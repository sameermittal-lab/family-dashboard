"""Combined ambient layout: every widget at once without overlap at 1366x768, 1920x1080 and 4K,
density and widget visibility from the phone, and themes that reach every widget."""
import json
import urllib.request

import pytest
from bhelpers import PHONE, WALL_VIEWPORTS, screenshot
from fixtures import wait_for, widget_routes, youtube_routes

from dashboard import themes

SIZES = dict(WALL_VIEWPORTS, **{"3840x2160-100pct": {"viewport": {"width": 3840, "height": 2160}, "device_scale_factor": 1}})
WIDGETS = ["#clock-overlay", "#weather-widget", "#commute-widget", "#calendar-widget", "#pinned-note", "#music-widget", "#news-ticker"]
RECTS_JS = """sels => sels.map(s => { const e = document.querySelector(s); if (!e || getComputedStyle(e).display === 'none' || !e.offsetParent && s !== '#news-ticker') return null;
  const r = e.getBoundingClientRect();  // already in zoomed (device-independent) pixels
  return {sel: s, x: r.left, y: r.top, w: r.width, h: r.height}; })"""


def _post(server, path, body):
    req = urllib.request.Request(server.url + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"X-FD-Request": "1", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310 (loopback test server)
        return json.loads(r.read())


def _setup(page):
    widget_routes(page)
    youtube_routes(page)


def _full_wall(open_page, full_server, size="1920x1080"):
    page, probe = open_page("/", SIZES[size], base=full_server.url, setup=_setup)
    for sel in ("#slide-current img", "#weather-widget .weather-temp-big", "#commute-widget .commute-item", "#calendar-widget .cw-event",
                "#pinned-note .pinned-note-item", "#music-widget", "#news-ticker .ticker-item"):
        page.wait_for_selector(sel, timeout=15000)
    page.wait_for_timeout(1200)
    return page, probe


def _overlaps(rects):
    out = []
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            if a["x"] < b["x"] + b["w"] - 1 and b["x"] < a["x"] + a["w"] - 1 and a["y"] < b["y"] + b["h"] - 1 and b["y"] < a["y"] + a["h"] - 1:
                out.append((a["sel"], b["sel"]))
    return out


@pytest.mark.parametrize("size", list(SIZES))
def test_all_widgets_at_once_without_overlap(open_page, full_server, size):
    page, probe = _full_wall(open_page, full_server, size)
    vw, vh = SIZES[size]["viewport"]["width"], SIZES[size]["viewport"]["height"]
    rects = [r for r in page.evaluate(RECTS_JS, WIDGETS) if r]
    assert {r["sel"] for r in rects} == set(WIDGETS), "every widget is on screen together"
    assert _overlaps(rects) == []
    for r in rects:
        assert r["x"] >= -1 and r["y"] >= -1 and r["x"] + r["w"] <= vw + 1 and r["y"] + r["h"] <= vh + 1, r
    right = [r for r in rects if r["sel"] in ("#weather-widget", "#commute-widget", "#pinned-note", "#music-widget")]
    assert max(r["w"] for r in right) - min(r["w"] for r in right) <= 1, "the right stack has one width and one edge"
    clipped = page.evaluate("""() => [...document.querySelectorAll('.region')].filter(r => r.scrollHeight > r.clientHeight + 2).map(r => r.id)""")
    assert clipped == [], "no region had to cut a widget off"
    screenshot(page, f"wall-combined-{size}")
    page.mouse.click(vw // 2, vh // 2)
    page.wait_for_selector("#control-dock", state="visible")
    page.wait_for_timeout(500)
    with_dock = [r for r in page.evaluate(RECTS_JS, WIDGETS + ["#control-dock"]) if r]
    assert [o for o in _overlaps(with_dock) if "#control-dock" in o] == [], "touch controls fit between the widgets"
    assert probe.unexpected_errors() == []
    assert [u for u in probe.external if "youtube" not in u and "ytimg" not in u] == []


def test_widget_positions_are_still_configurable(open_page, full_server):
    page, _ = _full_wall(open_page, full_server)
    _post(full_server, "/api/config", {"weather": {"position": "bl"}, "calendar": {"widgetPosition": "tr"}})
    try:
        page.wait_for_selector("#region-bl #weather-widget", timeout=10000)
        page.wait_for_selector("#region-tr #calendar-widget", timeout=10000)
        assert _overlaps([r for r in page.evaluate(RECTS_JS, WIDGETS) if r]) == []
    finally:
        _post(full_server, "/api/actions/layout_reset", {})
    page.wait_for_selector("#region-tr #weather-widget", timeout=10000)


def test_phone_sets_density_and_widget_visibility(open_page, full_server):
    wall, _ = _full_wall(open_page, full_server)
    phone, probe = open_page("/remote", PHONE, base=full_server.url)
    phone.wait_for_selector("#display-root .seg button")
    screenshot(phone, "phone-display")
    try:
        phone.click(".seg button[data-density='essentials']")
        wait_for(lambda: wall.evaluate("() => document.documentElement.dataset.density") == "essentials", page=wall)
        assert wall.locator("#calendar-widget").is_hidden() and wall.locator("#music-widget").is_hidden()
        assert wall.locator("#weather-widget").is_visible() and wall.locator("#clock-overlay").is_visible()
        screenshot(wall, "wall-density-essentials")
        phone.click(".seg button[data-density='photos']")
        wait_for(lambda: wall.evaluate("() => document.documentElement.dataset.density") == "photos", page=wall)
        assert wall.locator("#weather-widget").is_hidden() and wall.locator("#news-ticker").is_hidden()
        assert wall.locator("#clock-overlay").is_visible()
        screenshot(wall, "wall-density-photos")
        phone.click(".seg button[data-density='all']")
        wait_for(lambda: wall.evaluate("() => document.documentElement.dataset.density") == "all", page=wall)
        phone.click("#display-root details.widgets > summary")
        phone.click("label[for='w-weather-show']")
        wait_for(lambda: wall.locator("#weather-widget").is_hidden(), page=wall)
        phone.click("label[for='w-weather-show']")
        wait_for(lambda: wall.locator("#weather-widget").is_visible(), page=wall)
        assert json.loads(urllib.request.urlopen(full_server.url + "/api/config").read())["display"]["density"] == "all"  # noqa: S310
    finally:
        _post(full_server, "/api/config", {"display": {"density": "all"}, "weather": {"show": True}})
    assert probe.unexpected_errors() == []


def test_phone_controls_photo_shade_strength(open_page, full_server):
    wall, _ = _full_wall(open_page, full_server)
    phone, probe = open_page("/remote", PHONE, base=full_server.url)
    phone.click("#nav-settings")
    phone.click("details[data-section='display'] > summary")
    slider = phone.locator("#f-display-photoShade")
    assert slider.count() == 1
    try:
        slider.evaluate("e => { e.value = '12'; e.dispatchEvent(new Event('input', {bubbles:true})); }")
        phone.click("details[data-section='display'] button[type=submit]")
        phone.wait_for_selector("#toast:has-text('Display and schedule saved')")
        wait_for(lambda: wall.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--fd-photo-shade-opacity').trim()") == "0.12", page=wall)
        assert json.loads(urllib.request.urlopen(full_server.url + "/api/config").read())["display"]["photoShade"] == 12  # noqa: S310
    finally:
        _post(full_server, "/api/config", {"display": {"photoShade": 45}})
    assert probe.unexpected_errors() == []


def test_news_refresh_does_not_restart_scroll_and_speed_is_independent(open_page, full_server):
    wall, _ = _full_wall(open_page, full_server)
    ticker = wall.locator("#ticker-content")
    _post(full_server, "/api/config", {"news": {"speed": 50}})
    wait_for(lambda: wall.evaluate("() => config.news.speed") == 50, page=wall)
    ticker.evaluate("e => { e.dataset.keep = 'same-node'; }")
    before = float(ticker.evaluate("e => parseFloat(getComputedStyle(e).animationDuration)"))
    try:
        _post(full_server, "/api/config", {"news": {"refreshInterval": 5}})
        wait_for(lambda: wall.evaluate("() => config.news.refreshInterval") == 5, page=wall)
        wall.wait_for_timeout(1000)
        assert ticker.get_attribute("data-keep") == "same-node", "unchanged headlines must not rebuild the ticker"
        after_refresh = float(ticker.evaluate("e => parseFloat(getComputedStyle(e).animationDuration)"))
        assert after_refresh == before, "RSS refresh cadence must not affect scroll speed"

        _post(full_server, "/api/config", {"news": {"speed": 300}})
        wait_for(lambda: wall.evaluate("() => config.news.speed") == 300, page=wall)
        faster = float(ticker.evaluate("e => parseFloat(getComputedStyle(e).animationDuration)"))
        assert faster < before and ticker.get_attribute("data-keep") == "same-node"
    finally:
        _post(full_server, "/api/config", {"news": {"refreshInterval": 15, "speed": 150}})


def test_all_news_visual_settings_apply_live(open_page, full_server):
    wall, probe = _full_wall(open_page, full_server)
    ticker = wall.locator("#news-ticker")
    content = wall.locator("#ticker-content")
    try:
        _post(full_server, "/api/config", {"news": {"show": True, "style": "ticker", "position": "top",
                                                            "height": 80, "fontSize": 30, "speed": 75, "font": "Lora"}})
        wait_for(lambda: wall.evaluate("() => config.news.height") == 80, page=wall)
        wait_for(lambda: abs(ticker.bounding_box()["height"] - 80) < 1, page=wall)
        assert wall.evaluate("() => getComputedStyle(document.getElementById('news-ticker')).top") == "0px"
        assert wall.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--fd-top-bar').trim()") == "80px"
        assert wall.evaluate("() => getComputedStyle(document.querySelector('#news-ticker .ticker-item')).fontSize") == "30px"
        assert "Lora" in wall.evaluate("() => getComputedStyle(document.getElementById('news-ticker')).fontFamily")
        copy_count, copy_width, track_width = wall.evaluate("() => { const track=document.querySelector('#news-ticker .ticker-track'); const copies=[...document.querySelectorAll('#ticker-content .ticker-copy')]; return [copies.length, copies[0].getBoundingClientRect().width, track.clientWidth]; }")
        assert copy_count == 2 and copy_width >= track_width, "a short article set must not duplicate within one visible track"
        assert wall.locator("#ticker-content .ticker-copy").nth(1).get_attribute("aria-hidden") == "true"
        half_width, duration = wall.evaluate("() => { const e=document.getElementById('ticker-content'); return [e.scrollWidth/2, parseFloat(getComputedStyle(e).animationDuration)]; }")
        assert abs(half_width / duration - 75) < 2, "scroll-speed setting must map to pixels per second"
        midpoint = wall.evaluate("""() => {
            const e = document.getElementById('ticker-content');
            const animation = e.getAnimations()[0];
            const durationMs = parseFloat(getComputedStyle(e).animationDuration) * 1000;
            animation.pause();
            animation.currentTime = durationMs / 2;
            const x = new DOMMatrixReadOnly(getComputedStyle(e).transform).m41;
            animation.play();
            return x;
        }""")
        assert abs(midpoint + half_width / 2) < 3, "one loop must traverse every headline before rewinding"
        x1 = content.bounding_box()["x"]
        wall.wait_for_timeout(400)
        assert content.bounding_box()["x"] < x1 - 10, "ticker must visibly move"
        screenshot(wall, "wall-news-settings")

        _post(full_server, "/api/config", {"news": {"style": "cards"}})
        wait_for(lambda: wall.locator("#news-cards").is_visible(), page=wall)
        assert ticker.is_hidden()
        _post(full_server, "/api/config", {"news": {"show": False}})
        wait_for(lambda: ticker.is_hidden() and wall.locator("#news-cards").is_hidden(), page=wall)
    finally:
        _post(full_server, "/api/config", {"news": {"show": True, "style": "ticker", "position": "bottom",
                                                            "height": 52, "fontSize": 20, "speed": 150, "font": "Outfit"}})
    assert probe.unexpected_errors() == []


def test_news_speed_overrides_os_reduced_motion(open_page, full_server):
    def setup(page):
        _setup(page)
        page.emulate_media(reduced_motion="reduce")

    wall, probe = open_page("/", SIZES["1920x1080"], base=full_server.url, setup=setup)
    wall.wait_for_selector("#news-ticker .ticker-item", timeout=15000)
    try:
        _post(full_server, "/api/config", {"news": {"speed": 1000}})
        wait_for(lambda: wall.evaluate("() => config.news.speed") == 1000, page=wall)
        half_width, duration = wall.evaluate("() => { const e=document.getElementById('ticker-content'); return [e.scrollWidth/2, parseFloat(getComputedStyle(e).animationDuration)]; }")
        assert duration < 120, "the OS reduced-motion fallback must not override an explicit dashboard speed"
        assert abs(half_width / duration - 1000) < 5
    finally:
        _post(full_server, "/api/config", {"news": {"speed": 150}})
    assert probe.unexpected_errors() == []


def test_phone_scales_compact_music_widget(open_page, full_server):
    wall, _ = _full_wall(open_page, full_server)
    phone, probe = open_page("/remote", PHONE, base=full_server.url)
    phone.click("#nav-settings")
    phone.click("details[data-section='music'] > summary")
    slider = phone.locator("#f-music-scale")
    assert slider.count() == 1
    original_width = wall.locator("#music-widget").bounding_box()["width"]
    try:
        slider.evaluate("e => { e.value = '65'; e.dispatchEvent(new Event('input', {bubbles:true})); }")
        phone.click("details[data-section='music'] button[type=submit]")
        phone.wait_for_selector("#toast:has-text('Music saved')")
        wait_for(lambda: wall.evaluate("() => getComputedStyle(document.getElementById('music-widget')).zoom") == "0.65", page=wall)
        assert wall.locator("#music-widget").bounding_box()["width"] < original_width * 0.75
        assert json.loads(urllib.request.urlopen(full_server.url + "/api/config").read())["music"]["scale"] == 65  # noqa: S310
    finally:
        _post(full_server, "/api/config", {"music": {"scale": 100}})
    assert probe.unexpected_errors() == []


def test_zero_photo_effect_values_are_not_replaced_by_defaults(open_page, full_server):
    wall, _ = _full_wall(open_page, full_server)
    try:
        _post(full_server, "/api/config", {"effects": {"blur": 0, "seam": 0}})
        wait_for(lambda: wall.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--fx-seam').trim()") == "0px", page=wall)
        assert wall.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--fx-blur').trim()") == "0px"
    finally:
        _post(full_server, "/api/config", {"effects": {"blur": 60, "seam": 60}})


def test_every_theme_reaches_every_widget(open_page, full_server):
    page, _ = _full_wall(open_page, full_server)
    js = """id => { FD.applyTheme(id); const c = s => getComputedStyle(document.querySelector(s));
      return {weather: c('#weather-widget .weather-temp-big').color, music: c('#music-widget .music-title').color,
              ticker: c('#news-ticker .ticker-item').color, label: c('#news-ticker .ticker-label').backgroundColor,
              calendar: c('#calendar-widget .cw-title').color, note: c('#pinned-note .pinned-note-text').color,
              clock: c('#clock-overlay').color, scheme: document.documentElement.dataset.scheme}; }"""
    page.add_style_tag(content="* { transition: none !important; }")  # read final colours, not mid-fade
    for theme in themes.THEMES:
        got = page.evaluate(js, theme["id"])
        text = "rgb({}, {}, {})".format(*themes.hex_rgb(theme["text"]))
        accent = "rgb({}, {}, {})".format(*themes.hex_rgb(theme["accent"]))
        for key in ("weather", "music", "ticker", "calendar", "note", "clock"):
            assert got[key] == text, (theme["id"], key, got[key])
        assert got["label"] == accent and got["scheme"] == theme["scheme"], theme["id"]
    for theme_id in ("warm-linen", "forest-glass", "ink-paper", "terracotta", "midnight-blue", "soft-lavender"):
        page.evaluate("id => FD.applyTheme(id)", theme_id)
        page.wait_for_timeout(700)
        screenshot(page, f"wall-theme-{theme_id}")
    page.evaluate("() => FD.applyTheme(config.display.theme)")


def test_phone_theme_picker_previews_and_persists(open_page, full_server):
    wall, _ = _full_wall(open_page, full_server)
    phone, probe = open_page("/remote", PHONE, base=full_server.url)
    phone.click("#theme-open")
    phone.wait_for_selector("#sheet .theme-card[data-theme='deep-teal']")
    assert phone.locator("#sheet .theme-card").count() == len(themes.THEMES) + 1
    try:
        phone.click("#sheet .theme-card[data-theme='deep-teal']")
        wait_for(lambda: wall.evaluate("() => document.documentElement.dataset.theme") == "deep-teal", page=wall)
        assert wall.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--fd-accent').trim()") == themes.BY_ID["deep-teal"]["accent"]
        assert phone.locator("#sheet .theme-card[data-theme='deep-teal']").get_attribute("aria-checked") == "true"
        screenshot(phone, "phone-theme-picker")
        cfg = json.loads(urllib.request.urlopen(full_server.url + "/api/config").read())  # noqa: S310
        assert cfg["display"]["theme"] == "deep-teal"
        wall.reload()
        wall.wait_for_selector("#clock-time:not(:empty)")
        wait_for(lambda: wall.evaluate("() => document.documentElement.dataset.resolvedTheme") == "deep-teal", page=wall)
        phone.click("#sheet .theme-card[data-theme='auto']")
        wait_for(lambda: wall.evaluate("() => document.documentElement.dataset.theme") == "auto", page=wall)
        assert wall.evaluate("() => document.documentElement.dataset.resolvedTheme") in ("museum-black", "nordic-fog")
    finally:
        _post(full_server, "/api/config", {"display": {"theme": "auto"}})
    assert probe.unexpected_errors() == []
