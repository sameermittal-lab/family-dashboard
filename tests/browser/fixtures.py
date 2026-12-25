"""Realistic widget data and an offline YouTube for browser tests (served with page.route)."""
import io
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

FAKE_YT = (Path(__file__).parent / "fake_youtube.js").read_text(encoding="utf-8")

TRACKS = [
    {"videoId": "vid00000001", "title": "A Sky Full of Stars", "channel": "Coldplay"},
    {"videoId": "vid00000002", "title": "Beautiful Day", "channel": "U2"},
    {"videoId": "vid00000003", "title": "Paradise", "channel": "Coldplay"},
    {"videoId": "vid00000004", "title": "Viva La Vida", "channel": "Coldplay"},
    {"videoId": "vid00000005", "title": "Clocks", "channel": "Coldplay"},
]
for t in TRACKS:
    t["thumbnail"] = f"https://i.ytimg.com/vi/{t['videoId']}/default.jpg"


def _png():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), (150, 110, 80)).save(buf, "PNG")
    return buf.getvalue()


PNG = _png()


def weather():
    now = datetime.now()
    hours = [(now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=h - now.hour)) for h in range(48)]
    days = [(now + timedelta(days=d)).strftime("%Y-%m-%d") for d in range(7)]
    return {
        "current_weather": {"temperature": 48, "weathercode": 1, "windspeed": 6},
        "hourly": {"time": [h.isoformat() for h in hours], "temperature_2m": [44 + (i % 12) * 0.6 for i in range(48)],
                   "weathercode": [1 if i % 5 else 3 for i in range(48)], "relative_humidity_2m": [62] * 48,
                   "precipitation_probability": [10 if i % 7 else 40 for i in range(48)]},
        "daily": {"time": days, "temperature_2m_max": [52, 54, 49, 47, 50, 55, 53], "temperature_2m_min": [41, 43, 40, 38, 39, 42, 44],
                  "weathercode": [1, 3, 61, 3, 0, 2, 1], "precipitation_probability_max": [10, 20, 70, 30, 0, 10, 10]},
        "_status": {"stale": False, "age_s": 60},
    }


def calendar():
    now = datetime.now().astimezone()
    def at(hours):
        return (now + timedelta(hours=hours)).isoformat()
    return {"connected": True, "stale": False, "events": [
        {"summary": "Swim practice", "location": "Mercer Island Pool", "start": {"dateTime": at(2)}, "end": {"dateTime": at(3)}},
        {"summary": "Dinner with the Shahs", "location": "At home", "start": {"dateTime": at(9)}, "end": {"dateTime": at(11)}},
        {"summary": "Piano lesson", "start": {"dateTime": at(27)}, "end": {"dateTime": at(28)}},
    ]}


NEWS = {"stale": False, "articles": [
    {"source": "Local", "title": "Weekend weather clears for outdoor plans", "link": ""},
    {"source": "Tech", "title": "Three technology developments worth knowing", "link": ""},
    {"source": "Arts", "title": "Galleries and concerts open late this weekend", "link": ""},
]}
COMMUTE = {"commute1": {"duration": "24 mins", "durationValue": 1440, "distance": "12 mi", "summary": "I-90"},
           "commute2": {"duration": "18 mins", "durationValue": 1080, "distance": "7 mi", "summary": "SR-520"}}
STATUS = {"internet": True, "nas": True, "photos": {"ok": True, "count": 4}}

# Server-side config for the combined-layout servers: every widget has something to show.
FULL_CONFIG = {
    "music": {"show": True},
    "calendar": {"connected": True},
    "commute": {"commute1": {"enabled": True, "label": "Work", "from": "Home", "to": "Office", "schedule": "always"},
                "commute2": {"enabled": True, "label": "School", "from": "Home", "to": "School", "schedule": "always"}},
}


def _json(route, data):
    route.fulfill(status=200, content_type="application/json", body=json.dumps(data))


def widget_routes(page):
    page.route("**/api/weather*", lambda r: _json(r, weather()))
    page.route("**/api/news*", lambda r: _json(r, NEWS))
    page.route("**/api/calendar*", lambda r: _json(r, calendar()))
    page.route("**/api/commute*", lambda r: _json(r, COMMUTE))
    page.route("**/api/status*", lambda r: _json(r, STATUS))


def search(route):
    q = (parse_qs(urlsplit(route.request.url).query).get("q") or [""])[0].lower()
    # Like real search: best matches first, then related results, so a pick leaves a queue.
    hits = [t for t in TRACKS if q.split()[0] in (t["title"] + " " + t["channel"]).lower()] if q else []
    _json(route, {"results": hits + [t for t in TRACKS if t not in hits]})


def youtube_routes(page):
    page.route("https://www.youtube.com/iframe_api", lambda r: r.fulfill(status=200, content_type="application/javascript", body=FAKE_YT))
    page.route("https://i.ytimg.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    page.route("**/api/youtube/search*", search)


def wait_for(fn, timeout=15, step=0.25, page=None):
    """Poll fn() until truthy. Pass the page so waits pump Playwright's routed requests."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = fn()
        if value:
            return value
        if page is not None:
            page.wait_for_timeout(int(step * 1000))
        else:
            time.sleep(step)
    raise AssertionError("condition not met in time")
