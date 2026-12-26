"""Photo library: incremental scan, bounded image work, display-sized cache, routes.

Robustness rules:
- Decoding is bounded: a pixel cap (Pillow decompression-bomb guard), a file-size
  cap, at most two concurrent decodes, and faces are detected on an 800 px copy.
- The wall is served display-sized JPEGs (long edge 3840 px) from cache/display/,
  so a 100-megapixel photo never reaches Chrome, and cached photos keep showing
  while the NAS is offline.
- A file that fails to decode is remembered and skipped, never retried in a loop.
- Request threads never wait on a hung share for long: availability is probed in
  a background thread with a timeout.
- Logs carry photo ids and counts only, never file names or paths.
"""
import hashlib
import json
import logging
import ntpath
import os
import posixpath
import threading
import time
from pathlib import Path

from flask import Blueprint, jsonify, request, send_file
from PIL import Image, ImageOps

from . import bus, config_store, paths
from .atomic import atomic_write_json

log = logging.getLogger("dashboard")

Image.MAX_IMAGE_PIXELS = 210_000_000
MAX_FILE_BYTES = 400 * 1024 * 1024
DISPLAY_EDGE = 3840
DECODE_SLOTS = threading.BoundedSemaphore(2)
DECODE_WAIT_S = 20
DISPLAY_CACHE_MAX_BYTES = 3 * 1024 ** 3

SUPPORTED_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tiff", ".arw", ".cr2", ".nef", ".dng", ".raf", ".heic", ".heif"}
RAW_EXT = {".arw", ".cr2", ".nef", ".dng", ".raf"}
HEIC_EXT = {".heic", ".heif"}
VIDEO_EXT = {".mp4", ".mov", ".avi", ".mkv", ".webm"}
VIDEO_MIME = {".mp4": "video/mp4", ".mov": "video/quicktime", ".avi": "video/x-msvideo", ".mkv": "video/x-matroska", ".webm": "video/webm"}

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

manifest = {"photos": [], "lastScan": None, "scanning": False, "scanPhase": None, "scanProgress": 0, "scanTotal": 0, "error": None}
_manifest_lock = threading.Lock()
_scan_lock = threading.Lock()
_bad = set()
_source = {"available": None, "checked_at": 0.0}
_manifest_source = None
_face_cascade = None

bp = Blueprint("photos", __name__)


def _manifest_path():
    return paths.CACHE_DIR / "photo_manifest.json"


def _display_dir():
    d = paths.CACHE_DIR / "display"
    d.mkdir(parents=True, exist_ok=True)
    return d


def photo_id(path):
    return hashlib.sha256(str(path).encode("utf-8", "surrogatepass")).hexdigest()[:12]


def load_cached_manifest():
    global _manifest_source
    try:
        with open(_manifest_path(), encoding="utf-8") as f:
            cached = json.load(f)
    except FileNotFoundError:
        return
    except (OSError, ValueError) as e:
        log.warning(f"PHOTOS manifest cache unreadable ({type(e).__name__}); a rescan will rebuild it")
        return
    with _manifest_lock:
        manifest["photos"] = [p for p in cached.get("photos", []) if isinstance(p, dict) and "id" in p]
        manifest["lastScan"] = cached.get("lastScan")
        manifest["scanning"] = False
        manifest["scanPhase"] = None
    _manifest_source = cached.get("sourcePath") if isinstance(cached.get("sourcePath"), str) else None
    log.info(f"PHOTOS loaded {len(manifest['photos'])} photos from cache")


def save_manifest():
    with _manifest_lock:
        data = {"photos": list(manifest["photos"]), "lastScan": manifest["lastScan"], "sourcePath": _manifest_source}
    atomic_write_json(_manifest_path(), data, indent=None)


def _path_module(path):
    return ntpath if str(path).startswith("\\\\") or (len(str(path)) > 1 and str(path)[1] == ":") else posixpath


