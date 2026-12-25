"""Write-only credential storage.

Windows: Windows Credential Manager through `keyring` (service "FamilyDashboard").
Elsewhere, or when no usable keyring exists: secrets.local.json, mode 0600.
DASHBOARD_SECRETS_BACKEND=file|keyring forces a backend (tests use file).

The Google OAuth client is kept as credentials.json (0600) because google-auth
reads it from disk; the store only validates and writes it.
Values are never returned to a browser and are registered with the redactor.
"""
import json
import logging
import os
import threading
import time

from . import paths, redact
from .atomic import atomic_write_json

log = logging.getLogger("dashboard")

SERVICE = "FamilyDashboard"
NAMES = {
    "weather.apiKey": "OpenWeatherMap API key",
    "commute.googleMapsApiKey": "Google Maps API key",
    "music.youtubeApiKey": "YouTube Data API key",
    "voice.geminiApiKey": "Gemini API key",
    "google.oauthClient": "Google OAuth client (credentials.json)",
}
MAX_LEN = 1000
MAX_OAUTH_CLIENT_LEN = 20000

_lock = threading.RLock()
_cache = {}
_backend = {"name": None, "kr": None}


class SecretError(ValueError):
    pass


def _select_backend():
    if _backend["name"]:
        return _backend["name"]
    forced = os.environ.get("DASHBOARD_SECRETS_BACKEND", "").strip().lower()
    name = "file"
    if forced != "file":
        try:
            import keyring
            from keyring.backends import fail
            kr = keyring.get_keyring()
            usable = not isinstance(kr, fail.Keyring) and getattr(kr, "priority", 0) > 0
            if usable or forced == "keyring":
                _backend["kr"] = keyring
                name = "windows-credential-manager" if type(kr).__name__ == "WinVaultKeyring" else "keyring"
        except Exception as e:  # noqa: BLE001 (any import/backend failure means: use the file store)
            log.warning(f"SECRETS keyring unavailable ({type(e).__name__}); using the local file store")
    _backend["name"] = name
    return name


def backend_name():
    return _select_backend()


def _file_read():
    try:
        with open(paths.SECRETS_FALLBACK_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        log.error(f"SECRETS local store unreadable ({type(e).__name__})")
        return {}


def _check_name(name):
    if name not in NAMES:
        raise SecretError("unknown credential name")


def _check_value(value, limit=MAX_LEN):
    if not isinstance(value, str):
        raise SecretError("value must be text")
    value = value.strip()
    if not value or len(value) > limit:
        raise SecretError(f"value must be 1-{limit} characters")
    if any(ord(c) < 32 for c in value if c not in "\n\r\t"):
        raise SecretError("value contains control characters")
    return value


def _validate_oauth_client(text):
    try:
        data = json.loads(text)
    except ValueError as e:
        raise SecretError("not valid JSON; paste the whole downloaded client file") from e
    client = data.get("installed") or data.get("web") if isinstance(data, dict) else None
    if not isinstance(client, dict) or not isinstance(client.get("client_id"), str):
        raise SecretError("expected a Google OAuth client file with an 'installed' or 'web' section")
    return data


def _register(value):
    redact.register_secret(value)
    if isinstance(value, str) and value.startswith("{"):
        try:
            data = json.loads(value)
            client = data.get("installed") or data.get("web") or {}
            redact.register_secret(client.get("client_secret", ""))
        except (ValueError, AttributeError):
            pass


def set_secret(name, value):
    _check_name(name)
    with _lock:
        if name == "google.oauthClient":
            value = _check_value(value, MAX_OAUTH_CLIENT_LEN)
            data = _validate_oauth_client(value)
            atomic_write_json(paths.CREDENTIALS_FILE, data, mode=0o600)
        else:
            value = _check_value(value)
            if _select_backend() == "file":
                data = _file_read()
                data[name] = value
                atomic_write_json(paths.SECRETS_FALLBACK_PATH, data, mode=0o600)
            else:
                _backend["kr"].set_password(SERVICE, name, value)
        _cache[name] = value
        _register(value)
    log.info(f"SECRETS {name} set ({_select_backend() if name != 'google.oauthClient' else 'credentials.json'})")


def get_secret(name):
    _check_name(name)
    with _lock:
        if name in _cache:
            return _cache[name]
        value = None
        if name == "google.oauthClient":
            try:
                value = paths.CREDENTIALS_FILE.read_text(encoding="utf-8")
            except OSError:
                value = None
        elif _select_backend() == "file":
            value = _file_read().get(name)
        else:
            try:
                value = _backend["kr"].get_password(SERVICE, name)
            except Exception as e:  # noqa: BLE001 (report as unset; never crash a request on a vault error)
                log.error(f"SECRETS could not read {name} ({type(e).__name__})")
                return None
        if value:
            _cache[name] = value
            _register(value)
        return value or None


def has_secret(name):
    return bool(get_secret(name))


def delete_secret(name):
    _check_name(name)
    with _lock:
        if name == "google.oauthClient":
            if paths.CREDENTIALS_FILE.exists():
                paths.CONFIG_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
                paths.CREDENTIALS_FILE.replace(paths.CONFIG_BACKUP_DIR / f"credentials.removed-{int(time.time())}.json")
        elif _select_backend() == "file":
            data = _file_read()
            if data.pop(name, None) is not None:
                atomic_write_json(paths.SECRETS_FALLBACK_PATH, data, mode=0o600)
        else:
            try:
                _backend["kr"].delete_password(SERVICE, name)
            except Exception as e:  # noqa: BLE001 (already absent is success)
                log.info(f"SECRETS {name} was not set ({type(e).__name__})")
        _cache.pop(name, None)
    log.info(f"SECRETS {name} cleared")


def listing():
    return [{"name": n, "label": label, "set": has_secret(n)} for n, label in NAMES.items()]


def preload():
    """Read every secret once at startup so the log redactor knows all of them."""
    for name in NAMES:
        get_secret(name)


def reset_for_tests():
    with _lock:
        _cache.clear()
        _backend.update(name=None, kr=None)
