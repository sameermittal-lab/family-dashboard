import time

import pytest
import requests
from fakes import FakeResponse, rss
from fdtest import example_config, write_config

from dashboard import config_store, feeds, gcal, telemetry

WEATHER = {"current_weather": {"temperature": 51, "weathercode": 3, "windspeed": 4}, "daily": {"time": ["2026-12-25"]}}


def _route(monkeypatch, table):
    calls = []

    def fake_get(url, params=None, **kw):
        calls.append((url, kw))
        for prefix, resp in table.items():
            if url.startswith(prefix):
                if isinstance(resp, Exception):
                    raise resp
                return resp() if callable(resp) else resp
        raise requests.ConnectionError("unexpected url")
    monkeypatch.setattr(feeds.requests, "get", fake_get)
    return calls


def test_weather_offline_without_cache_returns_error_not_500(client):
    r = client.get("/api/weather")
    assert r.status_code == 200
    body = r.get_json()
    assert body["error"] and body["stale"] is True
    assert telemetry.snapshot()["geocoding"]["ok"] is False


def test_weather_failure_serves_last_known_data_as_stale(client, monkeypatch):
    calls = _route(monkeypatch, {"https://geocoding-api": FakeResponse(payload={"results": [{"latitude": 1, "longitude": 2}]}),
                                 "https://api.open-meteo.com": FakeResponse(payload=WEATHER)})
    ok = client.get("/api/weather").get_json()
    assert ok["current_weather"]["temperature"] == 51 and ok["_status"]["stale"] is False
    assert all(kw.get("timeout") for _, kw in calls)
    _route(monkeypatch, {"https://api.open-meteo.com": requests.Timeout("slow")})
    stale = client.get("/api/weather?force=true").get_json()
    assert stale["current_weather"]["temperature"] == 51 and stale["_status"]["stale"] is True
    assert stale["_status"]["error"] == "Timeout"


def test_news_titles_are_plain_text_and_links_safe(home, monkeypatch):
    now = time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())
    body = rss([("&lt;img src=x onerror=alert(1)&gt;Rates &amp; <b>bonds</b>", "javascript:alert(1)", now),
                ("Plain headline", "https://news.test/a", now)])
    _route(monkeypatch, {"https://feed.test": FakeResponse(body=body)})
    articles = feeds.fetch_news(["https://feed.test/rss"])
    titles = {a["title"] for a in articles}
    assert "<" not in "".join(titles) and "Rates & bonds" in "".join(titles)
    assert {a["link"] for a in articles} == {"", "https://news.test/a"}


@pytest.mark.parametrize(("url", "feed_title", "expected"), [
    ("https://feeds.bbci.co.uk/news/world/rss.xml", "BBC News", "BBC World"),
    ("https://feeds.npr.org/1001/rss.xml", "NPR Topics: News", "NPR News"),
    ("https://www.seattletimes.com/feed/", "The Seattle Times The Seattle Times", "Seattle Times"),
    ("https://rss.nytimes.com/services/xml/rss/nyt/World.xml", "NYT > World News", "NYT World"),
    ("https://feeds.content.dowjones.io/public/rss/RSSWorldNews", "WSJ.com: World News", "WSJ World"),
    ("https://search.cnbc.com/rs/search/combinedcms/view.xml?id=100003114", "US Top News and Analysis", "CNBC Top News"),
])
def test_news_sources_have_clean_names(url, feed_title, expected):
    parsed = feeds.feedparser.parse(rss([], title=feed_title))
    assert feeds._source_name(parsed, url) == expected


def test_news_cap_keeps_each_active_feed_represented():
    articles = ([{"_feed": "a", "title": f"A{n}"} for n in range(10)]
                + [{"_feed": "b", "title": f"B{n}"} for n in range(4)]
                + [{"_feed": "c", "title": f"C{n}"} for n in range(4)])
    selected = feeds._balanced_feed_cap(articles, 6)
    assert [a["_feed"] for a in selected].count("a") == 2
    assert [a["_feed"] for a in selected].count("b") == 2
    assert [a["_feed"] for a in selected].count("c") == 2


def test_news_deduplicates_cross_feed_titles_and_keeps_stable_order(home, monkeypatch):
    now = time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())
    feed_a = rss([("Markets rally", "https://n.test/shared", now), ("Unique A", "https://n.test/a", now)])
    feed_b = rss([("Markets rally!", "https://n.test/shared?tracking=1", now), ("Unique B", "https://n.test/b", now)])
    _route(monkeypatch, {
        "https://feed-a.test": lambda: FakeResponse(body=feed_a),
        "https://feed-b.test": lambda: FakeResponse(body=feed_b),
    })
    first = feeds.fetch_news(["https://feed-a.test/rss", "https://feed-b.test/rss"])
    assert [a["title"] for a in first] == ["Markets rally", "Unique A", "Unique B"]
    feeds._feed_state.clear()
    second = feeds.fetch_news(["https://feed-a.test/rss", "https://feed-b.test/rss"])
    assert [a["title"] for a in second] == ["Markets rally", "Unique A", "Unique B"]


