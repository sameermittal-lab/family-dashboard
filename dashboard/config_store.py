"""config.json: load, validate, migrate, back up and recover.

Guarantees:
- An existing config.json is never wiped. Migration writes
  config-backups/config.pre-v2.json first and only then rewrites the file.
- Every save keeps the previous file in config-backups/ (newest 10) and writes
  atomically; config-backups/config.last-good.json is the newest config that
  parsed and validated.
- A corrupt config.json is moved aside to config.corrupt-<UTC>.json and the
  last-good copy (or the defaults) takes its place, so the kiosk keeps running.
- Read-modify-write (update()) holds one lock for the whole cycle.
- Secret fields never stay in config.json: they move to secrets_store.
"""
import copy
import json
import logging
import re
import shutil
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from . import bus, paths, secrets_store
from .atomic import atomic_write_json
from . import themes
from .config_schema import FIELDS, HOSTNAME, RECOMMENDED_LAYOUT, SECRET_KEYS, TIME12
from .version import CONFIG_SCHEMA_VERSION, __version__

log = logging.getLogger("dashboard")

_lock = threading.RLock()
_cache = {"stat": None, "config": None}
_file_secrets = {}
STATE = {"status": "starting", "recovered": False, "recovered_from": None, "invalid_fields": 0}
KEEP_BACKUPS = 10
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


class ValidationError(ValueError):
    def __init__(self, fields):
        super().__init__("invalid config")
        self.fields = fields


