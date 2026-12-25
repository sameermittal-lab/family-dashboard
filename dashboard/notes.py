"""Family notes (notes.json): validated input, one lock across read-modify-write, atomic save.

Note text and authors are family content: the log records ids and counts only.
"""
import json
import logging
import re
import secrets
import shutil
import threading
import time

from flask import Blueprint, jsonify, request

from . import bus, paths
from .atomic import atomic_write_json

log = logging.getLogger("dashboard")
bp = Blueprint("notes", __name__)

MAX_TEXT = 500
MAX_AUTHOR = 40
MAX_NOTES = 200
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
_ID = re.compile(r"^[0-9a-f]{10}$")
_lock = threading.RLock()


def _load_locked():
    try:
        with open(paths.NOTES_PATH, encoding="utf-8") as f:
            text = f.read().strip()
    except FileNotFoundError:
        return []
    if not text:
        return []
    try:
        data = json.loads(text)
        if not isinstance(data, list):
            raise ValueError("not a list")
        return [n for n in data if isinstance(n, dict) and "id" in n]
    except ValueError:
        keep = paths.HOME / f"notes.corrupt-{int(time.time())}.json"
        shutil.copy2(paths.NOTES_PATH, keep)
        log.error(f"NOTES notes.json unreadable; copy kept as {keep.name}, starting empty")
        return []


def load():
    with _lock:
        return _load_locked()


def mutate(fn):
    """Apply fn(notes) -> result under the lock, then save atomically."""
    with _lock:
        notes = _load_locked()
        result = fn(notes)
        atomic_write_json(paths.NOTES_PATH, notes[:MAX_NOTES])
    bus.publish("notes_changed")
    return result


def validate_note(data):
    errors = {}
    text = data.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        errors["text"] = f"must be 1-{MAX_TEXT} characters"
    author = data.get("author", "")
    if author is None:
        author = ""
    if not isinstance(author, str) or len(author) > MAX_AUTHOR:
        errors["author"] = f"must be up to {MAX_AUTHOR} characters"
    color = data.get("color") or "#fbbc04"
    if not isinstance(color, str) or not _HEX.match(color):
        errors["color"] = "must be a colour like #fbbc04"
    pin = data.get("pinned", False)
    if not isinstance(pin, bool):
        errors["pinned"] = "must be true or false"
    if errors:
        return None, errors
    return {"text": text.strip(), "author": author.strip() or "Family", "color": color, "pinned": pin}, None


def add(data):
    clean, errors = validate_note(data)
    if errors:
        return None, errors
    note = dict(clean, id=secrets.token_hex(5), timestamp=time.strftime("%Y-%m-%d %H:%M:%S"))

    def _add(notes):
        notes.insert(0, note)
    mutate(_add)
    log.info(f"NOTES added note {note['id']}")
    return note, None


def delete(note_id):
    def _delete(notes):
        before = len(notes)
        notes[:] = [n for n in notes if n.get("id") != note_id]
        return before != len(notes)
    found = mutate(_delete)
    log.info(f"NOTES deleted note {note_id} (found={found})")
    return found


def set_pin(note_id, pinned=None):
    def _pin(notes):
        for n in notes:
            if n.get("id") == note_id:
                n["pinned"] = (not n.get("pinned", False)) if pinned is None else bool(pinned)
                return n["pinned"]
        return None
    state = mutate(_pin)
    log.info(f"NOTES note {note_id} pinned={state}")
    return state


@bp.get("/api/notes")
def get_notes():
    return jsonify({"notes": load()})


@bp.post("/api/notes")
def add_note():
    note, errors = add(request.get_json(silent=True) or {})
    if errors:
        return jsonify({"ok": False, "error": "invalid_args", "fields": errors}), 400
    return jsonify(dict(note, ok=True))


@bp.delete("/api/notes/<note_id>")
def delete_note(note_id):
    if not _ID.match(note_id or "") and not re.match(r"^[0-9a-f]{6,32}$", note_id or ""):
        return jsonify({"ok": False, "error": "invalid_args"}), 400
    found = delete(note_id)
    return jsonify({"ok": True, "found": found}), (200 if found else 404)


@bp.post("/api/notes/<note_id>/pin")
def pin_note(note_id):
    if not re.match(r"^[0-9a-f]{6,32}$", note_id or ""):
        return jsonify({"ok": False, "error": "invalid_args"}), 400
    data = request.get_json(silent=True) or {}
    pinned = data.get("pinned") if isinstance(data.get("pinned"), bool) else None
    state = set_pin(note_id, pinned)
    if state is None:
        return jsonify({"ok": False, "error": "not_found"}), 404
    return jsonify({"ok": True, "pinned": state})
