"""Small fakes for external HTTP calls."""
import io
import json

import requests


class FakeResponse:
    def __init__(self, status=200, payload=None, body=None, headers=None):
        self.status_code = status
        self._payload = payload
        self._body = body if body is not None else (json.dumps(payload).encode() if payload is not None else b"")
        self.headers = headers or {}
        self.raw = io.BytesIO(self._body)
        _read = self.raw.read
        self.raw.read = lambda n=-1, decode_content=True: _read(n)

    def json(self):
        if self._payload is None:
            return json.loads(self._body or b"null")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            err = requests.HTTPError(f"{self.status_code}")
            err.response = self
            raise err


def rss(items, title="Test Feed"):
    entries = "".join(
        f"<item><title>{t}</title><link>{link}</link><pubDate>{date}</pubDate></item>" for t, link, date in items)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>{title}</title>{entries}</channel></rss>'.encode()
