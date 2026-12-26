"""Compact YouTube Music on the wall and the phone, with an offline YouTube test double.

Wall: search through the on-screen keyboard, select, previous / play-pause / next, mute, volume.
Phone: search with the phone keyboard, select, and every control, each verified on the wall's
player and reported back to the phone."""
import json
import urllib.request

from bhelpers import PHONE, WALL_VIEWPORTS, screenshot
from fixtures import TRACKS, wait_for, widget_routes, youtube_routes


def _setup(page):
    widget_routes(page)
    youtube_routes(page)


def _yt(page, expr):
    return page.evaluate(f"() => window.__fakeYT ? window.__fakeYT.{expr} : null")


def _wall(open_page, full_server):
    page, probe = open_page("/", WALL_VIEWPORTS["1920x1080"], base=full_server.url, setup=_setup)
    page.wait_for_selector("#music-widget", state="visible", timeout=15000)
    wait_for(lambda: page.evaluate("() => !!window.__fakeYT && ytReady"), page=page)
    return page, probe


def _type_on_wall_keyboard(page, text):
    for ch in text:
        page.click(f"#vkb .vkb-key[data-key='{ch}']")


def test_wall_search_with_on_screen_keyboard_and_controls(open_page, full_server):
    page, probe = _wall(open_page, full_server)
    page.click("#music-expand-btn")
    page.wait_for_selector("#music-panel.panel-visible")
    page.click("#music-search-input")
    page.wait_for_selector("#vkb-overlay", state="visible")
    assert page.locator("#vkb-overlay .vkb-emoji-row").is_hidden(), "no emoji row for a song search"
    _type_on_wall_keyboard(page, "beau")
    page.wait_for_selector("#music-search-results .music-result-item:has-text('Beautiful Day')", timeout=8000)
    screenshot(page, "wall-music-search-keyboard")
    page.click("#music-search-results .music-result-item:has-text('Beautiful Day')")
    wait_for(lambda: _yt(page, "videoId") == "vid00000002", page=page)
    page.wait_for_selector("#music-search-history .music-history-query:has-text('beau')", timeout=10000)
    assert page.locator("#vkb-overlay").is_hidden(), "choosing a song closes the keyboard"
    page.wait_for_selector("#music-title-display:has-text('Beautiful Day')")
    assert page.locator("#music-artist-display").text_content() == "U2"
    page.click("#btn-close-music")
    page.mouse.click(960, 540)

    page.click("#music-play-btn")
    wait_for(lambda: _yt(page, "state") == 2, page=page)
    assert page.locator("#music-play-btn").get_attribute("aria-label") == "Play"
    page.click("#music-play-btn")
    wait_for(lambda: _yt(page, "state") == 1, page=page)
    page.click("#music-mute-btn")
    wait_for(lambda: _yt(page, "muted") is True, page=page)
    assert page.locator("#music-mute-btn").get_attribute("aria-pressed") == "true"
    page.click("#music-mute-btn")
    wait_for(lambda: _yt(page, "muted") is False, page=page)
    page.fill("#music-volume", "30")
    wait_for(lambda: _yt(page, "volume") == 30, page=page)
    page.click("#music-next-btn")
    wait_for(lambda: _yt(page, "videoId") != "vid00000002", page=page)
    page.click("#music-prev-btn")
    wait_for(lambda: _yt(page, "videoId") == "vid00000002", page=page)
    page.wait_for_timeout(1200)
    assert page.locator("#music-time-display").text_content().endswith("/ 3:35")
    assert page.locator("#music-art-display img").count() == 1
    page.click("#music-expand-btn")
    page.wait_for_selector("#music-queue .music-queue-item.current:has-text('Beautiful Day')")
    screenshot(page, "wall-music-panel")
    assert probe.unexpected_errors() == []


def test_unembeddable_results_are_skipped_instead_of_sticking(open_page, full_server):
    page, probe = _wall(open_page, full_server)
    page.evaluate("tracks => Music.play({...tracks[0], queue: tracks})", TRACKS[:3])
    wait_for(lambda: _yt(page, "videoId") == TRACKS[0]["videoId"], page=page)

    page.evaluate("() => window.__fakeYT.fail(150)")
    wait_for(lambda: _yt(page, "videoId") == TRACKS[1]["videoId"], page=page)
    page.wait_for_selector(f"#music-title-display:has-text('{TRACKS[1]['title']}')")

    page.evaluate("() => window.__fakeYT.fail(101)")
    wait_for(lambda: _yt(page, "videoId") == TRACKS[2]["videoId"], page=page)
    page.evaluate("() => window.__fakeYT.fail(150)")
    page.wait_for_selector("#music-title-display:has-text('Nothing playing')")
    page.wait_for_selector("#music-artist-display:has-text('None of these results can be played here')")
    assert probe.unexpected_errors() == []


