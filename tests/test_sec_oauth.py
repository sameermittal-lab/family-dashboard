import json
import os
import stat
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from fakes import FakeResponse

from dashboard import gcal

INSTALLED = {"installed": {"client_id": "abc.apps.googleusercontent.com", "client_secret": "GOCSPX-installed"}}
WEB = {"web": {"client_id": "web.apps.googleusercontent.com", "client_secret": "GOCSPX-web"}}


@pytest.fixture
def installed_client(home):
    (home / "credentials.json").write_text(json.dumps(INSTALLED))


def _start(client, **headers):
    r = client.get("/oauth/start", headers=headers)
    assert r.status_code == 302
    return parse_qs(urlsplit(r.headers["Location"]).query)


def test_start_without_client_redirects_to_phone_with_error(client):
    r = client.get("/oauth/start")
    assert r.status_code == 302 and "oauth=error" in r.headers["Location"]


def test_start_uses_state_pkce_and_loopback_redirect(client, installed_client, home):
    q = _start(client)
    assert q["state"][0] and q["code_challenge_method"] == ["S256"]
    assert q["redirect_uri"] == ["http://localhost:5000/oauth/callback"]
    saved = json.loads((home / "oauth_state.json").read_text())
    assert saved["state"] == q["state"][0] and "client_secret" not in saved
    if os.name == "posix":
        assert stat.S_IMODE((home / "oauth_state.json").stat().st_mode) == 0o600


def test_web_client_through_tailscale_uses_https_redirect(client, home):
    (home / "credentials.json").write_text(json.dumps(WEB))
    q = _start(client, Host="kiosk.tail1234.ts.net")
    assert q["redirect_uri"] == ["https://kiosk.tail1234.ts.net/oauth/callback"]


def test_callback_with_wrong_state_is_rejected(client, installed_client, home):
    _start(client)
    r = client.get("/oauth/callback?code=4/abc&state=forged")
    assert "reason=state_mismatch" in r.headers["Location"] and not (home / "token.json").exists()


def test_expired_state_is_rejected(client, installed_client, home):
    q = _start(client)
    saved = json.loads((home / "oauth_state.json").read_text())
    saved["created_at"] = time.time() - 3600
    (home / "oauth_state.json").write_text(json.dumps(saved))
    r = client.get(f"/oauth/callback?code=4/abc&state={q['state'][0]}")
    assert "reason=state_expired" in r.headers["Location"]


def test_successful_exchange_has_timeout_and_saves_private_token(client, installed_client, home, monkeypatch):
    seen = {}

    def fake_post(url, data=None, timeout=None):
        seen.update(url=url, data=data, timeout=timeout)
        return FakeResponse(payload={"access_token": "ya29.access", "refresh_token": "1//refresh-token-abcdefghijklmnop"})
    monkeypatch.setattr(gcal.requests, "post", fake_post)
    q = _start(client)
    r = client.get(f"/oauth/callback?code=4/goodcode&state={q['state'][0]}")
    assert "oauth=ok" in r.headers["Location"]
    assert seen["timeout"] and seen["data"]["code_verifier"] and seen["data"]["redirect_uri"] == "http://localhost:5000/oauth/callback"
    token = json.loads((home / "token.json").read_text())
    assert token["refresh_token"].startswith("1//")
    if os.name == "posix":
        assert stat.S_IMODE((home / "token.json").stat().st_mode) == 0o600
    assert json.loads((home / "config.json").read_text())["calendar"]["connected"] is True
    assert not (home / "oauth_state.json").exists()


def test_phone_can_paste_the_loopback_redirect(client, installed_client, home, monkeypatch, unsafe_headers):
    monkeypatch.setattr(gcal.requests, "post", lambda *a, **k: FakeResponse(payload={"access_token": "ya29.x"}))
    q = _start(client)
    pasted = f"http://localhost:5000/oauth/callback?state={q['state'][0]}&code=4/pasted&scope=x"
    r = client.post("/api/oauth/complete", data=json.dumps({"url": pasted}), headers=unsafe_headers)
    assert r.status_code == 200 and r.get_json()["ok"] is True and (home / "token.json").exists()
    bad = client.post("/api/oauth/complete", data=json.dumps({"url": "http://localhost:5000/oauth/callback"}), headers=unsafe_headers)
    assert bad.status_code == 400


def test_refused_exchange_does_not_save_token(client, installed_client, home, monkeypatch):
    monkeypatch.setattr(gcal.requests, "post", lambda *a, **k: FakeResponse(payload={"error": "invalid_grant"}))
    q = _start(client)
    r = client.get(f"/oauth/callback?code=4/x&state={q['state'][0]}")
    assert "reason=exchange_refused" in r.headers["Location"] and not (home / "token.json").exists()


def test_disconnect_keeps_a_copy_of_the_token(client, home, unsafe_headers):
    (home / "token.json").write_text("{}")
    r = client.post("/api/oauth/disconnect", headers=unsafe_headers)
    assert r.get_json()["connected"] is False and not (home / "token.json").exists()
    assert list((home / "config-backups").glob("token.removed-*.json"))
