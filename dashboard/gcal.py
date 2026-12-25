"""Google Calendar (read-only) and its OAuth flow, completable from a phone.

- PKCE plus a random `state` (expires after 10 minutes, compared in constant time).
- Token exchange and Calendar calls have timeouts.
- Redirect URI: a "web" OAuth client used through the Tailscale HTTPS name gets
  https://<name>.ts.net/oauth/callback (register it in Google Cloud). A "Desktop"
  client uses the loopback http://localhost:<port>/oauth/callback; from a phone
  that page cannot load, so the phone UI asks the user to paste that URL into
  POST /api/oauth/complete, which finishes the exchange on the kiosk.
- Events are cached; when Google is unreachable the last events are served as stale.
- Event content and tokens never reach the log.
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlencode, urlsplit

import requests
from flask import Blueprint, jsonify, redirect, request

from . import config_store, paths, redact, telemetry
from .atomic import atomic_write_json

log = logging.getLogger("dashboard")
bp = Blueprint("gcal", __name__)

SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]
# Token endpoint URL, not a credential.
TOKEN_URI = "https://oauth2.googleapis.com/token"  # noqa: S105  # nosec B105
STATE_TTL_S = 600
_events = {"items": [], "at": 0.0, "error": None, "days": None}
_lock = threading.Lock()


def _client():
    try:
        with open(paths.CREDENTIALS_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None, None
    for kind in ("web", "installed"):
        if isinstance(data.get(kind), dict) and data[kind].get("client_id"):
            redact.register_secret(data[kind].get("client_secret", ""))
            return kind, data[kind]
    return None, None


def _port():
    host = request.host
    return host.rsplit(":", 1)[1] if ":" in host and not host.endswith("]") else os.environ.get("DASHBOARD_PORT", "5000")


def _redirect_uri(kind):
    host = request.headers.get("X-Forwarded-Host") or request.host
    if kind == "web" and host.split(":")[0].endswith(".ts.net"):
        return f"https://{host.split(':')[0]}/oauth/callback"
    return f"http://localhost:{_port()}/oauth/callback"


def _save_token(token):
    atomic_write_json(paths.TOKEN_FILE, token, mode=0o600)
    for k in ("token", "refresh_token"):
        redact.register_secret(token.get(k) or "")


def _exchange(code, state):
    try:
        with open(paths.OAUTH_STATE_FILE, encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return False, "state_missing"
    paths.OAUTH_STATE_FILE.unlink(missing_ok=True)
    if not (isinstance(state, str) and hmac.compare_digest(state, saved.get("state", ""))):
        log.warning("OAUTH rejected callback with a wrong state")
        return False, "state_mismatch"
    if time.time() - saved.get("created_at", 0) > STATE_TTL_S:
        return False, "state_expired"
    kind, client = _client()
    if not client or client["client_id"] != saved.get("client_id"):
        return False, "client_changed"
    redact.register_secret(code)
    try:
        with telemetry.timed("oauth"):
            r = requests.post(TOKEN_URI, timeout=(3.05, 15), data={
                "client_id": client["client_id"], "client_secret": client.get("client_secret", ""), "code": code,
                "code_verifier": saved["code_verifier"], "grant_type": "authorization_code", "redirect_uri": saved["redirect_uri"]})
        resp = r.json()
    except (requests.RequestException, ValueError) as e:
        log.warning(f"OAUTH token exchange failed ({telemetry.error_class(e)})")
        return False, "exchange_failed"
    if "error" in resp or "access_token" not in resp:
        log.warning("OAUTH token exchange refused by Google")
        return False, "exchange_refused"
    _save_token({"token": resp["access_token"], "refresh_token": resp.get("refresh_token"), "token_uri": TOKEN_URI,
                 "client_id": client["client_id"], "client_secret": client.get("client_secret", ""), "scopes": SCOPES})
    config_store.set_value("calendar.connected", True, reason="oauth")
    _events.update(items=[], at=0.0, error=None)
    log.info("OAUTH Google Calendar connected")
    return True, "ok"


@bp.get("/oauth/start")
def oauth_start():
    kind, client = _client()
    back = "/remote?oauth=error&reason=no_client#calendar"
    if not client:
        return redirect(back)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(32)
    redirect_uri = _redirect_uri(kind)
    atomic_write_json(paths.OAUTH_STATE_FILE, {"state": state, "code_verifier": verifier, "client_id": client["client_id"],
                                               "redirect_uri": redirect_uri, "created_at": time.time()}, mode=0o600)
    log.info(f"OAUTH starting Google authorization ({kind} client)")
    return redirect("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": client["client_id"], "redirect_uri": redirect_uri, "response_type": "code", "scope": " ".join(SCOPES),
        "access_type": "offline", "prompt": "consent", "state": state, "code_challenge": challenge, "code_challenge_method": "S256"}))


@bp.get("/oauth/callback")
def oauth_callback():
    if request.args.get("error"):
        return redirect("/remote?oauth=error&reason=denied#calendar")
    ok, reason = _exchange(request.args.get("code", ""), request.args.get("state", ""))
    return redirect(f"/remote?oauth={'ok' if ok else 'error'}&reason={reason}#calendar")


@bp.post("/api/oauth/complete")
def oauth_complete():
    data = request.get_json(silent=True) or {}
    url = data.get("url")
    if not isinstance(url, str) or len(url) > 4096:
        return jsonify({"ok": False, "error": "invalid_args", "detail": "paste the full address from the browser"}), 400
    q = parse_qs(urlsplit(url.strip()).query)
    code, state = (q.get("code") or [""])[0], (q.get("state") or [""])[0]
    if not code or not state:
        return jsonify({"ok": False, "error": "invalid_args", "detail": "that address has no code; copy it after approving access"}), 400
    ok, reason = _exchange(code, state)
    return jsonify({"ok": ok, "reason": reason}), (200 if ok else 400)


@bp.get("/api/oauth/status")
def oauth_status():
    kind, client = _client()
    return jsonify({"ok": True, "connected": paths.TOKEN_FILE.exists(), "client_configured": bool(client), "client_type": kind,
                    "redirect_uri": _redirect_uri(kind) if client else None})


@bp.post("/api/oauth/disconnect")
def oauth_disconnect():
    if paths.TOKEN_FILE.exists():
        paths.CONFIG_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        paths.TOKEN_FILE.replace(paths.CONFIG_BACKUP_DIR / f"token.removed-{int(time.time())}.json")
    config_store.set_value("calendar.connected", False, reason="oauth-disconnect")
    _events.update(items=[], at=0.0, error=None)
    log.info("OAUTH Google Calendar disconnected")
    return jsonify({"ok": True, "connected": False})


def _service():
    import google_auth_httplib2
    import httplib2
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    with open(paths.TOKEN_FILE, encoding="utf-8") as f:
        token = json.load(f)
    creds = Credentials(token=token.get("token"), refresh_token=token.get("refresh_token"), token_uri=token.get("token_uri", TOKEN_URI),
                        client_id=token.get("client_id"), client_secret=token.get("client_secret"), scopes=token.get("scopes"))
    for k in ("token", "refresh_token", "client_secret"):
        redact.register_secret(token.get(k) or "")
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token["token"] = creds.token
        _save_token(token)
    http = google_auth_httplib2.AuthorizedHttp(creds, http=httplib2.Http(timeout=15))
    return build("calendar", "v3", http=http, cache_discovery=False, static_discovery=True)


def fetch_events(days):
    now = datetime.now(timezone.utc)
    with telemetry.timed("calendar"):
        result = _service().events().list(calendarId="primary", timeMin=now.isoformat(), timeMax=(now + timedelta(days=days)).isoformat(),
                                          maxResults=50, singleEvents=True, orderBy="startTime").execute()
    return result.get("items", [])


def events(days):
    if not paths.TOKEN_FILE.exists():
        return {"events": [], "connected": False}
    with _lock:
        if _events["items"] and _events["days"] == days and time.time() - _events["at"] < 300:
            return {"events": _events["items"], "connected": True, "stale": False}
        try:
            items = fetch_events(days)
            _events.update(items=items, at=time.time(), error=None, days=days)
        except Exception as e:  # noqa: BLE001 (google-auth/httplib2 raise many types; serve last-known events)
            name = telemetry.error_class(e)
            _events["error"] = "reconnect" if "RefreshError" in name or "invalid_grant" in str(e) else name
            log.warning(f"CALENDAR fetch failed ({name})")
        age = int(time.time() - _events["at"]) if _events["at"] else None
        return {"events": _events["items"], "connected": True, "stale": bool(_events["error"]), "age_s": age, "error": _events["error"]}


@bp.get("/api/calendar")
def get_calendar():
    return jsonify(events(config_store.load()["calendar"]["daysToShow"]))


def reset_for_tests():
    _events.update(items=[], at=0.0, error=None, days=None)
