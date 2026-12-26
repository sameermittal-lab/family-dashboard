"""Wall display: offline base page, scaling, viewing-distance type, recovery, overlays."""
import contextlib
import json
import shutil
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from bhelpers import WALL_VIEWPORTS, PageProbe, make_photos, screenshot, start_server

WALL_SIZES = dict(WALL_VIEWPORTS, **{"3840x2160-100pct": {"viewport": {"width": 3840, "height": 2160}, "device_scale_factor": 1}})

TEXT_SIZES_JS = """els => els.filter(e => e.offsetParent && getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).opacity !== '0'
    && [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()))
  .map(e => ({t: e.textContent.trim().slice(0, 30), px: parseFloat(getComputedStyle(e).fontSize) * (parseFloat(getComputedStyle(document.documentElement).zoom) || 1)}))"""


def _post(server, path, body):
    req = urllib.request.Request(server.url + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"X-FD-Request": "1", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310 (loopback test server)
        return json.loads(r.read())


def _wall(open_page, size="1920x1080"):
    page, probe = open_page("/", WALL_SIZES[size])
    page.wait_for_selector("#clock-time:not(:empty)", timeout=15000)
    page.wait_for_selector("#slide-current img", timeout=15000)
    return page, probe


@pytest.mark.parametrize("size", list(WALL_SIZES))
def test_wall_renders_offline_at_each_size(open_page, size):
    page, probe = _wall(open_page, size)
    page.wait_for_selector("#slide-current img", timeout=15000)
    page.wait_for_timeout(3500)
    screenshot(page, f"wall-{size}")
    assert probe.unexpected_errors() == []
    assert probe.external == [], "base display must not need the internet"
    fonts_ok = page.evaluate("() => document.fonts.check('300 48px Outfit')")
    assert fonts_ok
    clock = page.locator("#clock-time").bounding_box()
    vw = WALL_SIZES[size]["viewport"]["width"]
    assert clock["x"] >= 0 and clock["x"] + clock["width"] <= vw and clock["height"] > 0
    zoom = float(page.evaluate("() => document.documentElement.style.zoom || '1'"))
    expected = {"1366x768": 0.85, "1920x1080": 1.0, "3840x2160": 1.0, "3840x2160-100pct": 2.0}[size]
    assert abs(zoom - expected) < 0.01


def test_wall_text_is_readable_from_a_distance(open_page):
    page, _ = _wall(open_page)
    sizes = page.eval_on_selector_all("#slideshow-container *", TEXT_SIZES_JS)
    small = [s for s in sizes if s["px"] < 14]
    assert small == []


def test_disabled_music_loads_no_youtube_even_when_asked(open_page, server):
    page, probe = _wall(open_page)
    page.wait_for_timeout(1000)
    seq = _post(server, "/api/actions/play_music", {"videoId": "dQw4w9WgXcQ", "title": "Test"})["seq"]
    for _ in range(40):
        with urllib.request.urlopen(f"{server.url}/api/actions/status/{seq}", timeout=5) as r:  # noqa: S310 (loopback test server)
            st = json.loads(r.read())
        if st["state"] in ("done", "failed"):
            break
        page.wait_for_timeout(250)  # a Playwright wait, so the page's routed requests keep flowing
    assert st["state"] == "failed" and "turned off" in st["error"]
    page.wait_for_timeout(1500)
    assert not any("youtube" in u or "ytimg" in u for u in probe.external)
    assert page.locator("#music-widget").is_hidden() and page.locator("#btn-music").is_hidden()


def test_settings_open_as_the_phone_ui_and_close(open_page):
    page, probe = _wall(open_page)
    page.mouse.click(960, 540)
    page.click("#btn-settings")
    frame = page.frame_locator("#settings-frame")
    frame.locator("details.section").first.wait_for(timeout=10000)
    screenshot(page, "wall-settings-overlay")
    frame.locator("#embed-close").click()
    page.wait_for_selector("#settings-overlay", state="hidden")
    assert probe.unexpected_errors() == []


def test_scheduled_off_shows_clock_reason_and_wake_button(open_page, server):
    def time12(dt):
        return dt.strftime("%I:%M %p").lstrip("0")

    now = datetime.now()
    on, off = time12(now + timedelta(hours=2)), time12(now + timedelta(hours=3))
    _post(server, "/api/config", {"display": {"screenSchedule": "custom", "offMode": "clock",
                                                   "weekdayOn": on, "weekdayOff": off,
                                                   "weekendOn": on, "weekendOff": off}})
    try:
        def screen_actions(page):
            page.route("**/api/actions/screen_*", lambda route: route.fulfill(status=200, content_type="application/json", body='{"ok":true}'))

        page, probe = open_page("/", WALL_SIZES["1920x1080"], setup=screen_actions)
        page.wait_for_selector("#sleep-screen:not([hidden])", timeout=15000)
        assert "Scheduled off" in page.locator("#sleep-message").text_content()
        assert page.locator("#slideshow-container").is_hidden()
        assert page.locator(".analog-clock").get_attribute("aria-label")
        screenshot(page, "wall-scheduled-clock")
        page.click("#sleep-wake")
        page.wait_for_selector("#sleep-screen", state="hidden")
        page.wait_for_selector("#slideshow-container", state="visible")
        assert page.evaluate("() => FD.screenOn") is True
        assert probe.unexpected_errors() == []
    finally:
        _post(server, "/api/config", {"display": {"screenSchedule": "always", "offMode": "clock"}})


def test_wall_bottom_controls_show_phone_qr(open_page):
    page, probe = _wall(open_page)
    page.mouse.click(960, 540)
    page.wait_for_selector("#control-dock", state="visible")
    page.click("#btn-qr")
    page.wait_for_selector("#onboarding-card:not([hidden])", timeout=10000)
    assert page.locator("#btn-qr").get_attribute("aria-label") == "Show phone QR code"
    page.click("#onboarding-close")
    page.wait_for_selector("#onboarding-card", state="hidden")
    assert probe.unexpected_errors() == []


def test_phone_access_card_on_request(open_page, server):
    page, _ = _wall(open_page)
    _post(server, "/api/actions/show_onboarding", {"seconds": 30})
    page.wait_for_selector("#onboarding-card:not([hidden])", timeout=10000)
    assert "Phone access" in page.locator("#onboarding-text").text_content()
    screenshot(page, "wall-onboarding")


def test_phone_access_qr_when_tailscale_serve_is_ready(open_page):
    from dashboard.onboarding import qr_svg
    svg = qr_svg("https://kiosk.tail1234.ts.net/remote")
    page, probe = open_page("/", WALL_SIZES["1920x1080"])
    page.route("**/api/onboarding", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(
        {"ok": True, "remote_url": "https://kiosk.tail1234.ts.net/remote", "remote_seen": False,
         "tailscale": {"installed": True, "running": True, "serve_configured": True}})))
    page.route("**/api/onboarding/qr.svg*", lambda r: r.fulfill(status=200, content_type="image/svg+xml", body=svg))
    page.wait_for_selector("#onboarding-card:not([hidden]) #onboarding-qr:not([hidden])", timeout=15000)
    page.wait_for_timeout(2500)
    screenshot(page, "wall-onboarding-qr")
    assert page.evaluate("() => document.getElementById('onboarding-qr').naturalWidth > 0")


