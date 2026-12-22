"""Custom feeds: plain Python files in the feeds/ folder.

A feed file defines `feed = Feed(...)`, an optional `keep(post, ctx) -> bool` and a
`score(post, ctx)` that returns a number, or a dict of named numbers (shown as the
"why am I seeing this" breakdown). Files reload automatically when you save them.

Starter feeds ship in the repo's feeds/ folder; any your feeds folder doesn't have yet are offered
under "Add more feeds" on the Feeds page. Tab order and which feeds show on Home (set on the Arrange tabs page) are
saved in the database (feed_prefs), not in the files.

Feed(languages=["en", "fr"]) keeps only posts tagged in those languages (untagged posts stay). Leave it out
to follow Settings → Languages, or pass languages=[] to show every language whatever that setting says.

Your Mix (your_mix.py, next to this file) is built in, so it improves with every app update. Copy it on the Feeds page
to make your own version.

Three options shape the finished page rather than the scores:
    hide_seen=True                   leave out posts that have already been on your screen
    per_author=2                     at most this many posts by one person (or reposted by them) on each page
    reserve={"mastodon": 1/3}        keep at least this share of each page for a network or one of the sources

Sources a feed can draw from:
    bluesky:following      bluesky:discover        bluesky:for-you            bluesky:with-friends
    bluesky:feed:<at:// uri>                       bluesky:list:<at:// uri>
    mastodon:home          mastodon:local          mastodon:public            mastodon:trending
    mastodon:trending-wide (about ten servers)     mastodon:list:<id>         mastodon:tag:<name>
    x:home (costs money)
"""
from __future__ import annotations

import asyncio
import bisect
import hashlib
import importlib.util
import json
import logging
import math
import secrets
import sys
import time
from collections import Counter, OrderedDict, defaultdict
from urllib.parse import urlsplit
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from . import cache
from .config import settings
from .models import Account, Post

log = logging.getLogger(__name__)

__all__ = ["Feed", "Ctx", "Post", "Account"]


@dataclass
class Feed:
    name: str
    sources: list[str]
    window_hours: float = 24
    description: str = ""
    limit: int = 300            # most posts to rank, shared evenly between the networks in sources
    include_replies: bool = True
    languages: list[str] | None = None  # e.g. ["en", "fr"]; None follows Settings → Languages, [] shows every language
    hide_seen: bool = False     # leave out posts that have already been on screen
    per_author: int | None = None  # most posts per person on each page
    reserve: dict[str, float] = field(default_factory=dict)  # least share of each page for a network or source


# Tags that mean "no particular language": undetermined, no text, media/hashtags/emoji only (X uses the q* ones).
NO_LANGUAGE = {"", "und", "zxx", "mul", "mis", "qme", "qht", "qam", "qct", "qst", "art"}


LANGUAGE_NAMES = {
    "ar": "Arabic", "ca": "Catalan", "cs": "Czech", "cy": "Welsh", "da": "Danish", "de": "German", "el": "Greek",
    "en": "English", "eo": "Esperanto", "es": "Spanish", "et": "Estonian", "eu": "Basque", "fa": "Persian",
    "fi": "Finnish", "fr": "French", "ga": "Irish", "gl": "Galician", "he": "Hebrew", "hi": "Hindi",
    "hu": "Hungarian", "id": "Indonesian", "is": "Icelandic", "it": "Italian", "ja": "Japanese", "ko": "Korean",
    "lt": "Lithuanian", "lv": "Latvian", "nb": "Norwegian", "nl": "Dutch", "nn": "Norwegian Nynorsk",
    "no": "Norwegian", "pl": "Polish", "pt": "Portuguese", "ro": "Romanian", "ru": "Russian", "sk": "Slovak",
    "sl": "Slovenian", "sr": "Serbian", "sv": "Swedish", "th": "Thai", "tl": "Tagalog", "tr": "Turkish",
    "uk": "Ukrainian", "vi": "Vietnamese", "zh": "Chinese",
}


