"""Browser-test helpers shared by tests/browser/*.py."""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUPPORT = ROOT / "tests" / "support"
SHOTS = ROOT / "artifacts" / "screenshots"

WALL_VIEWPORTS = {
    "1366x768": {"viewport": {"width": 1366, "height": 768}, "device_scale_factor": 1},
    "1920x1080": {"viewport": {"width": 1920, "height": 1080}, "device_scale_factor": 1},
    "3840x2160": {"viewport": {"width": 1920, "height": 1080}, "device_scale_factor": 2},
}
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 3, "is_mobile": True, "has_touch": True}


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_photos(folder):
    from PIL import Image, ImageDraw
    folder.mkdir(parents=True, exist_ok=True)
    specs = [("landscape-1.jpg", (1600, 1000), (52, 84, 120)), ("portrait-1.jpg", (900, 1400), (120, 80, 60)),
             ("portrait-2.jpg", (900, 1400), (70, 110, 80)), ("landscape-2.jpg", (1600, 1000), (90, 90, 130))]
    for name, size, color in specs:
        img = Image.new("RGB", size, color)
        d = ImageDraw.Draw(img)
        for i in range(0, size[0], 80):
            d.line([(i, 0), (size[0] - i, size[1])], fill=(color[0] + 40, color[1] + 40, color[2] + 40), width=6)
        img.save(folder / name, "JPEG", quality=80)


class Server:
    def __init__(self, home, port, proc):
        self.home, self.port, self.proc = home, port, proc
        self.url = f"http://127.0.0.1:{port}"

    def get(self, path, timeout=5):
        with urllib.request.urlopen(self.url + path, timeout=timeout) as r:  # noqa: S310 (loopback test server)
            return r.status, json.loads(r.read() or b"null")

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def start_server(home, config_overrides=None, port=None):
    port = port or _free_port()
    cfg = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    cfg["photos"]["path"] = str(home / "photos")
    cfg["photos"]["scanInterval"] = 0
    for section, values in (config_overrides or {}).items():
        cfg.setdefault(section, {}).update(values)
    (home / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    env = dict(os.environ, DASHBOARD_HOME=str(home), DASHBOARD_PORT=str(port), PYTHONPATH=str(SUPPORT),
               PYTHONDONTWRITEBYTECODE="1", DASHBOARD_SECRETS_BACKEND="file")
    env.pop("DASHBOARD_SUPERVISED", None)
    log = open(home / "server-stdout.log", "ab")  # noqa: SIM115 (closed with the process)
    proc = subprocess.Popen([sys.executable, str(ROOT / "app.py")], cwd=str(ROOT), env=env,
                            stdout=log, stderr=subprocess.STDOUT)
    server = Server(home, port, proc)
    deadline = time.time() + 40
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"server exited early: {(home / 'server-stdout.log').read_text()[-2000:]}")
        try:
            status, _ = server.get("/health/ready", timeout=2)
            if status == 200:
                return server
        except Exception:  # noqa: BLE001 (polling until the server is up)
            time.sleep(0.3)
    server.stop()
    raise RuntimeError("server did not become ready")


class PageProbe:
    """Collects console errors, page errors and blocked external requests."""

    def __init__(self, page, base_url):
        self.page, self.errors, self.external = page, [], []
        page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: self.errors.append(str(e)))

        def route(r):
            if r.request.url.startswith(base_url) or r.request.url.startswith("data:"):
                r.continue_()
            else:
                self.external.append(r.request.url)
                r.abort()
        page.route("**/*", route)

    def unexpected_errors(self):
        noise = ("net::ERR_FAILED", "ERR_INTERNET_DISCONNECTED")
        return [e for e in self.errors if not any(n in e for n in noise)]


def screenshot(page, name):
    SHOTS.mkdir(parents=True, exist_ok=True)
    path = SHOTS / f"{name}.png"
    page.screenshot(path=str(path))
    return path
