from bhelpers import PHONE, WALL_VIEWPORTS, screenshot


def test_wall_loads_offline(open_page):
    page, probe = open_page("/", WALL_VIEWPORTS["1920x1080"])
    page.wait_for_function("document.getElementById('clock-time').textContent.length > 0", timeout=15000)
    screenshot(page, "smoke-wall-1920x1080")
    assert page.title()


def test_phone_page_loads(open_page):
    page, probe = open_page("/remote", PHONE)
    page.wait_for_load_state("domcontentloaded")
    screenshot(page, "smoke-phone-390x844")
    assert page.title()
