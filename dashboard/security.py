"""Request perimeter for the loopback-only server.

The app listens on 127.0.0.1. Phones reach it only through Tailscale Serve, which
authenticates the device/user on the tailnet and proxies to loopback. This module
adds what a loopback service still needs:
- Host allowlist (DNS-rebinding defence): loopback names, *.ts.net, and any
  names in config remote.allowedHosts.
- CSRF defence on every state-changing request: a custom X-FD-Request header
  (forces a CORS preflight that this server never approves), a matching Origin
  when one is sent, no cross-site Sec-Fetch-Site, and JSON bodies only.
- Cross-site subresource requests are refused (top-level navigations, such as
  the OAuth return from Google, are allowed), so other sites cannot embed or
  trigger anything through the browser.
- Security headers and a CSP that only allows this origin plus the YouTube
  player hosts.
"""
import ipaddress
import logging
from urllib.parse import urlsplit

from flask import g, jsonify, request

log = logging.getLogger("dashboard")

LOOPBACK_NAMES = {"127.0.0.1", "localhost", "::1"}
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
MAX_BODY = 1024 * 1024

CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' https://www.youtube.com https://s.ytimg.com",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: https:",
    "font-src 'self'",
    "connect-src 'self'",
    "media-src 'self'",
    "frame-src 'self' https://www.youtube.com https://www.youtube-nocookie.com https://calendar.google.com",
    "worker-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'self'",
])
HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-Frame-Options": "SAMEORIGIN",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=(self), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}


def split_host(value):
    """'Host' header -> lower-case host name without port ('' when malformed)."""
    if not value or len(value) > 255:
        return ""
    value = value.strip().lower()
    if value.startswith("["):
        end = value.find("]")
        return value[1:end] if end > 0 else ""
    if value.count(":") > 1:
        return value
    return value.split(":", 1)[0]


def host_allowed(host, extra=()):
    name = split_host(host)
    if not name:
        return False
    if name in LOOPBACK_NAMES:
        return True
    try:
        if ipaddress.ip_address(name).is_loopback:
            return True
    except ValueError:
        pass
    if name.endswith(".ts.net") and len(name) > len(".ts.net"):
        return True
    return name in {h.lower() for h in extra}


def _forbidden(detail, status=403):
    return jsonify({"ok": False, "error": "forbidden", "detail": detail}), status


def init_app(app, extra_hosts=lambda: (), on_remote_request=None):
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY

    @app.before_request
    def _perimeter():
        host = request.host
        fwd = request.headers.get("X-Forwarded-Host", "")
        extra = ()
        if not host_allowed(host) or (fwd and not host_allowed(fwd)):
            try:
                extra = tuple(extra_hosts() or ())
            except Exception:  # noqa: BLE001 (config trouble must not open or close the perimeter)
                extra = ()
        if not host_allowed(host, extra) or (fwd and not host_allowed(fwd, extra)):
            log.warning("SECURITY rejected request with a disallowed Host header")
            return _forbidden("host", 400)
        g.remote_user = bool(request.headers.get("Tailscale-User-Login"))
        if g.remote_user and on_remote_request:
            on_remote_request()

        site = request.headers.get("Sec-Fetch-Site", "")
        mode = request.headers.get("Sec-Fetch-Mode", "")
        if site == "cross-site" and not (request.method == "GET" and mode == "navigate"):
            return _forbidden("cross-site")

        if request.method in UNSAFE_METHODS:
            if request.headers.get("X-FD-Request") != "1":
                return _forbidden("missing X-FD-Request header")
            origin = request.headers.get("Origin")
            if origin and origin != "null":
                o = urlsplit(origin)
                allowed = {host.lower()}
                if fwd:
                    allowed.add(fwd.lower())
                if o.netloc.lower() not in allowed:
                    log.warning("SECURITY rejected cross-origin state-changing request")
                    return _forbidden("origin")
            elif origin == "null":
                return _forbidden("origin")
            if request.content_length and request.mimetype != "application/json":
                return _forbidden("JSON body required", 415)
        return None

    @app.after_request
    def _headers(resp):
        for k, v in HEADERS.items():
            resp.headers.setdefault(k, v)
        path = request.path
        if path.startswith("/api/photo/") and resp.status_code == 200:
            # Display copies are cached by the wall browser so photos keep showing offline.
            resp.headers["Cache-Control"] = "private, max-age=86400"
        elif path.startswith("/api/") or path.startswith("/health/") or path.startswith("/oauth/"):
            resp.headers["Cache-Control"] = "no-store"
        else:
            resp.headers.setdefault("Cache-Control", "no-cache")
        return resp
