"""Direct, validated remote actions and the server-to-wall command channel.

Phone -> POST /api/actions/<name>. Server actions run immediately and return
their result. Display actions are queued; the wall long-polls
GET /api/display/commands, runs them and acks with POST /api/display/ack, so the
phone can show whether the wall actually did it (GET /api/actions/status/<seq>).
Long-poll (not SSE) because waitress holds one thread per request and delivers
whole responses, so nothing can be stuck in a streaming buffer.
"""
import collections
import logging
import re
import threading
import time

from flask import Blueprint, jsonify, request

from . import bus, config_schema, config_store, health, photos, supervisor_link

log = logging.getLogger("dashboard")
bp = Blueprint("commands", __name__)

MAX_AGE_S = 120
MAX_WAIT_S = 25
MAX_WAITERS = 4
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_THUMB = re.compile(r"^https://i\.ytimg\.com/[A-Za-z0-9_./-]{1,200}$")
MAX_QUEUE = 25

_cond = threading.Condition()
_queue = collections.deque(maxlen=200)
_status = collections.OrderedDict()
_seq = {"n": 0}
_waiters = {"n": 0}
_server_actions = {}


class InvalidArgs(ValueError):
    pass


def _no_args(args):
    if args:
        raise InvalidArgs("this action takes no arguments")
    return {}


def _panel(args):
    panel = args.get("panel")
    if panel not in ("calendar", "weather", "notes", "music"):
        raise InvalidArgs("panel must be calendar, weather, notes or music")
    return {"panel": panel}


def _track(item, label="track"):
    if not isinstance(item, dict):
        raise InvalidArgs(f"{label} must be an object")
    vid = item.get("videoId")
    if not isinstance(vid, str) or not _VIDEO_ID.match(vid):
        raise InvalidArgs("videoId must be an 11-character YouTube id")
    out = {"videoId": vid}
    for key, limit in (("title", 200), ("channel", 100)):
        value = item.get(key, "")
        if not isinstance(value, str) or len(value) > limit:
            raise InvalidArgs(f"{key} must be text up to {limit} characters")
        out[key] = value
    thumb = item.get("thumbnail", "")
    if not isinstance(thumb, str) or (thumb and not _THUMB.match(thumb)):
        raise InvalidArgs("thumbnail must be an i.ytimg.com https URL")
    out["thumbnail"] = thumb
    return out


def _play(args):
    out = _track(args)
    queue = args.get("queue")
    if queue is not None:
        if not isinstance(queue, list) or not 1 <= len(queue) <= MAX_QUEUE:
            raise InvalidArgs(f"queue must be a list of 1-{MAX_QUEUE} tracks")
        out["queue"] = [_track(q, "queue item") for q in queue]
    return out


def _index(args):
    index = args.get("index")
    if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < MAX_QUEUE:
        raise InvalidArgs(f"index must be 0-{MAX_QUEUE - 1}")
    return {"index": index}


def _onboarding(args):
    seconds = args.get("seconds", 120)
    if not isinstance(seconds, int) or isinstance(seconds, bool) or not 10 <= seconds <= 600:
        raise InvalidArgs("seconds must be 10-600")
    return {"seconds": seconds}


def _level(args):
    level = args.get("level")
    if not isinstance(level, int) or isinstance(level, bool) or not 0 <= level <= 100:
        raise InvalidArgs("level must be 0-100")
    return {"level": level}


def _muted(args):
    if "muted" in args and not isinstance(args["muted"], bool):
        raise InvalidArgs("muted must be true or false")
    return {"muted": args.get("muted")}


def _full(args):
    if "full" in args and not isinstance(args["full"], bool):
        raise InvalidArgs("full must be true or false")
    return {"full": bool(args.get("full", False))}


