"""Shared pytest fixtures.

DASHBOARD_HOME points at a throwaway directory before app.py is imported, and all
non-loopback network access is blocked so tests are deterministic and offline.
"""
import json
import os
import shutil
import socket
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEST_HOME = Path(tempfile.mkdtemp(prefix="fd-test-home-"))
os.environ["DASHBOARD_HOME"] = str(TEST_HOME)
os.environ.pop("DASHBOARD_SUPERVISED", None)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

import netguard  # noqa: E402  (tests/support/netguard.py)

netguard.install()


def example_config():
    return json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))


def write_config(cfg):
    (TEST_HOME / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def _reset_home():
    for child in TEST_HOME.iterdir():
        if child.name == "logs":
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    for d in ("cache", "logs", "run"):
        (TEST_HOME / d).mkdir(exist_ok=True)


@pytest.fixture(scope="session")
def app_module():
    _reset_home()
    write_config(example_config())
    import app as app_mod
    return app_mod


@pytest.fixture
def home(app_module):
    """Fresh DASHBOARD_HOME with config.json copied from config.example.json."""
    _reset_home()
    write_config(example_config())
    reset = getattr(app_module, "_reset_state_for_tests", None)
    if reset:
        reset()
    yield TEST_HOME


@pytest.fixture
def client(app_module, home):
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as c:
        yield c


# Headers the frontends send on every state-changing request.
UNSAFE_HEADERS = {"X-FD-Request": "1", "Content-Type": "application/json"}


@pytest.fixture
def unsafe_headers():
    return dict(UNSAFE_HEADERS)


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(TEST_HOME, ignore_errors=True)


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
