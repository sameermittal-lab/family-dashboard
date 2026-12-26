import json
import threading
import time

import pytest

from dashboard import commands, supervisor_link
from dashboard.atomic import atomic_write_json


def _act(client, h, name, body=None):
    return client.post(f"/api/actions/{name}", data=json.dumps(body or {}), headers=h)


def _poll(client, after=0, wait=0):
    return client.get(f"/api/display/commands?after={after}&wait={wait}").get_json()


def test_display_action_is_delivered_and_acknowledged(client, unsafe_headers):
    r = _act(client, unsafe_headers, "next_photo")
    assert r.status_code == 200 and r.get_json()["queued"] is True
    seq = r.get_json()["seq"]
    assert client.get(f"/api/actions/status/{seq}").get_json()["state"] == "queued"
    batch = _poll(client)
    assert [c["name"] for c in batch["commands"]] == ["next_photo"] and batch["boot_id"]
    assert client.get(f"/api/actions/status/{seq}").get_json()["state"] == "delivered"
    client.post("/api/display/ack", data=json.dumps({"seq": seq, "ok": True}), headers=unsafe_headers)
    assert client.get(f"/api/actions/status/{seq}").get_json()["state"] == "done"
    assert _poll(client, after=batch["seq"])["commands"] == []


def test_failed_ack_is_reported(client, unsafe_headers):
    seq = _act(client, unsafe_headers, "pause_music").get_json()["seq"]
    client.post("/api/display/ack", data=json.dumps({"seq": seq, "ok": False, "error": "player not ready"}), headers=unsafe_headers)
    st = client.get(f"/api/actions/status/{seq}").get_json()
    assert st["state"] == "failed" and st["error"] == "player not ready"


@pytest.mark.parametrize("name,body", [
    ("show_panel", {"panel": "settings"}), ("play_music", {"videoId": "<script>"}), ("play_music", {"videoId": "dQw4w9WgXcQ", "title": "x" * 201}),
    ("next_photo", {"extra": 1}), ("show_onboarding", {"seconds": 5}), ("volume_set", {"level": 101}), ("volume_set", {"level": True}),
    ("volume_mute", {"muted": "yes"}), ("photos_scan", {"full": "true"}),
])
def test_invalid_arguments_are_rejected(client, unsafe_headers, name, body):
    r = _act(client, unsafe_headers, name, body)
    assert r.status_code == 400 and r.get_json()["error"] == "invalid_args"


def test_unknown_action_and_non_object_body(client, unsafe_headers):
    assert _act(client, unsafe_headers, "format_disk").status_code == 404
    assert client.post("/api/actions/next_photo", data="[1]", headers=unsafe_headers).status_code == 400


def test_actions_require_csrf_header(client):
    assert client.post("/api/actions/next_photo", data="{}", headers={"Content-Type": "application/json"}).status_code == 403


def test_long_poll_wakes_when_a_command_arrives(client, unsafe_headers, app_module):
    result = {}

    def waiter():
        with app_module.app.test_client() as c2:
            start = time.time()
            result["body"] = c2.get("/api/display/commands?after=0&wait=10").get_json()
            result["elapsed"] = time.time() - start
    t = threading.Thread(target=waiter)
    t.start()
    time.sleep(0.3)
    _act(client, unsafe_headers, "show_panel", {"panel": "weather"})
    t.join(5)
    assert result["body"]["commands"][0]["args"] == {"panel": "weather"} and result["elapsed"] < 5


def test_old_commands_expire(client, unsafe_headers, monkeypatch):
    seq = _act(client, unsafe_headers, "next_photo").get_json()["seq"]
    real = time.time
    monkeypatch.setattr(commands.time, "time", lambda: real() + commands.MAX_AGE_S + 5)
    assert _poll(client)["commands"] == []
    assert client.get(f"/api/actions/status/{seq}").get_json()["state"] == "expired"


def test_data_changes_notify_the_wall_once(client, unsafe_headers):
    client.post("/api/config", data=json.dumps({"clock": {"fontSize": 50}}), headers=unsafe_headers)
    client.post("/api/config", data=json.dumps({"clock": {"fontSize": 51}}), headers=unsafe_headers)
    client.post("/api/notes", data=json.dumps({"text": "hi"}), headers=unsafe_headers)
    names = [c["name"] for c in _poll(client)["commands"]]
    assert names == ["apply_config", "notes_changed"]


def test_server_actions_off_windows_say_unsupported(client, unsafe_headers):
    import sys
    if sys.platform == "win32":
        pytest.skip("real Windows audio")
    assert _act(client, unsafe_headers, "volume_set", {"level": 30}).status_code == 501
    assert _act(client, unsafe_headers, "screen_off").status_code == 501


def test_photo_scan_action_runs_on_server(client, unsafe_headers):
    r = _act(client, unsafe_headers, "photos_scan", {"full": True})
    assert r.status_code == 200 and r.get_json()["queued"] is False


