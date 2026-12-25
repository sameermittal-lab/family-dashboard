"""Playwright fixtures: a real app server (waitress, offline) plus wall and phone pages.

Run: python -m playwright install chromium   (once)
     pytest tests/browser
Screenshots land in artifacts/screenshots/.
"""
import shutil
import tempfile
from pathlib import Path

import pytest
from bhelpers import WALL_VIEWPORTS, PageProbe, make_photos, start_server

@pytest.fixture(scope="session")
def server():
    home = Path(tempfile.mkdtemp(prefix="fd-browser-home-"))
    make_photos(home / "photos")
    srv = start_server(home)
    yield srv
    srv.stop()
    shutil.rmtree(home, ignore_errors=True)


@pytest.fixture(scope="session")
def full_server():
    """A server whose config turns on every widget (music, calendar, two commute routes) with a pinned note."""
    import json
    import urllib.request

    from fixtures import FULL_CONFIG
    home = Path(tempfile.mkdtemp(prefix="fd-full-home-"))
    make_photos(home / "photos")
    srv = start_server(home, FULL_CONFIG)
    req = urllib.request.Request(srv.url + "/api/notes", method="POST", headers={"X-FD-Request": "1", "Content-Type": "application/json"},
                                 data=json.dumps({"text": "Package is in the side entry. Please bring it in before dinner.", "author": "Sameer",
                                                  "pinned": True}).encode())
    urllib.request.urlopen(req, timeout=10).close()  # noqa: S310 (loopback test server)
    yield srv
    srv.stop()
    shutil.rmtree(home, ignore_errors=True)


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def open_page(browser, server):
    contexts = []

    def _open(path="/", device=None, base=None, setup=None):
        base = base or server.url
        ctx = browser.new_context(**(device or WALL_VIEWPORTS["1920x1080"]))
        contexts.append(ctx)
        page = ctx.new_page()
        probe = PageProbe(page, base)
        if setup:
            setup(page)  # routes registered after the probe take precedence over it
        page.goto(base + path, wait_until="domcontentloaded")
        return page, probe

    yield _open
    for ctx in contexts:
        ctx.close()



def pytest_collection_modifyitems(config, items):
    for item in items:
        if "tests/browser/" in str(item.fspath).replace("\\", "/"):
            item.add_marker(pytest.mark.browser)
