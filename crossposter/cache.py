"""A rolling local cache of posts. Custom feeds rank what is in here, and actions look posts up by key."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time

from . import people
from .adapters.x import reading_enabled
from .config import settings
from .models import Post

log = logging.getLogger(__name__)
FETCH_EVERY = 300  # seconds between background refreshes of one source
FETCH_SLOWLY = {"mastodon:trending-wide": 1800}  # asks other people's servers, and trends change slowly


def save_posts(db, posts: list[Post], source: str | None = None) -> None:
    now = time.time()
    merged: dict[str, tuple[dict, set[str]]] = {}
    for p in posts:
        if p.key in merged:
            old, sources = merged[p.key]
        else:
            row = db.one("select sources, data from posts where key=?", (p.key,))
            old, sources = (json.loads(row["data"]), set(json.loads(row["sources"]))) if row else ({}, set())
        if source:
            sources.add(source)
        merged[p.key] = (_keep_history(p, old), sources)
    rows = [(k, d["account_id"], d["network"], d["id"], d["created_at"], now, json.dumps(sorted(sources)), json.dumps(d),
             max(d["created_at"], d["reposted_at"])) for k, (d, sources) in merged.items()]
    db.xmany("""insert into posts(key, account_id, network, post_id, created_at, fetched_at, sources, data, active_at)
                values(?, ?, ?, ?, ?, ?, ?, ?, ?)
                on conflict(key) do update set fetched_at=excluded.fetched_at, sources=excluded.sources,
                data=excluded.data, active_at=excluded.active_at""", rows)
    people.remember(db, [a for p in posts for a in (p.author, p.reposted_by, p.quote.author if p.quote else None) if a])


def _keep_history(p: Post, old: dict) -> dict:
    """The post as fetched now, plus what only earlier fetches knew: everyone who reposted it, and its place in
    each ranked feed it came from. A network returns one reposter at a time, so without this the last one wins."""
    new, was = p.to_dict(), old.get("extra") or {}
    before = old.get("reposted_by") or {}
    boosters = list(dict.fromkeys(h for h in [*(was.get("boosted_by") or []), before.get("handle"),
                                              *(p.extra.get("boosted_by") or []),
                                              p.reposted_by.handle if p.reposted_by else None] if h))
    if boosters:
        new["extra"]["boosted_by"] = boosters
    if (old.get("reposted_at") or 0) > p.reposted_at or not p.reposted_by:
        new["reposted_by"] = old.get("reposted_by") or new["reposted_by"]
        new["reposted_at"] = max(old.get("reposted_at") or 0, p.reposted_at)
    if was.get("ranks"):
        new["extra"]["ranks"] = {**was["ranks"], **(p.extra.get("ranks") or {})}
    return new


SEEN_DAYS = 14


def mark_seen(db, idents: list[str]) -> None:
    """Remember posts that were on screen, so feeds with hide_seen leave them out next time."""
    now = time.time()
    db.xmany("insert or ignore into seen_posts(ident, at) values(?, ?)", [(i, now) for i in dict.fromkeys(idents)])


def seen(db) -> set[str]:
    return {r["ident"] for r in db.q("select ident from seen_posts")}


def get_post(db, key: str) -> Post | None:
    row = db.one("select data from posts where key=?", (key,))
    return Post.from_dict(json.loads(row["data"])) if row else None


def update_post(db, post: Post) -> None:
    db.x("update posts set data=? where key=?", (json.dumps(post.to_dict()), post.key))


def candidates(db, sources: list[str], window_hours: float) -> list[Post]:
    """Posts from any of the given sources, newest first, within the window. extra["sources"] lists where each was seen.

    A post counts from when it was written, or from when someone you follow reposted it if that's later."""
    since = time.time() - window_hours * 3600
    wanted = set(sources)
    out = []
    for row in db.q("select sources, data from posts where active_at > ? order by active_at desc", (since,)):
        srcs = json.loads(row["sources"])
        if wanted & set(srcs):
            p = Post.from_dict(json.loads(row["data"]))
            p.extra["sources"] = srcs
            out.append(p)
    return out


