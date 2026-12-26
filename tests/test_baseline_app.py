import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_import_starts_no_threads_and_no_network(tmp_path):
    """Importing app must not start background threads or open sockets."""
    (tmp_path / "config.json").write_text((ROOT / "config.example.json").read_text())
    code = (
        "import threading, socket\n"
        "opened = []\n"
        "real = socket.socket.connect\n"
        "socket.socket.connect = lambda self, a: opened.append(a) or real(self, a)\n"
        "before = {t.name for t in threading.enumerate()}\n"
        "import app\n"
        "after = {t.name for t in threading.enumerate()}\n"
        "print(sorted(after - before), opened)\n"
    )
    env = dict(os.environ, DASHBOARD_HOME=str(tmp_path))
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[] []"


def test_bind_is_loopback_only(app_module):
    assert app_module.resolve_bind({}) == ("127.0.0.1", 5000)
    assert app_module.resolve_bind({"DASHBOARD_HOST": "0.0.0.0"})[0] == "127.0.0.1"
    assert app_module.resolve_bind({"DASHBOARD_HOST": "192.168.1.20"})[0] == "127.0.0.1"
    assert app_module.resolve_bind({"DASHBOARD_HOST": "::1", "DASHBOARD_PORT": "5050"}) == ("::1", 5050)
    assert app_module.resolve_bind({"DASHBOARD_PORT": "nope"}) == ("127.0.0.1", 5000)


def test_audio_helper_isolated_from_server_process(app_module, monkeypatch):
    monkeypatch.setattr(app_module.sys, "platform", "win32")
    calls = []

    def ok(args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, 0, '{"volume":37,"muted":false}\n', "native warning")

    monkeypatch.setattr(subprocess, "run", ok)
    assert app_module.volume_state() == {"volume": 37, "muted": False}
    assert calls[0][0][0] == sys.executable and calls[0][0][1].endswith("dashboard/audio_helper.py")
    assert calls[0][1]["timeout"] == 8 and calls[0][1]["capture_output"] is True

    monkeypatch.setattr(subprocess, "run", lambda args, **kwargs: subprocess.CompletedProcess(args, 3, "", "COMError"))
    with pytest.raises(OSError, match="audio_helper_failed"):
        app_module.volume_state()


def test_pages_render_with_asset_version(client):
    for path in ("/", "/remote"):
        r = client.get(path)
        assert r.status_code == 200


def test_notes_roundtrip(client, unsafe_headers):
    r = client.post("/api/notes", data=json.dumps({"text": "milk", "author": "Mom"}), headers=unsafe_headers)
    assert r.status_code == 200
    note_id = r.get_json()["id"]
    assert [n["id"] for n in client.get("/api/notes").get_json()["notes"]] == [note_id]
    client.post(f"/api/notes/{note_id}/pin", headers=unsafe_headers)
    assert client.get("/api/notes").get_json()["notes"][0]["pinned"] is True
    client.delete(f"/api/notes/{note_id}", headers={"X-FD-Request": "1"})
    assert client.get("/api/notes").get_json()["notes"] == []


def test_photos_manifest_empty_by_default(client):
    data = client.get("/api/photos").get_json()
    assert data["photos"] == []


def test_dependencies_are_pinned():
    for line in (ROOT / "requirements.txt").read_text().splitlines():
        line = line.split("#")[0].strip()
        if line:
            assert "==" in line, line
    lock = (ROOT / "requirements.lock").read_text()
    assert "--hash=sha256:" in lock and "pycaw==" in lock and "sys_platform == 'win32'" in lock