def networks_of(sources: list[str]) -> list[str]:
    """The networks a list of sources draws on, in order: ["bluesky:following", "mastodon:home"] -> ["bluesky", "mastodon"]."""
    return list(dict.fromkeys(s.split(":", 1)[0] for s in sources))


def language_name(code: str) -> str:
    return LANGUAGE_NAMES.get(code, code)


def seen_languages(db, hours: float = 48) -> dict[str, int]:
    """How many recently cached posts are tagged with each language, most common first."""
    counts: dict[str, int] = defaultdict(int)
    for row in db.q("select data from posts where created_at > ?", (time.time() - hours * 3600,)):
        for c in post_languages(Post.from_dict(json.loads(row["data"]))):
            counts[c] += 1
    return dict(sorted(counts.items(), key=lambda kv: -kv[1]))


def lang_code(tag: str) -> str:
    """The primary language of a tag, lower case: "en-GB" -> "en", "pt_BR" -> "pt". "" for no particular language."""
    code = (tag or "").strip().lower().replace("_", "-").split("-")[0]
    return "" if code in NO_LANGUAGE else code


def post_languages(post: Post) -> set[str]:
    """Every language a post is tagged with (Bluesky allows several). Empty when it isn't tagged."""
    tags = [post.lang, *(post.extra.get("langs") or [])]
    return {c for c in map(lang_code, tags) if c}


def in_language(post: Post, languages, untagged: bool = True) -> bool:
    """True when the post is tagged with any of `languages`, or isn't tagged and `untagged` is True."""
    wanted = {lang_code(c) for c in languages} - {""}
    got = post_languages(post)
    return untagged if not got else bool(got & wanted)


def feed_languages(feed: Feed, db=None) -> list[str]:
    """The languages a feed keeps: its own list, or the Settings choice when it has none. [] means all."""
    if feed.languages is not None:
        return list(feed.languages)
    return list(db.get("languages", [])) if db is not None else []


def pool(db, feed: Feed) -> list[Post]:
    """The posts a feed ranks: cached candidates, cross-posts merged, other languages dropped, shared fairly."""
    posts = cache.collapse(cache.candidates(db, feed.sources, feed.window_hours))
    langs = feed_languages(feed, db)
    if langs:
        posts = [p for p in posts if in_language(p, langs)]
    return fair_share(posts, feed.limit)


