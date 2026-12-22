import os
import re

import pytest
from starlette.testclient import TestClient

from crossposter.adapters import NetworkError
from crossposter.adapters import x as xapi
from crossposter.config import settings
from crossposter.db import DB


def test_x_usage_and_cap():
    db = DB(":memory:")
    xapi.record_usage(db, post_reads=100, link_posts=1)
    u = xapi.usage(db)
    assert u["cost"] == pytest.approx(100 * 0.005 + 0.2)
    old = settings.x_monthly_cap_usd
    settings.x_monthly_cap_usd = 1.0
    try:
        xapi.check_budget(db, post_reads=10)
        with pytest.raises(NetworkError):
            xapi.check_budget(db, post_reads=200)
    finally:
        settings.x_monthly_cap_usd = old


@pytest.fixture(scope="module")
def client():
    from crossposter.app import app
    with TestClient(app, base_url="https://testserver") as c:
        yield c


def test_pages_render_in_demo_mode(client):
    for path in ["/", "/timeline?custom=combined", "/timeline?custom=popular_in_my_network",
                 "/timeline?custom=across_networks", "/feeds/new/edit?start=across_networks", "/compose",
                 "/notifications", "/feeds", "/settings", "/feeds/new/edit",
                 "/timeline?feed=bluesky:following&acct=demo-bluesky", "/thread?key=demo-mastodon%7C1",
                 "/profile/bluesky/ada.bsky.social?acct=demo-bluesky"]:
        r = client.get(path)
        assert r.status_code == 200, path
        assert "Something went wrong" not in r.text, path


def test_pwa_and_oauth_documents(client):
    assert client.get("/manifest.webmanifest").json()["display"] == "standalone"
    sw = client.get("/sw.js")
    assert sw.headers["service-worker-allowed"] == "/" and "showNotification" in sw.text
    assert client.get("/oauth/bluesky/client-metadata.json").json()["token_endpoint_auth_method"] == "private_key_jwt"
    assert client.get("/oauth/bluesky/jwks.json").json()["keys"]


def test_stylesheet_and_script_urls_change_with_their_contents(client):
    # The service worker caches /static/ files, so the page must ask for a new URL after an update
    # or phones keep showing the stylesheet from their first install.
    from crossposter.app import ASSET_V
    page = client.get("/").text
    assert f"/static/app.css?v={ASSET_V}" in page and f"/static/app.js?v={ASSET_V}" in page
    assert client.get(f"/static/app.css?v={ASSET_V}").status_code == 200


def test_working_directory_files_are_not_served(client):
    assert client.get("/requirements.txt").status_code == 404
    assert client.get("/static/../requirements.txt").status_code == 404


def test_compose_posts_to_demo_accounts(client):
    r = client.post("/compose", data={"text": "hello both", "accounts": ["demo-bluesky", "demo-mastodon"], "thread": "on"})
    assert r.status_code == 200 and "Posted." in r.text


def test_feed_preview(client):
    code = ('from crossposter.feeds import Feed\nfeed = Feed(name="t", sources=["bluesky:following"])\n'
            'def score(post, ctx):\n    return post.likes\n')
    r = client.post("/feeds/preview", data={"code": code})
    assert r.status_code == 200 and "candidates" in r.text
    r = client.post("/feeds/preview", data={"code": "feed = 1"})
    assert "must define" in r.text


def test_feed_order_and_visibility(client):
    from crossposter.app import db
    try:
        r = client.post("/feeds/quiet_posters/visibility")
        assert r.status_code == 200 and "Show on Home" in r.text
        assert 'href="/?custom=quiet_posters"' not in client.get("/").text
        assert 'href="/?custom=quiet_posters"' in client.get("/?custom=quiet_posters").text
        client.post("/feeds/quiet_posters/visibility")
        assert 'href="/?custom=quiet_posters"' in client.get("/").text

        page = client.get("/feeds/arrange").text
        keys = re.findall(r'data-key="([^"]+)"', page)
        assert "across_networks" in keys and any(k.startswith("native|") for k in keys)
        # Put a network's own feed first, Across networks before Combined, and show an unpinned native feed.
        native = next(k for k in keys if k.startswith("native|") and k.endswith("bluesky:following"))
        discover = next(k for k in keys if k.endswith("bluesky:discover"))
        order = [native, "across_networks", "combined"] + [k for k in keys if k not in (native, "across_networks", "combined")]
        r = client.post("/feeds/arrange", json={"tabs": [{"key": k, "visible": k != "quiet_posters" and
                                                          (k == discover or not k.startswith("native|") or k == native)}
                                                         for k in order]})
        assert r.json() == {"ok": True}
        home = client.get("/").text
        assert home.index("bluesky%3Afollowing") < home.index("?custom=across_networks") < home.index("?custom=combined")
        assert "bluesky%3Adiscover" in home and "mastodon%3Ahome" not in home
        assert 'href="/?custom=quiet_posters"' not in home
        # Home opens on whichever tab you put first.
        assert 'data-refresh="/timeline?feed=bluesky%3Afollowing&amp;acct=demo-bluesky"' in home
        combined = client.get("/?custom=combined").text
        assert 'data-refresh="/timeline?custom=combined&amp;fresh=1"' in combined
        assert "feed-bar" in combined
    finally:
        db.set("feed_prefs", {})


