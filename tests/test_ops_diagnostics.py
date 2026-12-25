import io
import json
import zipfile

import pytest
from fdtest import example_config, write_config

from dashboard import notes, onboarding, paths, secrets_store

SECRET = "AIzaDiagSecret1234567890123456789012345"


@pytest.fixture
def seeded(home, client):
    cfg = example_config()
    cfg["photos"]["path"] = "\\\\nas\\family\\Kids 2024"
    cfg["commute"]["commute1"].update({"from": "12 Elm Street, Springfield", "to": "Acme Corp"})
    cfg["weather"]["city"] = "Springfield, IL"
    write_config(cfg)
    secrets_store.set_secret("voice.geminiApiKey", SECRET)
    notes.add({"text": "Grandma's surgery Tuesday", "author": "Mom"})
    (home / "logs" / "watchdog.log").write_text(
        "2026-12-25 03:00:00 [WARNING] backend recovery: hang: /health/live failed 3 times; restarting in 2s\r\n"
        "2026-12-25 03:01:00 [INFO] backend started pid=42 (scheduled start) from C:\\Users\\Dad\\dash\r\n", encoding="utf-8")
    (home / "logs" / "installer.log").write_text("\ufeff2026-12-25 02:00:00 [INFO] Python 3.12 found\n", encoding="utf-8")
    return home


def test_diagnostics_summary(client, seeded):
    d = client.get("/api/diagnostics").get_json()
    from dashboard.version import CONFIG_SCHEMA_VERSION, __version__
    assert d["version"] == __version__ and d["schemaVersion"] == CONFIG_SCHEMA_VERSION and d["credentials"]["voice.geminiApiKey"] is True
    assert d["supervisor"] is None and d["recent_recoveries"] and "hang" in d["recent_recoveries"][0]
    assert {f["name"] for f in d["logs"]} >= {"watchdog", "installer"}
    text = json.dumps(d)
    assert SECRET not in text and "Elm Street" not in text and "Kids 2024" not in text and "Dad" not in text


def test_log_tail_is_redacted_and_bounded(client, seeded):
    r = client.get("/api/logs/watchdog?lines=1").get_json()
    assert len(r["lines"]) == 1 and "Dad" not in r["lines"][0] and "<path>" in r["lines"][0]
    assert client.get("/api/logs/installer").get_json()["lines"][0].startswith("2026")
    assert client.get("/api/logs/../../config").status_code == 404
    assert client.get("/api/logs/app?lines=abc").status_code == 400


def test_support_bundle_contains_no_family_content(client, seeded, app_module):
    app_module.log.info("PHOTOS loaded 12 photos from cache")
    r = client.get("/api/diagnostics/bundle")
    assert r.status_code == 200 and r.mimetype == "application/zip"
    assert "attachment" in r.headers["Content-Disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.data))
    names = [n.split("/", 1)[1] for n in z.namelist()]
    assert {"manifest.json", "diagnostics.json", "config-redacted.json", "versions.json", "logs/app.log", "logs/watchdog.log"} <= set(names)
    blob = b"".join(z.read(n) for n in z.namelist()).decode()
    for forbidden in (SECRET, "Grandma", "Elm Street", "Acme", "Kids 2024", "Springfield", "Dad"):
        assert forbidden not in blob, forbidden
    cfg = json.loads(z.read([n for n in z.namelist() if n.endswith("config-redacted.json")][0]))
    assert cfg["photos"]["path"] == "<set>" and cfg["voice"]["geminiApiKey"] == ""


def test_onboarding_without_tailscale(client, monkeypatch):
    monkeypatch.setattr(onboarding, "_tailscale_exe", lambda: None)
    d = client.get("/api/onboarding").get_json()
    assert d["remote_url"] is None and d["tailscale"]["installed"] is False and d["remote_seen"] is False
    assert client.get("/api/onboarding/qr.svg").status_code == 404


def test_onboarding_with_tailscale_serve(client, monkeypatch):
    monkeypatch.setattr(onboarding, "_tailscale_exe", lambda: "/usr/bin/tailscale")
    outputs = {("status", "--json"): (0, json.dumps({"BackendState": "Running", "Self": {"DNSName": "kiosk.tail1234.ts.net."}})),
               ("serve", "status", "--json"): (0, json.dumps({"Web": {"kiosk.tail1234.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:5000"}}}}}))}
    monkeypatch.setattr(onboarding, "_run", lambda exe, *args: outputs[args])
    d = client.get("/api/onboarding").get_json()
    assert d["remote_url"] == "https://kiosk.tail1234.ts.net/remote" and d["tailscale"]["serve_configured"] is True
    svg = client.get("/api/onboarding/qr.svg")
    assert svg.status_code == 200 and svg.mimetype == "image/svg+xml" and b"<svg" in svg.data


def test_phone_through_tailscale_marks_remote_seen(client, home):
    client.get("/api/config", headers={"Host": "kiosk.tail1234.ts.net", "Tailscale-User-Login": "dad@example.com"})
    assert client.get("/api/onboarding").get_json()["remote_seen"] is True
    assert (paths.RUN_DIR / "remote-seen.json").exists()
    assert "dad@example.com" not in (paths.RUN_DIR / "remote-seen.json").read_text()