class Ctx:
    """Helpers passed to keep() and score(). Everything here works on cached data; no network calls."""

    def __init__(self, posts: list[Post], my_handles: set[str], muted: set[str], now: float | None = None):
        self.posts = posts
        self.my_handles = my_handles
        self.muted = muted
        self.now = now or time.time()
        self._eng: dict[str, list[int]] = defaultdict(list)
        for p in posts:
            self._eng[p.network].append(p.engagement)
        for v in self._eng.values():
            v.sort()
        self._spread: dict[str, dict[str, set[str]]] | None = None
        self._by_field: dict[str, dict[str, list[float]]] = {}

    def age_hours(self, post: Post) -> float:
        """How many hours ago the post was made, or reposted by someone you follow if that's more recent."""
        return max(0.0, (self.now - post.active_at) / 3600)

    def normalised_engagement(self, post: Post) -> float:
        """0..1: the share of posts from the same network in this feed with less engagement."""
        values = self._eng.get(post.network) or [0]
        return bisect.bisect_left(values, post.engagement) / max(1, len(values))

    def normalised(self, post: Post, value: str | Callable[[Post], float]) -> float:
        """0..1: the share of posts from the same network in this feed with a lower value.

        value is a Post field name like "replies", or a function of a post, e.g.
        lambda p: p.replies + p.quotes. Use it instead of raw counts when mixing networks."""
        if isinstance(value, str):
            if value not in self._by_field:
                by_net: dict[str, list[float]] = defaultdict(list)
                for p in self.posts:
                    by_net[p.network].append(getattr(p, value))
                self._by_field[value] = {n: sorted(v) for n, v in by_net.items()}
            values = self._by_field[value].get(post.network) or [0]
            mine = getattr(post, value)
        else:
            values = sorted(value(p) for p in self.posts if p.network == post.network) or [0]
            mine = value(post)
        return bisect.bisect_left(values, mine) / max(1, len(values))

    def follows_who_engaged(self, post: Post) -> list[str]:
        """Handles of people you follow who reposted or boosted this post, as seen in your timelines."""
        return list(dict.fromkeys(post.extra.get("boosted_by") or []))

    @staticmethod
    def place_in(post: Post, source: str) -> float:
        """How high a source ranked the post: 1 at the top, falling to 0 at its 100th post. 0 if it wasn't there."""
        place = (post.extra.get("ranks") or {}).get(source)
        return 0.0 if place is None else max(0.0, 1 - place / 100)

    @staticmethod
    def trending_servers(post: Post) -> int:
        """How many Mastodon servers the post is trending on, from mastodon:trending-wide."""
        return post.extra.get("trending_on") or 0

    @staticmethod
    def seen_in(post: Post) -> list[str]:
        """The sources this post was fetched from, e.g. ["bluesky:following", "bluesky:discover"]."""
        return list(post.extra.get("sources") or [])

    def is_mine(self, post: Post) -> bool:
        """True for posts from your own connected accounts."""
        return post.author.handle in self.my_handles

    @staticmethod
    def in_language(post: Post, *languages: str, untagged: bool = True) -> bool:
        """True if the post is in any of these languages ("en", "fr"...); untagged posts count unless untagged=False."""
        return in_language(post, languages, untagged)

    @staticmethod
    def languages(post: Post) -> set[str]:
        """The languages a post is tagged with, as short codes like {"en"}. Empty when untagged."""
        return post_languages(post)

    def is_muted(self, post: Post) -> bool:
        """True for authors on your muted list (they are already left out before keep() runs)."""
        return post.author.handle in self.muted

    @staticmethod
    def log1p(x: float) -> float:
        """log(1 + x), clamped at 0: tames big counts like likes so one viral post doesn't swamp the rest."""
        return math.log1p(max(0.0, x))

    @staticmethod
    def links(post: Post) -> list[str]:
        """The web links in a post (its link card and any links in the text), normalised so the same page matches."""
        urls = ([post.card.url] if post.card else []) + [s.href for s in post.text if s.kind == "link" and s.href]
        return list(dict.fromkeys(u for u in map(normalise_url, urls) if u))

    @staticmethod
    def tags(post: Post) -> list[str]:
        """The hashtags in a post, lower case and without the #."""
        return list(dict.fromkeys((s.target or s.text).lstrip("#").lower() for s in post.text if s.kind == "tag"))

    def _topics(self) -> dict[str, dict[str, set[str]]]:
        if self._spread is None:
            spread: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
            for p in self.posts:
                who = (p.reposted_by or p.author).handle
                for topic in [f"link:{u}" for u in self.links(p)] + [f"tag:{t}" for t in self.tags(p)]:
                    spread[topic][p.network].add(who)
                    for o in p.also_on:
                        spread[topic][o["network"]].add(p.author.handle)
            self._spread = spread
        return self._spread

    def networks_discussing(self, post: Post) -> set[str]:
        """Every network where this post, or a post sharing one of its links, shows up in this feed's candidates."""
        nets = {post.network} | {o["network"] for o in post.also_on}
        for u in self.links(post):
            nets |= set(self._topics().get(f"link:{u}", {}))
        return nets

    def people_sharing_link(self, post: Post) -> int:
        """How many different people (across every network) shared any of this post's links."""
        who: set[str] = set()
        for u in self.links(post):
            for handles in self._topics().get(f"link:{u}", {}).values():
                who |= handles
        return len(who)

    def tag_networks(self, tag: str) -> set[str]:
        """The networks where a hashtag is being used in this feed's candidates."""
        return set(self._topics().get(f"tag:{tag.lstrip('#').lower()}", {}))


