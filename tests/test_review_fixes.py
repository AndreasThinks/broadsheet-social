"""Bugs found in the November 2026 code review, each pinned so it stays fixed."""
import asyncio
import re
import time

import httpx
import pytest
import respx
from starlette.testclient import TestClient

from crossposter.adapters import base
from crossposter.adapters import bluesky_oauth as oauth
from crossposter.adapters import x as xapi
from crossposter.db import DB
from crossposter.richtext import split_for_thread
from crossposter.ui import ago


@pytest.fixture(scope="module")
def client():
    from crossposter.app import app
    with TestClient(app, base_url="https://testserver") as c:
        yield c


def test_http_client_is_remade_for_each_event_loop(monkeypatch):
    # Android's background check runs each notification poll in a new event loop; reusing the first loop's
    # client then failed every request with "Event loop is closed".
    monkeypatch.setattr(base, "_client", None)

    async def grab():
        return base.http(), base.http(), base.lock_for("k"), base.lock_for("k")

    c1, c1_again, l1, l1_again = asyncio.run(grab())
    c2, _, l2, _ = asyncio.run(grab())
    assert c1 is c1_again and l1 is l1_again
    assert c1 is not c2 and l1 is not l2


def test_old_dates_format_without_platform_specific_strftime():
    # "%-d" isn't supported by Windows' strftime, so this raised on the Windows desktop app.
    assert re.fullmatch(r"\d{1,2} [A-Z][a-z]{2}", ago(time.time() - 30 * 86400))


def test_long_threads_stay_within_the_limit_once_there_are_ten_parts():
    text = "x" * 3200  # no spaces, so every part is cut as long as the counter allows
    chunks = split_for_thread(text, 300)
    assert len(chunks) >= 10
    assert all(len(c) <= 300 for c in chunks), max(len(c) for c in chunks)
    assert chunks[-1].endswith(f"({len(chunks)}/{len(chunks)})")


def test_short_threads_split_as_before():
    text = "First sentence here. " * 30
    chunks = split_for_thread(text, 300)
    assert len(chunks) < 10 and all(len(c) <= 300 for c in chunks)


def test_redirects_stay_on_this_app():
    from crossposter.app import local_path
    assert local_path("/feeds", "/") == "/feeds"
    for bad in ("//evil.example", "/\\evil.example", "https://evil.example", "javascript:alert(1)", ""):
        assert local_path(bad, "/") == "/"


def test_people_link_refuses_backslash_redirect(client):
    r = client.post("/people/link", data={"network": "bluesky", "handle": "a.bsky.social", "other_network": "x",
                                          "other_handle": "", "back": "/\\evil.example"}, follow_redirects=False)
    assert r.headers["location"] == "/people"


def test_profile_feed_for_a_removed_account_says_so(client):
    r = client.get("/profile-feed", params={"handle": "someone", "acct": "bluesky:gone"})
    assert r.status_code == 200 and "isn't connected" in r.text


def test_static_files_stay_inside_static(client):
    assert client.get("/static/app.css").status_code == 200
    assert client.get("/static/..%2fREADME.md").status_code == 404


def test_x_mentions_are_read_at_most_every_15_minutes():
    # The Activity page used to read X mentions on every visit, paid each time, while the poller waited 15 minutes.
    db = DB(":memory:")
    assert not xapi.notifications_due(db, "x:1")  # reading is off
    db.set("x_read_enabled", True)
    assert xapi.notifications_due(db, "x:1")
    assert not xapi.notifications_due(db, "x:1")
    db.set("xpoll:x:1", time.time() - 901)
    assert xapi.notifications_due(db, "x:1")


def test_sign_in_server_error_page_is_reported_not_crashed():
    from joserfc.jwk import ECKey
    key = ECKey.generate_key("P-256", private=True)

    async def go():
        with respx.mock as router:
            router.post("https://auth.example/token").mock(return_value=httpx.Response(400, text="<html>Bad gateway</html>"))
            await oauth.auth_server_post("https://auth.example/token", {}, key, None)

    with pytest.raises(oauth.OAuthError, match="Bad gateway"):
        asyncio.run(go())
