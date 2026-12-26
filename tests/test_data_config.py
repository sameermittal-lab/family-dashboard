import json
import threading

import pytest
from fdtest import example_config, write_config

from dashboard import config_schema, config_store, health, secrets_store
from dashboard.version import CONFIG_SCHEMA_VERSION


def _v1_config():
    cfg = example_config()
    cfg.pop("schemaVersion", None)
    cfg.pop("remote", None)
    cfg["photos"]["path"] = "\\\\nas\\family\\photos"
    cfg["weather"]["city"] = "Portland, OR"
    cfg["weather"]["apiKey"] = "owm-secret-123456"
    cfg["voice"]["geminiApiKey"] = "AIzaGeminiSecretValue123456789012345"
    cfg["custom"] = {"keep": "me"}
    return cfg


def _read(home):
    return json.loads((home / "config.json").read_text())


def test_v1_migration_moves_secrets_and_keeps_everything_else(home, client):
    write_config(_v1_config())
    cfg = config_store.load()
    disk = _read(home)
    assert disk["schemaVersion"] == CONFIG_SCHEMA_VERSION
    assert disk["weather"]["apiKey"] == "" and disk["voice"]["geminiApiKey"] == ""
    assert disk["photos"]["path"] == "\\\\nas\\family\\photos" and disk["weather"]["city"] == "Portland, OR"
    assert disk["custom"] == {"keep": "me"}
    pre = json.loads((home / "config-backups" / "config.pre-v2.json").read_text())
    assert pre["weather"]["apiKey"] == "owm-secret-123456"
    assert secrets_store.get_secret("weather.apiKey") == "owm-secret-123456"
    assert config_store.resolved()["voice"]["geminiApiKey"].startswith("AIzaGemini")
    assert cfg["weather"]["apiKey"] == ""


def test_api_config_never_returns_secrets(home, client):
    write_config(_v1_config())
    body = client.get("/api/config").get_data(as_text=True)
    assert "owm-secret-123456" not in body and "AIzaGemini" not in body
    data = json.loads(body)
    assert data["_secrets"]["weather.apiKey"] is True and data["_secrets"]["music.youtubeApiKey"] is False
    assert data["_meta"]["schemaVersion"] == CONFIG_SCHEMA_VERSION


def test_failed_secret_store_keeps_value_in_file_and_retries(home, monkeypatch):
    write_config(_v1_config())

    def broken(name, value):
        raise OSError("vault locked")
    monkeypatch.setattr(secrets_store, "set_secret", broken)
    config_store.load()
    disk = _read(home)
    assert disk.get("schemaVersion", 1) == 1 and disk["weather"]["apiKey"] == "owm-secret-123456"
    assert config_store.resolved()["weather"]["apiKey"] == "owm-secret-123456"
    assert config_store.public_view()["weather"]["apiKey"] == ""


def test_corrupt_config_is_quarantined_and_last_good_restored(home):
    cfg = example_config()
    cfg["weather"]["city"] = "Lisbon"
    write_config(cfg)
    config_store.load()
    (home / "config.json").write_text("{ this is not json")
    config_store.reset_for_tests()
    restored = config_store.load()
    assert restored["weather"]["city"] == "Lisbon"
    assert list(home.glob("config.corrupt-*.json"))
    assert config_store.STATE["recovered"] is True and config_store.STATE["status"] == "recovered"


def test_corrupt_config_without_backup_falls_back_to_defaults(home):
    (home / "config.json").write_text("[]")
    cfg = config_store.load()
    assert cfg["photos"] == example_config()["photos"]
    assert list(home.glob("config.corrupt-*.json"))


def test_missing_config_is_created_from_defaults(home):
    (home / "config.json").unlink()
    cfg = config_store.load()
    assert (home / "config.json").exists() and cfg["schemaVersion"] == CONFIG_SCHEMA_VERSION
    assert config_store.STATE["status"] == "defaults"


def test_invalid_values_are_replaced_in_memory_only(home):
    cfg = example_config()
    cfg["slideshow"]["intervalSec"] = "abc"
    cfg["clock"]["color"] = "red; background:url(x)"
    write_config(cfg)
    loaded = config_store.load()
    assert loaded["slideshow"]["intervalSec"] == 15 and loaded["clock"]["color"] == "#ffffff"
    assert _read(home)["slideshow"]["intervalSec"] == "abc"


def test_missing_sections_are_filled_without_touching_the_file(home):
    cfg = example_config()
    del cfg["effects"]
    write_config(cfg)
    assert config_store.load()["effects"]["blur"] == 60
    assert "effects" not in _read(home)


