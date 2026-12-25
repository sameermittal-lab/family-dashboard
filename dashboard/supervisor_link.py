"""File-based link to the Windows supervisor (windows/supervisor.ps1).

The backend never restarts itself or runs git: it drops a request file in
run/requests/ and the supervisor, which owns the processes, acts on it and moves
the file to run/requests/done/ with a result. run/supervisor.json is the
supervisor's own status, rewritten every few seconds.
"""
import json
import time
import uuid
from datetime import datetime, timezone

from . import paths
from .atomic import atomic_write_json

SUPERVISOR_ACTIONS = ("restart_backend", "restart_browser", "update_check", "update_apply", "rollback")
STALE_AFTER_S = 60


def _iso(ts=None):
    return datetime.fromtimestamp(ts or time.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(value):
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def read_status():
    """Supervisor status dict, or None when the supervisor is not running (missing or stale file)."""
    try:
        with open(paths.SUPERVISOR_STATUS_PATH, encoding="utf-8-sig") as f:
            status = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(status, dict):
        return None
    updated = _parse_iso(status.get("updated_at"))
    if updated is None or time.time() - updated > STALE_AFTER_S:
        return None
    return status


def available():
    return read_status() is not None


def submit(action, source="api"):
    if action not in SUPERVISOR_ACTIONS:
        raise ValueError(f"unknown supervisor action: {action}")
    request_id = f"{int(time.time())}-{uuid.uuid4().hex[:8]}"
    body = {"id": request_id, "action": action, "requested_at": _iso(), "source": source}
    atomic_write_json(paths.REQUESTS_DIR / f"{request_id}.json", body)
    return request_id


def result(request_id):
    """'pending', a finished result dict, or None when the id is unknown."""
    if not isinstance(request_id, str) or not request_id.replace("-", "").isalnum():
        return None
    if (paths.REQUESTS_DIR / f"{request_id}.json").exists():
        return "pending"
    done = paths.REQUESTS_DIR / "done" / f"{request_id}.json"
    try:
        with open(done, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def recent_results(limit=10):
    done_dir = paths.REQUESTS_DIR / "done"
    if not done_dir.is_dir():
        return []
    files = sorted(done_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    out = []
    for f in files:
        try:
            with open(f, encoding="utf-8-sig") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        out.append({k: data.get(k) for k in ("id", "action", "requested_at", "finished_at", "ok", "message")})
    return out
