"""Settings and credentials API used by the phone (and the wall's settings overlay)."""
import logging

from flask import Blueprint, jsonify, request

from . import config_schema, config_store, secrets_store

log = logging.getLogger("dashboard")
bp = Blueprint("settings", __name__)


@bp.get("/api/config")
def get_config():
    return jsonify(config_store.public_view())


@bp.post("/api/config")
def update_config():
    incoming = request.get_json(silent=True)
    if not isinstance(incoming, dict):
        return jsonify({"ok": False, "error": "invalid_config", "fields": {"_": "body must be a JSON object"}}), 400
    try:
        cfg = config_store.update(incoming)
    except config_store.ValidationError as e:
        return jsonify({"ok": False, "error": "invalid_config", "fields": e.fields}), 400
    return jsonify({"ok": True, "config": config_store.public_view(cfg)})


@bp.get("/api/config/schema")
def get_schema():
    return jsonify({"ok": True, **config_schema.public_schema(), "credentials": secrets_store.listing(),
                    "store": secrets_store.backend_name()})


@bp.get("/api/credentials")
def list_credentials():
    return jsonify({"ok": True, "store": secrets_store.backend_name(), "credentials": secrets_store.listing()})


@bp.put("/api/credentials/<name>")
def put_credential(name):
    if name not in secrets_store.NAMES:
        return jsonify({"ok": False, "error": "unknown_credential"}), 404
    data = request.get_json(silent=True) or {}
    try:
        secrets_store.set_secret(name, data.get("value"))
    except secrets_store.SecretError as e:
        return jsonify({"ok": False, "error": "invalid_args", "detail": str(e)}), 400
    return jsonify({"ok": True, "name": name, "set": True})


@bp.delete("/api/credentials/<name>")
def delete_credential(name):
    if name not in secrets_store.NAMES:
        return jsonify({"ok": False, "error": "unknown_credential"}), 404
    secrets_store.delete_secret(name)
    return jsonify({"ok": True, "name": name, "set": False})
