import pytest
from starlette.testclient import TestClient


@pytest.fixture()
def client():
    from crossposter.app import app
    with TestClient(app, follow_redirects=False) as c:
        yield c
    from crossposter.app import db
    db.set("appearance", "device")


def test_follows_the_device_by_default(client):
    page = client.get("/").text
    assert '<html data-pref="device">' in page
    assert "prefers-color-scheme: dark" in page  # the head script asks the device


def test_light_or_dark_can_be_picked(client):
    r = client.post("/settings/appearance", data={"theme": "dark"})
    assert r.status_code == 303 and r.headers["location"] == "/settings#appearance"
    assert '<html data-pref="dark" data-theme="dark">' in client.get("/").text
    client.post("/settings/appearance", data={"theme": "light"})
    assert 'data-theme="light"' in client.get("/settings").text


def test_unknown_choice_is_ignored(client):
    client.post("/settings/appearance", data={"theme": "dark"})
    client.post("/settings/appearance", data={"theme": "neon"})
    assert 'data-pref="dark"' in client.get("/").text


def test_settings_shows_the_three_choices(client):
    page = client.get("/settings").text
    for value in ("device", "light", "dark"):
        assert f'value="{value}"' in page
    assert "Match this device" in page
