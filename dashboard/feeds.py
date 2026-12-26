"""Weather, news, stocks and commute: external fetches with timeouts and last-known data.

A failed fetch never blanks the wall: routes return the last good payload marked
"stale": true with its age, or an "error" when nothing was ever fetched.
Feeds are downloaded with requests (timeouts, size cap) and only then parsed, so
a hanging feed cannot block a thread. Titles are reduced to plain text here as a
first line of defence; the frontends also insert them with textContent.
"""
import calendar as _calendar
import html
import logging
import random
import re
import threading
import time
from datetime import datetime

import feedparser
import requests
from flask import Blueprint, jsonify, request

from . import config_store, telemetry

log = logging.getLogger("dashboard")
bp = Blueprint("feeds", __name__)

TIMEOUT = (3.05, 10)
MAX_FEED_BYTES = 5 * 1024 * 1024
UA = {"User-Agent": "FamilyDashboard/2 (+https://github.com/sameermittal-lab/family-dashboard)"}
NEWS_MAX_AGE_S = 24 * 3600
NEWS_PER_FEED = 20
NEWS_CAP = 40
_TAG = re.compile(r"<[^>]+>")

weather_cache = {"data": None, "lastFetch": 0.0, "error": None, "key": None}
news_cache = {"articles": [], "lastFetch": 0.0, "error": None}
stock_cache = {"articles": [], "lastFetch": 0.0, "error": None}
commute_cache = {}
_geo_cache = {}
_feed_state = {}
_locks = {"weather": threading.Lock(), "news": threading.Lock(), "stocks": threading.Lock()}


def plain_text(value, limit=300):
    text = html.unescape(_TAG.sub(" ", str(value or "")))
    return " ".join(text.split())[:limit]


def safe_link(value):
    value = str(value or "").strip()
    return value if value.startswith(("https://", "http://")) and len(value) < 2048 else ""


def _get_json(service, url, params):
    with telemetry.timed(service):
        r = requests.get(url, params=params, timeout=TIMEOUT, headers=UA)
        r.raise_for_status()
        return r.json()


def _with_age(cache, payload_key):
    age = int(time.time() - cache["lastFetch"]) if cache["lastFetch"] else None
    return {"stale": True, "age_s": age, "error": cache["error"]} if cache["error"] else {"stale": False, "age_s": age}


# ---------------------------------------------------------------- weather
def _geocode(city):
    key = city.strip().lower()
    if key in _geo_cache:
        return _geo_cache[key]
    geo = _get_json("geocoding", "https://geocoding-api.open-meteo.com/v1/search", {"name": city.split(",")[0].strip(), "count": 1})
    if not geo.get("results"):
        return None
    loc = (geo["results"][0]["latitude"], geo["results"][0]["longitude"])
    _geo_cache[key] = loc
    return loc


def fetch_weather(cfg):
    w = cfg["weather"]
    city, unit = w.get("city") or "Seattle, WA", w.get("unit", "f")
    if w["source"] == "openweather":
        if not w.get("apiKey"):
            raise ValueError("OpenWeatherMap needs an API key")
        return _get_json("weather", "https://api.openweathermap.org/data/2.5/forecast",
                         {"q": city, "appid": w["apiKey"], "units": "imperial" if unit == "f" else "metric"})
    loc = _geocode(city)
    if not loc:
        raise LookupError("city not found")
    return _get_json("weather", "https://api.open-meteo.com/v1/forecast", {
        "latitude": loc[0], "longitude": loc[1],
        "hourly": "temperature_2m,weathercode,relative_humidity_2m,windspeed_10m,precipitation_probability",
        "daily": "temperature_2m_max,temperature_2m_min,weathercode,precipitation_probability_max",
        "current_weather": True, "temperature_unit": "fahrenheit" if unit == "f" else "celsius",
        "windspeed_unit": "mph", "timezone": "auto", "forecast_days": 7})


