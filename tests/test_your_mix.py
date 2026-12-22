"""Your Mix and what it relies on: repost history, seen posts, page layout, borrowed feeds and wide Mastodon trends."""
import asyncio
import sqlite3
import time
from collections import Counter

import httpx
import pytest
import respx
from starlette.testclient import TestClient

from crossposter import cache, feeds
from crossposter.adapters.base import AccountRecord
from crossposter.adapters.bluesky import to_post as bsky_post
from crossposter.adapters.mastodon import TREND_SERVERS, MastodonAdapter
from crossposter.db import DB
from crossposter.models import Account, Post
from crossposter.richtext import plain_segments


def mk(network, pid, handle="a", ago=1.0, by=None, by_ago=0.0, sources=(), **extra):
    now = time.time()
    return Post(network=network, id=pid, account_id=f"{network}:me", author=Account(network, handle, handle),
                created_at=now - ago * 3600, text=plain_segments(f"post {pid} says something of its own"),
                reposted_by=Account(network, by, by) if by else None, reposted_at=now - by_ago * 3600 if by else 0,
                extra={**extra, **({"sources": list(sources)} if sources else {})})


def test_everyone_who_reposted_is_remembered():
    db = DB(":memory:")
    cache.save_posts(db, [mk("bluesky", "at://1", by="ann", by_ago=3), mk("bluesky", "at://1", by="bob", by_ago=1)],
                     "bluesky:following")
    cache.save_posts(db, [mk("bluesky", "at://1", by="cat", by_ago=2)], "bluesky:following")
    cache.save_posts(db, [mk("bluesky", "at://1")], "bluesky:discover")
    [p] = cache.collapse(cache.candidates(db, ["bluesky:following"], 24))
    assert feeds.Ctx([p], set(), set()).follows_who_engaged(p) == ["ann", "bob", "cat"]
    assert p.reposted_by.handle == "bob"  # the latest


def test_old_post_reposted_now_is_a_candidate():
    db = DB(":memory:")
    cache.save_posts(db, [mk("mastodon", "1", ago=60, by="ann", by_ago=0.5), mk("mastodon", "2", ago=60),
                          mk("mastodon", "3", ago=2)], "mastodon:home")
    assert [p.id for p in cache.candidates(db, ["mastodon:home"], 24)] == ["1", "3"]


def test_database_from_an_earlier_version_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("create table posts (key text primary key, account_id text not null, network text not null, post_id text "
                "not null, created_at real not null, fetched_at real not null, sources text not null, data text not null)")
    con.execute("insert into posts values('k', 'a', 'bluesky', '1', 123.0, 1, '[]', '{}')")
    con.commit()
    con.close()
    for _ in range(2):  # opening it again changes nothing
        assert DB(path).one("select active_at from posts")["active_at"] == 123.0


def ranked(posts):
    return [feeds.Ranked(p, float(-i)) for i, p in enumerate(posts)]


def test_layout_caps_each_person_and_reserves_room():
    busy = [mk("bluesky", f"b{i}", "busy") for i in range(20)]
    others = [mk("bluesky", f"o{i}", f"o{i}") for i in range(40)]
    masto = [mk("mastodon", f"m{i}", f"m{i}") for i in range(20)]
    out = [r.post for r in feeds.lay_out(ranked(busy + others + masto), 2, {"mastodon": 1 / 3})]
    assert len(out) == 80 and len({p.id for p in out}) == 80
    page = out[:feeds.PAGE]
    assert page[0].id == "b0"
    assert Counter(p.author.handle for p in page)["busy"] == 2
    assert Counter(p.network for p in page)["mastodon"] == 8
    # Someone who only reposts counts too, and with nobody else to show the cap gives way.
    boosts = [mk("bluesky", f"r{i}", f"w{i}", by="booster") for i in range(5)]
    assert len(feeds.lay_out(ranked(boosts), 2, {"mastodon": 0.5})) == 5
    assert feeds.lay_out(ranked(busy)) == ranked(busy)