def test_post_validates_and_reports_fields(client, unsafe_headers):
    r = client.post("/api/config", data=json.dumps({"slideshow": {"intervalSec": 999}, "clock": {"color": "blue"}}), headers=unsafe_headers)
    assert r.status_code == 400
    assert set(r.get_json()["fields"]) == {"slideshow.intervalSec", "clock.color"}


def test_post_partial_update_saves_backup_and_ignores_secrets(client, home, unsafe_headers):
    r = client.post("/api/config", data=json.dumps({"weather": {"city": "Oslo", "apiKey": "sneaky-key-000"}, "_meta": {"x": 1}}), headers=unsafe_headers)
    assert r.status_code == 200 and r.get_json()["config"]["weather"]["city"] == "Oslo"
    disk = _read(home)
    assert disk["weather"]["city"] == "Oslo" and disk["weather"]["apiKey"] == "" and "_meta" not in disk
    assert not secrets_store.has_secret("weather.apiKey")
    assert list((home / "config-backups").glob("config.2*.json"))
    assert (home / "config-backups" / "config.last-good.json").exists()


def test_rejects_non_object_body(client, unsafe_headers):
    assert client.post("/api/config", data="[1]", headers=unsafe_headers).status_code == 400


def test_concurrent_updates_do_not_lose_writes(home):
    config_store.load()
    keys = ["clock.fontSize", "clock.dateFontSize", "weather.opacity", "weather.scale", "news.height", "news.fontSize",
            "effects.blur", "effects.seam", "notes.overlayFontSize", "calendar.zoom"]
    values = [40, 20, 50, 120, 30, 16, 70, 40, 18, 110]

    def run(k, v):
        section, name = k.split(".")
        config_store.update({section: {name: v}})
    threads = [threading.Thread(target=run, args=kv) for kv in zip(keys, values, strict=True)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    disk = _read(home)
    for k, v in zip(keys, values, strict=True):
        section, name = k.split(".")
        assert disk[section][name] == v, k


def test_backups_are_capped(home):
    config_store.load()
    for n in range(14):
        config_store.update({"clock": {"fontSize": 20 + n}})
    assert len(list((home / "config-backups").glob("config.2*.json"))) == config_store.KEEP_BACKUPS


def test_schema_covers_every_example_key():
    def leaves(d, prefix=""):
        for k, v in d.items():
            if isinstance(v, dict):
                yield from leaves(v, f"{prefix}{k}.")
            else:
                yield f"{prefix}{k}"
    missing = [k for k in leaves(example_config()) if k not in config_schema.FIELDS and k != "schemaVersion"]
    assert missing == []


def test_schema_endpoint_lists_sections_and_credentials(client):
    data = client.get("/api/config/schema").get_json()
    assert {s["id"] for s in data["sections"]} >= {"photos", "slideshow", "weather", "calendar", "display", "remote"}
    assert {c["name"] for c in data["credentials"]} == set(secrets_store.NAMES)
    assert data["store"] == "file"


@pytest.mark.parametrize("field,value,ok", [
    ("news.feeds", ["https://a.test/rss"], True), ("news.feeds", ["javascript:alert(1)"], False),
    ("news.feeds", ["ftp://x"], False), ("calendar.embedUrl", "", True), ("calendar.embedUrl", "https://calendar.google.com/x", True),
    ("calendar.embedUrl", "data:text/html,x", False), ("display.weekdayOn", "6:30 AM", True), ("display.weekdayOn", "25:00", False),
    ("photos.scanInterval", 30, True), ("photos.scanInterval", 31, False), ("remote.allowedHosts", ["kiosk.lan"], True),
    ("remote.allowedHosts", ["evil host"], False), ("clock.position", "tl", True), ("clock.position", "zz", False),
])
def test_field_validation(field, value, ok):
    assert config_store.check_value(config_schema.FIELDS[field], value)[0] is ok


def test_readiness_reflects_recovered_config(home, app_module):
    (home / "config.json").write_text("garbage")
    config_store.load()
    assert config_store.STATE["status"] in ("recovered", "defaults")
    health.set_check("config", config_store.STATE["status"])
    health.set_check("background", "ok")
    assert health.readiness()[0] is True


def _v2_config():
    cfg = example_config()
    cfg["schemaVersion"] = 2
    cfg["display"]["overlayTheme"] = "light"
    for section, key in (("display", "theme"), ("display", "density"), ("calendar", "showWidget"), ("calendar", "widgetPosition"),
                         ("calendar", "widgetEvents"), ("notes", "showOverlay"), ("commute", "show"), ("music", "volume")):
        cfg[section].pop(key)
    cfg["weather"]["position"] = "bl"
    cfg["notes"]["overlayPosition"] = "cr"
    cfg["music"]["position"] = "tl"
    return cfg


def test_v2_migration_maps_theme_and_moves_only_default_positions(home):
    write_config(_v2_config())
    config_store.load()
    disk = _read(home)
    assert disk["schemaVersion"] == CONFIG_SCHEMA_VERSION
    assert disk["display"]["theme"] == "ink-paper" and disk["display"]["density"] == "all"
    assert disk["display"]["overlayTheme"] == "light", "kept so older code can still read it"
    assert disk["weather"]["position"] == "tr" and disk["notes"]["overlayPosition"] == "br"
    assert disk["music"]["position"] == "tl", "a position the user chose is kept"
    assert disk["calendar"]["showWidget"] is True and disk["calendar"]["widgetPosition"] == "bl"
    assert disk["notes"]["showOverlay"] is True and disk["commute"]["show"] is True and disk["music"]["volume"] == 60
    pre = json.loads((home / "config-backups" / "config.pre-v3.json").read_text())
    assert pre["schemaVersion"] == 2 and pre["weather"]["position"] == "bl"


def test_v3_to_v4_replaces_only_retired_default_news_feeds(home):
    cfg = example_config()
    cfg["schemaVersion"] = 3
    cfg["news"]["feeds"] = list(config_store._V3_OBSOLETE_NEWS_FEEDS)
    write_config(cfg)

    loaded = config_store.load()

    assert loaded["schemaVersion"] == CONFIG_SCHEMA_VERSION
    assert loaded["news"]["feeds"] == example_config()["news"]["feeds"]
    pre = json.loads((home / "config-backups" / "config.pre-v4.json").read_text())
    assert pre["news"]["feeds"] == list(config_store._V3_OBSOLETE_NEWS_FEEDS)


@pytest.mark.parametrize("old_feeds", [config_store._V4_DEFAULT_NEWS_FEEDS, config_store._LEGACY_SIX_NEWS_FEEDS])
def test_v4_to_v5_expands_known_news_feed_lists(home, old_feeds):
    cfg = example_config()
    cfg["schemaVersion"] = 4
    cfg["news"]["feeds"] = list(old_feeds)
    write_config(cfg)

    loaded = config_store.load()

    assert loaded["schemaVersion"] == CONFIG_SCHEMA_VERSION
    assert loaded["news"]["feeds"] == example_config()["news"]["feeds"]
    pre = json.loads((home / "config-backups" / "config.pre-v5.json").read_text())
    assert pre["news"]["feeds"] == list(old_feeds)


def test_v3_to_v4_keeps_custom_news_feeds(home):
    cfg = example_config()
    cfg["schemaVersion"] = 3
    cfg["news"]["feeds"] = ["https://family.example/news.xml"]
    write_config(cfg)

    assert config_store.load()["news"]["feeds"] == ["https://family.example/news.xml"]


@pytest.mark.parametrize("legacy,theme", [("auto", "auto"), ("dark", "museum-black"), ("light", "ink-paper"), ("bogus", "auto")])
def test_v2_to_v3_legacy_theme_mapping(home, legacy, theme):
    cfg = _v2_config()
    cfg["display"]["overlayTheme"] = legacy
    write_config(cfg)
    assert config_store.load()["display"]["theme"] == theme


def test_v1_goes_through_all_migrations(home):
    write_config(_v1_config())
    cfg = config_store.load()
    assert cfg["schemaVersion"] == CONFIG_SCHEMA_VERSION and cfg["display"]["theme"] in ("auto", "museum-black", "ink-paper")
    assert (home / "config-backups" / "config.pre-v2.json").exists()
    assert not (home / "config-backups" / "config.pre-v3.json").exists(), "the v1 original is the only backup needed"
    assert not (home / "config-backups" / "config.pre-v4.json").exists()
    assert not (home / "config-backups" / "config.pre-v5.json").exists()


def test_theme_and_density_validation(client, unsafe_headers):
    ok = client.post("/api/config", data=json.dumps({"display": {"theme": "deep-teal", "density": "essentials"}}), headers=unsafe_headers)
    assert ok.status_code == 200 and ok.get_json()["config"]["display"]["theme"] == "deep-teal"
    bad = client.post("/api/config", data=json.dumps({"display": {"theme": "neon", "density": "everything"}}), headers=unsafe_headers)
    assert bad.status_code == 400 and set(bad.get_json()["fields"]) == {"display.theme", "display.density"}


def test_layout_reset_action_restores_the_combined_layout(client, home, unsafe_headers):
    client.post("/api/config", data=json.dumps({"weather": {"position": "bl"}, "notes": {"overlayPosition": "tl"}}), headers=unsafe_headers)
    r = client.post("/api/actions/layout_reset", data="{}", headers=unsafe_headers)
    assert r.status_code == 200 and r.get_json()["queued"] is False
    disk = _read(home)
    for section, values in config_schema.RECOMMENDED_LAYOUT.items():
        for k, v in values.items():
            assert disk[section][k] == v
