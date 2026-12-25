"""Every display theme is complete, coherent and readable over any photo."""
import json
import re

import pytest

from dashboard import config_schema, themes

RGBA = re.compile(r"^rgba\((\d+), (\d+), (\d+), (0(?:\.\d+)?|1(?:\.0+)?)\)$")
HEX = re.compile(r"^#[0-9a-f]{6}$")
EXPECTED_NAMES = ["Museum Black", "Warm Linen", "Nordic Fog", "Forest Glass", "Midnight Blue", "Slate Copper", "Desert Dusk",
                  "Coastal Stone", "Olive Studio", "Graphite Mono", "Burgundy Room", "Deep Teal", "Soft Lavender", "Ink & Paper",
                  "Amber Cinema", "Alpine Frost", "Espresso", "Terracotta", "Pearl Sage", "Night Bloom", "Cloud Blue"]


def color(value):
    if HEX.match(value):
        return themes.hex_rgb(value), 1.0
    m = RGBA.match(value)
    assert m, f"not a colour: {value}"
    return tuple(int(m.group(i)) for i in (1, 2, 3)), float(m.group(4))


def over(token, backdrop):
    rgb, a = color(token)
    return themes.composite(rgb, a, backdrop)


def test_all_named_themes_exist_in_order():
    assert [t["name"] for t in themes.THEMES] == EXPECTED_NAMES
    assert len({t["id"] for t in themes.THEMES}) == 21


@pytest.mark.parametrize("theme", themes.THEMES, ids=lambda t: t["id"])
def test_tokens_complete_and_valid(theme):
    assert set(themes.TOKENS) <= set(theme)
    for token in themes.TOKENS:
        color(theme[token])
    assert theme["scheme"] in ("dark", "light") and theme["mood"].lower().startswith(theme["scheme"])
    bg_l, text_l = themes.luminance(color(theme["bg"])[0]), themes.luminance(color(theme["text"])[0])
    assert (bg_l < text_l) if theme["scheme"] == "dark" else (bg_l > text_l)


@pytest.mark.parametrize("theme", themes.THEMES, ids=lambda t: t["id"])
def test_text_contrast_over_any_photo(theme):
    text = color(theme["text"])[0]
    worst = themes.worst_photo(theme["scheme"])
    for backdrop in (worst, themes.MID_GREY, (0, 0, 0), (255, 255, 255)):
        glass = over(theme["surface"], backdrop)
        assert themes.contrast(text, glass) >= 4.5, (theme["id"], backdrop)
        ticker = over(theme["surfaceStrong"], backdrop)
        assert themes.contrast(text, ticker) >= 4.5, (theme["id"], "ticker", backdrop)
    glass_mid = over(theme["surface"], themes.MID_GREY)
    assert themes.contrast(over(theme["muted"], glass_mid), glass_mid) >= 4.5
    glass_worst = over(theme["surface"], worst)
    assert themes.contrast(over(theme["muted"], glass_worst), glass_worst) >= 3.0


@pytest.mark.parametrize("theme", themes.THEMES, ids=lambda t: t["id"])
def test_accent_and_on_photo_text(theme):
    assert themes.contrast(color(theme["accentText"])[0], color(theme["accent"])[0]) >= 4.5
    glass_mid = over(theme["surface"], themes.MID_GREY)
    assert themes.contrast(color(theme["accentInk"])[0], glass_mid) >= 3.0
    shaded = over(theme["shade"], themes.MID_GREY)
    assert themes.contrast(color(theme["text"])[0], shaded) >= 4.5, "clock and date sit on the shaded photo edge"
    panel = over(theme["panel"], (0, 0, 0))
    assert themes.contrast(color(theme["panelText"])[0], panel) >= 7


def test_json_is_generated_from_the_module():
    assert themes.JSON_PATH.read_text(encoding="utf-8") == themes.json_text()
    doc = json.loads(themes.JSON_PATH.read_text(encoding="utf-8"))
    assert doc["auto"]["dark"] in themes.BY_ID and doc["auto"]["light"] in themes.BY_ID
    assert themes.BY_ID[doc["auto"]["light"]]["scheme"] == "light" and themes.BY_ID[doc["auto"]["dark"]]["scheme"] == "dark"


def test_schema_offers_every_theme_and_legacy_values_map():
    field = config_schema.FIELDS["display.theme"]
    assert [o[0] for o in field["options"]] == list(themes.IDS)
    assert {themes.from_legacy(v) for v in ("auto", "light", "dark")} <= set(themes.IDS)
    assert themes.from_legacy("something-else") == "auto"