def test_supervisor_actions_need_a_running_supervisor(client, home, unsafe_headers):
    assert _act(client, unsafe_headers, "restart_browser").status_code == 409
    atomic_write_json(home / "run" / "supervisor.json", {"schema": 1, "updated_at": supervisor_link._iso()})
    r = _act(client, unsafe_headers, "restart_browser")
    assert r.status_code == 200
    rid = r.get_json()["result"]["request_id"]
    assert client.get(f"/api/supervisor/requests/{rid}").get_json()["state"] == "pending"
    req = json.loads((home / "run" / "requests" / f"{rid}.json").read_text())
    assert req["action"] == "restart_browser"


def test_catalog_lists_actions(client):
    data = client.get("/api/actions").get_json()
    assert "next_photo" in data["display"] and "wake_display" in data["display"]
    assert "update_apply" in data["server"] and data["supervisor"] is False


def test_voice_is_optional_and_never_logs_text(client, unsafe_headers, caplog):
    import logging
    with caplog.at_level(logging.DEBUG, logger="dashboard"):
        r = client.post("/api/voice", data=json.dumps({"text": "remind me about the surprise party"}), headers=unsafe_headers)
    assert r.status_code == 200 and "Gemini API key" in r.get_json()["error"]
    assert "surprise" not in " ".join(rec.getMessage() for rec in caplog.records)


TRACK = {"videoId": "dQw4w9WgXcQ", "title": "Song", "channel": "Artist", "thumbnail": "https://i.ytimg.com/vi/dQw4w9WgXcQ/default.jpg"}


def test_play_music_with_queue_and_music_actions(client, unsafe_headers):
    queue = [TRACK, dict(TRACK, videoId="aaaaaaaaaaa", title="Two")]
    r = _act(client, unsafe_headers, "play_music", dict(TRACK, queue=queue))
    assert r.status_code == 200
    for name, body in (("music_toggle", {}), ("music_mute", {"muted": True}), ("music_volume", {"level": 35}), ("music_play_index", {"index": 1})):
        assert _act(client, unsafe_headers, name, body).status_code == 200, name
    cmds = _poll(client)["commands"]
    assert cmds[0]["args"]["queue"][1]["title"] == "Two"
    assert [c["name"] for c in cmds] == ["play_music", "music_toggle", "music_mute", "music_volume", "music_play_index"]


@pytest.mark.parametrize("name,body", [
    ("play_music", dict(TRACK, thumbnail="https://evil.example/x.png")), ("play_music", dict(TRACK, queue=[])),
    ("play_music", dict(TRACK, queue=[TRACK] * 26)), ("play_music", dict(TRACK, queue=[{"videoId": "bad"}])),
    ("play_music", dict(TRACK, channel="x" * 101)), ("music_volume", {"level": -1}), ("music_play_index", {"index": 25}),
    ("music_mute", {"muted": 1}),
])
def test_music_action_validation(client, unsafe_headers, name, body):
    assert _act(client, unsafe_headers, name, body).status_code == 400


def test_music_state_roundtrip_and_validation(client, unsafe_headers):
    assert client.get("/api/display/music").get_json()["state"] is None
    state = {"ready": True, "playing": True, "muted": False, "volume": 40, "index": 0, "position": 12.5, "duration": 200,
             "current": TRACK, "queue": [TRACK], "shuffle": False, "repeat": False, "error": None}
    assert client.post("/api/display/music", data=json.dumps(state), headers=unsafe_headers).status_code == 200
    got = client.get("/api/display/music").get_json()
    assert got["state"]["current"]["title"] == "Song" and got["state"]["volume"] == 40 and got["age_s"] < 5
    for bad in ({**state, "volume": 101}, {**state, "current": {"videoId": "x"}}, {**state, "queue": [TRACK] * 26},
                {**state, "playing": "yes"}, {**state, "position": -3}):
        assert client.post("/api/display/music", data=json.dumps(bad), headers=unsafe_headers).status_code == 400
    assert client.post("/api/display/music", data=json.dumps(state), headers={"Content-Type": "application/json"}).status_code == 403


def test_display_state_roundtrip_and_validation(client, unsafe_headers):
    assert client.get("/api/display/state").get_json()["state"] is None
    state = {"slideshow_paused": True, "overlays_visible": True, "screen_on": True,
             "photo_index": 2, "photo_count": 8, "panel": "calendar"}
    assert client.post("/api/display/state", data=json.dumps(state), headers=unsafe_headers).status_code == 200
    got = client.get("/api/display/state").get_json()
    assert got["state"] == state and got["age_s"] < 5
    for bad in ({**state, "slideshow_paused": "yes"}, {**state, "photo_index": 8},
                {**state, "photo_count": 0}, {**state, "panel": "settings"}):
        assert client.post("/api/display/state", data=json.dumps(bad), headers=unsafe_headers).status_code == 400
    assert client.post("/api/display/state", data=json.dumps(state), headers={"Content-Type": "application/json"}).status_code == 403


def test_music_titles_are_not_logged(client, unsafe_headers, caplog):
    import logging
    with caplog.at_level(logging.DEBUG, logger="dashboard"):
        _act(client, unsafe_headers, "play_music", dict(TRACK, title="Secret Lullaby"))
        client.post("/api/display/music", data=json.dumps({"current": dict(TRACK, title="Secret Lullaby")}), headers=unsafe_headers)
    assert "Secret Lullaby" not in " ".join(r.getMessage() for r in caplog.records)
