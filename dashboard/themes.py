"""Display themes: the single source for the wall, the phone picker and validation.

Each theme is named by its base colours (canvas, text, accent) and light/dark
treatment. Every other token is derived here so that text stays readable over
any photo: glass opacity is raised until text reaches WCAG AA (4.5:1) against
the glass composited over the worst-case photo (white behind dark glass, black
behind light glass). tests/test_themes.py checks every theme.

static/themes.json is generated from this module (`python -m dashboard.themes`)
and a test fails if the two drift apart.
"""
import json
from pathlib import Path

# id, name, mood, scheme, canvas, text, accent
BASE = [
    ("museum-black", "Museum Black", "Dark · quiet", "dark", "#191d20", "#ffffff", "#a8b3ad"),
    ("warm-linen", "Warm Linen", "Light · warm", "light", "#e8e1d4", "#242321", "#a98158"),
    ("nordic-fog", "Nordic Fog", "Light · cool", "light", "#dce1e0", "#20282a", "#80989b"),
    ("forest-glass", "Forest Glass", "Dark · organic", "dark", "#1f302c", "#f5f2e9", "#9db29d"),
    ("midnight-blue", "Midnight Blue", "Dark · blue", "dark", "#111c2d", "#f5f7fb", "#7fa4c7"),
    ("slate-copper", "Slate Copper", "Dark · warm", "dark", "#293036", "#f4efe8", "#bc8662"),
    ("desert-dusk", "Desert Dusk", "Dark · earthy", "dark", "#4b3b34", "#fbefe4", "#d29a73"),
    ("coastal-stone", "Coastal Stone", "Light · coastal", "light", "#d9dfdf", "#203034", "#6f9eaa"),
    ("olive-studio", "Olive Studio", "Dark · olive", "dark", "#373b2d", "#f4f0df", "#b5b17a"),
    ("graphite-mono", "Graphite Mono", "Dark · monochrome", "dark", "#202124", "#f4f4f2", "#a5a5a5"),
    ("burgundy-room", "Burgundy Room", "Dark · rich", "dark", "#3c2029", "#fbf0ed", "#c78a92"),
    ("deep-teal", "Deep Teal", "Dark · teal", "dark", "#123338", "#eff8f6", "#6fa7a2"),
    ("soft-lavender", "Soft Lavender", "Light · soft", "light", "#e4e0ea", "#292632", "#998cae"),
    ("ink-paper", "Ink & Paper", "Light · editorial", "light", "#f0eee8", "#17191d", "#7d8893"),
    ("amber-cinema", "Amber Cinema", "Dark · cinematic", "dark", "#261e17", "#fff3df", "#d2a15f"),
    ("alpine-frost", "Alpine Frost", "Light · crisp", "light", "#e7ecec", "#1f2b30", "#8cabb4"),
    ("espresso", "Espresso", "Dark · brown", "dark", "#2d2521", "#f8f0e8", "#a9826e"),
    ("terracotta", "Terracotta", "Dark · clay", "dark", "#653a2e", "#fff0e7", "#d79878"),
    ("pearl-sage", "Pearl Sage", "Light · sage", "light", "#e7e9df", "#263029", "#8ea18e"),
    ("night-bloom", "Night Bloom", "Dark · plum", "dark", "#221d2b", "#fbf1ff", "#a987b2"),
    ("cloud-blue", "Cloud Blue", "Light · airy", "light", "#dfe8ed", "#1e2a31", "#819fb2"),
]

AUTO = {"id": "auto", "name": "Automatic", "mood": "Light or dark for each photo", "dark": "museum-black", "light": "nordic-fog"}
# v1/v2 display.overlayTheme -> v3 display.theme
LEGACY = {"auto": "auto", "dark": "museum-black", "light": "ink-paper"}
DEFAULT = "auto"

TEXT_MIN = 4.5       # WCAG AA, normal text
MUTED_MIN = 4.5      # muted text over glass on a mid-grey photo
MUTED_WORST_MIN = 3.0  # muted text over glass on the worst-case photo (large/secondary text)
UI_MIN = 3.0         # WCAG non-text contrast for progress bars and active states
MID_GREY = (128, 128, 128)

