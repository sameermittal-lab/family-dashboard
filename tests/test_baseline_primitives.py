import json
import logging
import threading

import pytest

from dashboard import atomic, bus, redact, telemetry


def test_atomic_write_json_replaces_and_leaves_no_temp(tmp_path):
    target = tmp_path / "x.json"
    atomic.atomic_write_json(target, {"a": 1})
    atomic.atomic_write_json(target, {"a": 2})
    assert json.loads(target.read_text()) == {"a": 2}
    assert [p.name for p in tmp_path.iterdir()] == ["x.json"]


def test_atomic_write_failure_keeps_original(tmp_path, monkeypatch):
    target = tmp_path / "x.json"
    atomic.atomic_write_json(target, {"keep": True})

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(atomic.os, "replace", boom)
    with pytest.raises(OSError):
        atomic.atomic_write_json(target, {"keep": False})
    assert json.loads(target.read_text()) == {"keep": True}
    assert [p.name for p in tmp_path.iterdir()] == ["x.json"]


def test_atomic_write_retries_transient_permission_error(tmp_path, monkeypatch):
    target = tmp_path / "x.json"
    real = atomic.os.replace
    calls = {"n": 0}

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError("locked by indexer")
        return real(a, b)
    monkeypatch.setattr(atomic.os, "replace", flaky)
    atomic.atomic_write_json(target, {"ok": 1})
    assert calls["n"] == 3 and json.loads(target.read_text()) == {"ok": 1}


def test_bus_isolates_failing_subscriber():
    seen = []

    def bad(name, args):
        raise RuntimeError("boom")

    def good(name, args):
        seen.append((name, args))
    bus.subscribe(bad)
    bus.subscribe(good)
    try:
        bus.publish("config_changed", {"x": 1})
    finally:
        bus.unsubscribe(bad)
        bus.unsubscribe(good)
    assert seen == [("config_changed", {"x": 1})]


@pytest.mark.parametrize("raw,leaked", [
    ("key=AIzaSyA1234567890abcdefghijklmnopqrstuv", "AIzaSyA1234567890"),
    ("Authorization: Bearer abc.def.ghi", "abc.def.ghi"),
    ("token ya29.a0AfH6SMBx-secret", "ya29.a0AfH6SMBx"),
    ("open C:\\Users\\Dad\\Pictures\\Grandma.jpg failed", "Grandma"),
    ("open \\\\nas\\photos\\2024\\beach.jpg failed", "beach"),
    ("scan /home/dad/Pictures/kids/birthday.jpg", "birthday"),
    ("mail dad@example.com", "dad@example.com"),
    ('{"client_secret": "GOCSPX-abcdef123"}', "GOCSPX"),
    ("url https://x.test/cb?code=4/0AbCdEf&state=1", "4/0AbCdEf"),
])
def test_redact_text_removes_sensitive_values(raw, leaked):
    assert leaked not in redact.redact_text(raw)


def test_redact_keeps_route_paths_and_registered_secrets():
    redact.register_secret("super-secret-value")
    try:
        out = redact.redact_text("GET /api/photo/abc123 with super-secret-value")
        assert "/api/photo/abc123" in out
        assert "super-secret-value" not in out
    finally:
        redact.clear_secrets()


def test_redacting_formatter_covers_tracebacks():
    fmt = redact.RedactingFormatter("%(message)s")
    try:
        raise ValueError("failed on /home/dad/secret-folder/x.jpg")
    except ValueError:
        import sys
        rec = logging.LogRecord("t", logging.ERROR, __file__, 1, "boom %s", ("C:\\Users\\Dad\\a.jpg",), sys.exc_info())
    out = fmt.format(rec)
    assert "secret-folder" not in out and "Dad" not in out and "ValueError" in out


def test_telemetry_records_latency_and_error_class(caplog):
    telemetry.reset()
    with caplog.at_level(logging.INFO, logger="dashboard"):
        with telemetry.timed("weather"):
            pass
        with pytest.raises(TimeoutError):
            with telemetry.timed("news"):
                raise TimeoutError()
    snap = telemetry.snapshot()
    assert snap["weather"]["ok"] is True and snap["weather"]["last_ok_at"]
    assert snap["news"]["ok"] is False and snap["news"]["error_class"] == "TimeoutError"
    assert any(r.getMessage().startswith("EXT news error") for r in caplog.records)


def test_telemetry_is_thread_safe():
    telemetry.reset()
    threads = [threading.Thread(target=lambda: [telemetry.record("svc", True, 1) for _ in range(200)]) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert telemetry.snapshot()["svc"]["calls"] == 1600
