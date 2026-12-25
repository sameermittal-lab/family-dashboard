"""Redaction for logs, diagnostics and support bundles.

Removes registered secret values, credential-looking tokens, e-mail addresses and
filesystem paths. App route paths (/api/..., /static/...) are kept because they
are needed to diagnose failures and contain no family data.
"""
import logging
import re
import threading

_lock = threading.Lock()
_secrets = set()

REDACTED = "<redacted>"
PATH = "<path>"

_KEEP_PREFIXES = ("/api/", "/static/", "/health/", "/oauth/", "/remote", "/docs/")

_TOKEN_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"ya29\.[0-9A-Za-z_\-.]+"),
    re.compile(r"1//[0-9A-Za-z_\-]{20,}"),
    re.compile(r"GOCSPX-[0-9A-Za-z_\-]+"),
    re.compile(r"(?i)\bbearer\s+[0-9A-Za-z_\-.=~+/]+"),
]
_KV_PATTERN = re.compile(
    r"(?i)\b(api[_-]?key|apikey|appid|key|token|access_token|refresh_token|client_secret|secret|password|code|code_verifier)"
    r"(\s*[=:]\s*|\"\s*:\s*\")([^&\s\"',;]+)"
)
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
_UNC_PATH = re.compile(r"\\\\[^\\\s\"'<>|]+\\[^\s\"'<>|]*")
_WIN_PATH = re.compile(r"\b[A-Za-z]:[\\/][^\s\"'<>|]*")
_POSIX_PATH = re.compile(r"(?<![\w.:/<>])/(?:[^\s/\"'<>]+/)+[^\s/\"'<>]*")
_FILE_URL = re.compile(r"file:/+[^\s\"'<>]*")


def register_secret(value):
    if isinstance(value, str) and len(value.strip()) >= 6:
        with _lock:
            _secrets.add(value.strip())


def clear_secrets():
    with _lock:
        _secrets.clear()


def _posix_sub(m):
    text = m.group(0)
    if text.startswith(_KEEP_PREFIXES):
        return text
    return PATH


def redact_text(text):
    if not text:
        return text
    s = str(text)
    with _lock:
        secrets = sorted(_secrets, key=len, reverse=True)
    for value in secrets:
        if value in s:
            s = s.replace(value, REDACTED)
    for pattern in _TOKEN_PATTERNS:
        s = pattern.sub(REDACTED, s)
    s = _KV_PATTERN.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", s)
    s = _EMAIL.sub("<email>", s)
    s = _FILE_URL.sub(PATH, s)
    s = _UNC_PATH.sub(PATH, s)
    s = _WIN_PATH.sub(PATH, s)
    s = _POSIX_PATH.sub(_posix_sub, s)
    return s


class RedactingFormatter(logging.Formatter):
    """Formats the record (including any traceback) and redacts the whole result."""

    def format(self, record):
        return redact_text(super().format(record))


def redact_obj(obj):
    """Recursively redact strings inside JSON-like data."""
    if isinstance(obj, dict):
        return {k: redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_obj(v) for v in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj
