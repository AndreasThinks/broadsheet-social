"""Your Mix: the best of the people you follow and of people you don't, from every network.

Built in, and the first tab on Home. It brings together posts from people you follow, Bluesky feeds that build a page
for you (For You, Popular With Friends, Discover) and what's trending across about ten Mastodon servers. Posts you've
already seen are left out, nobody gets more than two posts a page, and every page keeps room for Bluesky, Mastodon and
people you follow.
"""
from crossposter.feeds import Feed, Post, Ctx

FOLLOWING = {"bluesky:following", "mastodon:home", "x:home"}

feed = Feed(
    name="Your Mix",
    description="People you follow and good things from people you don't, on every network. Nothing twice.",
    sources=["bluesky:following", "mastodon:home", "x:home",
             "bluesky:for-you", "bluesky:with-friends", "bluesky:discover",
             "mastodon:trending", "mastodon:trending-wide"],
    window_hours=48,
    limit=1200,
    include_replies=False,
    hide_seen=True,
    per_author=2,
    reserve={"mastodon": 0.33, "bluesky": 0.4, "bluesky:following": 0.2, "mastodon:home": 0.15},
)


def keep(post: Post, ctx: Ctx) -> bool:
    if ctx.is_mine(post) or post.liked or post.extra.get("pinned"):
        return False
    if FOLLOWING & set(ctx.seen_in(post)):
        return True
    # From someone you don't follow: leave out anything carrying a warning or a moderation label.
    return not (post.sensitive or post.content_warning or post.extra.get("labels"))


def score(post: Post, ctx: Ctx) -> dict:
    decay = 1 / (1 + ctx.age_hours(post) / 12)
    followed = bool(FOLLOWING & set(ctx.seen_in(post)))
    return {
        "from your timelines": 0.6 * followed * decay,
        "reposted by people you follow": 0.5 * ctx.log1p(len(ctx.follows_who_engaged(post))) * decay,
        "people with your taste liked it": 1.2 * ctx.place_in(post, "bluesky:for-you") * decay,
        "popular with people you follow": 0.9 * ctx.place_in(post, "bluesky:with-friends") * decay,
        "picked by Discover": 0.4 * ctx.place_in(post, "bluesky:discover") * decay,
        "trending on Mastodon servers": 0.35 * ctx.log1p(ctx.trending_servers(post)) * decay,
        "trending on your server": 0.3 * ctx.place_in(post, "mastodon:trending") * decay,
        "doing well on its network": ctx.normalised_engagement(post) * decay,
    }
