"""The drawings that show what a feed is made of: they have to follow the feed's own code."""
from pathlib import Path

from crossposter import sweets

FEEDS = Path(__file__).resolve().parent.parent / "feeds"


def test_ingredients_read_names_and_numbers_from_score():
    source = (FEEDS / "across_networks.py").read_text()
    assert sweets.ingredients(source) == [("on other networks", 4.0), ("people sharing the link", 1.5),
                                          ("tags used elsewhere", 0.5), ("engagement", 2.0)]
    source = 'def score(post, ctx):\n    return {"plain": f(post), "cut": -2 * f(post), "aged": 0.5 / age, "a": 1 + f(post)}\n'
    assert sweets.ingredients(source) == [("plain", 1.0), ("cut", -2.0), ("aged", 0.5), ("a", 1.0)]


def test_feeds_without_named_parts_have_no_recipe():
    for source in ("", "def score(post, ctx):\n    return post.likes", "def score(", "x = 1"):
        assert sweets.ingredients(source) == [] and sweets.recipe(source) == ""
        assert "<svg" in sweets.bag("mine", sweets.kinds(source))


def test_a_post_shows_the_sweets_that_earned_its_place():
    html = sweets.handful({"first": 3.0, "second": 1.0, "third": 0.0, "fourth": -2.0})
    assert html.count("#sweet-allsort") == 4 and html.count("#sweet-wrapped") == 1
    assert "gobstopper" not in html and "cola" not in html
    assert sweets.handful({}) == "" and sweets.handful({"a": 0.0, "b": -1.0}) == ""


def test_part_names_and_sweets_from_elsewhere_are_safe():
    source = 'def score(post, ctx):\n    return {"<script>alert(1)</script>": 1}'
    assert "<script" not in sweets.recipe(source)
    assert "<script" not in sweets.bag("x", ['"><script>', "heart"])


def test_home_shows_the_bag_of_the_feed_being_read():
    from starlette.testclient import TestClient

    from crossposter import app as webapp
    with TestClient(webapp.app) as c:
        page = c.get("/?custom=combined").text
        assert "Pickmix" in page and "Broadsheet" not in page


def test_every_part_of_your_mix_has_its_own_sweet():
    from crossposter import feeds
    kinds = sweets.kinds(feeds.your_mix().source)
    assert len(kinds) == len(set(kinds)) >= 6