_TRACKING = ("utm_", "fbclid", "gclid", "ref_src", "mc_")


def normalise_url(url: str) -> str:
    """Strip scheme, www., tracking parameters and trailing slashes so two shares of one page compare equal."""
    try:
        u = urlsplit(url.strip())
    except ValueError:
        return ""
    if not u.netloc:
        return ""
    host = u.netloc.lower().removeprefix("www.")
    query = "&".join(q for q in u.query.split("&") if q and not q.lower().startswith(_TRACKING))
    return host + u.path.rstrip("/") + ("?" + query if query else "")


@dataclass
class LoadedFeed:
    slug: str
    path: Path | None
    feed: Feed | None
    keep: Callable | None
    score: Callable | None
    source: str
    mtime: float
    error: str = ""
    builtin: bool = False

    @property
    def networks(self) -> list[str]:
        return networks_of(self.feed.sources) if self.feed else []


def _combined_score(post: Post, ctx: Ctx) -> float:
    return post.active_at


COMBINED_SOURCE = '''# Built in: your Following (Bluesky), Home (Mastodon) and, if enabled, X home, newest first.
feed = Feed(name="Combined", sources=["bluesky:following", "mastodon:home", "x:home"], window_hours=48)

def score(post, ctx):
    return post.active_at  # when it was posted, or reposted by someone you follow
'''

COMBINED = LoadedFeed(slug="combined", path=None, builtin=True, keep=None, score=_combined_score,
                      feed=Feed(name="Combined", sources=["bluesky:following", "mastodon:home", "x:home"],
                                window_hours=48, description="Following and Home from every network, newest first."),
                      source=COMBINED_SOURCE, mtime=0)

_loaded: dict[str, LoadedFeed] = {}