def _defaults():
    with open(paths.CONFIG_EXAMPLE_PATH, encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg["schemaVersion"] = CONFIG_SCHEMA_VERSION
    cfg.setdefault("remote", {"allowedHosts": []})
    return cfg


def _get(cfg, dotted):
    cur = cfg
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None, False
        cur = cur[part]
    return cur, True


def _set(cfg, dotted, value):
    parts = dotted.split(".")
    cur = cfg
    for part in parts[:-1]:
        if not isinstance(cur.get(part), dict):
            cur[part] = {}
        cur = cur[part]
    cur[parts[-1]] = value


def _is_http_url(v):
    if not isinstance(v, str) or len(v) > 2048:
        return False
    try:
        u = urlsplit(v.strip())
    except ValueError:
        return False
    return u.scheme in ("http", "https") and bool(u.netloc) and not any(c in v for c in "\r\n\t ")


def check_value(field, value):
    """Return (ok, normalized_value, message)."""
    t = field["type"]
    if t == "bool":
        return (isinstance(value, bool), value, "must be true or false")
    if t == "int":
        if isinstance(value, bool):
            return False, value, "must be a number"
        if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
            value = int(value.strip())
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if not isinstance(value, int):
            return False, value, "must be a whole number"
        if "options" in field:
            return (value in [o[0] for o in field["options"]], value, "is not one of the choices")
        return (field["min"] <= value <= field["max"], value, f"must be between {field['min']} and {field['max']}")
    if t in ("enum", "theme"):
        value = str(value) if isinstance(value, (int, str)) and not isinstance(value, bool) else value
        return (value in [o[0] for o in field["options"]], value, "is not one of the choices")
    if t in ("str", "path"):
        ok = isinstance(value, str) and len(value) <= field.get("maxLength", 256) and "\x00" not in value
        return ok, value.strip() if ok else value, f"must be text up to {field.get('maxLength', 256)} characters"
    if t == "color":
        return (isinstance(value, str) and bool(_HEX.match(value)), value, "must be a colour like #ffffff")
    if t == "time12":
        return (isinstance(value, str) and bool(re.match(TIME12, value)), value, "must look like 6:30 AM")
    if t == "url":
        ok = value == "" or _is_http_url(value)
        return ok, value.strip() if isinstance(value, str) else value, "must be an http(s) URL"
    if t == "urllist":
        ok = isinstance(value, list) and len(value) <= field.get("maxItems", 20)
        if ok:
            value = [v.strip() for v in value if isinstance(v, str) and v.strip()]
            ok = all(_is_http_url(v) for v in value)
        return ok, value, f"must be up to {field.get('maxItems', 20)} http(s) URLs"
    if t == "hostlist":
        ok = isinstance(value, list) and len(value) <= field.get("maxItems", 10)
        if ok:
            value = [v.strip().lower() for v in value if isinstance(v, str) and v.strip()]
            ok = all(re.match(HOSTNAME, v) for v in value)
        return ok, value, "must be a list of host names"
    if t == "secret":
        return True, value, ""
    return False, value, "unknown field type"


def validate(cfg):
    """Return {dotted: message} for every invalid known field; normalizes values in place."""
    errors = {}
    for key, field in FIELDS.items():
        if field["type"] == "secret":
            continue
        value, present = _get(cfg, key)
        if not present:
            if field.get("optional"):
                continue
            errors[key] = "is missing"
            continue
        ok, norm, msg = check_value(field, value)
        if ok:
            _set(cfg, key, norm)
        else:
            errors[key] = msg
    sl = cfg.get("slideshow", {})
    if isinstance(sl.get("intervalMin"), int) and isinstance(sl.get("intervalSec"), int) and sl["intervalMin"] * 60 + sl["intervalSec"] < 3:
        errors["slideshow.intervalSec"] = "slides must stay up for at least 3 seconds"
    return errors


def _fill_defaults(cfg, defaults):
    for k, v in defaults.items():
        if k not in cfg:
            cfg[k] = copy.deepcopy(v)
        elif isinstance(v, dict) and isinstance(cfg[k], dict):
            _fill_defaults(cfg[k], v)


def _sanitize(cfg):
    """Replace invalid values with defaults in memory so a bad value never stops the kiosk."""
    defaults = _defaults()
    _fill_defaults(cfg, defaults)
    errors = validate(cfg)
    for key in errors:
        dv, present = _get(defaults, key)
        if present:
            _set(cfg, key, copy.deepcopy(dv))
    if errors:
        log.warning(f"CONFIG {len(errors)} invalid value(s) replaced with defaults in memory: {sorted(errors)}")
    return len(errors)


def _ts():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _backup_current(reason):
    if not paths.CONFIG_PATH.exists():
        return None
    paths.CONFIG_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dest = paths.CONFIG_BACKUP_DIR / f"config.{_ts()}-{int(time.time() * 1000) % 1000:03d}.json"
    shutil.copy2(paths.CONFIG_PATH, dest)
    olds = sorted(paths.CONFIG_BACKUP_DIR.glob("config.2*.json"))
    for old in olds[:-KEEP_BACKUPS]:
        old.unlink(missing_ok=True)
    log.info(f"CONFIG backup written ({reason}); {min(len(olds), KEEP_BACKUPS)} kept")
    return dest


def _last_good_path():
    return paths.CONFIG_BACKUP_DIR / "config.last-good.json"


def _write_last_good(cfg):
    atomic_write_json(_last_good_path(), cfg, indent=4)


def _strip_secrets(cfg):
    for key in SECRET_KEYS:
        value, present = _get(cfg, key)
        if present:
            _set(cfg, key, "")


def _move_secrets(raw):
    """Move non-empty secret fields into the secret store. A field whose store write
    fails stays in the file (still never sent to a browser) and is retried next load."""
    moved = failed = 0
    for key in SECRET_KEYS:
        value, present = _get(raw, key)
        if not (present and isinstance(value, str) and value.strip()):
            continue
        try:
            secrets_store.set_secret(key, value.strip())
        except Exception as e:  # noqa: BLE001 (keyring backends raise many types; the value stays in the file)
            failed += 1
            log.error(f"CONFIG could not move {key} to the secret store ({type(e).__name__}); left in config.json")
            continue
        _set(raw, key, "")
        moved += 1
    return moved, failed


def _keep_original(version):
    pre = paths.CONFIG_BACKUP_DIR / f"config.pre-v{version + 1}.json"
    if pre.exists() or not paths.CONFIG_PATH.exists():
        return
    paths.CONFIG_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(paths.CONFIG_PATH, pre)
    try:
        pre.chmod(0o600)
    except OSError:
        pass
    log.info(f"CONFIG migration: original v{version} config kept in config-backups/{pre.name}")


# Positions that were the shipped defaults before v3. Only these move to the combined
# layout; a position the user chose is kept.
_V2_DEFAULT_POSITIONS = {("weather", "position"): "bl", ("notes", "overlayPosition"): "cr"}

# These WSJ endpoints still return HTTP 200, but stopped publishing in January
# 2025. Replace only the exact shipped pair so a feed list the family edited is
# never overwritten during migration.
_V3_OBSOLETE_NEWS_FEEDS = [
    "https://feeds.a.dj.com/rss/WSJcomUSBusiness.xml",
    "https://feeds.a.dj.com/rss/RSSWorldNews.xml",
]

# Schema v4 briefly shipped four replacement feeds. Some earlier installs also
# carried this exact six-feed WSJ/CNBC list. Both can move safely to the expanded
# live defaults; every other list is treated as a family customisation.
_V4_DEFAULT_NEWS_FEEDS = [
    "https://feeds.bbci.co.uk/news/world/rss.xml",
    "https://feeds.npr.org/1001/rss.xml",
    "https://www.seattletimes.com/feed/",
    "https://techcrunch.com/feed/",
]
_LEGACY_SIX_NEWS_FEEDS = [
    "https://feeds.a.dj.com/rss/WSJcomUSBusiness.xml",
    "https://feeds.a.dj.com/rss/RSSWorldNews.xml",
    "https://feeds.a.dj.com/rss/RSSMarketsMain.xml",
    "https://feeds.a.dj.com/rss/RSSWSJD.xml",
    "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258",
    "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114",
]


def _v2_to_v3(raw):
    """Themes, density, widget visibility and the combined layout."""
    if not isinstance(raw.get("display"), dict):
        raw["display"] = {}
    display = raw["display"]
    if "theme" not in display:
        display["theme"] = themes.from_legacy(display.get("overlayTheme", "auto"))
    display.setdefault("density", "all")
    moved = []
    for (section, key), old in _V2_DEFAULT_POSITIONS.items():
        sec = raw.get(section)
        if isinstance(sec, dict) and sec.get(key) == old:
            sec[key] = RECOMMENDED_LAYOUT[section][key]
            moved.append(f"{section}.{key}")
    defaults = _defaults()
    for section, key in (("calendar", "showWidget"), ("calendar", "widgetPosition"), ("calendar", "widgetEvents"),
                         ("notes", "showOverlay"), ("commute", "show"), ("music", "volume")):
        if isinstance(raw.get(section), dict):
            raw[section].setdefault(key, defaults[section][key])
    log.info(f"CONFIG v3: theme={display['theme']}, moved to the combined layout: {moved or 'nothing'}")


def _v3_to_v4(raw):
    """Replace the retired shipped news feeds without touching custom lists."""
    news = raw.get("news")
    replaced = isinstance(news, dict) and news.get("feeds") == _V3_OBSOLETE_NEWS_FEEDS
    if replaced:
        news["feeds"] = copy.deepcopy(_defaults()["news"]["feeds"])
    log.info(f"CONFIG v4: retired default news feeds replaced={replaced}")


def _v4_to_v5(raw):
    """Expand known shipped feed lists with current CNBC, WSJ and NYT URLs."""
    news = raw.get("news")
    feeds = news.get("feeds") if isinstance(news, dict) else None
    replaced = feeds in (_V4_DEFAULT_NEWS_FEEDS, _LEGACY_SIX_NEWS_FEEDS)
    if replaced:
        news["feeds"] = copy.deepcopy(_defaults()["news"]["feeds"])
    log.info(f"CONFIG v5: expanded default news feeds replaced={replaced}")


def _migrate(raw):
    """Bring an older file up to CONFIG_SCHEMA_VERSION. Returns True when raw changed.
    v1 -> v2 moves credentials to the store; v2 -> v3 adds themes and the combined
    layout; v3 -> v4 replaces the retired shipped WSJ pair; v4 -> v5 expands known
    shipped lists with current CNBC, WSJ and NYT URLs. The file as it was before
    each step is kept in config-backups/config.pre-v<N>.json."""
    version = raw.get("schemaVersion", 1)
    if not isinstance(version, int) or version >= CONFIG_SCHEMA_VERSION:
        return False
    changed = False
    if version < 2:
        _keep_original(1)
        moved, failed = _move_secrets(raw)
        if failed:
            return moved > 0
        log.info(f"CONFIG migrated to schema v2; {moved} credential(s) moved to {secrets_store.backend_name()}")
        raw["schemaVersion"] = version = 2
        changed = True
    if version < 3:
        if not changed:
            _keep_original(2)
        _v2_to_v3(raw)
        raw["schemaVersion"] = version = 3
        changed = True
    if version < 4:
        if not changed:
            _keep_original(3)
        _v3_to_v4(raw)
        raw["schemaVersion"] = version = 4
        changed = True
    if version < 5:
        if not changed:
            _keep_original(4)
        _v4_to_v5(raw)
        raw["schemaVersion"] = 5
        changed = True
    return changed


def _read_file():
    with open(paths.CONFIG_PATH, encoding="utf-8-sig") as fh:
        raw = json.load(fh)
    if not isinstance(raw, dict):
        raise ValueError("top level is not an object")
    return raw


def _recover(reason):
    """config.json missing or corrupt: restore last-good, else defaults. Never deletes the bad file."""
    if paths.CONFIG_PATH.exists():
        quarantine = paths.HOME / f"config.corrupt-{_ts()}.json"
        paths.CONFIG_PATH.replace(quarantine)
        log.error(f"CONFIG config.json unreadable ({reason}); moved aside to {quarantine.name}")
    source = "defaults"
    cfg = None
    lg = _last_good_path()
    if lg.exists():
        try:
            with open(lg, encoding="utf-8") as fh:
                cfg = json.load(fh)
            source = "last-good"
        except (OSError, ValueError):
            cfg = None
    if cfg is None:
        cfg = _defaults()
    atomic_write_json(paths.CONFIG_PATH, cfg, indent=4)
    STATE.update(recovered=source != "defaults" or reason != "missing", recovered_from=source)
    log.warning(f"CONFIG restored from {source} ({reason})")
    return cfg


def _load_locked():
    try:
        st = paths.CONFIG_PATH.stat()
        stat_key = (st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        stat_key = None
    if stat_key is not None and _cache["stat"] == stat_key and _cache["config"] is not None:
        return _cache["config"]
    if stat_key is None:
        raw = _recover("missing")
        status = "defaults" if STATE["recovered_from"] == "defaults" else "recovered"
    else:
        try:
            raw = _read_file()
            status = "ok"
        except (OSError, ValueError) as e:
            raw = _recover(type(e).__name__)
            status = "recovered"
    if _migrate(raw):
        atomic_write_json(paths.CONFIG_PATH, raw, indent=4)
    elif raw.get("schemaVersion") == CONFIG_SCHEMA_VERSION and _move_secrets(raw)[0]:
        atomic_write_json(paths.CONFIG_PATH, raw, indent=4)
    _file_secrets.clear()
    for key in SECRET_KEYS:
        value, present = _get(raw, key)
        if present and isinstance(value, str) and value.strip():
            _file_secrets[key] = value.strip()
    cfg = copy.deepcopy(raw)
    _strip_secrets(cfg)
    invalid = _sanitize(cfg)
    if invalid == 0 and status == "ok":
        try:
            _write_last_good(raw)
        except OSError as e:
            log.warning(f"CONFIG could not write last-good copy: {type(e).__name__}")
    STATE.update(status=status, invalid_fields=invalid)
    st = paths.CONFIG_PATH.stat()
    _cache.update(stat=(st.st_mtime_ns, st.st_size), config=cfg)
    return cfg


def load():
    """Validated config without secrets (a fresh copy, safe to mutate)."""
    with _lock:
        return copy.deepcopy(_load_locked())


def resolved():
    """Config with secret fields filled in from the store. Server-side use only."""
    with _lock:
        cfg = copy.deepcopy(_load_locked())
        fallback = dict(_file_secrets)
    for key in SECRET_KEYS:
        _set(cfg, key, secrets_store.get_secret(key) or fallback.get(key, ""))
    return cfg


def public_view(cfg=None):
    cfg = copy.deepcopy(cfg if cfg is not None else load())
    _strip_secrets(cfg)
    cfg["_secrets"] = {k: secrets_store.has_secret(k) for k in SECRET_KEYS + ("google.oauthClient",)}
    cfg["_meta"] = {"schemaVersion": CONFIG_SCHEMA_VERSION, "version": __version__,
                    "recovered": bool(STATE["recovered"]), "recoveredFrom": STATE["recovered_from"]}
    return cfg


def _deep_merge(base, override):
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = copy.deepcopy(v)


def _filter_incoming(incoming, prefix=""):
    out = {}
    for k, v in incoming.items():
        if not isinstance(k, str) or k.startswith("_"):
            continue
        dotted = f"{prefix}{k}"
        if dotted in SECRET_KEYS or dotted == "schemaVersion":
            continue
        out[k] = _filter_incoming(v, dotted + ".") if isinstance(v, dict) else v
    return out


def save(cfg, reason="save"):
    with _lock:
        cfg = copy.deepcopy(cfg)
        _strip_secrets(cfg)
        cfg["schemaVersion"] = CONFIG_SCHEMA_VERSION
        errors = validate(cfg)
        if errors:
            raise ValidationError(errors)
        _backup_current(reason)
        atomic_write_json(paths.CONFIG_PATH, cfg, indent=4)
        _write_last_good(cfg)
        _cache.update(stat=None, config=None)
        STATE.update(status="ok")
        cfg_loaded = _load_locked()
    log.info(f"CONFIG saved ({reason})")
    bus.publish("config_changed")
    return copy.deepcopy(cfg_loaded)


def update(incoming, reason="api"):
    """Deep-merge a partial config under one lock. Secret fields and _keys are ignored."""
    if not isinstance(incoming, dict):
        raise ValidationError({"_": "body must be a JSON object"})
    with _lock:
        current = copy.deepcopy(_load_locked())
        _deep_merge(current, _filter_incoming(incoming))
        return save(current, reason)


def set_value(dotted, value, reason="api"):
    with _lock:
        current = copy.deepcopy(_load_locked())
        _set(current, dotted, value)
        return save(current, reason)


def backup_count():
    if not paths.CONFIG_BACKUP_DIR.is_dir():
        return 0
    return len(list(paths.CONFIG_BACKUP_DIR.glob("config.2*.json")))


def reset_for_tests():
    with _lock:
        _cache.update(stat=None, config=None)
        STATE.update(status="starting", recovered=False, recovered_from=None, invalid_fields=0)
