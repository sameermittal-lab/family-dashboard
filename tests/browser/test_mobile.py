"""Phone flows at a 390x844 phone viewport against a real server and a real wall page."""
import json
import urllib.request

from bhelpers import PHONE, WALL_VIEWPORTS, screenshot


def _api(server, path, body=None, method=None):
    req = urllib.request.Request(server.url + path, data=json.dumps(body).encode() if body is not None else None,
                                 method=method or ("POST" if body is not None else "GET"),
                                 headers={"X-FD-Request": "1", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310 (loopback test server)
        return json.loads(r.read())


def _phone(open_page, path="/remote"):
    page, probe = open_page(path, PHONE)
    page.wait_for_selector("#conn[data-state='ok']", timeout=10000)
    return page, probe


def test_phone_tabs_render_without_errors(open_page):
    page, probe = _phone(open_page)
    screenshot(page, "phone-control")
    for tab, ready in (("notes", "#note-form"), ("settings", "details.section"), ("system", "text=Health")):
        page.click(f"#nav-{tab}")
        page.wait_for_selector(ready, timeout=10000)
        screenshot(page, f"phone-{tab}")
    assert probe.unexpected_errors() == []
    assert probe.external == []


def test_phone_controls_reach_the_wall_and_are_confirmed(open_page, server):
    wall, wall_probe = open_page("/", WALL_VIEWPORTS["1920x1080"])
    wall.wait_for_selector("#clock-time:not(:empty)", timeout=15000)
    page, _ = _phone(open_page)
    page.click("button[data-action='next_photo']")
    page.wait_for_selector("#toast:has-text('Done on the wall')", timeout=15000)
    page.click("button[data-action='show_panel'][data-panel='notes']")
    page.wait_for_selector("#toast:has-text('Done on the wall')", timeout=15000)
    wall.wait_for_selector(".panel-visible", timeout=5000)
    assert wall_probe.unexpected_errors() == []


def test_phone_mirrors_live_wall_state(open_page, server):
    wall, wall_probe = open_page("/", WALL_VIEWPORTS["1920x1080"])
    wall.wait_for_selector("#clock-time:not(:empty)", timeout=15000)
    page, probe = _phone(open_page)
    page.wait_for_selector("#wall-status:has-text('Wall display is in sync')", timeout=10000)
    page.wait_for_selector("#wall-live-state:has-text('Slideshow running')")

    page.click("button[data-action='pause_slideshow']")
    page.wait_for_selector("#toast:has-text('Done on the wall')", timeout=15000)
    page.wait_for_selector("#wall-live-state:has-text('Slideshow paused')", timeout=10000)
    assert page.locator("button[data-action='pause_slideshow']").get_attribute("aria-pressed") == "true"

    page.click("button[data-action='resume_slideshow']")
    page.wait_for_selector("#toast:has-text('Done on the wall')", timeout=15000)
    page.wait_for_selector("#wall-live-state:has-text('Slideshow running')", timeout=10000)
    assert page.locator("button[data-action='resume_slideshow']").get_attribute("aria-pressed") == "true"

    page.click("button[data-action='show_panel'][data-panel='calendar']")
    page.wait_for_selector("#toast:has-text('Done on the wall')", timeout=15000)
    page.wait_for_selector("#wall-live-state:has-text('Calendar open')", timeout=10000)
    assert wall.locator("#calendar-panel").get_attribute("class").find("panel-visible") >= 0
    assert probe.unexpected_errors() == [] and wall_probe.unexpected_errors() == []


def test_every_setting_is_editable_from_the_phone(open_page, server):
    schema = _api(server, "/api/config/schema")
    page, probe = _phone(open_page)
    page.click("#nav-settings")
    page.wait_for_selector("details.section")
    cfg = _api(server, "/api/config")
    missing = []
    for section in schema["sections"]:
        for field in section["fields"]:
            if field["type"] == "secret" or field.get("readOnly"):
                continue
            node = cfg
            for part in field["key"].split("."):
                node = node.get(part) if isinstance(node, dict) else None
            if node is None and field.get("optional"):
                continue
            if page.locator(f"#f-{field['key'].replace('.', '-')}").count() != 1:
                missing.append(field["key"])
    assert missing == []
    secrets = page.locator(".field.secret").count()
    assert secrets == len([f for s in schema["sections"] for f in s["fields"] if f["type"] == "secret"])


def test_phone_saves_a_setting_and_a_write_only_key(open_page, server):
    page, probe = _phone(open_page)
    page.click("#nav-settings")
    page.click("details[data-section='weather'] > summary")
    page.fill("#f-weather-city", "Lisbon, Portugal")
    page.locator("details[data-section='weather'] .field.secret input[type=password]").fill("owm-browser-test-key-123")
    page.locator("details[data-section='weather'] .field.secret button:has-text('Save key')").click()
    page.wait_for_selector("#toast:has-text('Key saved')")
    page.wait_for_selector("details[data-section='weather'] .pill.ok:has-text('Saved')")
    page.click("details[data-section='weather'] button[type=submit]")
    page.wait_for_selector("#toast:has-text('Weather saved')")
    cfg = _api(server, "/api/config")
    assert cfg["weather"]["city"] == "Lisbon, Portugal" and cfg["_secrets"]["weather.apiKey"] is True
    assert "owm-browser-test-key-123" not in json.dumps(cfg)
    screenshot(page, "phone-settings-weather")


def test_phone_shows_validation_errors(open_page):
    page, _ = _phone(open_page)
    page.click("#nav-settings")
    page.click("details[data-section='news'] > summary")
    page.fill("details[data-section='news'] .list-editor input", "javascript:alert(1)")
    page.click("details[data-section='news'] .list-editor button:has-text('Add')")
    page.click("details[data-section='news'] button[type=submit]")
    page.wait_for_selector("[data-error-for='news.feeds']:not([hidden])")


def test_phone_notes_roundtrip(open_page):
    page, probe = _phone(open_page)
    page.click("#nav-notes")
    page.fill("#note-text", "<img src=x onerror=alert(1)> Pick up milk")
    page.click("#note-form button[type=submit]")
    page.wait_for_selector("#notes-list li.note:has-text('Pick up milk')")
    assert page.locator("#notes-list img").count() == 0
    assert probe.unexpected_errors() == []


def test_phone_system_tab_shows_health_and_logs(open_page):
    page, _ = _phone(open_page)
    page.click("#nav-system")
    page.wait_for_selector("text=Healthy", timeout=10000)
    page.click("button:has-text('View')")
    page.wait_for_selector("pre.log:not(:has-text('Loading'))")
    assert page.locator("a:has-text('Download support bundle')").get_attribute("href") == "/api/diagnostics/bundle"


def test_phone_touch_targets_and_text_size(open_page):
    page, _ = _phone(open_page)
    small_targets = page.eval_on_selector_all(
        "button, a.button, select, input:not([type=hidden]):not([type=range])",
        "els => els.filter(e => e.offsetParent).map(e => (e.closest('label') || e).getBoundingClientRect())"
        ".filter(r => r.height < 44 || r.width < 44).length")  # a control inside a label is hit through the whole label
    tiny_text = page.eval_on_selector_all(
        "body *", "els => els.filter(e => e.offsetParent && e.childNodes.length && [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()))"
                  ".filter(e => !e.closest('[aria-hidden=\"true\"]'))"  # decorative theme thumbnails
                  ".filter(e => parseFloat(getComputedStyle(e).fontSize) < 13).length")
    assert small_targets == 0 and tiny_text == 0
