"""External-service call telemetry: one log line per call plus the last status per service.

Log format: ``EXT <service> ok|error <latency>ms [error_class]``. Only the service
name, outcome, latency and exception class are recorded, never URLs, parameters
or payloads, so nothing family-specific or secret reaches the log.
"""
import logging
import threading
import time
from contextlib import contextmanager

log = logging.getLogger("dashboard")
_lock = threading.Lock()
_status = {}


def error_class(exc):
    name = type(exc).__name__
    response = getattr(exc, "response", None)
    code = getattr(response, "status_code", None)
    return f"{name}:{code}" if code else name


def record(service, ok, latency_ms, error_class=None):
    now = time.time()
    latency_ms = int(latency_ms)
    with _lock:
        entry = _status.setdefault(service, {"ok": None, "last_ok_at": None, "last_error_at": None,
                                             "latency_ms": None, "error_class": None, "calls": 0, "errors": 0})
        entry["ok"] = bool(ok)
        entry["latency_ms"] = latency_ms
        entry["calls"] += 1
        if ok:
            entry["last_ok_at"] = now
            entry["error_class"] = None
        else:
            entry["last_error_at"] = now
            entry["error_class"] = error_class or "error"
            entry["errors"] += 1
    if ok:
        log.info(f"EXT {service} ok {latency_ms}ms")
    else:
        log.warning(f"EXT {service} error {latency_ms}ms {error_class or 'error'}")


@contextmanager
def timed(service):
    """Time a block; record ok on normal exit, error (with class) on exception, then re-raise."""
    start = time.monotonic()
    try:
        yield
    except Exception as e:
        record(service, False, (time.monotonic() - start) * 1000, error_class(e))
        raise
    record(service, True, (time.monotonic() - start) * 1000)


def snapshot():
    with _lock:
        return {k: dict(v) for k, v in _status.items()}


def reset():
    with _lock:
        _status.clear()