def weather(force=False):
    cfg = config_store.resolved()
    key = (cfg["weather"]["source"], cfg["weather"].get("city"), cfg["weather"].get("unit"))
    with _locks["weather"]:
        fresh = weather_cache["data"] and weather_cache["key"] == key and time.time() - weather_cache["lastFetch"] < 600
        if force or not fresh:
            try:
                weather_cache.update(data=fetch_weather(cfg), lastFetch=time.time(), error=None, key=key)
            except (requests.RequestException, ValueError, LookupError, KeyError) as e:
                weather_cache["error"] = telemetry.error_class(e) if not isinstance(e, (ValueError, LookupError)) else str(e)
                if weather_cache["key"] != key:
                    weather_cache["data"] = None
        if not weather_cache["data"]:
            return {"error": weather_cache["error"] or "weather unavailable", "stale": True}
        out = dict(weather_cache["data"])
        out["_status"] = _with_age(weather_cache, "data")
        return out


# ---------------------------------------------------------------- news / stocks
def _entry_ts(entry):
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        ts = entry.get(key)
        if ts:
            try:
                return _calendar.timegm(ts)
            except (TypeError, ValueError, OverflowError):
                continue
    return None


def _source_name(feed, url):
    for marker, name in (
        ("feeds.bbci.co.uk/", "BBC World"),
        ("feeds.npr.org/", "NPR News"),
        ("seattletimes.com/", "Seattle Times"),
        ("techcrunch.com/", "TechCrunch"),
        ("rss.nytimes.com/", "NYT World"),
        ("id=20910258", "CNBC Economy"),
        ("id=100003114", "CNBC Top News"),
    ):
        if marker in url:
            return name
    source = plain_text(feed.feed.get("title", "News"), 60) or "News"
    if "WSJ" in source or "Wall Street" in source:
        for marker, name in (("WorldNews", "WSJ World"), ("Markets", "WSJ Markets"), ("RSSWSJD", "WSJ Tech"), ("USBusiness", "WSJ Business")):
            if marker in url:
                return name
        return "WSJ"
    return source


def _download_feed(url, service):
    state = _feed_state.get(url, {})
    headers = dict(UA)
    if state.get("etag"):
        headers["If-None-Match"] = state["etag"]
    if state.get("modified"):
        headers["If-Modified-Since"] = state["modified"]
    with telemetry.timed(service):
        r = requests.get(url, headers=headers, timeout=TIMEOUT, stream=True)
        if r.status_code == 304:
            return None
        r.raise_for_status()
        body = r.raw.read(MAX_FEED_BYTES + 1, decode_content=True)
        if len(body) > MAX_FEED_BYTES:
            raise ValueError("feed too large")
    _feed_state[url] = {k: v for k, v in (("etag", r.headers.get("ETag")), ("modified", r.headers.get("Last-Modified"))) if v}
    return feedparser.parse(body)