DISPLAY_ACTIONS = {
    "next_photo": _no_args, "prev_photo": _no_args, "pause_slideshow": _no_args, "resume_slideshow": _no_args,
    "show_panel": _panel, "close_panels": _no_args, "play_music": _play, "pause_music": _no_args,
    "resume_music": _no_args, "next_song": _no_args, "prev_song": _no_args, "show_onboarding": _onboarding,
    "wake_display": _no_args, "music_toggle": _no_args, "music_mute": _muted, "music_volume": _level, "music_play_index": _index,
    "reload_display": _no_args,
}
INTERNAL_DISPLAY = {"apply_config", "notes_changed", "photos_changed"}
SERVER_VALIDATORS = {
    "volume_set": _level, "volume_mute": _muted, "screen_off": _no_args, "screen_on": _no_args, "photos_scan": _full,
    "voice_reset": _no_args, "restart_backend": _no_args, "restart_browser": _no_args, "update_check": _no_args,
    "update_apply": _no_args, "rollback": _no_args, "layout_reset": _no_args,
}


def register_server_action(name, fn):
    """fn(clean_args) -> dict. Raise RuntimeError('unsupported_platform') off Windows."""
    _server_actions[name] = fn


def _expire_locked(now):
    for cmd in _queue:
        st = _status.get(cmd["seq"])
        if st and st["state"] == "queued" and now - cmd["ts"] > MAX_AGE_S:
            st["state"] = "expired"


def enqueue(name, args=None, source="api"):
    now = time.time()
    with _cond:
        if name in INTERNAL_DISPLAY and _queue and _queue[-1]["name"] == name and _status[_queue[-1]["seq"]]["state"] == "queued":
            return _queue[-1]["seq"]
        _seq["n"] += 1
        cmd = {"seq": _seq["n"], "name": name, "args": dict(args or {}), "ts": now}
        _queue.append(cmd)
        _status[cmd["seq"]] = {"state": "queued", "error": None, "name": name, "source": source}
        while len(_status) > 500:
            _status.popitem(last=False)
        _cond.notify_all()
    return cmd["seq"]


def _on_bus(name, args):
    mapping = {"config_changed": "apply_config", "notes_changed": "notes_changed", "photos_changed": "photos_changed"}
    if name in mapping:
        enqueue(mapping[name], source="server")


bus.subscribe(_on_bus)


def _server_photos_scan(args):
    return {"started": photos.start_scan_thread(full=args["full"])}


def _supervisor(action):
    def run(args):
        if not supervisor_link.available():
            raise LookupError("supervisor_unavailable")
        return {"request_id": supervisor_link.submit(action, source="mobile")}
    return run


def _layout_reset(args):
    config_store.update(config_schema.RECOMMENDED_LAYOUT, reason="layout-reset")
    return {"layout": "recommended"}


register_server_action("photos_scan", _server_photos_scan)
register_server_action("layout_reset", _layout_reset)
for _a in supervisor_link.SUPERVISOR_ACTIONS:
    register_server_action(_a, _supervisor(_a))


def run_action(name, args, source="api"):
    """Returns (http_status, body)."""
    if not isinstance(args, dict):
        return 400, {"ok": False, "error": "invalid_args", "detail": "body must be a JSON object"}
    if name in DISPLAY_ACTIONS:
        try:
            clean = DISPLAY_ACTIONS[name](args)
        except InvalidArgs as e:
            return 400, {"ok": False, "error": "invalid_args", "detail": str(e)}
        seq = enqueue(name, clean, source)
        log.info(f"ACTION {name} queued for the wall (seq {seq}, {source})")
        return 200, {"ok": True, "action": name, "queued": True, "seq": seq}
    if name in SERVER_VALIDATORS and name in _server_actions:
        try:
            clean = SERVER_VALIDATORS[name](args)
            result = _server_actions[name](clean)
        except InvalidArgs as e:
            return 400, {"ok": False, "error": "invalid_args", "detail": str(e)}
        except LookupError as e:
            return 409, {"ok": False, "error": str(e)}
        except RuntimeError as e:
            if str(e) == "unsupported_platform":
                return 501, {"ok": False, "error": "unsupported_platform"}
            raise
        except OSError as e:
            log.warning(f"ACTION {name} failed ({type(e).__name__})")
            return 503, {"ok": False, "error": type(e).__name__}
        log.info(f"ACTION {name} done ({source})")
        return 200, {"ok": True, "action": name, "queued": False, "result": result or {}}
    return 404, {"ok": False, "error": "unknown_action"}