def _rebase_cached_paths(entries, new_root):
    """Keep cached metadata/display ids when the same library changes UNC host.

    Legacy manifests did not record their source root, so infer the common root.
    A stored sourcePath is used on every subsequent change.
    """
    global _manifest_source
    paths_in_cache = [p.get("path") for p in entries if isinstance(p.get("path"), str)]
    if not paths_in_cache:
        _manifest_source = str(new_root)
        return 0
    module = _path_module(paths_in_cache[0])
    old_root = _manifest_source
    if not old_root:
        try:
            old_root = module.commonpath(paths_in_cache)
        except ValueError:
            old_root = None
        if old_root and (old_root in paths_in_cache or module.splitext(old_root)[1].lower() in (SUPPORTED_EXT | VIDEO_EXT)):
            old_root = module.dirname(old_root)
    if not old_root or module.normcase(module.normpath(old_root)) == module.normcase(module.normpath(str(new_root))):
        _manifest_source = str(new_root)
        return 0
    changed = 0
    for entry in entries:
        old_path = entry.get("path")
        if not isinstance(old_path, str):
            continue
        try:
            relative = module.relpath(old_path, old_root)
        except ValueError:
            continue
        if relative == module.pardir or relative.startswith(module.pardir + module.sep):
            continue
        entry["path"] = module.join(str(new_root), relative)
        changed += 1
    _manifest_source = str(new_root)
    if changed:
        log.info(f"PHOTOS rebased {changed} cached entries after the photo source changed")
    return changed


def _open_bounded(path):
    if os.path.getsize(path) > MAX_FILE_BYTES:
        raise ValueError("file too large")
    return Image.open(path)


def _face_center(img):
    """Average face centre as (x%, y%) on an 800 px copy; (50, 50) when none or on error."""
    try:
        import cv2
        import numpy as np
        global _face_cascade
        if _face_cascade is None:
            _face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        small = img.convert("L")
        small.thumbnail((800, 800))
        faces = _face_cascade.detectMultiScale(np.asarray(small), scaleFactor=1.1, minNeighbors=5, minSize=(30, 30))
        if len(faces) == 0:
            return 50, 50
        cx = sum(x + w / 2 for x, y, w, h in faces) / len(faces)
        cy = sum(y + h / 2 for x, y, w, h in faces) / len(faces)
        return round(cx / small.width * 100, 1), round(cy / small.height * 100, 1)
    except Exception:  # noqa: BLE001 (face focus is cosmetic; centre crop is the safe fallback)
        return 50, 50


def process_single_file(f):
    f = Path(f)
    ext = f.suffix.lower()
    pid = photo_id(f)
    entry = {"path": str(f), "name": f.name, "mtime": os.path.getmtime(f), "width": 0, "height": 0,
             "orientation": "landscape", "type": "video" if ext in VIDEO_EXT else "image", "focusX": 50, "focusY": 50, "id": pid}
    if ext in VIDEO_EXT or ext in RAW_EXT:
        return entry
    with DECODE_SLOTS:
        try:
            with _open_bounded(f) as img:
                img.draft("RGB", (1600, 1600))
                img = ImageOps.exif_transpose(img)
                entry["width"], entry["height"] = img.size
                entry["orientation"] = "portrait" if img.height > img.width else "landscape"
                entry["focusX"], entry["focusY"] = _face_center(img)
        except (OSError, ValueError, Image.DecompressionBombError, SyntaxError) as e:
            entry["bad"] = True
            log.warning(f"PHOTOS cannot read photo {pid} ({type(e).__name__}); it will be skipped")
    return entry


def _source_available(path, timeout=5.0):
    """Path.exists() on a disconnected share can block for a long time: bound it."""
    result = {}
    t = threading.Thread(target=lambda: result.setdefault("ok", Path(path).is_dir()), name="photo-source-probe", daemon=True)
    t.start()
    t.join(timeout)
    ok = bool(result.get("ok")) if not t.is_alive() else False
    _source.update(available=ok, checked_at=time.time())
    return ok


def source_status():
    return {"available": _source["available"], "checked_at": _source["checked_at"] or None}