def prune(db) -> None:
    db.x("delete from posts where fetched_at < ?", (time.time() - settings.cache_hours * 3600,))
    db.x("delete from seen_posts where at < ?", (time.time() - SEEN_DAYS * 86400,))
    db.x("delete from notifications where created_at < ?", (time.time() - 30 * 86400,))


async def refresh(db, adapters, sources: list[str], force: bool = False, pages: int = 2) -> list[str]:
    """Fetch each source for every account on that network. Returns any errors."""
    errors: list[str] = []
    turns = asyncio.Semaphore(4)

    async def fetch(a, src: str) -> None:
        stamp_key = f"fetched:{a.account_id}:{src}"
        if not force and time.time() - (db.get(stamp_key) or 0) < FETCH_SLOWLY.get(src, FETCH_EVERY):
            return
        cursor, place = None, 0
        async with turns:
            try:
                for _ in range(1 if a.network == "x" else pages):
                    page = await a.timeline(src, cursor, limit=50 if a.network != "x" else 20)
                    for p in page.posts:
                        p.extra["ranks"] = {src: place}
                        place += 1
                    save_posts(db, page.posts, src)
                    cursor = page.cursor
                    if not cursor:
                        break
                db.set(stamp_key, time.time())
            except Exception as e:  # one broken source shouldn't stop the others
                log.warning("refresh %s %s failed: %s", a.account_id, src, e)
                errors.append(f"{a.rec.handle} {src}: {e}")

    await asyncio.gather(*[fetch(a, src) for src in sources for a in adapters
                           if a.network == src.split(":", 1)[0] and (a.network != "x" or reading_enabled(db))])
    return errors


_ws = re.compile(r"\s+")
_url = re.compile(r"https?://\S+")


def _fingerprint(p: Post) -> str:
    text = _url.sub("", p.plain_text).lower()
    return _ws.sub(" ", re.sub(r"[^\w\s]", "", text)).strip()


def _union(extra: dict, key: str, values) -> None:
    """Add values to a list in extra, without repeats."""
    if values:
        extra[key] = list(dict.fromkeys([*(extra.get(key) or []), *values]))


def collapse(posts: list[Post]) -> list[Post]:
    """Merge duplicates: the same post fetched twice, or the same text cross-posted to two networks.

    Reposts of a post are folded into one entry; who reposted it is kept in extra["boosted_by"]."""
    by_id: dict[str, Post] = {}
    order: list[str] = []
    for p in posts:
        ident = p.ident
        if p.reposted_by:
            _union(p.extra, "boosted_by", [p.reposted_by.handle])
        if ident in by_id:
            keep = by_id[ident]
            if keep.extra.get("elsewhere") and not p.extra.get("elsewhere"):
                by_id[ident], keep, p = p, p, keep  # the copy from your own server knows what you've liked
            for what in ("boosted_by", "sources"):
                _union(keep.extra, what, p.extra.get(what))
            if p.extra.get("ranks"):
                keep.extra["ranks"] = {**p.extra["ranks"], **(keep.extra.get("ranks") or {})}
            if p.extra.get("trending_on"):
                keep.extra["trending_on"] = p.extra["trending_on"]
            # Servers only count what they've heard of, so the highest count is the closest to the truth.
            keep.likes, keep.reposts = max(keep.likes, p.likes), max(keep.reposts, p.reposts)
            keep.replies, keep.quotes = max(keep.replies, p.replies), max(keep.quotes, p.quotes)
            keep.liked, keep.reposted = keep.liked or p.liked, keep.reposted or p.reposted
            if p.reposted_at > keep.reposted_at:
                keep.reposted_by, keep.reposted_at = p.reposted_by, p.reposted_at
            continue
        by_id[ident] = p
        order.append(ident)
    out: list[Post] = []
    seen: dict[str, Post] = {}
    for ident in order:
        p = by_id[ident]
        fp = _fingerprint(p)
        twin = seen.get(fp) if len(fp) >= 20 else None
        if twin and twin.network != p.network and abs(twin.created_at - p.created_at) < 900:
            _union(twin.extra, "sources", p.extra.get("sources"))
            twin.also_on.append({"network": p.network, "url": p.url, "key": p.key})
            twin.likes += p.likes
            twin.reposts += p.reposts
            twin.replies += p.replies
            continue
        if len(fp) >= 20:
            seen[fp] = p
        out.append(p)
    return out