def test_note_html_is_shown_as_text(open_page, server):
    page, _ = _wall(open_page)
    _post(server, "/api/notes", {"text": "<img src=x onerror=alert(1)>Dinner at 7", "pinned": True})
    page.wait_for_selector("#pinned-note .pinned-notes-container .pinned-note-text:has-text('Dinner at 7')", timeout=10000)
    assert page.locator("#pinned-note img").count() == 0


def test_scan_phase_replaces_stale_offline_warning(open_page):
    page, probe = _wall(open_page)
    page.route("**/api/photos", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(
        {"photos": [], "scanning": True, "scanPhase": "enumerating", "scanProgress": 0, "scanTotal": 0,
         "error": "Photo folder is not reachable right now; showing cached photos"})))
    page.evaluate("() => loadPhotos()")
    page.wait_for_selector("#wall-status:not([hidden]):has-text('Reading photo folders')", timeout=5000)
    assert "offline" not in page.locator("#wall-status-text").text_content().lower()
    assert page.locator("#slide-current img").count() >= 1
    assert probe.unexpected_errors() == []


def test_broken_photo_is_skipped(open_page, server):
    page, probe = open_page("/", WALL_SIZES["1920x1080"])
    page.route("**/api/photo/**", lambda r: r.fulfill(status=404, body="{}", content_type="application/json"))
    page.wait_for_selector("#clock-time:not(:empty)")
    page.wait_for_timeout(2500)
    bad = page.evaluate("() => FD.badPhotos.size")
    assert bad >= 1


