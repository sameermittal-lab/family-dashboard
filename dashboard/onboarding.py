"""Phone onboarding: find the Tailscale HTTPS address and render it as a QR code.

The wall shows the QR until a phone has connected through Tailscale (a request
carrying Tailscale's identity header), or whenever the phone asks it to.
`tailscale` is only queried (status), never reconfigured from here.
"""
import io
import json
import logging
import os
import shutil
import subprocess  # nosec B404
import sys
import threading
import time

import segno
from flask import Blueprint, Response, jsonify, request

from . import paths
from .atomic import atomic_write_json

log = logging.getLogger("dashboard")
bp = Blueprint("onboarding", __name__)

CACHE_S = 60
_lock = threading.Lock()
_ts = {"at": 0.0, "info": None}
_seen = {"at": None, "loaded": False}


def _seen_path():
    return paths.RUN_DIR / "remote-seen.json"


def mark_remote():
    now = time.time()
    if _seen["at"] and now - _seen["at"] < 300:
        _seen["at"] = now
        return
    _seen["at"] = now
    try:
        atomic_write_json(_seen_path(), {"at": now})
    except OSError:
        pass


def remote_seen():
    if not _seen["loaded"]:
        _seen["loaded"] = True
        try:
            with open(_seen_path(), encoding="utf-8") as f:
                _seen["at"] = _seen["at"] or json.load(f).get("at")
        except (OSError, ValueError):
            pass
    return bool(_seen["at"])


def _tailscale_exe():
    exe = shutil.which("tailscale")
    if exe:
        return exe
    if sys.platform == "win32":
        candidate = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tailscale", "tailscale.exe")
        if os.path.exists(candidate):
            return candidate
    return None


def _run(exe, *args):
    out = subprocess.run([exe, *args], capture_output=True, timeout=5, check=False, text=True)  # noqa: S603  # nosec B603
    return out.returncode, out.stdout


def tailscale_info():
    with _lock:
        if _ts["info"] is not None and time.time() - _ts["at"] < CACHE_S:
            return dict(_ts["info"])
    info = {"installed": False, "running": False, "serve_configured": False, "dns_name": None}
    exe = _tailscale_exe()
    if exe:
        info["installed"] = True
        try:
            code, out = _run(exe, "status", "--json")
            if code == 0:
                st = json.loads(out or "{}")
                info["running"] = st.get("BackendState") == "Running"
                info["dns_name"] = ((st.get("Self") or {}).get("DNSName") or "").rstrip(".") or None
            code, out = _run(exe, "serve", "status", "--json")
            if code == 0 and out.strip() not in ("", "{}", "null"):
                info["serve_configured"] = "5000" in out
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            log.warning(f"ONBOARDING tailscale query failed ({type(e).__name__})")
    with _lock:
        _ts.update(at=time.time(), info=info)
    return dict(info)


def remote_url():
    host = (request.headers.get("X-Forwarded-Host") or request.host or "").split(":")[0] if request else ""
    if host.endswith(".ts.net"):
        return f"https://{host}/remote"
    info = tailscale_info()
    if info["running"] and info["dns_name"] and info["serve_configured"]:
        return f"https://{info['dns_name']}/remote"
    return None


def qr_svg(url):
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=8, border=2, dark="#111418", light="#ffffff", xmldecl=False, svgns=True)
    return buf.getvalue()


@bp.get("/api/onboarding")
def onboarding():
    info = tailscale_info()
    return jsonify({"ok": True, "remote_url": remote_url(), "remote_seen": remote_seen(),
                    "tailscale": {k: info[k] for k in ("installed", "running", "serve_configured")}})


@bp.get("/api/onboarding/qr.svg")
def onboarding_qr():
    url = remote_url()
    if not url:
        return jsonify({"ok": False, "error": "no_remote_url"}), 404
    return Response(qr_svg(url), mimetype="image/svg+xml", headers={"Cache-Control": "no-store"})


def reset_for_tests():
    with _lock:
        _ts.update(at=0.0, info=None)
    _seen.update(at=None, loaded=False)
