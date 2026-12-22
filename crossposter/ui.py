"""FastHTML components: post cards, account chips, layout."""
from __future__ import annotations

import json
import time
from html import escape
from datetime import datetime
from urllib.parse import quote, urlencode

from fasthtml.common import (A, Article, Aside, Button, Details, Div, Footer, Form, Header, Img, Input, Label, Li, Main,
                             Nav, P, Small, Span, Strong, Summary, Title, Ul, Video, NotStr)

from . import sweets
from .models import NETWORK_LABELS, Account, Notification, Poll, Post, Segment
from .richtext import emoji_segments

ICONS = {
    "read": '<path d="M4 6h16M4 11h16M4 16h11M4 21h7"/>',
    "compose": '<path d="M4 20h4L19 9l-4-4L4 16zM14 6l4 4"/>',
    "bell": '<path d="M6 16V11a6 6 0 1 1 12 0v5l2 2H4zM10 20a2 2 0 0 0 4 0"/>',
    "feeds": '<path d="M4 7h9M19 7h1M4 17h1M11 17h9"/><circle cx="16" cy="7" r="2.5"/><circle cx="8" cy="17" r="2.5"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
    "reply": '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1.1-4.6A8 8 0 1 1 21 12z"/>',
    "repost": '<path d="M17 2l4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4M21 13v2a3 3 0 0 1-3 3H3"/>',
    "like": '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8l1 1.1L12 21l7.8-7.5 1-1.1a5.5 5.5 0 0 0 0-7.8z"/>',
    "crosspost": '<rect x="2.5" y="3" width="12" height="9" rx="2.5"/><rect x="9.5" y="12" width="12" height="9" rx="2.5"/><path d="M15 6.5h3.5a2 2 0 0 1 2 2V10M9 17.5H5.5a2 2 0 0 1-2-2V14"/>',
    "share": '<circle cx="6" cy="12" r="2.5"/><circle cx="18" cy="5.5" r="2.5"/><circle cx="18" cy="18.5" r="2.5"/><path d="M8.3 10.9l7.4-4.2M8.3 13.1l7.4 4.2"/>',
    "link": '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
    "send": '<path d="M12 3v12M7 8l5-5 5 5M5 14v5a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-5"/>',
    "quote": '<path d="M4 5h16v11H9l-5 4z"/><path d="M9 9h6M9 12h4"/>',
    "caret": '<path d="M6 9l6 6 6-6"/>',
    "external": '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
    "grip": '<circle cx="9" cy="6" r="1"/><circle cx="15" cy="6" r="1"/><circle cx="9" cy="12" r="1"/><circle cx="15" cy="12" r="1"/><circle cx="9" cy="18" r="1"/><circle cx="15" cy="18" r="1"/>',
    "why": '<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6V14M12 17.5v.01"/>',
}


def icon(name: str, cls: str = "icon") -> NotStr:
    return NotStr(f'<svg class="{cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
                  f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONS[name]}</svg>')


def safe(url: str | None) -> str:
    """Only http(s) and in-app links; anything else (javascript:, data:) becomes inert."""
    url = (url or "").strip()
    return url if url.startswith(("https://", "http://", "/")) else "#"


def ago(ts: float) -> str:
    d = max(0, time.time() - ts)
    if d < 60:
        return "now"
    if d < 3600:
        return f"{int(d // 60)}m"
    if d < 86400:
        return f"{int(d // 3600)}h"
    if d < 86400 * 7:
        return f"{int(d // 86400)}d"
    when = datetime.fromtimestamp(ts)
    return f"{when.day} {when:%b}"  # not %-d, which Windows' strftime doesn't have


def badge(network: str):
    return Span(NETWORK_LABELS.get(network, network), cls=f"badge badge-{network}", title=NETWORK_LABELS.get(network, network))


def profile_url(network: str, handle: str, account_id: str = "") -> str:
    url = f"/profile/{network}/{quote(handle)}"
    return url + ("?" + urlencode({"acct": account_id}) if account_id else "")