def test_bootstrap_retries_then_starts(open_page, server, browser):
    ctx = browser.new_context(**WALL_SIZES["1920x1080"])
    page = ctx.new_page()
    probe = PageProbe(page, server.url)
    calls = {"n": 0}

    def flaky(route):
        calls["n"] += 1
        if calls["n"] <= 2:
            route.fulfill(status=503, body='{"ok": false}', content_type="application/json")
        else:
            route.continue_()
    page.route("**/api/config", flaky)
    page.goto(server.url + "/")
    page.wait_for_selector("#clock-time:not(:empty)", timeout=20000)
    assert calls["n"] >= 3
    ctx.close()
    assert [e for e in probe.unexpected_errors() if "503" not in e] == []


def test_command_channel_failure_does_not_claim_backend_is_down(open_page):
    def break_commands(page):
        page.route("**/api/display/commands*", lambda route: route.fulfill(status=503, content_type="application/json", body='{"error":"test"}'))

    page, _ = open_page("/", WALL_SIZES["1920x1080"], setup=break_commands)
    page.wait_for_selector("#clock-time:not(:empty)", timeout=15000)
    page.wait_for_selector("#wall-status:not([hidden]):has-text('Phone controls are reconnecting')", timeout=10000)
    assert "dashboard service" not in page.locator("#wall-status-text").text_content().lower()
    assert page.evaluate("async () => (await fetch('/health/live')).ok") is True


def test_wall_recovers_after_backend_restart(browser):
    home = Path(tempfile.mkdtemp(prefix="fd-recover-"))
    make_photos(home / "photos")
    srv = start_server(home)
    ctx = browser.new_context(**WALL_SIZES["1920x1080"])
    try:
        page = ctx.new_page()
        PageProbe(page, srv.url)
        page.goto(srv.url + "/")
        page.wait_for_selector("#slide-current img", timeout=15000)
        for _ in range(60):
            if page.evaluate("() => [...document.querySelectorAll('#slide-current img')].every(i => i.complete && i.naturalWidth > 0)"):
                break
            time.sleep(0.25)
        page.wait_for_timeout(1600)
        page.evaluate("() => { window.__marker = 1; }")
        port = srv.port
        srv.stop()
        page.wait_for_selector("#wall-status:not([hidden]):has-text('Reconnecting')", timeout=30000)
        screenshot(page, "wall-reconnecting")
        assert page.locator("#slide-current img").count() >= 1, "photos stay on screen while the backend is down"
        assert page.evaluate("() => [...document.querySelectorAll('#slide-current img')].some(i => i.naturalWidth > 0)")
        time.sleep(1)
        srv = start_server(home, port=port)
        deadline = time.time() + 60
        while time.time() < deadline:
            with contextlib.suppress(Exception):  # evaluate fails while the page navigates
                if page.evaluate("() => window.__marker") is None:
                    break
            time.sleep(0.5)
        page.wait_for_selector("#clock-time:not(:empty)", timeout=15000)
        assert page.evaluate("() => window.__marker") is None, "page reloaded after the backend came back"
        page.wait_for_selector("#wall-status:not(:has-text('Reconnecting'))", timeout=15000)
    finally:
        ctx.close()
        srv.stop()
        shutil.rmtree(home, ignore_errors=True)
