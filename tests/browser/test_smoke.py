from bhelpers import PHONE, WALL_VIEWPORTS, screenshot


def test_wall_loads_offline(open_page):
    page, probe = open_page("/", WALL_VIEWPORTS["1920x1080"])
    page.wait_for_selector("#clock-time:not(:empty)", timeout=15000)
    screenshot(page, "smoke-wall-1920x1080")
    assert page.title()
    assert probe.unexpected_errors() == []
    assert probe.external == []


def test_phone_page_loads(open_page):
    page, probe = open_page("/remote", PHONE)
    page.wait_for_selector("#conn[data-state='ok']", timeout=10000)
    screenshot(page, "smoke-phone-390x844")
    assert probe.unexpected_errors() == []
    assert probe.external == []