def test_pool_keeps_every_source_when_one_is_busy():
    posts = [mk("bluesky", f"f{i}", sources=["bluesky:following"], ago=i * 0.01) for i in range(100)] + \
            [mk("bluesky", f"y{i}", sources=["bluesky:for-you"], ago=20 + i) for i in range(10)]
    got = Counter(p.extra["sources"][0] for p in feeds.fair_share(posts, 40))
    assert got == {"bluesky:for-you": 10, "bluesky:following": 30}


class Fake:
    network, account_id = "bluesky", "bluesky:me"
    rec = AccountRecord("bluesky:me", "bluesky", "me", "me", "", "", "", {})

    def __init__(self, posts):
        self.posts = posts

    async def timeline(self, source, cursor=None, limit=30):
        from crossposter.models import Page
        return Page([p for p in self.posts if source == "bluesky:following"])


def test_seen_posts_leave_the_mix_but_scrolling_stays_put():
    db = DB(":memory:")
    me = Fake([mk("bluesky", f"at://{i}", f"h{i}", ago=1 + i / 10) for i in range(60)])
    feeds.invalidate()

    async def go():
        first = await feeds.run(db, [me], feeds.MIX)
        assert len(first.ranked) == 60 and first.hidden == 0
        shown = [r.post.ident for r in first.ranked[:25]]
        cache.mark_seen(db, shown + shown)
        later = await feeds.run(db, [me], feeds.MIX, fresh=True)
        assert len(later.ranked) == 35 and later.hidden == 25
        assert not {r.post.ident for r in later.ranked} & set(shown)
        assert (await feeds.run(db, [me], feeds.MIX, page_of=first.id)) is first
        assert len((await feeds.run(db, [me], feeds.MIX, include_seen=True)).ranked) == 60

    try:
        asyncio.run(go())
    finally:
        feeds.invalidate()


def test_mix_ranks_and_filters_strangers():
    lf = feeds.your_mix()
    assert not lf.error and lf.path is None
    posts = [mk("bluesky", "top", "s1", sources=["bluesky:for-you"], ranks={"bluesky:for-you": 0}),
             mk("bluesky", "low", "s2", sources=["bluesky:for-you"], ranks={"bluesky:for-you": 99}),
             mk("bluesky", "labelled", "s3", sources=["bluesky:discover"], labels=["spam"]),
             mk("bluesky", "note", "s4", sources=["bluesky:for-you"], pinned=True),
             mk("bluesky", "friend", "f1", sources=["bluesky:following"], labels=["bot"])]
    liked = mk("bluesky", "liked", "s5", sources=["bluesky:discover"])
    liked.liked = True
    out = feeds.rank(lf, posts + [liked], feeds.Ctx(posts, set(), set()))
    assert [r.post.id for r in out] == ["top", "friend", "low"]
    assert out[0].terms["people with your taste liked it"] > 0


def test_bluesky_reposts_pins_and_labels_are_read():
    view = {"uri": "at://x/app.bsky.feed.post/1", "cid": "c", "author": {"did": "did:x", "handle": "x.test",
            "labels": [{"val": "!no-unauthenticated"}, {"val": "spam"}]}, "record": {"text": "hi", "createdAt": "2026-01-01T00:00:00Z"}}
    p = bsky_post(view, "bluesky:me", {"$type": "app.bsky.feed.defs#reasonRepost", "indexedAt": "2026-01-03T00:00:00Z",
                                       "by": {"did": "did:y", "handle": "y.test"}})
    assert p.active_at - p.created_at == 2 * 86400 and p.extra["labels"] == ["spam"] and "pinned" not in p.extra
    assert bsky_post(view, "bluesky:me", {"$type": "app.bsky.feed.defs#reasonPin"}).extra["pinned"]


def status(n, host, acct="ann", **kw):
    return {"id": str(n), "uri": f"https://{host}/s/{n}", "url": f"https://{host}/@{acct}/{n}", "content": "<p>hello</p>",
            "created_at": "2026-12-22T08:00:00.000Z", "account": {"id": "1", "acct": acct, "username": acct}, **kw}