@bp.get("/api/actions")
def catalog():
    return jsonify({"ok": True, "display": sorted(DISPLAY_ACTIONS), "server": sorted(k for k in SERVER_VALIDATORS if k in _server_actions),
                    "supervisor": supervisor_link.available()})


@bp.post("/api/actions/<name>")
def post_action(name):
    if request.content_length and not request.is_json:
        return jsonify({"ok": False, "error": "invalid_args"}), 400
    args = request.get_json(silent=True) if request.content_length else {}
    status, body = run_action(name, args if args is not None else {}, source="mobile" if request.headers.get("Tailscale-User-Login") else "api")
    return jsonify(body), status


@bp.get("/api/actions/status/<int:seq>")
def action_status(seq):
    with _cond:
        _expire_locked(time.time())
        st = _status.get(seq)
        if not st:
            return jsonify({"ok": False, "error": "unknown_seq"}), 404
        return jsonify({"ok": True, "seq": seq, "state": st["state"], "error": st["error"]})


@bp.get("/api/supervisor/requests/<rid>")
def supervisor_request(rid):
    res = supervisor_link.result(rid)
    if res is None:
        return jsonify({"ok": False, "error": "unknown_request"}), 404
    if res == "pending":
        return jsonify({"ok": True, "state": "pending"})
    return jsonify({"ok": True, "state": "done", "result": {k: res.get(k) for k in ("action", "ok", "message", "finished_at")}})


@bp.get("/api/display/commands")
def poll_commands():
    try:
        after = int(request.args.get("after", 0))
        wait = max(0, min(MAX_WAIT_S, int(request.args.get("wait", MAX_WAIT_S))))
    except ValueError:
        return jsonify({"ok": False, "error": "invalid_args"}), 400
    deadline = time.monotonic() + wait
    with _cond:
        if _waiters["n"] >= MAX_WAITERS:
            wait = 0
        _waiters["n"] += 1
        try:
            while True:
                now = time.time()
                _expire_locked(now)
                ready = [c for c in _queue if c["seq"] > after and now - c["ts"] <= MAX_AGE_S]
                remaining = deadline - time.monotonic()
                if ready or remaining <= 0 or wait == 0:
                    break
                _cond.wait(min(remaining, 5))
            for c in ready:
                st = _status.get(c["seq"])
                if st and st["state"] == "queued":
                    st["state"] = "delivered"
            return jsonify({"ok": True, "boot_id": health.BOOT_ID, "seq": _seq["n"],
                            "commands": [{k: c[k] for k in ("seq", "name", "args", "ts")} for c in ready]})
        finally:
            _waiters["n"] -= 1


@bp.post("/api/display/ack")
def ack():
    data = request.get_json(silent=True) or {}
    seq, ok, err = data.get("seq"), data.get("ok"), data.get("error")
    if not isinstance(seq, int) or not isinstance(ok, bool) or (err is not None and not isinstance(err, str)):
        return jsonify({"ok": False, "error": "invalid_args"}), 400
    with _cond:
        st = _status.get(seq)
        if not st:
            return jsonify({"ok": False, "error": "unknown_seq"}), 404
        st["state"] = "done" if ok else "failed"
        st["error"] = (err or "")[:200] or None
    return jsonify({"ok": True})


# ---------------------------------------------------------------- wall state
# The wall reports only non-sensitive UI state so the phone can mirror it on
# opening and after controls are used. Photo names and paths are never included.
_display_lock = threading.Lock()
_display = {"state": None, "at": None}
_DISPLAY_PANELS = {"none", "calendar", "notes", "music"}