def scan_photos(photo_path, include_subfolders=True, full=False):
    if not _scan_lock.acquire(blocking=False):
        log.info("PHOTOS scan already in progress; skipping")
        return
    try:
        with _manifest_lock:
            manifest.update(scanning=True, scanPhase="connecting", scanProgress=0, scanTotal=0)
        if not _source_available(photo_path):
            with _manifest_lock:
                manifest["error"] = "Photo folder is not reachable right now; showing cached photos"
            log.warning("PHOTOS source not reachable; keeping the last manifest")
            return
        with _manifest_lock:
            manifest.update(error=None, scanPhase="enumerating")
        with _manifest_lock:
            rebased = _rebase_cached_paths(manifest["photos"], photo_path)
            cached = {p["path"]: p for p in manifest["photos"]}
        if rebased:
            save_manifest()
        if full:
            _bad.clear()
            log.info("PHOTOS full inventory requested; unchanged metadata will be reused and unreadable files retried")
        pattern = "**/*" if include_subfolders else "*"
        exts = SUPPORTED_EXT | VIDEO_EXT
        all_files = [f for f in Path(photo_path).glob(pattern) if f.suffix.lower() in exts and f.is_file()]
        to_process = []
        for f in all_files:
            old = cached.get(str(f))
            try:
                if old and old.get("mtime") == os.path.getmtime(f) and not (full and old.get("bad")):
                    continue
            except OSError:
                continue
            to_process.append(f)
        with _manifest_lock:
            manifest.update(scanTotal=len(to_process), scanPhase="processing")
        log.info(f"PHOTOS found {len(all_files)} files, {len(to_process)} new or changed")
        fresh = {}
        for idx, f in enumerate(to_process):
            with _manifest_lock:
                manifest["scanProgress"] = idx + 1
            try:
                e = process_single_file(f)
                fresh[e["path"]] = e
            except OSError as e:
                log.warning(f"PHOTOS skipped photo {photo_id(f)} ({type(e).__name__})")
        final = [fresh.get(str(f)) or cached.get(str(f)) for f in all_files]
        final = [p for p in final if p]
        with _manifest_lock:
            manifest.update(photos=final, lastScan=time.strftime("%Y-%m-%d %H:%M:%S"), error=None, scanPhase="finalizing")
        save_manifest()
        log.info(f"PHOTOS scan complete: {len(final)} total ({len(fresh)} processed)")
        bus.publish("photos_changed")
        prune_display_cache()
    finally:
        with _manifest_lock:
            manifest["scanning"] = False
            manifest["scanPhase"] = None
        _scan_lock.release()


def prune_display_cache(max_bytes=None):
    """Keep cache/display under a size budget: drop copies of photos no longer in the
    library first, then the oldest copies. Returns the number of files removed."""
    max_bytes = DISPLAY_CACHE_MAX_BYTES if max_bytes is None else max_bytes
    with _manifest_lock:
        known = {p["id"] for p in manifest["photos"]}
    files = []
    for f in _display_dir().glob("*.jpg"):
        try:
            st = f.stat()
        except OSError:
            continue
        files.append((f.name.split("-", 1)[0] not in known, st.st_mtime, st.st_size, f))
    total = sum(size for _, _, size, _ in files)
    removed = 0
    for orphan, _, size, f in sorted(files, key=lambda t: (not t[0], t[1])):
        if not orphan and total <= max_bytes:
            break
        if orphan and known == set():
            continue
        try:
            f.unlink()
        except OSError:
            continue
        total -= size
        removed += 1
    if removed:
        log.info(f"PHOTOS display cache pruned {removed} file(s)")
    return removed


def start_scan_thread(full=False):
    cfg = config_store.load()
    if not cfg["photos"]["path"]:
        return False
    if manifest.get("scanning"):
        return False
    threading.Thread(target=scan_photos, args=(cfg["photos"]["path"], cfg["photos"]["includeSubfolders"], full),
                     name="photo-scan", daemon=True).start()
    return True


