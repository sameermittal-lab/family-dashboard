"""Family Dashboard — Flask backend entry point.

Run with `python app.py` (the Windows supervisor runs .venv\\Scripts\\python.exe app.py).
Each concern lives in its own module under dashboard/; this file wires them
together and keeps the voice, status, volume and screen sections.
"""
import json
import logging
import os
import platform
import re
import sys
import threading
import time
from logging.handlers import RotatingFileHandler

import requests
from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from dashboard import (commands, config_store, diagnostics, feeds, gcal, health, lookup, notes, onboarding, paths,
                       photos, redact, secrets_store, security, settings_api, telemetry)
from dashboard.atomic import atomic_write_bytes
from dashboard.version import CONFIG_SCHEMA_VERSION, __version__

app = Flask(__name__)
paths.ensure_dirs()
CONFIG_PATH = paths.CONFIG_PATH

if paths.SECRET_KEY_PATH.exists():
    app.secret_key = paths.SECRET_KEY_PATH.read_bytes()
else:
    app.secret_key = os.urandom(32)
    atomic_write_bytes(paths.SECRET_KEY_PATH, app.secret_key, mode=0o600)

# ==================== LOGGING ====================
log = logging.getLogger("dashboard")
log.setLevel(logging.DEBUG)
log.propagate = False
_fmt = redact.RedactingFormatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
if not any(getattr(h, "_fd_handler", False) for h in log.handlers):
    _fh = RotatingFileHandler(paths.LOG_DIR / "app.log", maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
    _fh.setLevel(logging.INFO)
    _ch = logging.StreamHandler()
    _ch.setLevel(logging.WARNING if os.environ.get("DASHBOARD_SUPERVISED") else logging.INFO)
    for _h in (_fh, _ch):
        _h.setFormatter(_fmt)
        _h._fd_handler = True
        log.addHandler(_h)


def _crash_handler(exc_type, exc_value, exc_tb):
    log.critical(f"UNHANDLED CRASH: {exc_type.__name__}", exc_info=(exc_type, exc_value, exc_tb))


def _thread_crash_handler(args):
    log.critical(f"THREAD CRASH in {args.thread.name}: {args.exc_type.__name__}",
                 exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


sys.excepthook = _crash_handler
threading.excepthook = _thread_crash_handler

# ==================== APP WIRING ====================
security.init_app(app, extra_hosts=lambda: config_store.load().get("remote", {}).get("allowedHosts", []),
                  on_remote_request=onboarding.mark_remote)
for _bp in (health.bp, settings_api.bp, photos.bp, feeds.bp, gcal.bp, notes.bp, lookup.bp, commands.bp, diagnostics.bp, onboarding.bp):
    app.register_blueprint(_bp)


def load_config():
    """Validated config with credentials resolved. Server-side only; never send it to a client."""
    return config_store.resolved()


# ==================== ERROR HANDLERS ====================
@app.errorhandler(Exception)
def handle_exception(e):
    if isinstance(e, HTTPException):
        return jsonify({"ok": False, "error": e.name.lower().replace(" ", "_")}), e.code
    log.error(f"Unhandled exception on {request.path}: {type(e).__name__}", exc_info=True)
    return jsonify({"ok": False, "error": "internal_error"}), 500


# ==================== PAGES ====================
def _compute_asset_version():
    import hashlib
    digest = hashlib.sha256(__version__.encode())
    for f in sorted(paths.STATIC_DIR.rglob("*")):
        if f.is_file():
            st = f.stat()
            digest.update(f"{f.relative_to(paths.STATIC_DIR)}:{st.st_size}:{st.st_mtime_ns}".encode())
    return digest.hexdigest()[:12]


_ASSET_VERSION = _compute_asset_version()


@app.context_processor
def _inject_asset_version():
    return {"asset_version": _ASSET_VERSION, "app_version": __version__}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/remote")
def remote():
    return render_template("remote.html")


# ==================== VOICE ASSISTANT (GEMINI, OPTIONAL) ====================
voice_history = []
_voice_lock = threading.Lock()


@app.route("/api/voice", methods=["POST"])
def voice_command():
    global voice_history
    data = request.get_json(silent=True) or {}
    user_text = data.get("text", "")
    if not isinstance(user_text, str) or not user_text.strip() or len(user_text) > 500:
        return jsonify({"ok": False, "error": "invalid_args"}), 400
    cfg = load_config()
    gemini_key = cfg["voice"]["geminiApiKey"]
    if not gemini_key:
        return jsonify({"ok": False, "error": "No Gemini API key configured. Add it in phone Settings > Voice assistant.", "action": "none"})
    log.info(f"VOICE request ({len(user_text)} chars)")
    context_parts = []
    wd = feeds.weather_cache.get("data")
    if wd and isinstance(wd, dict) and wd.get("current_weather"):
        cw = wd["current_weather"]
        context_parts.append(f"Weather now: {cw.get('temperature', '?')}°, code {cw.get('weathercode', 0)}, wind {cw.get('windspeed', 0)}mph")
    cal = gcal.events(cfg["calendar"]["daysToShow"])
    for ev in cal.get("events", [])[:8]:
        start = ev.get("start", {}).get("dateTime", ev.get("start", {}).get("date", ""))
        context_parts.append(f"Calendar: {ev.get('summary', 'No title')} at {start}")
    for n in notes.load()[:5]:
        context_parts.append(f"Note{' (PINNED)' if n.get('pinned') else ''}: {n.get('text', '')} — by {n.get('author', '?')}")
    context_str = "\n".join(context_parts) or "No dashboard data available."
    system_prompt = f"""You are a friendly family dashboard voice assistant. You control a wall-mounted display showing photos, weather, calendar, news, music, and notes.

Available actions (respond with exactly one in your JSON):
- {{"action":"play_music","query":"search term"}}
- {{"action":"pause_music"}} / {{"action":"resume_music"}} / {{"action":"next_song"}}
- {{"action":"volume_up"}} or {{"action":"volume_down"}} or {{"action":"set_volume","level":0-100}}
- {{"action":"mute"}} or {{"action":"unmute"}}
- {{"action":"show_calendar"}} / {{"action":"show_weather"}} / {{"action":"show_notes"}} / {{"action":"close_panels"}}
- {{"action":"add_note","text":"note content","pin":false}} / {{"action":"pin_note"}} / {{"action":"hide_note"}}
- {{"action":"next_photo"}} / {{"action":"prev_photo"}} / {{"action":"pause_slideshow"}} / {{"action":"resume_slideshow"}}
- {{"action":"none"}} — just respond verbally

Current dashboard data:
{context_str}

IMPORTANT: Respond ONLY with valid JSON: {{"speech":"your spoken response","action":"action_name",...}}
Keep responses natural, warm, and concise (1-3 sentences)."""
    with _voice_lock:
        history = list(voice_history[-10:])
    messages = []
    for h in history:
        messages.append({"role": "user", "parts": [{"text": h["user"]}]})
        messages.append({"role": "model", "parts": [{"text": h["ai"]}]})
    messages.append({"role": "user", "parts": [{"text": user_text}]})
    try:
        from google import genai
        with telemetry.timed("gemini"):
            response = genai.Client(api_key=gemini_key).models.generate_content(
                model=cfg["voice"]["model"], contents=messages, config={"system_instruction": system_prompt})
        ai_text = (response.text or "").strip()
        match = re.search(r"\{.*\}", ai_text, re.DOTALL)
        result = json.loads(match.group()) if match else {"speech": ai_text, "action": "none"}
        if not isinstance(result, dict):
            result = {"speech": str(result), "action": "none"}
    except Exception as e:  # noqa: BLE001 (SDK raises many types; voice is optional and must fail soft)
        log.warning(f"VOICE request failed ({telemetry.error_class(e)})")
        return jsonify({"ok": False, "speech": "Sorry, I could not do that right now.", "action": "none", "error": telemetry.error_class(e)})
    with _voice_lock:
        voice_history.append({"user": user_text, "ai": json.dumps(result)})
        if len(voice_history) > 20:
            voice_history = voice_history[-10:]
    log.info(f"VOICE response action={str(result.get('action'))[:32]}")
    return jsonify(result)


@app.route("/api/voice/reset", methods=["POST"])
def voice_reset():
    global voice_history
    with _voice_lock:
        voice_history = []
    log.info("VOICE history reset")
    return jsonify({"ok": True})


# ==================== NETWORK STATUS ====================
_internet = {"ok": None, "at": 0.0}


def _internet_ok():
    if time.time() - _internet["at"] > 60:
        try:
            requests.head("https://dns.google", timeout=3)
            _internet["ok"] = True
        except requests.RequestException:
            _internet["ok"] = False
        _internet["at"] = time.time()
    return _internet["ok"]


@app.route("/api/status")
def network_status():
    cfg = config_store.load()
    snap = photos.snapshot()
    src = photos.source_status()
    wd = feeds.weather_cache
    status = {
        "internet": bool(_internet_ok()),
        "nas": bool(src["available"]) if cfg["photos"]["path"] else True,
        "weather": {"ok": bool(wd["data"]) and not wd["error"], "error": wd["error"] or "", "lastFetch": wd["lastFetch"]},
        "news": {"ok": bool(feeds.news_cache["articles"]), "count": len(feeds.news_cache["articles"]), "lastFetch": feeds.news_cache["lastFetch"]},
        "calendar": {"ok": paths.TOKEN_FILE.exists(), "error": "" if paths.TOKEN_FILE.exists() else "Not connected"},
        "commute": {"ok": secrets_store.has_secret("commute.googleMapsApiKey"), "error": "" if secrets_store.has_secret("commute.googleMapsApiKey") else "No API key"},
        "youtube": {"ok": secrets_store.has_secret("music.youtubeApiKey"), "error": "" if secrets_store.has_secret("music.youtubeApiKey") else "No API key"},
        "voice": {"ok": secrets_store.has_secret("voice.geminiApiKey"), "error": "" if secrets_store.has_secret("voice.geminiApiKey") else "No API key"},
        "photos": {"ok": len(snap["photos"]) > 0, "count": len(snap["photos"]), "scanning": snap["scanning"], "error": snap["error"] or ""},
    }
    return jsonify(status)


# ==================== SYSTEM VOLUME (WINDOWS) ====================
def _get_volume_interface():
    """pycaw versions differ: older returns the raw IMMDevice (with .Activate),
    newer returns an AudioDevice wrapper exposing the IMMDevice on ._dev."""
    from ctypes import POINTER, cast

    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    target = AudioUtilities.GetSpeakers()
    if not hasattr(target, "Activate"):
        for attr in ("_dev", "iunknown"):
            inner = getattr(target, attr, None)
            if inner is not None and hasattr(inner, "Activate"):
                target = inner
                break
    interface = target.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(interface, POINTER(IAudioEndpointVolume))


def with_volume(fn):
    """Run fn(volume_interface) with COM init/cleanup. Raises RuntimeError off Windows."""
    if sys.platform != "win32":
        raise RuntimeError("unsupported_platform")
    import comtypes
    comtypes.CoInitialize()
    try:
        return fn(_get_volume_interface())
    finally:
        comtypes.CoUninitialize()


def volume_state():
    return with_volume(lambda v: {"volume": int(round(v.GetMasterVolumeLevelScalar() * 100)), "muted": bool(v.GetMute())})


def set_volume_level(level):
    level = max(0, min(100, int(level)))
    with_volume(lambda v: v.SetMasterVolumeLevelScalar(level / 100, None))
    return {"volume": level}


def set_mute(muted=None):
    def _m(v):
        target = (not v.GetMute()) if muted is None else bool(muted)
        v.SetMute(target, None)
        return {"muted": target}
    return with_volume(_m)


_SCREEN_PS = "(Add-Type '[DllImport(\"user32.dll\")]public static extern int SendMessage(int hWnd,int hMsg,int wParam,int lParam);' -Name a -Pas)::SendMessage(-1,0x0112,0xF170,{arg})"


def screen_power(on):
    if sys.platform != "win32":
        raise RuntimeError("unsupported_platform")
    # Fixed PowerShell argv with no user input; bandit B404/B603 reviewed.
    import subprocess  # nosec B404
    ps = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    subprocess.run([ps, "-NoProfile", "-NonInteractive", "-Command", _SCREEN_PS.format(arg=-1 if on else 2)],  # noqa: S603  # nosec B603
                   capture_output=True, timeout=5, check=False)
    return {"screen": "on" if on else "off"}


def _platform_guard(fn):
    try:
        return jsonify({"ok": True, **fn()})
    except RuntimeError as e:
        if str(e) == "unsupported_platform":
            return jsonify({"ok": False, "error": "unsupported_platform"}), 501
        raise
    except OSError as e:
        log.warning(f"VOLUME/SCREEN call failed ({type(e).__name__})")
        return jsonify({"ok": False, "error": type(e).__name__}), 503


@app.route("/api/volume", methods=["GET"])
def get_volume():
    if sys.platform != "win32":
        return jsonify({"ok": True, "supported": False})
    return _platform_guard(lambda: dict(volume_state(), supported=True))


@app.route("/api/volume", methods=["POST"])
def set_volume():
    level = (request.get_json(silent=True) or {}).get("volume")
    if not isinstance(level, int) or isinstance(level, bool) or not 0 <= level <= 100:
        return jsonify({"ok": False, "error": "invalid_args", "detail": "volume must be 0-100"}), 400
    return _platform_guard(lambda: set_volume_level(level))


@app.route("/api/volume/mute", methods=["POST"])
def toggle_mute():
    return _platform_guard(set_mute)


@app.route("/api/screen/off", methods=["POST"])
def screen_off():
    return _platform_guard(lambda: screen_power(False))


@app.route("/api/screen/on", methods=["POST"])
def screen_on():
    return _platform_guard(lambda: screen_power(True))


commands.register_server_action("volume_set", lambda a: set_volume_level(a["level"]))
commands.register_server_action("volume_mute", lambda a: set_mute(a["muted"]))
commands.register_server_action("screen_off", lambda a: screen_power(False))
commands.register_server_action("screen_on", lambda a: screen_power(True))
commands.register_server_action("voice_reset", lambda a: _clear_voice_history())


def _clear_voice_history():
    with _voice_lock:
        voice_history.clear()
    log.info("VOICE history reset")
    return {}


# ==================== MAIN ====================
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
_background_started = False


def resolve_bind(env=None):
    """Loopback-only bind. Remote access goes through Tailscale Serve, never a LAN bind."""
    env = os.environ if env is None else env
    host = (env.get("DASHBOARD_HOST") or "127.0.0.1").strip()
    if host not in _LOOPBACK_HOSTS:
        log.error(f"SERVER refusing non-loopback DASHBOARD_HOST={host!r}; binding 127.0.0.1 (use Tailscale Serve for phone access)")
        host = "127.0.0.1"
    if host == "localhost":
        host = "127.0.0.1"
    try:
        port = int(env.get("DASHBOARD_PORT") or 5000)
        if not 1 <= port <= 65535:
            raise ValueError(port)
    except ValueError:
        log.error("SERVER invalid DASHBOARD_PORT; using 5000")
        port = 5000
    return host, port


def start_background():
    """Start long-lived background threads. Called once from main(), never at import."""
    global _background_started
    if _background_started:
        return
    _background_started = True
    photos.load_cached_manifest()
    threading.Thread(target=photos.auto_scan_loop, name="auto-scan", daemon=True).start()
    threading.Thread(target=feeds.news_refresh_loop, name="news-refresh", daemon=True).start()
    health.watch_threads("auto-scan", "news-refresh")
    health.set_check("background", "ok")


def main():
    secrets_store.preload()
    cfg = config_store.load()
    state = config_store.STATE
    health.set_check("config", {"ok": "ok", "recovered": "recovered", "defaults": "defaults"}.get(state["status"], "ok"))
    host, port = resolve_bind()
    log.info(f"=== Family Dashboard {__version__} starting: schema v{CONFIG_SCHEMA_VERSION}, boot {health.BOOT_ID}, "
             f"python {platform.python_version()}, {platform.system()} {platform.release()}, "
             f"supervised={bool(os.environ.get('DASHBOARD_SUPERVISED'))}, config={state['status']}"
             f"{' from ' + str(state['recovered_from']) if state['recovered_from'] else ''}, secrets={secrets_store.backend_name()}, "
             f"weather={cfg['weather']['source']}, voice={'on' if cfg['voice']['enabled'] else 'off'}")
    start_background()
    if cfg["photos"]["path"]:
        photos.start_scan_thread()
    log.info(f"SERVER starting on http://{host}:{port} (waitress, 16 threads)")
    try:
        from waitress import serve
        serve(app, host=host, port=port, threads=16, channel_timeout=60, ident="FamilyDashboard")
    except ImportError:
        log.warning("SERVER waitress not installed, falling back to Flask dev server")
        app.run(host=host, port=port, debug=False)


def _reset_state_for_tests():
    for mod in (config_store, secrets_store, photos, feeds, gcal, health, commands, onboarding):
        mod.reset_for_tests()
    telemetry.reset()
    redact.clear_secrets()
    with _voice_lock:
        voice_history.clear()



if __name__ == "__main__":
    main()