def test_phone_controls_the_wall_player(open_page, full_server):
    wall, _ = _wall(open_page, full_server)
    phone, probe = open_page("/remote", PHONE, base=full_server.url, setup=youtube_routes)
    phone.wait_for_selector("#pm-q")
    phone.fill("#pm-q", "coldplay")
    phone.click("#music-root form button[type=submit]")
    phone.wait_for_selector("#pm-results .track:has-text('Paradise')")
    phone.click("#pm-results .track:has-text('Paradise')")
    wait_for(lambda: _yt(wall, "videoId") == "vid00000003", page=wall)
    phone.wait_for_selector("#pm-history .history-query:has-text('coldplay')", timeout=10000)
    wall.wait_for_selector("#music-title-display:has-text('Paradise')")
    phone.wait_for_selector("#pm-title:has-text('Paradise')", timeout=10000)
    phone.wait_for_selector("#pm-queue .track", timeout=10000)

    phone.click("#pm-play")
    wait_for(lambda: _yt(wall, "state") == 2, page=wall)
    phone.wait_for_selector("#pm-play[aria-label='Play music']", timeout=10000)
    phone.click("#pm-play")
    wait_for(lambda: _yt(wall, "state") == 1, page=wall)

    phone.click("#pm-next")
    wait_for(lambda: _yt(wall, "videoId") not in (None, "vid00000003"), page=wall)
    nxt = _yt(wall, "videoId")
    phone.wait_for_selector(f"#pm-title:has-text('{[t for t in TRACKS if t['videoId'] == nxt][0]['title']}')", timeout=10000)
    phone.click("#pm-prev")
    wait_for(lambda: _yt(wall, "videoId") == "vid00000003", page=wall)

    phone.click("#pm-mute")
    wait_for(lambda: _yt(wall, "muted") is True, page=wall)
    phone.wait_for_selector("#pm-mute[aria-pressed='true']", timeout=10000)
    assert wall.locator("#music-mute-btn").get_attribute("aria-pressed") == "true"
    phone.click("#pm-mute")
    wait_for(lambda: _yt(wall, "muted") is False, page=wall)

    phone.fill("#pm-volume", "25")
    wait_for(lambda: _yt(wall, "volume") == 25, page=wall)
    wait_for(lambda: wall.evaluate("() => document.getElementById('music-volume').value") == "25", page=wall)

    phone.locator("#pm-queue .track").nth(0).click()
    wait_for(lambda: _yt(wall, "videoId") == "vid00000001", page=wall)
    phone.wait_for_timeout(1500)
    phone.evaluate("() => document.getElementById('music-root').scrollIntoView({block: 'start'})")
    screenshot(phone, "phone-music")
    state = json.loads(urllib.request.urlopen(full_server.url + "/api/display/music").read())["state"]  # noqa: S310
    assert state["current"]["videoId"] == "vid00000001" and state["volume"] == 25 and state["playing"] is True
    assert probe.unexpected_errors() == []


def test_phone_turns_music_on_and_off(open_page, full_server):
    phone, _ = open_page("/remote", PHONE, base=full_server.url)
    phone.wait_for_selector("#pm-q")
    req = urllib.request.Request(full_server.url + "/api/config", data=json.dumps({"music": {"show": False}}).encode(), method="POST",
                                 headers={"X-FD-Request": "1", "Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=10).close()  # noqa: S310
    try:
        phone.reload()
        phone.wait_for_selector("#pm-enable")
        phone.click("#pm-enable")
        phone.wait_for_selector("#pm-q", timeout=10000)
        cfg = json.loads(urllib.request.urlopen(full_server.url + "/api/config").read())  # noqa: S310
        assert cfg["music"]["show"] is True
    finally:
        req = urllib.request.Request(full_server.url + "/api/config", data=json.dumps({"music": {"show": True}}).encode(), method="POST",
                                     headers={"X-FD-Request": "1", "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10).close()  # noqa: S310
