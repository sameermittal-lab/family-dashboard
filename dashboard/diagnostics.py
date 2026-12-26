"""Diagnostics for the phone: status summary, redacted log tails, support bundle.

Everything leaving this module goes through dashboard.redact. The bundle holds
versions, health, supervisor state, service latencies and log tails. It never
holds notes, calendar events, photos or their paths, tokens or credential values,
and config is included only as a redacted summary (locations and paths removed).
"""
import copy
import io
import json
import logging
import platform
import sys
import time
import zipfile
from datetime import datetime, timezone
from importlib import metadata

from flask import Blueprint, Response, jsonify, request

from . import config_store, health, paths, photos, redact, secrets_store, supervisor_link, telemetry
from .version import CONFIG_SCHEMA_VERSION, __version__

log = logging.getLogger("dashboard")
bp = Blueprint("diagnostics", __name__)

LOGS = {
    "app": ("app.log",),
    "watchdog": ("watchdog.log",),
    "installer": ("installer.log",),
    "backend-console": ("backend-console.err.log", "backend-console.log"),
}
PACKAGES = ("flask", "waitress", "pillow", "pillow-heif", "rawpy", "opencv-python-headless", "requests", "feedparser",
            "google-auth", "google-api-python-client", "google-genai", "keyring", "segno", "pycaw")
CONFIG_REDACT = {"photos.path", "weather.city", "calendar.embedUrl", "commute.commute1.from", "commute.commute1.to",
                 "commute.commute1.label", "commute.commute2.from", "commute.commute2.to", "commute.commute2.label",
                 "news.feeds", "stocks.feeds", "remote.allowedHosts"}


def tail(path, lines):
    """Last `lines` lines of a text file, reading backwards so big logs stay cheap."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            block, data = 8192, b""
            while size > 0 and data.count(b"\n") <= lines:
                step = min(block, size)
                size -= step
                f.seek(size)
                data = f.read(step) + data
    except FileNotFoundError:
        return []
    text = data.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
    return [redact.redact_text(line) for line in text.split("\n")[-lines - 1:] if line.strip()][-lines:]


def log_lines(name, lines):
    out = []
    for fname in LOGS[name]:
        out.extend(tail(paths.LOG_DIR / fname, lines))
    return out[-lines:]


def _log_files():
    out = []
    for name, files in LOGS.items():
        for fname in files:
            p = paths.LOG_DIR / fname
            if p.exists():
                st = p.stat()
                out.append({"name": name, "file": fname, "size": st.st_size,
                            "modified": datetime.fromtimestamp(st.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    return out


def _recoveries(limit=20):
    lines = [ln for ln in log_lines("watchdog", 2000) if "recovery:" in ln or "rolled back" in ln]
    return lines[-limit:]


def summary():
    snap = photos.snapshot()
    sup = supervisor_link.read_status()
    ok, checks, reasons = health.readiness()
    return {
        "ok": True, "version": __version__, "schemaVersion": CONFIG_SCHEMA_VERSION, "boot_id": health.BOOT_ID,
        "uptime_s": health.uptime(), "platform": f"{platform.system()} {platform.release()}", "python": platform.python_version(),
        "ready": ok, "checks": checks, "reasons": reasons, "display_heartbeat_age_s": health.display_heartbeat_age(),
        "supervisor": sup, "supervisor_requests": supervisor_link.recent_results(5),
        "services": telemetry.snapshot(),
        "photos": {"count": len(snap["photos"]), "scanning": snap["scanning"], "last_scan_at": snap["lastScan"],
                   "source_available": photos.source_status()["available"], "error": snap["error"]},
        "config": {"status": config_store.STATE["status"], "recovered": bool(config_store.STATE["recovered"]),
                   "recovered_from": config_store.STATE["recovered_from"], "invalid_fields": config_store.STATE["invalid_fields"],
                   "backups": config_store.backup_count()},
        "secrets_store": secrets_store.backend_name(),
        "credentials": {c["name"]: c["set"] for c in secrets_store.listing()},
        "logs": _log_files(), "recent_recoveries": _recoveries(),
    }


def _redacted_config():
    cfg = copy.deepcopy(config_store.public_view())
    for dotted in CONFIG_REDACT:
        parts, cur = dotted.split("."), cfg
        for p in parts[:-1]:
            cur = cur.get(p, {}) if isinstance(cur, dict) else {}
        if isinstance(cur, dict) and parts[-1] in cur:
            v = cur[parts[-1]]
            cur[parts[-1]] = (f"<{len(v)} item(s)>" if isinstance(v, list) else ("<set>" if v else "<empty>"))
    return redact.redact_obj(cfg)


def _versions():
    out = {"python": sys.version.split()[0]}
    for name in PACKAGES:
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = None
    return out


def bundle_bytes():
    created = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    files = {
        "diagnostics.json": json.dumps(redact.redact_obj(summary()), indent=2, default=str),
        "config-redacted.json": json.dumps(_redacted_config(), indent=2),
        "versions.json": json.dumps(_versions(), indent=2),
    }
    for name in LOGS:
        files[f"logs/{name}.log"] = "\n".join(log_lines(name, 3000)) + "\n"
    for extra in ("update-state.json",):
        p = paths.RUN_DIR / extra
        if p.exists():
            try:
                files[f"run/{extra}"] = json.dumps(redact.redact_obj(json.loads(p.read_text(encoding="utf-8-sig"))), indent=2)
            except (OSError, ValueError):
                files[f"run/{extra}"] = "unreadable\n"
    files["manifest.json"] = json.dumps({"created_at": created, "version": __version__, "files": sorted(files),
                                         "excluded": ["notes", "calendar events", "photos and photo paths", "tokens and credential values",
                                                      "voice text", "music search history", "locations, addresses and feed URLs"]}, indent=2)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(f"family-dashboard-support-{created}/{name}", text)
    return created, buf.getvalue()


@bp.get("/api/diagnostics")
def diagnostics():
    return jsonify(redact.redact_obj(summary()))


@bp.get("/api/logs/<name>")
def logs(name):
    if name not in LOGS:
        return jsonify({"ok": False, "error": "unknown_log"}), 404
    try:
        lines = max(1, min(1000, int(request.args.get("lines", 200))))
    except ValueError:
        return jsonify({"ok": False, "error": "invalid_args"}), 400
    return jsonify({"ok": True, "name": name, "lines": log_lines(name, lines)})


@bp.get("/api/diagnostics/bundle")
def bundle():
    start = time.monotonic()
    created, data = bundle_bytes()
    log.info(f"DIAGNOSTICS support bundle built ({len(data)} bytes, {int((time.monotonic() - start) * 1000)}ms)")
    return Response(data, mimetype="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="family-dashboard-support-{created}.zip"'})