# CSS custom property names, in the order the wall sets them.
TOKENS = ("bg", "text", "muted", "surface", "surfaceStrong", "border", "accent", "accentText", "accentInk",
          "shade", "shadow", "panel", "panelText")


def hex_rgb(value):
    v = value.lstrip("#")
    return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))


def rgb_hex(rgb):
    return "#" + "".join(f"{max(0, min(255, round(c))):02x}" for c in rgb)


def composite(fg, alpha, bg):
    return tuple(f * alpha + b * (1 - alpha) for f, b in zip(fg, bg, strict=True))


def luminance(rgb):
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def rgba(rgb, alpha):
    r, g, b = (round(c) for c in rgb)
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


def worst_photo(scheme):
    return (255, 255, 255) if scheme == "dark" else (0, 0, 0)


def _min_alpha(start, ok):
    a = start
    while a < 0.95 and not ok(a):
        a = round(a + 0.01, 2)
    return a


def _shift_until(color, toward, ok):
    c = color
    for _ in range(40):
        if ok(c):
            return c
        c = composite(toward, 0.08, c)
    return c


def derive(tid, name, mood, scheme, canvas, text, accent):
    bg, fg, acc = hex_rgb(canvas), hex_rgb(text), hex_rgb(accent)
    worst = worst_photo(scheme)
    surface_a = _min_alpha(0.55 if scheme == "dark" else 0.62,
                           lambda a: contrast(fg, composite(bg, a, worst)) >= TEXT_MIN + 0.05)
    glass_worst = composite(bg, surface_a, worst)
    glass_mid = composite(bg, surface_a, MID_GREY)
    muted_a = _min_alpha(0.62, lambda a: contrast(composite(fg, a, glass_mid), glass_mid) >= MUTED_MIN + 0.05
                         and contrast(composite(fg, a, glass_worst), glass_worst) >= MUTED_WORST_MIN + 0.05)
    strong_a = min(0.92, round(surface_a + 0.2, 2))
    dark_ink = bg if scheme == "dark" else fg
    choices = [dark_ink, bg, fg, (0, 0, 0), (255, 255, 255)]
    accent_text = next((c for c in choices if contrast(c, acc) >= TEXT_MIN + 0.05), max(choices, key=lambda c: contrast(c, acc)))
    toward = (0, 0, 0) if scheme == "light" else (255, 255, 255)
    accent_ink = _shift_until(acc, toward, lambda c: contrast(c, glass_mid) >= UI_MIN + 0.05)
    if scheme == "dark":
        shade = rgba(composite((0, 0, 0), 0.55, bg), 0.55)
        shadow = "rgba(0, 0, 0, 0.55)"
        panel, panel_text = rgba(bg, 0.94), text
    else:
        shade = rgba(bg, 0.55)
        shadow = "rgba(255, 255, 255, 0.6)"
        panel, panel_text = rgba(fg, 0.94), canvas
    return {
        "id": tid, "name": name, "mood": mood, "scheme": scheme,
        "bg": canvas, "text": text, "muted": rgba(fg, muted_a),
        "surface": rgba(bg, surface_a), "surfaceStrong": rgba(bg, strong_a), "border": rgba(fg, 0.16 if scheme == "dark" else 0.14),
        "accent": accent, "accentText": rgb_hex(accent_text), "accentInk": rgb_hex(accent_ink),
        "shade": shade, "shadow": shadow, "panel": panel, "panelText": panel_text,
    }


THEMES = [derive(*b) for b in BASE]
BY_ID = {t["id"]: t for t in THEMES}
IDS = ("auto",) + tuple(BY_ID)


def options():
    return [["auto", AUTO["name"]]] + [[t["id"], t["name"]] for t in THEMES]


def from_legacy(value):
    return LEGACY.get(value, DEFAULT)


def document():
    return {"version": 1, "default": DEFAULT, "auto": AUTO, "tokens": list(TOKENS), "themes": THEMES}


def json_text():
    return json.dumps(document(), indent=2, ensure_ascii=False) + "\n"


JSON_PATH = Path(__file__).resolve().parent.parent / "static" / "themes.json"

if __name__ == "__main__":
    JSON_PATH.write_text(json_text(), encoding="utf-8")
    print(f"wrote {JSON_PATH} ({len(THEMES)} themes)")
