"""Docs must match the scripts and defaults they describe."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = {p.name: p.read_text(encoding="utf-8") for p in (ROOT / "docs").glob("*.md")}
ALL_DOCS = "\n".join(DOCS.values()) + (ROOT / "README.md").read_text(encoding="utf-8")


def _params(script):
    text = (ROOT / "windows" / script).read_text(encoding="utf-8")
    block = text[text.index("param("):text.index(")\n", text.index("param("))]
    return set(re.findall(r"\$(\w+)", block))


def test_installer_options_in_docs_exist():
    documented = set(re.findall(r"\| `-(\w+)` \|", DOCS["INSTALL-WINDOWS.md"]))
    assert documented and documented <= _params("bootstrap.ps1")


def test_uninstall_and_kiosk_options_in_docs_exist():
    assert {"RemoveVenv", "RemoveTailscaleServe"} <= _params("uninstall.ps1")
    assert "RestoreLockDefaults" in _params("configure-kiosk.ps1")
    for opt in ("-RemoveVenv", "-RemoveTailscaleServe", "-RestoreLockDefaults", "-ConfigureTailscale"):
        assert opt in ALL_DOCS


def test_referenced_repo_files_exist():
    refs = set(re.findall(r"`((?:windows|static|dashboard|tests)[\\/][\w./\\-]+\.(?:ps1|psm1|py|js|html|md))`", ALL_DOCS))
    missing = [r for r in refs if not (ROOT / r.replace("\\", "/")).exists()]
    assert refs and missing == []


def test_recovery_numbers_match_the_supervisor():
    sup = (ROOT / "windows" / "supervisor.ps1").read_text(encoding="utf-8")
    mod = (ROOT / "windows" / "FamilyDashboard.psm1").read_text(encoding="utf-8")
    ops = DOCS["OPERATIONS.md"]
    assert "[int]$Max = 300" in mod and "capped at 300 s" in ops
    assert "TotalSeconds -ge 10" in sup and "-TimeoutSec 5" in sup and "every 10 s with a 5 s timeout" in ops
    assert "LiveFailures -ge 3" in sup and "3 misses" in ops
    assert "TotalSeconds -gt 120) {" in sup and "within 120 s" in ops
    assert "[double]$age -gt 180" in sup and "180 s" in ops
    assert "TotalMinutes -ge 10" in sup and "10 minutes healthy" in ops
    assert "-WindowMinutes 30" in sup and "3 or more recoveries in 30 minutes" in ops
    assert "HealthTimeoutSec = 180" in (ROOT / "windows" / "FamilyDashboard.Update.psm1").read_text(encoding="utf-8")


def test_documented_defaults_match_the_code():
    from dashboard import config_store, photos
    assert photos.Image.MAX_IMAGE_PIXELS == 210_000_000 and "210 megapixels" in ALL_DOCS
    assert photos.MAX_FILE_BYTES == 400 * 1024 * 1024 and "400 MB" in ALL_DOCS
    assert config_store.KEEP_BACKUPS == 10 and "newest 10" in ALL_DOCS
    cfg = json.loads((ROOT / "config.example.json").read_text())
    assert cfg["photos"]["scanInterval"] == 30 and "default every 30 minutes" in ALL_DOCS
    assert cfg["display"]["photoShade"] == 45 and "default is 45" in ALL_DOCS
    assert cfg["display"]["offMode"] == "clock" and "dim analog clock" in ALL_DOCS
    assert "127.0.0.1" in ALL_DOCS and "0.0.0.0" not in ALL_DOCS
