"""Folder browsing (photo source picker), location and search helpers.

Folder browsing lists directory names only, never files. Filesystem calls on a
network share can block for a long time, so they run in a small worker pool
with a timeout and the request answers with an error instead of hanging.
"""
import logging
import os
import re
import string
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path

import requests
from flask import Blueprint, jsonify, request

from . import config_store, paths, telemetry
from .atomic import atomic_write_json, read_json
from .feeds import plain_text

log = logging.getLogger("dashboard")
bp = Blueprint("lookup", __name__)

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="fs-lookup")
FS_TIMEOUT_S = 8
MAX_PATH = 1024
MAX_QUERY = 100
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
HISTORY_MAX = 12
_history_lock = threading.Lock()


def _history():
    try:
        data = read_json(paths.MUSIC_HISTORY_PATH)
    except (OSError, ValueError):
        return []
    values = data.get("queries", []) if isinstance(data, dict) else []
    return [q for q in values if isinstance(q, str) and 2 <= len(q) <= MAX_QUERY][:HISTORY_MAX]


def _remember_query(value):
    query = " ".join(str(value or "").split())[:MAX_QUERY]
    if len(query) < 2:
        raise ValueError("query must be at least two characters")
    with _history_lock:
        values = [q for q in _history() if q.casefold() != query.casefold()]
        values.insert(0, query)
        atomic_write_json(paths.MUSIC_HISTORY_PATH, {"queries": values[:HISTORY_MAX]}, mode=0o600)
        return values[:HISTORY_MAX]


def _bounded(fn, *args):
    """Run a filesystem call with a timeout. Returns its result, or the OSError / TimeoutError."""
    future = _pool.submit(fn, *args)
    try:
        return future.result(timeout=FS_TIMEOUT_S)
    except FutureTimeout:
        return TimeoutError("timed out")
    except OSError as e:
        return e


def _roots():
    if sys.platform == "win32":
        return [{"name": f"{c}:", "path": f"{c}:\\"} for c in string.ascii_uppercase if os.path.exists(f"{c}:\\")]
    return [{"name": "Home", "path": str(Path.home())}, {"name": "/", "path": "/"}]


def _list_dirs(path):
    p = Path(path)
    if not p.is_dir():
        return None
    folders = []
    with os.scandir(p) as it:
        for entry in it:
            try:
                if entry.is_dir() and not entry.name.startswith((".", "$")):
                    folders.append({"name": entry.name, "path": entry.path})
            except OSError:
                continue
    folders.sort(key=lambda f: f["name"].lower())
    return {"folders": folders[:200], "current": str(p), "parent": str(p.parent) if p.parent != p else ""}


def _valid_path(value):
    return isinstance(value, str) and 0 < len(value) <= MAX_PATH and "\x00" not in value and (os.path.isabs(value) or value.startswith("\\\\"))


@bp.get("/api/browse")
def browse_folder():
    path = request.args.get("path", "")
    if not path:
        roots = _bounded(_roots)
        return jsonify({"folders": [] if isinstance(roots, Exception) else roots, "current": ""})
    if not _valid_path(path):
        return jsonify({"folders": [], "current": "", "error": "Enter a full folder path"}), 400
    result = _bounded(_list_dirs, path)
    if isinstance(result, TimeoutError):
        return jsonify({"folders": [], "current": path, "error": "The folder did not respond (network share offline?)"}), 504
    if isinstance(result, Exception):
        return jsonify({"folders": [], "current": path, "error": "Cannot open that folder"}), 400
    if result is None:
        return jsonify({"folders": [], "current": path, "error": "Folder not found"}), 404
    return jsonify(result)


def _resolve(name):
    for letter in string.ascii_uppercase if sys.platform == "win32" else []:
        candidate = Path(f"{letter}:\\{name}")
        if candidate.is_dir():
            return str(candidate)
    for base in (Path.home(), Path.home() / "Pictures", Path.home() / "Documents"):
        if (base / name).is_dir():
            return str(base / name)
    return ""


@bp.get("/api/resolve-folder")
def resolve_folder():
    name = request.args.get("name", "")
    if not name or len(name) > 255 or any(c in name for c in '\\/:*?"<>|\x00') or name in (".", ".."):
        return jsonify({"path": ""})
    result = _bounded(_resolve, name)
    return jsonify({"path": result if isinstance(result, str) else ""})


