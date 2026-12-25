"""Tiny in-process publish/subscribe used to tell the display about data changes.

Data code publishes (config_changed, notes_changed, photos_changed); the command
queue subscribes and turns them into display commands. A failing subscriber is
logged and never breaks the publisher.
"""
import logging
import threading

log = logging.getLogger("dashboard")
_subscribers = []
_lock = threading.Lock()


def subscribe(fn):
    with _lock:
        if fn not in _subscribers:
            _subscribers.append(fn)
    return fn


def unsubscribe(fn):
    with _lock:
        if fn in _subscribers:
            _subscribers.remove(fn)


def publish(name, args=None):
    with _lock:
        subs = list(_subscribers)
    for fn in subs:
        try:
            fn(name, dict(args or {}))
        except Exception:
            log.exception(f"BUS subscriber failed for event {name}")