def _balanced_feed_cap(items, cap):
    """Keep every active feed represented, then fill remaining slots by recency."""
    if len(items) <= cap:
        return items
    by_feed = {}
    for article in items:
        by_feed.setdefault(article.get("_feed"), []).append(article)
    per_feed = max(1, cap // len(by_feed))
    selected = {id(article) for feed_items in by_feed.values() for article in feed_items[:per_feed]}
    for article in items:
        if len(selected) >= cap:
            break
        selected.add(id(article))
    return [article for article in items if id(article) in selected][:cap]


def fetch_news(feeds):
    articles, now, failures = [], time.time(), 0
    previous = {a.get("_feed"): [] for a in news_cache["articles"]}
    for a in news_cache["articles"]:
        previous.setdefault(a.get("_feed"), []).append(a)
    for url in [f.strip() for f in feeds if isinstance(f, str) and f.strip()]:
        try:
            feed = _download_feed(url, "news")
        except (requests.RequestException, ValueError) as e:
            failures += 1
            log.warning(f"NEWS feed failed ({telemetry.error_class(e)})")
            articles.extend(previous.get(url, []))
            continue
        if feed is None:
            articles.extend(previous.get(url, []))
            continue
        source = _source_name(feed, url)
        for entry in feed.entries[:NEWS_PER_FEED]:
            ts = _entry_ts(entry)
            if ts is not None and now - ts > NEWS_MAX_AGE_S:
                continue
            title = plain_text(entry.get("title", ""))
            if title:
                articles.append({"source": source, "title": title, "link": safe_link(entry.get("link")),
                                 "published": plain_text(entry.get("published", ""), 64), "_ts": ts or 0, "_feed": url})
    # Keep the feed order stable for undated entries. Randomising them made an
    # unchanged feed look new to the wall and restarted the ticker animation.
    dated = sorted((a for a in articles if a["_ts"]), key=lambda a: a["_ts"], reverse=True)
    undated = [a for a in articles if not a["_ts"]]
    ordered = dated + undated

    # Feeds often repeat the same story with tracking links or punctuation
    # differences. Keep the newest copy so one story occupies one ticker slot.
    seen_titles, seen_links, unique = set(), set(), []
    for article in ordered:
        title_key = re.sub(r"[^a-z0-9]+", " ", article["title"].lower()).strip()
        link_key = article["link"].split("#", 1)[0].rstrip("/") if article["link"] else ""
        if (title_key and title_key in seen_titles) or (link_key and link_key in seen_links):
            continue
        if title_key:
            seen_titles.add(title_key)
        if link_key:
            seen_links.add(link_key)
        unique.append(article)
    final = _balanced_feed_cap(unique, NEWS_CAP)
    if final:
        news_cache.update(articles=final, lastFetch=now, error=None if failures < len(feeds) else "all feeds failed")
    else:
        news_cache["error"] = "no articles" if not failures else "feeds unavailable"
        log.warning("NEWS empty result; keeping previous articles")
    log.info(f"NEWS {len(final)} articles from {len(feeds)} feeds ({failures} failed); sources={_source_counts(final)}")
    return final


def _public_articles(items):
    return [{k: v for k, v in a.items() if not k.startswith("_")} for a in items]


def _source_counts(items):
    counts = {}
    for article in items:
        source = article.get("source") or "News"
        counts[source] = counts.get(source, 0) + 1
    return counts


def _refresh_async(name, fn):
    lock = _locks[name]
    if not lock.acquire(blocking=False):
        return

    def run():
        try:
            fn()
        except Exception:  # noqa: BLE001 (background refresh; logged)
            log.exception(f"{name.upper()} background refresh failed")
        finally:
            lock.release()
    threading.Thread(target=run, name=f"{name}-refresh-once", daemon=True).start()


def news(force=False):
    cfg = config_store.load()
    feeds, interval = cfg["news"]["feeds"], cfg["news"]["refreshInterval"] * 60
    if force or time.time() - news_cache["lastFetch"] > interval:
        _refresh_async("news", lambda: fetch_news(feeds))
    articles = _public_articles(news_cache["articles"])
    return {"articles": articles, "articleCount": len(articles),
            "sourceCounts": _source_counts(articles), "feedCount": len(feeds),
            **_with_age(news_cache, "articles"),
            "loading": not news_cache["lastFetch"] and bool(feeds), "refreshing": _locks["news"].locked()}


def news_refresh_loop():
    while True:
        try:
            cfg = config_store.load()
            if cfg["news"]["show"] and cfg["news"]["feeds"] and _locks["news"].acquire(blocking=False):
                try:
                    fetch_news(cfg["news"]["feeds"])
                finally:
                    _locks["news"].release()
            time.sleep(max(cfg["news"]["refreshInterval"], 1) * 60)
        except Exception:  # noqa: BLE001 (loop must survive; trace is logged)
            log.exception("NEWS refresh loop error; retrying in 60s")
            time.sleep(60)


def fetch_stocks(feeds):
    articles, failures = [], 0
    for url in [f.strip() for f in feeds if isinstance(f, str) and f.strip()]:
        try:
            feed = _download_feed(url, "stocks")
        except (requests.RequestException, ValueError) as e:
            failures += 1
            log.warning(f"STOCKS feed failed ({telemetry.error_class(e)})")
            continue
        if feed is None:
            continue
        source = plain_text(feed.feed.get("title", "Stocks"), 60)
        articles.extend({"source": source, "title": plain_text(e.get("title", ""))} for e in feed.entries[:15] if e.get("title"))
    random.shuffle(articles)
    if articles:
        stock_cache.update(articles=articles[:30], lastFetch=time.time(), error=None)
    else:
        stock_cache["error"] = "feeds unavailable" if failures else "no items"


def stocks(force=False):
    feeds = config_store.load()["stocks"]["feeds"]
    if not feeds:
        return {"articles": [], "stale": False}
    if force or time.time() - stock_cache["lastFetch"] > 600:
        _refresh_async("stocks", lambda: fetch_stocks(feeds))
    return {"articles": stock_cache["articles"], **_with_age(stock_cache, "articles"), "loading": not stock_cache["lastFetch"]}


# ---------------------------------------------------------------- commute
def fetch_commute(origin, destination, api_key):
    resp = _get_json("commute", "https://maps.googleapis.com/maps/api/directions/json",
                     {"origin": origin, "destination": destination, "departure_time": "now", "key": api_key})
    if resp.get("status") != "OK":
        raise LookupError(f"directions status {plain_text(resp.get('status'), 40)}")
    leg = resp["routes"][0]["legs"][0]
    duration = leg.get("duration_in_traffic", leg["duration"])
    return {"duration": duration["text"], "durationValue": duration["value"], "distance": leg["distance"]["text"],
            "summary": plain_text(resp["routes"][0].get("summary", ""), 120)}


def _commute_due(schedule, now):
    weekday, hour = now.weekday() < 5, now.hour
    morning, evening = weekday and 6 <= hour < 9, weekday and 16 <= hour < 19
    return {"always": True, "morning": morning, "evening": evening, "both": morning or evening}.get(schedule, True)


def commute():
    cfg = config_store.resolved()
    key, results, now = cfg["commute"]["googleMapsApiKey"], {}, datetime.now()
    for name in ("commute1", "commute2"):
        c = cfg["commute"][name]
        if not (c["enabled"] and c["from"] and c["to"] and key and _commute_due(c.get("schedule", "always"), now)):
            continue
        ck = (c["from"], c["to"])
        cached = commute_cache.get(ck)
        if cached and time.time() - cached["at"] < 300:
            results[name] = cached["data"]
            continue
        try:
            data = fetch_commute(c["from"], c["to"], key)
            commute_cache[ck] = {"data": data, "at": time.time()}
            results[name] = data
        except (requests.RequestException, LookupError, KeyError, IndexError, ValueError) as e:
            log.warning(f"COMMUTE {name} failed ({telemetry.error_class(e)})")
            if cached:
                results[name] = dict(cached["data"], stale=True)
    return results


@bp.get("/api/weather")
def get_weather():
    return jsonify(weather(force=request.args.get("force") == "true"))


@bp.get("/api/news")
def get_news():
    return jsonify(news(force=request.args.get("force") == "true"))


@bp.get("/api/stocks")
def get_stocks():
    return jsonify(stocks(force=request.args.get("force") == "true"))


@bp.get("/api/commute")
def get_commute():
    return jsonify(commute())


def reset_for_tests():
    weather_cache.update(data=None, lastFetch=0.0, error=None, key=None)
    news_cache.update(articles=[], lastFetch=0.0, error=None)
    stock_cache.update(articles=[], lastFetch=0.0, error=None)
    commute_cache.clear()
    _geo_cache.clear()
    _feed_state.clear()
