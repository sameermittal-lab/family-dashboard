import json
import time

import pytest

from dashboard import health, supervisor_link
from dashboard.atomic import atomic_write_json


@pytest.fixture(autouse=True)
def _reset_health():
    health.reset_for_tests()
    yield
    health.reset_for_tests()


def test_live_is_cheap_and_has_boot_id(client, app_module, monkeypatch):
    monkeypatch.setattr(app_module, "load_config", lambda: (_ for _ in ()).throw(RuntimeError("must not be called")))
    r = client.get("/health/live")
    assert r.status_code == 200
    body = r.get_json()
    assert body["ok"] is True and len(body["boot_id"]) == 32 and body["version"]


def test_ready_reports_503_until_started_then_200(client):
    r = client.get("/health/ready")
    assert r.status_code == 503
    assert "config:starting" in r.get_json()["reasons"]
    health.set_check("config", "ok")
    health.set_check("background", "ok")
    r = client.get("/health/ready")
    assert r.status_code == 200 and r.get_json()["ok"] is True
    assert r.get_json()["display_heartbeat_age_s"] is None


def test_ready_detects_dead_background_thread(client):
    health.set_check("config", "ok")
    health.set_check("background", "ok")
    health.watch_threads("no-such-thread")
    r = client.get("/health/ready")
    assert r.status_code == 503 and "background:dead" in r.get_json()["reasons"]


def test_recovered_config_is_still_ready(client):
    health.set_check("config", "recovered")
    health.set_check("background", "ok")
    assert client.get("/health/ready").status_code == 200


def test_display_heartbeat_sets_age(client, unsafe_headers):
    r = client.post("/api/display/heartbeat", data=json.dumps({"page": "wall", "asset_version": "abc"}), headers=unsafe_headers)
    assert r.status_code == 200 and r.get_json()["boot_id"] == health.BOOT_ID
    age = health.display_heartbeat_age()
    assert age is not None and age < 5


def test_supervisor_status_missing_or_stale_means_unavailable(home):
    assert supervisor_link.read_status() is None
    path = home / "run" / "supervisor.json"
    atomic_write_json(path, {"schema": 1, "updated_at": supervisor_link._iso(time.time() - 120)})
    assert supervisor_link.read_status() is None
    atomic_write_json(path, {"schema": 1, "updated_at": supervisor_link._iso(), "backend": {"state": "ready"}})
    assert supervisor_link.read_status()["backend"]["state"] == "ready"


def test_supervisor_status_accepts_windows_bom(home):
    path = home / "run" / "supervisor.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"schema": 1, "updated_at": supervisor_link._iso()}).encode())
    assert supervisor_link.available()


def test_submit_and_result_roundtrip(home):
    rid = supervisor_link.submit("restart_browser", source="mobile")
    req = json.loads((home / "run" / "requests" / f"{rid}.json").read_text())
    assert req["action"] == "restart_browser" and req["source"] == "mobile"
    assert supervisor_link.result(rid) == "pending"
    (home / "run" / "requests" / f"{rid}.json").unlink()
    atomic_write_json(home / "run" / "requests" / "done" / f"{rid}.json", {"id": rid, "action": "restart_browser", "ok": True, "message": "browser restarted"})
    assert supervisor_link.result(rid)["ok"] is True
    assert supervisor_link.recent_results()[0]["id"] == rid


def test_submit_rejects_unknown_action_and_bad_ids(home):
    with pytest.raises(ValueError):
        supervisor_link.submit("format_c")
    assert supervisor_link.result("../../etc/passwd") is None