def thread_url(post: Post) -> str:
    return "/thread?" + urlencode({"key": post.key})


def avatar(acct: Account, size: str = "md"):
    if acct.avatar:
        return Img(src=acct.avatar, alt="", cls=f"avatar avatar-{size}", loading="lazy")
    initial = (acct.display_name or acct.handle or "?")[:1].upper()
    return Span(initial, cls=f"avatar avatar-{size} avatar-blank", aria_hidden="true")


def account_chip(acct: Account, account_id: str = ""):
    return A(avatar(acct, "sm"), Span(name_of(acct), " ", Small(acct.at_handle)), cls="chip",
             href=profile_url(acct.network, acct.handle, account_id))


def _emoji_img(url: str, code: str) -> str:
    return (f'<img src="{escape(safe(url))}" alt=":{escape(code)}:" title=":{escape(code)}:" class="emoji" '
            f'loading="lazy" decoding="async">')


def emoji_html(text: str, emojis: dict[str, str] | None) -> str:
    """Escaped text with custom :shortcode: emoji drawn as pictures."""
    return "".join(_emoji_img(s.href, s.target) if s.kind == "emoji" else escape(s.text)
                   for s in emoji_segments(text, emojis))


def emojify(text: str, emojis: dict[str, str] | None):
    return NotStr(emoji_html(text, emojis)) if emojis else text


def name_of(acct: Account):
    """An account's name in bold, with any custom emoji in it drawn."""
    return Strong(emojify(acct.name, acct.emojis))


def rich_text(segments: list[Segment], network: str, account_id: str):
    # Built as one HTML string: the text is shown with white-space: pre-wrap, so the
    # indentation FastHTML adds between child elements would appear as stray blank lines.
    parts = []
    for s in segments:
        text = escape(s.text)
        if s.kind == "link":
            parts.append(f'<a href="{escape(safe(s.href))}" target="_blank" rel="noopener noreferrer" class="link">{text}</a>')
        elif s.kind == "mention":
            href = profile_url(network, s.target or s.text.lstrip("@"), account_id)
            parts.append(f'<a href="{escape(href)}" class="mention">{text}</a>')
        elif s.kind == "emoji":
            parts.append(_emoji_img(s.href, s.target))
        elif s.kind == "tag":
            if network == "mastodon":
                href = f"/?feed=mastodon:tag:{quote(s.target)}&acct={quote(account_id)}"
                parts.append(f'<a href="{escape(href)}" class="tag">{text}</a>')
            else:
                parts.append(f'<a href="{escape(safe(s.href))}" target="_blank" rel="noopener" class="tag">{text}</a>')
        else:
            parts.append(text)
    return NotStr(f'<div class="text">{"".join(parts)}</div>')


VIEWABLE = ("image", "video", "gif")
MAX_TILES = 4


