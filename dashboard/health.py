"""Liveness/readiness endpoints and the wall display heartbeat.

/health/live and /health/ready do no file or network I/O and take only tiny
in-memory locks, so they answer quickly even when the photo share or the
internet is down. The Windows supervisor polls /health/live to detect hangs.
"""
import threading
import time
import uuid

from flask import Blueprint, jsonify, request

from .version import __version__

BOOT_ID = uuid.uuid4().hex
STARTED_MONO = time.monotonic()
STARTED_AT = time.time()

_lock = threading.Lock()
_checks = {"config": "starting", "background": "starting"}
_display = {"last_seen": None, "asset_version": None}
_thread_names = set()

bp = Blueprint("health", __name__)


def set_check(name, value):
    with _lock:
        _checks[name] = value


def watch_threads(*names):
    with _lock:
        _thread_names.update(names)


def _background_state():
    with _lock:
        names = set(_thread_names)
        state = _checks.get("background")
    if not names:
        return state
    alive = {t.name for t in threading.enumerate() if t.is_alive()}
    return "ok" if names <= alive else "dead"


def display_heartbeat_age():
    with _lock:
        last = _display["last_seen"]
    return None if last is None else round(time.monotonic() - last, 1)


def uptime():
    return int(time.monotonic() - STARTED_MONO)


def readiness():
    background = _background_state()
    with _lock:
        checks = dict(_checks)
    checks["background"] = background
    reasons = []
    if checks.get("config") not in ("ok", "recovered", "defaults"):
        reasons.append(f"config:{checks.get('config')}")
    if background != "ok":
        reasons.append(f"background:{background}")
    return not reasons, checks, reasons


@bp.get("/health/live")
def live():
    return jsonify({"ok": True, "boot_id": BOOT_ID, "version": __version__, "uptime_s": uptime()})


@bp.get("/health/ready")
def ready():
    ok, checks, reasons = readiness()
    body = {"ok": ok, "boot_id": BOOT_ID, "version": __version__, "uptime_s": uptime(), "checks": checks,
            "reasons": reasons, "display_heartbeat_age_s": display_heartbeat_age()}
    return jsonify(body), (200 if ok else 503)


@bp.post("/api/display/heartbeat")
def heartbeat():
    data = request.get_json(silent=True) or {}
    asset_version = data.get("asset_version")
    with _lock:
        _display["last_seen"] = time.monotonic()
        _display["asset_version"] = asset_version if isinstance(asset_version, str) and len(asset_version) <= 64 else None
    return jsonify({"ok": True, "boot_id": BOOT_ID})


def reset_for_tests():
    with _lock:
        _checks.update({"config": "starting", "background": "starting"})
        _display.update({"last_seen": None, "asset_version": None})
        _thread_names.clear()