def _clean_display_state(data):
    if not isinstance(data, dict):
        raise InvalidArgs("body must be an object")
    out = {}
    for key in ("slideshow_paused", "overlays_visible", "screen_on"):
        value = data.get(key)
        if not isinstance(value, bool):
            raise InvalidArgs(f"{key} must be true or false")
        out[key] = value
    for key in ("photo_index", "photo_count"):
        value = data.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 1_000_000:
            raise InvalidArgs(f"{key} must be 0-1000000")
        out[key] = value
    if out["photo_count"] == 0 and out["photo_index"] != 0:
        raise InvalidArgs("photo_index must be 0 when there are no photos")
    if out["photo_count"] and out["photo_index"] >= out["photo_count"]:
        raise InvalidArgs("photo_index must be smaller than photo_count")
    panel = data.get("panel", "none")
    if panel not in _DISPLAY_PANELS:
        raise InvalidArgs("panel is invalid")
    out["panel"] = panel
    return out


@bp.post("/api/display/state")
def post_display_state():
    try:
        state = _clean_display_state(request.get_json(silent=True))
    except InvalidArgs as e:
        return jsonify({"ok": False, "error": "invalid_args", "detail": str(e)}), 400
    with _display_lock:
        _display.update(state=state, at=time.time())
    return jsonify({"ok": True})


@bp.get("/api/display/state")
def get_display_state():
    with _display_lock:
        state, at = _display["state"], _display["at"]
    return jsonify({"ok": True, "state": state, "age_s": None if at is None else round(time.time() - at, 1)})


# ---------------------------------------------------------------- music state
# The wall reports what its YouTube player is doing; the phone polls it to show the
# same now-playing card. Kept in memory only: track titles are never logged or stored.
_music_lock = threading.Lock()
_music = {"state": None, "at": None}


def _clean_music_state(data):
    if not isinstance(data, dict):
        raise InvalidArgs("body must be a JSON object")
    out = {}
    for key in ("ready", "playing", "muted", "shuffle", "repeat"):
        value = data.get(key, False)
        if not isinstance(value, bool):
            raise InvalidArgs(f"{key} must be true or false")
        out[key] = value
    for key, lo, hi in (("volume", 0, 100), ("index", -1, MAX_QUEUE - 1)):
        value = data.get(key, lo)
        if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
            raise InvalidArgs(f"{key} must be {lo}-{hi}")
        out[key] = value
    for key in ("position", "duration"):
        value = data.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 86400:
            raise InvalidArgs(f"{key} must be 0-86400 seconds")
        out[key] = round(float(value), 1)
    error = data.get("error")
    if error is not None and (not isinstance(error, str) or len(error) > 200):
        raise InvalidArgs("error must be text up to 200 characters")
    out["error"] = error
    current = data.get("current")
    out["current"] = _track(current, "current") if current else None
    queue = data.get("queue", [])
    if not isinstance(queue, list) or len(queue) > MAX_QUEUE:
        raise InvalidArgs(f"queue must be a list of up to {MAX_QUEUE} tracks")
    out["queue"] = [_track(q, "queue item") for q in queue]
    return out


@bp.post("/api/display/music")
def post_music_state():
    try:
        state = _clean_music_state(request.get_json(silent=True))
    except InvalidArgs as e:
        return jsonify({"ok": False, "error": "invalid_args", "detail": str(e)}), 400
    with _music_lock:
        _music.update(state=state, at=time.time())
    return jsonify({"ok": True})


@bp.get("/api/display/music")
def get_music_state():
    with _music_lock:
        state, at = _music["state"], _music["at"]
    return jsonify({"ok": True, "state": state, "age_s": None if at is None else round(time.time() - at, 1)})


def reset_for_tests():
    with _music_lock:
        _music.update(state=None, at=None)
    with _display_lock:
        _display.update(state=None, at=None)
    with _cond:
        _queue.clear()
        _status.clear()
        _seq["n"] = 0
        _waiters["n"] = 0
