"""Block non-loopback network access. Imported by tests/conftest.py and, via
tests/support/sitecustomize.py, by app servers that browser tests start."""
import socket

_LOOPBACK = {"127.0.0.1", "::1", "localhost", "0:0:0:0:0:0:0:1"}
_installed = False


class NetworkBlocked(OSError):
    pass


def _is_loopback(host):
    return isinstance(host, str) and (host in _LOOPBACK or host.startswith("127."))


def install():
    global _installed
    if _installed:
        return
    _installed = True
    real_getaddrinfo = socket.getaddrinfo
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def guarded_getaddrinfo(host, *args, **kwargs):
        if host is None or _is_loopback(host if isinstance(host, str) else host.decode() if isinstance(host, bytes) else str(host)):
            return real_getaddrinfo(host, *args, **kwargs)
        raise socket.gaierror(socket.EAI_NONAME, f"network blocked in tests: {host}")

    def _check(sock, address):
        if sock.family == getattr(socket, "AF_UNIX", None):
            return
        host = address[0] if isinstance(address, tuple) else address
        if not _is_loopback(host):
            raise NetworkBlocked(f"network blocked in tests: {host}")

    def guarded_connect(self, address):
        _check(self, address)
        return real_connect(self, address)

    def guarded_connect_ex(self, address):
        _check(self, address)
        return real_connect_ex(self, address)

    socket.getaddrinfo = guarded_getaddrinfo
    socket.socket.connect = guarded_connect
    socket.socket.connect_ex = guarded_connect_ex