@bp.get("/api/detect-location")
def detect_location():
    try:
        with telemetry.timed("geolocation"):
            r = requests.get("https://ipapi.co/json/", timeout=(3.05, 5)).json()
        city, region = plain_text(r.get("city", ""), 80), plain_text(r.get("region", ""), 80)
        return jsonify({"city": f"{city}, {region}" if region else city})
    except (requests.RequestException, ValueError):
        return jsonify({"city": "", "error": "Could not detect location"})


@bp.get("/api/autocomplete/city")
def autocomplete_city():
    q = request.args.get("q", "")[:MAX_QUERY]
    if len(q) < 2:
        return jsonify({"results": []})
    try:
        with telemetry.timed("geocoding"):
            r = requests.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": q, "count": 6, "language": "en"}, timeout=(3.05, 5)).json()
    except (requests.RequestException, ValueError):
        return jsonify({"results": []})
    out = []
    for item in r.get("results", []) or []:
        name, admin, country = (plain_text(item.get(k, ""), 80) for k in ("name", "admin1", "country"))
        out.append(f"{name}, {admin}" if admin else f"{name}, {country}")
    return jsonify({"results": out})


@bp.get("/api/autocomplete/address")
def autocomplete_address():
    q = request.args.get("q", "")[:MAX_QUERY]
    key = config_store.resolved()["commute"]["googleMapsApiKey"]
    if len(q) < 3 or not key:
        return jsonify({"results": []})
    try:
        with telemetry.timed("places"):
            r = requests.get("https://maps.googleapis.com/maps/api/place/autocomplete/json",
                             params={"input": q, "key": key, "types": "address"}, timeout=(3.05, 5)).json()
    except (requests.RequestException, ValueError):
        return jsonify({"results": []})
    return jsonify({"results": [plain_text(p.get("description", ""), 200) for p in (r.get("predictions") or [])[:6]]})


@bp.route("/api/youtube/history", methods=["GET", "POST", "DELETE"])
def youtube_history():
    if request.method == "GET":
        with _history_lock:
            return jsonify({"queries": _history()})
    if request.method == "DELETE":
        with _history_lock:
            atomic_write_json(paths.MUSIC_HISTORY_PATH, {"queries": []}, mode=0o600)
        return jsonify({"ok": True, "queries": []})
    data = request.get_json(silent=True) or {}
    try:
        values = _remember_query(data.get("query"))
    except ValueError as e:
        return jsonify({"ok": False, "error": "invalid_args", "detail": str(e)}), 400
    return jsonify({"ok": True, "queries": values})


@bp.get("/api/youtube/search")
def youtube_search():
    q = request.args.get("q", "")[:MAX_QUERY]
    if len(q) < 2:
        return jsonify({"results": []})
    cfg = config_store.resolved()
    key = cfg["music"]["youtubeApiKey"] or cfg["commute"]["googleMapsApiKey"]
    if not key:
        return jsonify({"results": [], "error": "Add a YouTube Data API key in Music settings."})
    try:
        with telemetry.timed("youtube"):
            r = requests.get("https://www.googleapis.com/youtube/v3/search", timeout=(3.05, 10), params={
                "part": "snippet", "q": f"{q} music", "type": "video", "videoCategoryId": "10",
                "videoEmbeddable": "true", "videoSyndicated": "true", "maxResults": 6, "key": key})
            r.raise_for_status()
            data = r.json()
    except (requests.RequestException, ValueError) as e:
        return jsonify({"results": [], "error": f"YouTube search failed ({telemetry.error_class(e)})"})
    results = []
    for item in data.get("items", []):
        vid = (item.get("id") or {}).get("videoId", "")
        sn = item.get("snippet") or {}
        if not _VIDEO_ID.match(vid or ""):
            continue
        thumb = ((sn.get("thumbnails") or {}).get("default") or {}).get("url", "")
        results.append({"videoId": vid, "title": plain_text(sn.get("title", ""), 200), "channel": plain_text(sn.get("channelTitle", ""), 100),
                        "thumbnail": thumb if thumb.startswith("https://") else ""})
    return jsonify({"results": results})
