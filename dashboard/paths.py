"""Filesystem layout. Everything lives under DASHBOARD_HOME (default: the repo dir).

User state stays exactly where v1 kept it so an upgrade never moves or wipes it.
"""
import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent


def _home():
    env = os.environ.get("DASHBOARD_HOME", "").strip()
    return Path(env).resolve() if env else APP_DIR


HOME = _home()

CONFIG_PATH = HOME / "config.json"
CONFIG_EXAMPLE_PATH = APP_DIR / "config.example.json"
CONFIG_BACKUP_DIR = HOME / "config-backups"
NOTES_PATH = HOME / "notes.json"
MUSIC_HISTORY_PATH = HOME / "music-history.json"
CREDENTIALS_FILE = HOME / "credentials.json"
TOKEN_FILE = HOME / "token.json"
OAUTH_STATE_FILE = HOME / "oauth_state.json"
SECRET_KEY_PATH = HOME / ".secret_key"
SECRETS_FALLBACK_PATH = HOME / "secrets.local.json"
CACHE_DIR = HOME / "cache"
LOG_DIR = HOME / "logs"
RUN_DIR = HOME / "run"
REQUESTS_DIR = RUN_DIR / "requests"
SUPERVISOR_STATUS_PATH = RUN_DIR / "supervisor.json"
STATIC_DIR = APP_DIR / "static"


def ensure_dirs():
    for d in (CACHE_DIR, LOG_DIR, RUN_DIR):
        d.mkdir(parents=True, exist_ok=True)
