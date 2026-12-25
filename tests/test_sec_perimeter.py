import json

import pytest

from dashboard import security


@pytest.mark.parametrize("host,ok", [
    ("127.0.0.1:5000", True), ("localhost:5000", True), ("[::1]:5000", True), ("kiosk.tail1234.ts.net", True),
    ("evil.example", False), ("127.0.0.1.evil.example", False), ("ts.net", False), (".ts.net", False), ("", False),
])
def test_host_allowlist(host, ok):
    assert security.host_allowed(host) is ok


def test_disallowed_host_is_rejected(client):
    assert client.get("/api/config", headers={"Host": "attacker.example"}).status_code == 400
    assert client.get("/api/config", headers={"Host": "kiosk.tail1234.ts.net"}).status_code == 200
    assert client.get("/api/config", headers={"X-Forwarded-Host": "attacker.example"}).status_code == 400


def test_configured_extra_host_is_allowed(client, unsafe_headers):
    client.post("/api/config", data=json.dumps({"remote": {"allowedHosts": ["kiosk.lan"]}}), headers=unsafe_headers)
    assert client.get("/api/config", headers={"Host": "kiosk.lan:5000"}).status_code == 200


def test_state_change_requires_custom_header(client):
    r = client.post("/api/notes", data=json.dumps({"text": "x"}), headers={"Content-Type": "application/json"})
    assert r.status_code == 403 and r.get_json()["error"] == "forbidden"


def test_cross_origin_post_is_rejected(client, unsafe_headers):
    bad = dict(unsafe_headers, Origin="https://evil.example")
    assert client.post("/api/notes", data=json.dumps({"text": "x"}), headers=bad).status_code == 403
    assert client.post("/api/notes", data=json.dumps({"text": "x"}), headers=dict(unsafe_headers, Origin="null")).status_code == 403
    good = dict(unsafe_headers, Origin="http://localhost")
    assert client.post("/api/notes", data=json.dumps({"text": "x"}), headers=good).status_code == 200


def test_origin_matches_forwarded_host_from_tailscale(client, unsafe_headers):
    h = dict(unsafe_headers, Host="127.0.0.1:5000", **{"X-Forwarded-Host": "kiosk.tail1234.ts.net",
             "Origin": "https://kiosk.tail1234.ts.net", "Tailscale-User-Login": "dad@example.com"})
    assert client.post("/api/notes", data=json.dumps({"text": "from phone"}), headers=h).status_code == 200


def test_cross_site_fetch_metadata_is_rejected_but_navigation_allowed(client):
    assert client.get("/api/diagnostics", headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors"}).status_code == 403
    r = client.get("/oauth/callback?error=access_denied", headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"})
    assert r.status_code == 302


def test_non_json_body_and_oversized_body_are_rejected(client):
    h = {"X-FD-Request": "1", "Content-Type": "application/x-www-form-urlencoded"}
    assert client.post("/api/notes", data="text=x", headers=h).status_code == 415
    big = json.dumps({"text": "x" * (2 * 1024 * 1024)})
    assert client.post("/api/notes", data=big, headers={"X-FD-Request": "1", "Content-Type": "application/json"}).status_code == 413


def test_security_headers(client):
    r = client.get("/")
    csp = r.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "object-src 'none'" in csp and "frame-ancestors 'self'" in csp
    assert "'unsafe-eval'" not in csp and "script-src 'self' https://www.youtube.com" in csp
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert client.get("/api/config").headers["Cache-Control"] == "no-store"
    assert client.get("/health/live").headers["Cache-Control"] == "no-store"


def test_unhandled_errors_do_not_leak_details(client, app_module, monkeypatch):
    def boom():
        raise RuntimeError("secret path C:\\Users\\Dad\\x")
    monkeypatch.setattr(app_module.config_store, "load", boom)
    r = client.get("/api/status")
    assert r.status_code == 500 and r.get_json() == {"ok": False, "error": "internal_error"}


def test_unknown_route_and_method_are_json(client):
    assert client.get("/nope").get_json()["error"] == "not_found"
    assert client.put("/api/notes", headers={"X-FD-Request": "1"}).status_code == 405