def test_password_protects_app(client):
    settings.app_password = "pw"
    try:
        client.cookies.clear()
        r = client.get("/", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login"
        assert client.get("/oauth/bluesky/client-metadata.json").status_code == 200
        r = client.post("/login", data={"password": "pw"}, follow_redirects=False)
        assert r.headers["location"] == "/"
        assert client.get("/", follow_redirects=False).status_code == 200
    finally:
        settings.app_password = ""


def test_desktop_token_login(client):
    settings.app_password = "launch-token"
    try:
        client.cookies.clear()
        # Off unless the desktop launcher started the app.
        r = client.get("/login/desktop?token=launch-token", follow_redirects=False)
        assert r.headers["location"] == "/login"
        settings.desktop = True
        assert client.get("/login/desktop?token=wrong", follow_redirects=False).headers["location"] == "/login"
        assert client.get("/", follow_redirects=False).status_code == 303
        r = client.get("/login/desktop?token=launch-token", follow_redirects=False)
        assert r.headers["location"] == "/"
        assert client.get("/", follow_redirects=False).status_code == 200
    finally:
        settings.app_password = ""
        settings.desktop = False
        client.cookies.clear()


def test_conversation_nests_replies_and_marks_who_started_it(client):
    r = client.get("/thread?key=demo-bluesky%7Cx")
    assert r.status_code == 200
    assert 'class="conversation"' in r.text and 'class="chain"' in r.text
    assert 'class="branch"' in r.text and "more repl" in r.text  # side-branches fold after two replies
    assert "10 replies" in r.text


def test_replies_in_feed_show_what_they_answer(client):
    r = client.get("/timeline?feed=bluesky:following&acct=demo-bluesky")
    assert 'class="peek"' in r.text and "Show conversation" in r.text and "data-href=" in r.text
    r = client.get("/timeline?feed=mastodon:home&acct=demo-mastodon")
    assert 'hx-get="/peek?' in r.text  # Mastodon only gives the id, so the preview loads as you scroll


def test_peek_loads_parent_and_falls_back(client):
    from crossposter import cache
    from crossposter.app import db
    from crossposter.models import Account, Post
    child = Post(network="mastodon", id="c1", account_id="demo-mastodon", created_at=0, is_reply=True,
                 reply_to_id="p1", reply_to_handle="grace@hachyderm.io",
                 author=Account(network="mastodon", id="1", handle="ada@x.y"))
    cache.save_posts(db, [child])
    r = client.get("/peek?key=demo-mastodon%7Cp1&child=demo-mastodon%7Cc1")
    assert 'class="peek"' in r.text and "/thread?key=demo-mastodon%7Cc1" in r.text
    r = client.get("/peek?key=gone%7Cp1&child=demo-mastodon%7Cc1")
    assert "Replying to" in r.text and 'class="peek"' not in r.text


def test_language_setting_saves_and_shows(client):
    from crossposter.app import db
    r = client.post("/settings/languages", data={"lang": ["en", "fr"], "other": "pt-BR, ??, ja"}, follow_redirects=False)
    assert r.status_code == 303
    assert db.get("languages") == ["en", "fr", "pt", "ja"]
    page = client.get("/settings").text
    assert "Showing posts in English, French, Portuguese, Japanese" in page
    client.post("/settings/languages", data={}, follow_redirects=False)
    assert db.get("languages") == [] and "Showing every language." in client.get("/settings").text


def test_expired_bluesky_sign_in_offers_reconnect(client):
    from crossposter.adapters.base import AccountRecord, save_account
    from crossposter.app import db
    rec = AccountRecord(id="bluesky:did:plc:dead", network="bluesky", native_id="did:plc:dead", handle="dead.test",
                        display_name="", avatar="", server="https://pds.example",
                        tokens={"access_token": "a", "refresh_token": "r", "expires_at": 0, "needs_reconnect": True})
    save_account(db, rec)
    try:
        page = client.get("/settings").text
        assert "Sign-in expired" in page and "Reconnect Bluesky" in page and 'value="dead.test"' in page
        r = client.post("/compose", data={"text": "hello", "accounts": rec.id})
        assert "not posted" in r.text and "Reconnect Bluesky" in r.text and 'action="/auth/bluesky/start"' in r.text
    finally:
        db.x("delete from accounts where id=?", (rec.id,))