def media_grid(post: Post):
    """Up to four tiles; every picture and video opens in the in-app viewer (static/app.js), which also
    reaches the ones past the fourth. Without scripts, pictures still open in a new tab."""
    if not post.media:
        return None
    viewable = [m for m in post.media if m.kind in VIEWABLE]
    listing = [{"kind": m.kind, "url": safe(m.url), "thumb": safe(m.thumb) if m.thumb else "", "alt": m.alt,
                "stream": safe(m.stream) if m.stream else ""} for m in viewable]
    extra = len(viewable) - MAX_TILES
    items = []
    for i, m in enumerate(viewable[:MAX_TILES]):
        marks = [Span("ALT", cls="media-badge") if m.alt else None,
                 Span(f"+{extra}", cls="media-more") if extra > 0 and i == MAX_TILES - 1 else None]
        if m.kind == "image":
            ratio = f"aspect-ratio:{m.width}/{m.height}" if m.width and m.height and len(viewable) == 1 else ""
            label = f"Picture {i + 1} of {len(viewable)}" + (f": {m.alt}" if m.alt else "")
            items.append(A(Img(src=m.thumb or m.url, alt=m.alt, loading="lazy", style=ratio), *marks,
                           href=safe(m.url), target="_blank", rel="noopener", cls="media-item", data_index=str(i),
                           aria_label=label))
            continue
        attrs = {"preload": "none", "poster": m.thumb, "playsinline": True, "muted": True}
        if m.kind == "gif":
            attrs.update(autoplay=True, loop=True)
            controls = [Span("GIF", cls="media-badge media-badge-top"),
                        Button(cls="media-pause", type="button", aria_label="Pause")]
        else:
            attrs.update(controls=True)
            controls = []
        player = (Video(cls="hls", data_src=m.stream, aria_label=m.alt or "video", **attrs) if m.stream
                  else Video(src=m.url, aria_label=m.alt or "video", **attrs))
        items.append(Div(player, *controls, *marks,
                         Button(cls="media-open", type="button", aria_label="Open full size"),
                         cls=f"media-item media-{m.kind}", data_index=str(i)))
    for m in post.media:
        if m.kind not in VIEWABLE:
            items.append(A("Audio attachment", href=safe(m.url), target="_blank", rel="noopener", cls="media-item"))
    return Div(*items, cls=f"media media-{min(len(items), MAX_TILES)}", data_media=json.dumps(listing))


def link_card(post: Post):
    c = post.card
    if not c:
        return None
    host = c.url.split("/")[2] if c.url.count("/") >= 2 else c.url
    return A(Img(src=c.image, alt="", loading="lazy") if c.image else None,
             Div(Small(host), Strong(c.title or c.url), P(c.description) if c.description else None, cls="card-body"),
             href=safe(c.url), target="_blank", rel="noopener noreferrer", cls="card" + (" card-img" if c.image else ""))