def auto_scan_loop():
    while True:
        try:
            cfg = config_store.load()
            interval = cfg["photos"]["scanInterval"]
            if interval > 0 and cfg["photos"]["path"]:
                scan_photos(cfg["photos"]["path"], cfg["photos"]["includeSubfolders"])
            time.sleep(max(interval * 60, 60))
        except Exception:  # noqa: BLE001 (loop must survive; trace is logged)
            log.exception("PHOTOS auto-scan loop error; retrying in 60s")
            time.sleep(60)


def snapshot():
    with _manifest_lock:
        photos = [{k: v for k, v in p.items() if k != "path"} for p in manifest["photos"] if not p.get("bad")]
        return {"photos": photos, "lastScan": manifest["lastScan"], "scanning": manifest["scanning"],
                "scanPhase": manifest["scanPhase"], "scanProgress": manifest["scanProgress"],
                "scanTotal": manifest["scanTotal"], "error": manifest["error"]}


def _find(pid):
    with _manifest_lock:
        return next((dict(p) for p in manifest["photos"] if p["id"] == pid), None)


def _render_display_copy(src, dest, ext):
    if ext in RAW_EXT:
        import rawpy
        if os.path.getsize(src) > MAX_FILE_BYTES:
            raise ValueError("file too large")
        with rawpy.imread(src) as raw:
            img = Image.fromarray(raw.postprocess(half_size=True))
    else:
        img = _open_bounded(src)
        img.draft("RGB", (DISPLAY_EDGE, DISPLAY_EDGE))
        img = ImageOps.exif_transpose(img)
    with img:
        img = img.convert("RGB")
        img.thumbnail((DISPLAY_EDGE, DISPLAY_EDGE), Image.Resampling.LANCZOS)
        tmp = dest.with_suffix(".tmp")
        img.save(tmp, "JPEG", quality=86, optimize=True)
    tmp.replace(dest)


@bp.get("/api/photos")
def get_photos():
    return jsonify(snapshot())


@bp.post("/api/photos/scan")
def trigger_scan():
    data = request.get_json(silent=True) or {}
    full = data.get("full") is True or request.args.get("full") == "true"
    started = start_scan_thread(full=full)
    log.info(f"PHOTOS scan requested (full={full}, started={started})")
    return jsonify({"ok": True, "started": started, "message": "Full scan started" if full else "Scan started"})


@bp.get("/api/photo/<pid>")
def serve_photo(pid):
    if not (len(pid) == 12 and all(c in "0123456789abcdef" for c in pid)):
        return jsonify({"ok": False, "error": "not_found"}), 404
    match = _find(pid)
    if match is None or pid in _bad or match.get("bad"):
        return jsonify({"ok": False, "error": "not_found"}), 404
    src, ext = match["path"], Path(match["path"]).suffix.lower()
    if ext in VIDEO_EXT:
        if not os.path.isfile(src):
            return jsonify({"ok": False, "error": "unavailable"}), 404
        return send_file(src, mimetype=VIDEO_MIME.get(ext, "video/mp4"), conditional=True)
    dest = _display_dir() / f"{pid}-{int(match.get('mtime') or 0)}.jpg"
    if not dest.exists():
        if not DECODE_SLOTS.acquire(timeout=DECODE_WAIT_S):
            return jsonify({"ok": False, "error": "busy"}), 503, {"Retry-After": "5"}
        try:
            if not dest.exists():
                _render_display_copy(src, dest, ext)
        except FileNotFoundError:
            return jsonify({"ok": False, "error": "unavailable"}), 404
        except (OSError, ValueError, Image.DecompressionBombError, SyntaxError, RuntimeError) as e:
            _bad.add(pid)
            log.warning(f"PHOTOS cannot render photo {pid} ({type(e).__name__}); skipped from now on")
            return jsonify({"ok": False, "error": "unreadable"}), 422
        finally:
            DECODE_SLOTS.release()
    return send_file(dest, mimetype="image/jpeg", conditional=True, max_age=86400)


def reset_for_tests():
    global _manifest_source
    with _manifest_lock:
        manifest.update(photos=[], lastScan=None, scanning=False, scanPhase=None, scanProgress=0, scanTotal=0, error=None)
    _manifest_source = None
    _bad.clear()
    _source.update(available=None, checked_at=0.0)
