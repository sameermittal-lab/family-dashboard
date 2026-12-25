"""Helpers shared by the Python tests (imported after tests/conftest.py set DASHBOARD_HOME)."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_HOME = Path(os.environ["DASHBOARD_HOME"])
UNSAFE_HEADERS = {"X-FD-Request": "1", "Content-Type": "application/json"}


def example_config():
    return json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))


def write_config(cfg):
    (TEST_HOME / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