def test_news_route_reports_article_and_source_counts(home, monkeypatch, client):
    now = time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())
    feed_a = rss([("One", "https://n.test/1", now), ("Two", "https://n.test/2", now)])
    feed_b = rss([("Three", "https://n.test/3", now)])
    _route(monkeypatch, {
        "https://feed-a.test": lambda: FakeResponse(body=feed_a),
        "https://feed-b.test": lambda: FakeResponse(body=feed_b),
    })
    articles = feeds.fetch_news(["https://feed-a.test/rss", "https://feed-b.test/rss"])
    body = client.get("/api/news").get_json()
    assert body["articleCount"] == len(body["articles"]) == len(articles) == 3
    assert body["sourceCounts"] == {"Test Feed": 3}
    assert body["feedCount"] == len(example_config()["news"]["feeds"])


def test_news_feed_failure_keeps_previous_articles(home, monkeypatch):
    now = time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())
    _route(monkeypatch, {"https://feed.test": FakeResponse(body=rss([("One", "https://n.test/1", now)]))})
    assert len(feeds.fetch_news(["https://feed.test/rss"])) == 1
    _route(monkeypatch, {"https://feed.test": requests.ConnectionError("down")})
    assert [a["title"] for a in feeds.fetch_news(["https://feed.test/rss"])] == ["One"]
    assert feeds.news_cache["articles"]


def test_oversized_feed_is_refused(home, monkeypatch):
    monkeypatch.setattr(feeds, "MAX_FEED_BYTES", 100)
    _route(monkeypatch, {"https://feed.test": FakeResponse(body=b"x" * 500)})
    assert feeds.fetch_news(["https://feed.test/rss"]) == []


def test_news_route_never_blocks_on_fetch(client, monkeypatch):
    cfg = example_config()
    cfg["news"]["feeds"] = ["https://feed.test/rss"]
    write_config(cfg)
    config_store.reset_for_tests()

    def slow(*a, **k):
        time.sleep(2)
        raise requests.Timeout()
    monkeypatch.setattr(feeds.requests, "get", slow)
    start = time.time()
    body = client.get("/api/news").get_json()
    assert time.time() - start < 1 and body["articles"] == [] and body["loading"] is True
    assert feeds._locks["news"].acquire(timeout=10)
    feeds._locks["news"].release()


def test_commute_failure_returns_last_known_as_stale(home, monkeypatch, client):
    from dashboard import secrets_store
    cfg = example_config()
    cfg["commute"]["commute1"].update(enabled=True, label="Work", **{"from": "A", "to": "B"}, schedule="always")
    write_config(cfg)
    secrets_store.set_secret("commute.googleMapsApiKey", "maps-key-1234567")
    leg = {"duration": {"text": "20 mins", "value": 1200}, "distance": {"text": "9 mi"}}
    _route(monkeypatch, {"https://maps.googleapis.com": FakeResponse(payload={"status": "OK", "routes": [{"summary": "I-5", "legs": [leg]}]})})
    assert client.get("/api/commute").get_json()["commute1"]["duration"] == "20 mins"
    feeds.commute_cache[("A", "B")]["at"] = 0
    _route(monkeypatch, {"https://maps.googleapis.com": requests.ConnectionError("offline")})
    stale = client.get("/api/commute").get_json()["commute1"]
    assert stale["duration"] == "20 mins" and stale["stale"] is True


def test_status_answers_offline(client):
    start = time.time()
    body = client.get("/api/status").get_json()
    assert time.time() - start < 5 and body["internet"] is False


def test_calendar_not_connected(client):
    assert client.get("/api/calendar").get_json() == {"events": [], "connected": False}


def test_calendar_failure_serves_cached_events(client, home, monkeypatch):
    (home / "token.json").write_text("{}")
    events = [{"summary": "Dentist", "start": {"dateTime": "2026-12-26T10:00:00Z"}}]
    monkeypatch.setattr(gcal, "fetch_events", lambda days: events)
    assert client.get("/api/calendar").get_json()["events"] == events
    gcal._events["at"] = 0

    def boom(days):
        raise requests.ConnectionError("offline")
    monkeypatch.setattr(gcal, "fetch_events", boom)
    body = client.get("/api/calendar").get_json()
    assert body["events"] == events and body["stale"] is True


@pytest.mark.parametrize("exc,expected", [(requests.Timeout(), "Timeout"), (ValueError("x"), "ValueError")])
def test_error_class_names(exc, expected):
    assert telemetry.error_class(exc) == expected


def test_calendar_real_client_builds_offline_and_fails_soft(client, home):
    import json as _json
    (home / "token.json").write_text(_json.dumps({"token": "ya29.test", "refresh_token": "1//test-refresh-token-xxxxxxxxxx",
                                                 "client_id": "x.apps.googleusercontent.com", "client_secret": "GOCSPX-x",
                                                 "scopes": ["https://www.googleapis.com/auth/calendar.readonly"]}))
    body = client.get("/api/calendar").get_json()
    assert body["connected"] is True and body["events"] == [] and body["stale"] is True and body["error"]
    assert telemetry.snapshot()["calendar"]["ok"] is False