def time_left(ts: float) -> str:
    d = ts - time.time()
    if d < 60:
        return "ends in under a minute"
    if d < 3600:
        return f"{int(d // 60)} min left"
    if d < 86400:
        n = int(d // 3600)
        return f"{n} hour{'s' if n != 1 else ''} left"
    n = int(d // 86400)
    return f"{n} day{'s' if n != 1 else ''} left"


def poll_block(post: Post, show_results: bool = False, error: str = ""):
    """A poll: tick boxes to vote while it is open and you haven't voted, otherwise bars with each option's share."""
    poll: Poll | None = post.poll
    if not poll or not poll.options:
        return None
    k = urlencode({"key": post.key})
    people = poll.people
    status = [f"{people:,} {'person' if people == 1 else 'people'}" if poll.voters is not None or not poll.multiple
              else f"{poll.votes:,} vote{'s' if poll.votes != 1 else ''}"]
    if poll.closed:
        status.append("Final results")
    elif poll.expires_at:
        status.append(time_left(poll.expires_at))
    votable = poll.can_vote and not poll.closed and not poll.voted
    if votable and not show_results:
        kind = "checkbox" if poll.multiple else "radio"
        rows = [Label(Input(type=kind, name="choice", value=str(i)), Span(emojify(o.title, post.extra.get("emojis")), cls="poll-title"), cls="poll-pick")
                for i, o in enumerate(poll.options)]
        return Form(*rows,
                    Div(Button("Vote", type="submit", cls="poll-vote"),
                        Button("See results", type="button", cls="poll-link", hx_get=f"/act/poll?{k}&results=1",
                               hx_target="closest .poll", hx_swap="outerHTML"),
                        Small(" · ".join(status) + (" · choose any" if poll.multiple else ""), cls="poll-meta"),
                        cls="poll-foot"),
                    Small(error, cls="error-inline") if error else None,
                    hx_post=f"/act/vote?{k}", hx_target="this", hx_swap="outerHTML", cls="poll")
    total = poll.votes or 0
    counts = [o.votes for o in poll.options]
    hidden = any(c is None for c in counts)
    top = max((c or 0 for c in counts), default=0)
    rows = []
    for i, o in enumerate(poll.options):
        share = round(100 * (o.votes or 0) / total) if total and not hidden else 0
        mine = i in poll.own_votes
        cls = "poll-row" + (" poll-lead" if not hidden and top and o.votes == top else "") + (" poll-mine" if mine else "")
        rows.append(Div(Div(cls="poll-bar", style=f"width:{share}%"),
                        Span(Strong("—" if hidden else f"{share}%", cls="poll-pct"),
                             Span(emojify(o.title, post.extra.get("emojis")), cls="poll-title"),
                             Span("✓", cls="poll-check", title="Your vote") if mine else None, cls="poll-label"),
                        cls=cls, title=None if hidden else f"{o.votes:,} vote{'s' if o.votes != 1 else ''}"))
    foot = [Small(" · ".join(status), cls="poll-meta")]
    if votable:
        foot.insert(0, Button("Back to voting", type="button", cls="poll-link", hx_get=f"/act/poll?{k}",
                              hx_target="closest .poll", hx_swap="outerHTML"))
    elif not poll.can_vote and not poll.closed and post.network == "x":
        foot.append(A("Vote on X", href=safe(post.url), target="_blank", rel="noopener", cls="poll-link"))
    return Div(*rows, Div(*foot, cls="poll-foot"), Small(error, cls="error-inline") if error else None, cls="poll")


def quote_card(post: Post):
    q = post.quote
    if not q:
        return None
    # Not a link itself: the quoted text holds its own links (mentions, URLs, pictures), and a link inside a link
    # makes the browser close the outer one early, which split the quote's text out of its box. The header is the
    # link, and tapping anywhere else on the card opens it too (static/app.js).
    href = thread_url(q)
    return Div(A(avatar(q.author, "xs"), name_of(q.author), Small(" ", q.author.at_handle, " · ", ago(q.created_at)),
                 href=href, cls="quote-head"),
               rich_text(q.text, q.network, q.account_id), media_grid(q),
               Div(f"Poll · {len(q.poll.options)} options", cls="poll-mini") if q.poll else None,
               cls="quote", data_href=href)


def on_badges(post: Post) -> list:
    """Every network a post was found on: beside the buttons on a wide screen, under the name on a phone."""
    return [badge(n) for n in dict.fromkeys([post.network] + [o["network"] for o in post.also_on])]


def _menu_item(ic: str, label: str, sub: str | None = None, **attrs):
    """One line of a post's Repost or Share menu: a link when given href, otherwise a button."""
    body = (icon(ic), Span(label, Small(sub) if sub else None))
    return A(*body, cls="menu-item", **attrs) if "href" in attrs else Button(*body, type="button", cls="menu-item", **attrs)


def _menu(cls: str, summary, title: str, *items):
    """A small menu under a post's button: drops down on a wide screen, slides up from the bottom on a phone."""
    return Details(Summary(*summary, cls="act", title=title, aria_label=title),
                   Div(Strong(title, cls="menu-title"), *items, cls="menu-box"), cls=f"act-menu {cls}")


def action_bar(post: Post):
    """Reply, Repost (repost, cross-post), Like and Share (copy link, send to an app, open the original).
    Repost holds every way of passing a post to your own followers; Share only ever hands over its link."""
    k = urlencode({"key": post.key})
    net = NETWORK_LABELS.get(post.network, post.network)
    repost = _menu(
        "repost-menu" + (" on-repost" if post.reposted else ""),
        (icon("repost"), Span(post.reposts or ""), icon("caret", "icon caret")), "Repost",
        _menu_item("repost", f"Undo repost on {net}" if post.reposted else f"Repost on {net}",
                   None if post.reposted else f"Your {net} followers see it",
                   hx_post=f"/act/repost?{k}", hx_target="closest footer", hx_swap="outerHTML"),
        _menu_item("crosspost", "Cross-post to your other networks", "A copy with its pictures and a link back",
                   href=f"/compose?crosspost={quote(post.key)}"),
        Div(icon("quote"), Span("Quote posts are coming later"), cls="menu-item menu-note"))
    links = [(post.network, post.url)] + [(o["network"], o.get("url")) for o in post.also_on]
    links = [(n, safe(u)) for n, u in dict(links).items() if safe(u) != "#"]
    copies = [_menu_item("link", "Copy link" if i == 0 else f"Copy {NETWORK_LABELS.get(n, n)} link",
                         f"{NETWORK_LABELS.get(n, n)} link" if i == 0 and len(links) > 1 else None, data_share_copy=u)
              for i, (n, u) in enumerate(links)]
    share = _menu(
        "share-menu", (icon("share"),), "Share",
        *copies,
        _menu_item("send", "Send to another app", "Messages, email, anything on your phone",
                   data_share_send=links[0][1], hidden=True) if links else None,
        _menu_item("external", f"Open on {net}", href=safe(post.url), target="_blank", rel="noopener"))
    return Footer(
        A(icon("reply"), Span(post.replies or ""), href=f"/compose?reply={quote(post.key)}", cls="act", title="Reply"),
        repost,
        Button(icon("like"), Span(post.likes or ""), cls="act" + (" on-like" if post.liked else ""),
               hx_post=f"/act/like?{k}", hx_target="closest footer", hx_swap="outerHTML", title="Like"),
        share,
        Div(*on_badges(post), cls="on-networks"),
        cls="actions")


def why(terms: dict[str, float], total: float):
    if not terms:
        return Details(Summary(icon("why"), cls="why-btn", title="Why am I seeing this?"),
                       Div(f"Score {total:.3g}", cls="why-box"), cls="why")
    # The sweets on the card and in this list are the ones in the feed's bag, matched by the order of its parts.
    rows = [Li(NotStr(sweets.sweet(sweets.kind_of(i))), Span(k), Span(f"{v:+.3g}")) 
            for i, (k, v) in enumerate(terms.items()) if v]
    earned = sweets.handful(terms)
    return Details(Summary(NotStr(earned) if earned else icon("why"), cls="why-btn", title="Why am I seeing this?",
                           aria_label="Why am I seeing this?"),
                   Div(Strong("Why this post"), Ul(*rows, Li(Strong("Total"), Strong(f"{total:.3g}"), cls="total")), cls="why-box"),
                   cls="why")


def _peek_text(post: Post):
    if not post.plain_text.strip():
        return "(no text)"
    if not any(s.kind == "emoji" for s in post.text):
        return post.plain_text.strip()
    return NotStr("".join(_emoji_img(s.href, s.target) if s.kind == "emoji" else escape(s.text)
                          for s in post.text).strip())


def parent_peek(parent: Post, href: str):
    """The post a reply answers, as a faded two-line preview joined to the reply by a thin line."""
    return A(Div(avatar(parent.author, "xs"), Span(cls="peek-line"), cls="peek-rail"),
             Div(Div(name_of(parent.author), " ", Span(parent.author.at_handle, cls="handle"), cls="peek-who"),
                 Div(_peek_text(parent), cls="peek-text"), cls="peek-body"),
             href=href, cls="peek")


def replying_to(post: Post):
    if not post.reply_to_handle:
        return None
    return Div("Replying to ", A("@" + post.reply_to_handle,
                                 href=profile_url(post.network, post.reply_to_handle, post.account_id)), cls="context")


def reply_context(post: Post):
    """Above a reply in a feed: the parent itself if we have it, otherwise fetch it once the reply scrolls into view."""
    if post.parent:
        return parent_peek(post.parent, thread_url(post))
    if post.reply_to_id and post.network in ("bluesky", "mastodon"):
        q = urlencode({"key": f"{post.account_id}|{post.reply_to_id}", "child": post.key})
        return Div(replying_to(post), hx_get=f"/peek?{q}", hx_trigger="revealed", hx_swap="outerHTML", cls="peek-wait")
    return replying_to(post)


def post_card(post: Post, score: tuple[float, dict] | None = None, focus: bool = False, in_thread: bool = False,
              op: bool = False):
    a = post.author
    head = Header(
        A(avatar(a, "sm"), href=profile_url(a.network, a.handle, post.account_id), cls="avatar-link"),
        Div(Div(A(name_of(a), href=profile_url(a.network, a.handle, post.account_id), cls="name"),
                Span("Started it", cls="op", title="Wrote the first post in this conversation") if op else None,
                cls="name-row"),
            Div(Span(a.at_handle, cls="handle"), Span(" · ", cls="sep"), Span(*on_badges(post), cls="nets-phone"),
                A(ago(post.created_at), href=thread_url(post), cls="time",
                  title=datetime.fromtimestamp(post.created_at).strftime("%d %b %Y %H:%M")), cls="byline"),
            cls="who"),
        Div(why(score[1], score[0]), cls="meta") if score else None)
    lines = []
    boosted = post.extra.get("boosted_by") or []
    if post.reposted_by or boosted:
        who = emojify(post.reposted_by.name, post.reposted_by.emojis) if post.reposted_by else boosted[0]
        more = len(set(boosted)) - 1 if boosted else 0
        lines.append(Div(icon("repost", "icon sm"), " ", who, " reposted" + (f" (+{more})" if more > 0 else ""), cls="context"))
    if post.is_reply and not in_thread and not focus:
        lines.append(reply_context(post))
    elif post.reply_to_handle and not in_thread and not focus:
        lines.append(replying_to(post))
    body = [rich_text(post.text, post.network, post.account_id), media_grid(post), poll_block(post), link_card(post),
            quote_card(post)]
    if post.content_warning or post.sensitive:
        body = [Details(Summary(emojify(post.content_warning, post.extra.get("emojis")) if post.content_warning else "Sensitive content", cls="cw"), *body)]
    convo = None
    if not in_thread and not focus and post.is_reply:
        label = "Show conversation" + (f" · {post.replies} repl{'y' if post.replies == 1 else 'ies'}" if post.replies else "")
        convo = A(label, Span("›", aria_hidden="true"), href=thread_url(post), cls="convo-link")
    return Article(*lines, head, *body, convo, action_bar(post),
                   cls="post" + (" focus" if focus else "") + (" in-thread" if in_thread else ""),
                   data_href=None if focus else thread_url(post), data_seen=None if focus or in_thread else post.ident, id="p-" + str(abs(hash(post.key))))


THREAD_DEPTH = 3       # deeper replies are listed flat under the third level
SHOW_TOP_REPLIES = 20  # direct replies shown before folding the rest
SHOW_SUB_REPLIES = 2   # replies shown under each reply before folding the rest


def conversation(ancestors: list[Post], post: Post, replies: list[Post], reply_button=None):
    """A conversation read top to bottom: what led up to the post, the post, then replies nested under what they answer."""
    root = (ancestors[0] if ancestors else post).author.handle
    ids = {r.id for r in replies}
    kids: dict[str, list[Post]] = {}
    for r in replies:
        pid = r.reply_to_id if r.reply_to_id in ids and r.reply_to_id != r.id else post.id
        kids.setdefault(pid, []).append(r)
    seen: set[str] = set()

    def card(p: Post):
        seen.add(p.id)
        return post_card(p, in_thread=True, op=p.author.handle == root and p is not (ancestors[0] if ancestors else post))

    def descendants(pid: str) -> list[Post]:
        out = []
        for k in kids.get(pid, []):
            if k.id not in seen and k not in out:
                out.append(k)
                out.extend(d for d in descendants(k.id) if d not in out)
        return out

    def level(pid: str, depth: int, show: int) -> tuple[list, int]:
        """The replies to pid as components, and how many posts they hold in total."""
        units, sizes = [], []
        for k in kids.get(pid, []):
            if k.id in seen:
                continue
            if depth >= THREAD_DEPTH:
                flat = [card(k)] + [card(d) for d in descendants(k.id)]
                units.append(Div(*flat, cls="reply-unit"))
                sizes.append(len(flat))
            else:
                first = card(k)
                sub, n = level(k.id, depth + 1, SHOW_SUB_REPLIES)
                units.append(Div(first, Div(*sub, cls="branch") if sub else None, cls="reply-unit"))
                sizes.append(1 + n)
        total = sum(sizes)
        if len(units) > show:
            hidden = sum(sizes[show:])
            units = units[:show] + [Details(Summary(f"Show {hidden} more repl{'y' if hidden == 1 else 'ies'}",
                                                    cls="fold-btn"), *units[show:], cls="fold")]
        return units, total

    focus = post_card(post, focus=True)
    top, _ = level(post.id, 1, SHOW_TOP_REPLIES)
    n = len(replies)
    if n:
        sep = Div(f"{n} repl{'y' if n == 1 else 'ies'}", cls="thread-sep")
    elif post.network == "x":
        sep = Div(A("See replies on X", href=safe(post.url), target="_blank", rel="noopener"), cls="thread-sep")
    else:
        sep = Div("No replies yet", cls="thread-sep")
    return Div(Div(*[card(p) for p in ancestors], cls="chain") if ancestors else None,
               focus, reply_button, sep, Div(*top, cls="replies"), cls="conversation")


def load_more(url: str | None):
    if not url:
        return Div("You're all caught up.", cls="end")
    return Div(Span(cls="spinner"), "Loading", hx_get=url, hx_trigger="revealed", hx_swap="outerHTML", cls="more")


def error_box(msg: str):
    return Div(Strong("Something went wrong. "), msg, cls="error", role="alert")


def notification_row(n: Notification):
    from .push import VERBS
    a = n.actor
    target = None
    if n.post:
        target = A(n.post.plain_text[:280] or "(no text)", href=thread_url(n.post), cls="notif-text")
    return Article(
        Div(avatar(a, "sm"), cls="notif-avatar"),
        Div(Div(A(name_of(a), href=profile_url(a.network, a.handle, n.account_id)), f" {VERBS.get(n.kind, '')}",
                Span(badge(n.network), Small(" ", ago(n.created_at)), cls="notif-meta")),
            target, cls="notif-body"),
        cls=f"notif notif-{n.kind}")


def bag_of(lf):
    """A custom feed's paper bag, holding a sweet for each part of its score."""
    return NotStr(sweets.bag(lf.slug, sweets.kinds(lf.source)))


def recipe(lf):
    """What a custom feed rewards, as sweets. None if its score has no named parts."""
    rows = sweets.recipe(lf.source)
    return Ul(NotStr(rows), cls="recipe") if rows else None


APP_NAME = "Pickmix"

# (href, label, icon, extra class). "Write" is the button at the right of the masthead, and sits in the middle on a phone.
NAV = [("/", "Read", "read", ""), ("/notifications", "Activity", "bell", ""), ("/compose", "Write", "compose", " write"),
       ("/feeds", "Feeds", "feeds", ""), ("/settings", "Settings", "settings", "")]


def page(title: str, *content, active: str = "/", unread: int = 0, wide: bool = False, aside=None, shelf=None):
    nav = Nav(*[A(icon(glyph), label, Span(str(unread), cls="dot", aria_label=f"{unread} new") if (href == "/notifications" and unread)
                  else None, href=href, cls="nav-item" + extra + (" active" if href == active else ""),
                  aria_current="page" if href == active else None)
                for href, label, glyph, extra in NAV], cls="nav", aria_label="Sections")
    return (Title(f"{title} · {APP_NAME}"),
            NotStr(sweets.sprite()),
            Header(Div(A(NotStr(sweets.logo()), APP_NAME, href="/", cls="brand"), nav, cls="masthead-inner"), cls="masthead"),
            Div(shelf, cls="shelf-row") if shelf else None,
            Div(Main(*content, cls="main" + (" wide" if wide else "")),
                Aside(*aside, cls="aside") if aside else None, cls="layout"))
