"""Shared pytest fixtures.

DASHBOARD_HOME points at a throwaway directory before app.py is imported, and all
non-loopback network access is blocked so tests are deterministic and offline.
"""
import os
import shutil
import socket
import sys
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEST_HOME = Path(tempfile.mkdtemp(prefix="fd-test-home-"))
os.environ["DASHBOARD_HOME"] = str(TEST_HOME)
os.environ.pop("DASHBOARD_SUPERVISED", None)
os.environ["DASHBOARD_SECRETS_BACKEND"] = "file"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

import netguard  # noqa: E402  (tests/support/netguard.py)
from fdtest import UNSAFE_HEADERS, example_config, write_config  # noqa: E402

netguard.install()


def _wait_for_background_work():
    photos = sys.modules.get("dashboard.photos")
    if photos and photos._scan_lock.acquire(timeout=15):
        photos._scan_lock.release()


def _reset_home():
    _wait_for_background_work()
    for child in TEST_HOME.iterdir():
        if child.name == "logs":
            continue
        if child.is_dir():
            for _ in range(5):
                shutil.rmtree(child, ignore_errors=True)
                if not child.exists():
                    break
                time.sleep(0.1)
        else:
            child.unlink(missing_ok=True)
    for d in ("cache", "logs", "run"):
        (TEST_HOME / d).mkdir(exist_ok=True)


@pytest.fixture(scope="session")
def app_module():
    _reset_home()
    write_config(example_config())
    import logging

    import app as app_mod
    for h in list(app_mod.log.handlers):
        if type(h) is logging.StreamHandler:
            app_mod.log.removeHandler(h)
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


@pytest.fixture
def unsafe_headers():
    return dict(UNSAFE_HEADERS)


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(TEST_HOME, ignore_errors=True)


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