def _load(path: Path) -> LoadedFeed:
    slug = path.stem
    source = path.read_text(encoding="utf-8")
    mtime = path.stat().st_mtime
    modname = f"crossposter_user_feeds.{slug}"
    try:
        spec = importlib.util.spec_from_file_location(modname, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[modname] = module
        spec.loader.exec_module(module)
        feed = getattr(module, "feed", None)
        if not isinstance(feed, Feed):
            raise ValueError("the file must define feed = Feed(name=..., sources=[...])")
        score = getattr(module, "score", None)
        if not callable(score):
            raise ValueError("the file must define score(post, ctx)")
        return LoadedFeed(slug, path, feed, getattr(module, "keep", None), score, source, mtime)
    except Exception as e:
        log.warning("feed %s failed to load: %s", path, e)
        return LoadedFeed(slug, path, None, None, None, source, mtime, error=f"{type(e).__name__}: {e}")


def all_feeds(feeds_dir: Path | None = None) -> list[LoadedFeed]:
    """Every feed file, reloading any that changed on disk."""
    d = feeds_dir or settings.feeds_dir
    if d not in _upgraded:
        _upgraded.add(d)
        upgrade_starters(d)
    out = [your_mix(), COMBINED]
    paths = sorted(d.glob("*.py")) if d.exists() else []
    out += [_cached_load(path) for path in paths if not path.name.startswith("_")]
    return out


MIX = "your_mix"
MIX_PATH = Path(__file__).resolve().parent / "your_mix.py"


def your_mix() -> LoadedFeed:
    """The built-in main feed. path is None like Combined's: it ships with the app, so it's copied rather than edited."""
    cached = _loaded.get(str(MIX_PATH))
    if cached is None or cached.mtime != MIX_PATH.stat().st_mtime:
        cached = _loaded[str(MIX_PATH)] = replace(_load(MIX_PATH), path=None, builtin=True)
    return cached


def get_feed(slug: str, feeds_dir: Path | None = None) -> LoadedFeed | None:
    return next((f for f in all_feeds(feeds_dir) if f.slug == slug), None)


STARTER_DIR = Path(__file__).resolve().parent.parent / "feeds"


def _cached_load(path: Path) -> LoadedFeed:
    cached = _loaded.get(str(path))
    if cached is None or cached.mtime != path.stat().st_mtime:
        cached = _loaded[str(path)] = _load(path)
    return cached


def starter_feeds(feeds_dir: Path | None = None, starter_dir: Path | None = None) -> list[LoadedFeed]:
    """Bundled feeds that aren't in your feeds folder yet (new ones arrive with app updates)."""
    d = feeds_dir or settings.feeds_dir
    src = starter_dir or STARTER_DIR
    if not src.exists() or (d.exists() and d.resolve() == src.resolve()):
        return []
    have = {p.stem for p in d.glob("*.py")} if d.exists() else set()
    removed = {p.stem.removeprefix("_removed_") for p in d.glob("_removed_*.py")} if d.exists() else set()
    return [_cached_load(p) for p in sorted(src.glob("*.py"))
            if not p.name.startswith("_") and p.stem not in have and p.stem not in removed]


# sha256 of earlier versions of starter feeds. An installed copy that still matches one (you never
# edited it) is replaced with the current version, so fixes reach feeds people already added.
OLD_STARTERS = {
    "links_and_reading": {"94ab27dc8cce87b7f59ea6df7dff33092d35ebbe7e01c8e291875098a800cdbf"},
}
_upgraded: set[Path] = set()


def _digest(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode()).hexdigest()


def upgrade_starters(feeds_dir: Path | None = None, starter_dir: Path | None = None) -> list[str]:
    """Update installed starter feeds you haven't edited to their latest version. Returns the slugs updated."""
    d = feeds_dir or settings.feeds_dir
    src = starter_dir or STARTER_DIR
    if not src.exists() or not d.exists() or d.resolve() == src.resolve():
        return []
    done = []
    for slug, old in OLD_STARTERS.items():
        mine, new = d / f"{slug}.py", src / f"{slug}.py"
        try:
            if mine.is_file() and new.is_file() and _digest(mine.read_text(encoding="utf-8")) in old:
                mine.write_text(new.read_text(encoding="utf-8"), encoding="utf-8")
                done.append(slug)
        except OSError as e:
            log.warning("couldn't update starter feed %s: %s", slug, e)
    return done


def install_starter(slug: str, feeds_dir: Path | None = None, starter_dir: Path | None = None) -> bool:
    d = feeds_dir or settings.feeds_dir
    src = (starter_dir or STARTER_DIR) / f"{slug}.py"
    if not src.is_file() or (d / src.name).exists():
        return False
    d.mkdir(parents=True, exist_ok=True)
    (d / src.name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    (d / f"_removed_{slug}.py").unlink(missing_ok=True)
    return True


def remove_feed(slug: str, feeds_dir: Path | None = None) -> bool:
    """Set a feed file aside as _removed_<slug>.py (ignored by the loader) rather than deleting it."""
    d = feeds_dir or settings.feeds_dir
    path = d / f"{slug}.py"
    if not path.is_file():
        return False
    path.replace(d / f"_removed_{slug}.py")
    _loaded.pop(str(path), None)
    invalidate(slug)
    return True


def arrange(items: list, prefs: dict, key: Callable = lambda lf: lf.slug) -> tuple[list, set[str]]:
    """Order items by the saved order (unlisted ones keep their given order, after), and return the hidden keys.

    The saved order holds the keys of every Home tab: custom feed slugs and native feed keys alike. Your Mix goes first
    until you've put it somewhere yourself."""
    order = {k: i for i, k in enumerate(prefs.get("order") or [])}
    order.setdefault(MIX, -1)
    ranked = sorted(enumerate(items), key=lambda t: (order.get(key(t[1]), len(order) + t[0]), t[0]))
    return [it for _, it in ranked], set(prefs.get("hidden") or [])


def save_arrangement(prefs: dict, tabs: list[tuple[str, bool, bool]], present: set[str]) -> dict:
    """New prefs from the Arrange page: tabs is [(key, visible, visible_by_default)] in the chosen order.

    Tabs that aren't listed right now (say an account whose feeds couldn't be fetched) keep their saved place
    and visibility, so a network hiccup doesn't scramble the order."""
    keys = [k for k, _, _ in tabs]
    order = keys + [k for k in prefs.get("order") or [] if k not in keys and k not in present]
    hidden = {k for k in prefs.get("hidden") or [] if k not in present} | {k for k, vis, dflt in tabs if dflt and not vis}
    shown = {k for k in prefs.get("shown") or [] if k not in present} | {k for k, vis, dflt in tabs if vis and not dflt}
    return {**prefs, "order": order, "hidden": sorted(hidden), "shown": sorted(shown)}


@dataclass
class Ranked:
    post: Post
    score: float
    terms: dict[str, float] = field(default_factory=dict)


def rank(lf: LoadedFeed, posts: list[Post], ctx: Ctx) -> list[Ranked]:
    out = []
    for p in posts:
        if not lf.feed.include_replies and p.is_reply:
            continue
        if ctx.is_muted(p):
            continue
        if lf.keep and not lf.keep(p, ctx):
            continue
        s = lf.score(p, ctx)
        if isinstance(s, dict):
            terms = {k: float(v) for k, v in s.items()}
            out.append(Ranked(p, sum(terms.values()), terms))
        else:
            out.append(Ranked(p, float(s)))
    out.sort(key=lambda r: r.score, reverse=True)
    return out


def _quotas(counts: dict[str, int], limit: int) -> dict[str, int]:
    """Split limit evenly between groups; a group with fewer posts than its share gives the spare slots to the others."""
    quota, left, groups = {}, limit, sorted(counts, key=counts.get)
    for i, g in enumerate(groups):
        quota[g] = min(counts[g], left // (len(groups) - i))
        left -= quota[g]
    return quota


def fair_share(posts: list[Post], limit: int) -> list[Post]:
    """The newest `limit` posts, split evenly between networks so a busy one can't crowd out the rest, then evenly
    between the sources within each network. Order is kept."""
    if len(posts) <= limit:
        return posts
    size = Counter(s for p in posts for s in Ctx.seen_in(p))
    # A post found in several sources counts towards the smallest, which has the least to choose from.
    lane = {id(p): min(Ctx.seen_in(p), key=lambda s: size[s], default="") for p in posts}
    by_net = _quotas(Counter(p.network for p in posts), limit)
    quota = {(n, s): q for n, slots in by_net.items()
             for s, q in _quotas(Counter(lane[id(p)] for p in posts if p.network == n), slots).items()}
    out = []
    for p in posts:
        k = (p.network, lane[id(p)])
        if quota[k] > 0:
            quota[k] -= 1
            out.append(p)
    return out


PAGE = 25


def lay_out(ranked: list[Ranked], per_author: int | None = None, reserve: dict[str, float] | None = None) -> list[Ranked]:
    """Put ranked posts in reading order: best first, but with room for each reserved network or source, and no one
    person taking over a page. Both give way rather than leave a gap when there's nothing else to show."""
    reserve = {k: share for k, share in (reserve or {}).items() if share > 0}
    if not per_author and not reserve:
        return ranked

    def people(p: Post) -> set[str]:
        return {a.handle for a in (p.author, p.reposted_by) if a}

    left, out = list(ranked), []
    groups = {id(r): {r.post.network, *Ctx.seen_in(r.post)} for r in ranked}
    on_page: Counter = Counter()
    placed: Counter = Counter()
    while left:
        if len(out) % PAGE == 0:
            on_page.clear()
        room = [r for r in left if all(on_page[h] < per_author for h in people(r.post))] if per_author else left
        room = room or left
        owed = {g: share * (len(out) + 1) - placed[g] for g, share in reserve.items()}
        pick = room[0]
        for g in sorted((g for g, n in owed.items() if n >= 1), key=owed.get, reverse=True):
            match = next((r for r in room if g in groups[id(r)]), None)
            if match:
                pick = match
                break
        left.remove(pick)
        out.append(pick)
        on_page.update(people(pick.post))
        placed.update(g for g in reserve if g in groups[id(pick)])
    return out


@dataclass
class Result:
    """One ranking of a feed. Paging asks for the same one by its id, so posts don't shift or vanish as you scroll."""
    id: str
    at: float
    ranked: list[Ranked]
    hidden: int = 0      # posts left out because they've already been on screen


_results: dict[str, Result] = {}
_paging: OrderedDict[str, Result] = OrderedDict()


def invalidate(slug: str | None = None) -> None:
    """Forget ranked results, for one feed or all of them, so the next view ranks afresh."""
    if slug is None:
        _results.clear()
    else:
        _results.pop(slug, None)


def reserved(db, lf: LoadedFeed) -> dict[str, float]:
    """The shares a feed keeps for each network. Your Mix's Mastodon share can be changed in Settings."""
    share = db.get("mix_mastodon_share") if lf.slug == MIX else None
    return lf.feed.reserve if share is None else {**lf.feed.reserve, "mastodon": share}


async def ranking(db, adapters, lf: LoadedFeed, include_seen: bool = False) -> tuple[list[Ranked], int, int]:
    """Refresh the feed's sources if stale, then rank cached posts. Returns the posts in reading order, how many were
    left out as already seen, and how many candidates there were."""
    await cache.refresh(db, adapters, lf.feed.sources)
    posts = pool(db, lf.feed)
    ctx = Ctx(posts, {a.rec.handle for a in adapters}, set(db.get("muted", [])))
    old = cache.seen(db) if lf.feed.hide_seen and not include_seen else set()
    reserve = reserved(db, lf)
    # A network you haven't connected can't fill its share.
    connected = {a.network for a in adapters}
    reserve = {k: v for k, v in reserve.items() if k.split(":", 1)[0] in connected}

    def work() -> tuple[list[Ranked], int]:
        ranked = rank(lf, posts, ctx)
        new = [r for r in ranked if r.post.ident not in old]
        return lay_out(new, lf.feed.per_author, reserve), len(ranked) - len(new)

    try:
        ranked, hidden = await asyncio.wait_for(asyncio.to_thread(work), timeout=settings.feed_timeout_seconds)
    except asyncio.TimeoutError:
        raise RuntimeError(f"Feed took longer than {settings.feed_timeout_seconds:g}s to rank and was stopped.")
    return ranked, hidden, len(posts)


async def run(db, adapters, slug: str, fresh: bool = False, page_of: str = "", include_seen: bool = False) -> Result:
    """Rank a feed. A ranking is reused for two minutes, or for as long as you keep scrolling it (page_of is its id)."""
    if page_of in _paging:
        _paging.move_to_end(page_of)
        return _paging[page_of]
    lf = get_feed(slug)
    if lf is None:
        raise KeyError(slug)
    if lf.error:
        raise RuntimeError(lf.error)
    hit = _results.get(slug)
    if hit and not fresh and not include_seen and time.time() - hit.at < 120 and hit.at > lf.mtime:
        return hit
    ranked, hidden, _ = await ranking(db, adapters, lf, include_seen)
    result = Result(secrets.token_hex(4), time.time(), ranked, hidden)
    if not include_seen:
        _results[slug] = result
    _paging[result.id] = result
    while len(_paging) > 8:
        _paging.popitem(last=False)
    return result


def all_sources(feeds_dir: Path | None = None) -> list[str]:
    srcs = []
    for lf in all_feeds(feeds_dir):
        if lf.feed:
            srcs += lf.feed.sources
    return list(dict.fromkeys(srcs))
