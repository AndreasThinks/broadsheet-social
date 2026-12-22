"""The unified model every adapter returns. The UI and custom feeds only see these."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
import re
import time
from typing import Any


NETWORK_LABELS = {"bluesky": "Bluesky", "mastodon": "Mastodon", "x": "X"}


@dataclass
class Segment:
    """A run of rich text: plain text, a link, a mention or a hashtag."""
    kind: str  # "text" | "link" | "mention" | "tag" | "emoji"
    text: str
    href: str = ""    # external URL for links, profile URL for mentions, image URL for custom emoji
    target: str = ""  # mention: the account's handle (or DID); tag: the tag name


@dataclass
class Account:
    network: str
    id: str             # DID on Bluesky, numeric id on Mastodon (server-local) or X
    handle: str         # "alice.bsky.social", "alice@mastodon.social", "alice" on X
    display_name: str = ""
    avatar: str = ""
    url: str = ""       # profile on the network's own website
    bio: str = ""
    followers: int | None = None
    following: int | None = None
    posts: int | None = None
    emojis: dict[str, str] = field(default_factory=dict)  # custom emoji in the name: shortcode -> image URL

    @property
    def name(self) -> str:
        return self.display_name or self.handle

    @property
    def plain_name(self) -> str:
        """The name with custom emoji shortcodes taken out, for places that can only show text."""
        if not self.emojis or not self.display_name:
            return self.name
        name = re.sub(r":([\w+-]+):", lambda m: "" if m.group(1) in self.emojis else m.group(0), self.display_name)
        return " ".join(name.split()) or self.handle

    @property
    def at_handle(self) -> str:
        return "@" + self.handle


@dataclass
class Media:
    kind: str  # "image" | "video" | "gif" | "audio"
    url: str
    thumb: str = ""
    alt: str = ""
    width: int | None = None
    height: int | None = None
    stream: str = ""  # HLS playlist for Bluesky video


@dataclass
class LinkCard:
    url: str
    title: str = ""
    description: str = ""
    image: str = ""


@dataclass
class PollOption:
    title: str
    votes: int | None = None   # None when the server hides counts until the poll ends


@dataclass
class Poll:
    """A poll attached to a post. Mastodon (and its cousins) and X have them; Bluesky has none."""
    id: str
    options: list[PollOption] = field(default_factory=list)
    votes: int = 0                 # total votes cast (one person can cast several in a multiple-choice poll)
    voters: int | None = None      # people who voted, when the server says
    multiple: bool = False
    expires_at: float | None = None
    expired: bool = False
    voted: bool = False
    own_votes: list[int] = field(default_factory=list)
    can_vote: bool = False         # whether Broadsheet can cast a vote on this network

    @property
    def closed(self) -> bool:
        return self.expired or (self.expires_at is not None and self.expires_at <= time.time())

    @property
    def people(self) -> int:
        return self.voters if self.voters is not None else self.votes


@dataclass
class Post:
    network: str
    id: str                 # native id: at:// URI, Mastodon status id, X tweet id
    account_id: str         # which of your accounts fetched this, e.g. "bluesky:did:plc:..."
    author: Account
    created_at: float       # unix seconds
    text: list[Segment] = field(default_factory=list)
    url: str = ""
    media: list[Media] = field(default_factory=list)
    card: LinkCard | None = None
    quote: Post | None = None
    poll: Poll | None = None
    reposted_by: Account | None = None
    reply_to_handle: str = ""
    is_reply: bool = False
    reply_to_id: str = ""        # native id of the post this replies to, when the network says
    parent: Post | None = None   # that post itself, when the network sent it along (Bluesky timelines do)
    likes: int = 0
    reposts: int = 0
    replies: int = 0
    quotes: int = 0
    liked: bool = False
    reposted: bool = False
    content_warning: str = ""
    sensitive: bool = False
    lang: str = ""
    extra: dict[str, Any] = field(default_factory=dict)   # network-specific bits (cid, like uri, ...)
    also_on: list[dict] = field(default_factory=list)     # same post seen on another network
    reposted_at: float = 0       # when reposted_by reposted it, unix seconds; 0 when nobody did or the network doesn't say

    @property
    def active_at(self) -> float:
        """When it last came up: when it was written, or when someone you follow reposted it if that's later."""
        return max(self.created_at, self.reposted_at)

    @property
    def ident(self) -> str:
        """The same for one post however it reached you: through any of your accounts, or another Mastodon server."""
        return f"{self.network}:{self.extra.get('uri') or self.id}"

    @property
    def plain_text(self) -> str:
        return "".join(s.text for s in self.text)

    @property
    def key(self) -> str:
        """Unique across networks and accounts; safe for URLs once quoted."""
        return f"{self.account_id}|{self.id}"

    @property
    def engagement(self) -> int:
        return self.likes + self.reposts + self.replies + self.quotes

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> Post:
        return _post_from_dict(d)


@dataclass
class Notification:
    network: str
    id: str
    account_id: str
    kind: str  # "reply" | "mention" | "quote" | "follow" | "like" | "repost" | "other"
    actor: Account
    created_at: float
    post: Post | None = None      # the post the notification is about (your post, or the reply)
    summary: str = ""

    @property
    def key(self) -> str:
        return f"{self.account_id}|{self.id}"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> Notification:
        d = dict(d)
        d["actor"] = _from(Account, d["actor"])
        d["post"] = _post_from_dict(d["post"]) if d.get("post") else None
        return cls(**_known(cls, d))


def _known(cls, d: dict) -> dict:
    names = {f.name for f in fields(cls)}
    return {k: v for k, v in d.items() if k in names}


def _from(cls, d: dict | None):
    return cls(**_known(cls, d)) if d else None


def _post_from_dict(d: dict) -> Post:
    d = dict(d)
    d["author"] = _from(Account, d["author"])
    d["text"] = [_from(Segment, s) for s in d.get("text") or []]
    d["media"] = [_from(Media, m) for m in d.get("media") or []]
    d["card"] = _from(LinkCard, d.get("card"))
    d["quote"] = _post_from_dict(d["quote"]) if d.get("quote") else None
    d["parent"] = _post_from_dict(d["parent"]) if d.get("parent") else None
    if d.get("poll"):
        poll = dict(d["poll"])
        poll["options"] = [_from(PollOption, o) for o in poll.get("options") or []]
        d["poll"] = Poll(**_known(Poll, poll))
    d["reposted_by"] = _from(Account, d.get("reposted_by"))
    return Post(**_known(Post, d))


@dataclass
class Page:
    """One page of a timeline plus the cursor for the next."""
    posts: list[Post]
    cursor: str | None = None


@dataclass
class FeedInfo:
    """A native feed an account offers, e.g. Following or a Bluesky feed generator."""
    source: str     # "bluesky:following", "bluesky:feed:at://...", "mastodon:list:42"
    name: str
    account_id: str
    description: str = ""
    pinned: bool = False