@pytest.fixture
def masto(monkeypatch):
    monkeypatch.setattr(MastodonAdapter, "_local_ids", {})
    monkeypatch.setattr(MastodonAdapter, "_avoided", {})
    rec = AccountRecord("mastodon:1", "mastodon", "1", "me@home.example", "", "", "https://home.example", {"access_token": "t"})
    return MastodonAdapter(rec, DB(":memory:"))


def test_wide_trends_merge_servers_and_respect_blocks(masto):
    a, b = TREND_SERVERS[:2]
    shared = status(5, a, favourites_count=9)
    with respx.mock(assert_all_called=False) as r:
        home = "https://home.example/api/v1"
        r.get(f"{home}/mutes").respond(json=[{"acct": f"rude@{a}"}])
        r.get(f"{home}/blocks").respond(json=[])
        r.get(f"{home}/domain_blocks").respond(json=["bad.example"])
        r.get(f"https://{a}/api/v1/trends/statuses").respond(json=[
            status(4, a), shared, status(6, a, "rude"), status(7, a, "x@bad.example")])
        r.get(f"https://{b}/api/v1/trends/statuses").respond(json=[
            {**shared, "id": "777", "favourites_count": 2, "account": {"id": "8", "acct": f"ann@{a}", "username": "ann"}}])
        r.get(url__regex=r".*/trends/statuses.*").mock(side_effect=httpx.ConnectError("down"))
        posts = asyncio.run(masto.timeline("mastodon:trending-wide")).posts
    assert [(p.id, p.extra["trending_on"], p.likes) for p in posts] == [(f"https://{a}/s/5", 2, 9), (f"https://{a}/s/4", 1, 0)]
    assert posts[0].author.handle == f"ann@{a}"


def test_posts_from_other_servers_are_acted_on_through_yours(masto):
    p = Post(network="mastodon", id="https://far.example/s/5", account_id="mastodon:1", author=Account("mastodon", "1", "z"),
             created_at=0)
    with respx.mock as r:
        search = r.get("https://home.example/api/v2/search").respond(json={"statuses": [status(42, "far.example")]})
        fav = r.post("https://home.example/api/v1/statuses/42/favourite").respond(json={})
        boost = r.post("https://home.example/api/v1/statuses/42/reblog").respond(json={})

        async def go():
            await masto.like(p, True)
            await masto.repost(p, True)
        asyncio.run(go())
        assert fav.called and boost.called and search.call_count == 1


def test_your_own_servers_copy_wins_when_merged():
    far = mk("mastodon", "https://far.example/s/5", uri="https://far.example/s/5", elsewhere="far.example",
             sources=["mastodon:trending-wide"], trending_on=4)
    near = mk("mastodon", "42", uri="https://far.example/s/5", sources=["mastodon:home"], by="ann")
    far.likes, near.likes, near.liked = 90, 3, True
    [p] = cache.collapse([far, near])
    assert p.id == "42" and p.liked and p.likes == 90 and p.extra["trending_on"] == 4
    assert set(p.extra["sources"]) == {"mastodon:home", "mastodon:trending-wide"} and p.extra["boosted_by"] == ["ann"]


def test_mix_in_the_app():
    from crossposter.app import app, db
    try:
        with TestClient(app, base_url="https://testserver") as c:
            home = c.get("/").text
            assert home.index("?custom=your_mix") < home.index("?custom=combined")
            assert 'data-refresh="/timeline?custom=your_mix&amp;fresh=1"' in home
            page = c.get("/timeline?custom=your_mix").text
            assert "data-seen=" in page and "Something went wrong" not in page and "page_of=" in page
            assert c.post("/seen", json={"posts": ["bluesky:one", 5, "x" * 2000]}).status_code == 204
            assert cache.seen(db) >= {"bluesky:one"} and "x" * 2000 not in cache.seen(db)
            c.post("/settings/mix", data={"share": "0.5"})
            assert feeds.reserved(db, feeds.your_mix())["mastodon"] == 0.5
            assert "Your Mix" in c.get("/settings").text
    finally:
        db.x("delete from kv where key='mix_mastodon_share'")
        db.x("delete from seen_posts")
        feeds.invalidate()
