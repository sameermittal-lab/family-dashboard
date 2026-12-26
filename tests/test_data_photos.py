import logging
import struct
import zlib

import pytest
from fdtest import example_config, write_config
from PIL import Image

from dashboard import photos


def _png_header_only(path, width, height):
    """A PNG whose header claims huge dimensions (decompression-bomb shape) without the pixels."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IEND", b""))


@pytest.fixture
def library(home):
    lib = home / "Family Pictures"
    lib.mkdir()
    Image.new("RGB", (5000, 3000), (40, 80, 120)).save(lib / "Beach Day.jpg", quality=70)
    Image.new("RGB", (900, 1400), (120, 80, 60)).save(lib / "portrait.jpg")
    (lib / "broken.jpg").write_bytes(b"\xff\xd8\xff\xe0 not really a jpeg")
    _png_header_only(lib / "bomb.png", 30000, 30000)
    cfg = example_config()
    cfg["photos"]["path"] = str(lib)
    write_config(cfg)
    return lib


def _scan(lib):
    photos.scan_photos(str(lib), True)
    return {p["name"]: p for p in photos.manifest["photos"]}


def test_scan_skips_bad_and_huge_images_without_crashing(client, library, caplog):
    with caplog.at_level(logging.INFO, logger="dashboard"):
        found = _scan(library)
    assert found["Beach Day.jpg"]["width"] == 5000 and found["portrait.jpg"]["orientation"] == "portrait"
    assert found["broken.jpg"].get("bad") and found["bomb.png"].get("bad")
    listed = client.get("/api/photos").get_json()["photos"]
    assert sorted(p["name"] for p in listed) == ["Beach Day.jpg", "portrait.jpg"]
    assert all("path" not in p for p in listed)
    log_text = " ".join(r.getMessage() for r in caplog.records)
    assert "Beach" not in log_text and "Family Pictures" not in log_text and "broken" not in log_text


def test_cached_unc_paths_rebase_without_changing_photo_ids(home):
    entries = [
        {"id": "old-id-1", "path": r"\\RAYAVAULT\Photos Store\PhotoFrame\2025\one.jpg"},
        {"id": "old-id-2", "path": r"\\RAYAVAULT\Photos Store\PhotoFrame\2026\two.jpg"},
    ]
    changed = photos._rebase_cached_paths(entries, r"\\192.168.50.219\Photos Store\PhotoFrame")
    assert changed == 2
    assert entries == [
        {"id": "old-id-1", "path": r"\\192.168.50.219\Photos Store\PhotoFrame\2025\one.jpg"},
        {"id": "old-id-2", "path": r"\\192.168.50.219\Photos Store\PhotoFrame\2026\two.jpg"},
    ]


def test_full_scan_reuses_unchanged_metadata_and_only_retries_bad_files(library, monkeypatch):
    _scan(library)
    original = photos.process_single_file
    processed = []

    def spy(path):
        processed.append(path.name)
        return original(path)

    monkeypatch.setattr(photos, "process_single_file", spy)
    photos.scan_photos(str(library), True, full=True)
    assert sorted(processed) == ["bomb.png", "broken.jpg"]
    assert len(photos.manifest["photos"]) == 4


def test_served_photo_is_display_sized_and_cached_for_offline_nas(client, library):
    found = _scan(library)
    pid = found["Beach Day.jpg"]["id"]
    r = client.get(f"/api/photo/{pid}")
    assert r.status_code == 200 and r.mimetype == "image/jpeg"
    from io import BytesIO
    assert max(Image.open(BytesIO(r.data)).size) <= photos.DISPLAY_EDGE
    (library / "Beach Day.jpg").unlink()
    assert client.get(f"/api/photo/{pid}").status_code == 200


def test_unreadable_photo_is_rejected_once_and_remembered(client, library, monkeypatch):
    found = _scan(library)
    pid = found["portrait.jpg"]["id"]
    monkeypatch.setattr(photos, "MAX_FILE_BYTES", 10)
    assert client.get(f"/api/photo/{pid}").status_code == 422
    monkeypatch.setattr(photos, "MAX_FILE_BYTES", 400 * 1024 * 1024)
    assert client.get(f"/api/photo/{pid}").status_code == 404


@pytest.mark.parametrize("pid", ["nothere00000", "../../etc/pa", "ABCDEF123456", "x"])
def test_unknown_or_malformed_ids(client, library, pid):
    r = client.get(f"/api/photo/{pid}")
    assert r.status_code == 404 and r.is_json


def test_unreachable_source_keeps_last_manifest(client, library, home):
    _scan(library)
    before = len(photos.manifest["photos"])
    photos.scan_photos(str(home / "nas-offline"), True)
    snap = client.get("/api/photos").get_json()
    assert len(photos.manifest["photos"]) == before and snap["scanning"] is False
    assert snap["scanPhase"] is None
    assert "not reachable" in snap["error"]


def test_source_probe_times_out_on_a_hung_share(monkeypatch):
    import threading
    gate = threading.Event()
    monkeypatch.setattr(photos.Path, "is_dir", lambda self: gate.wait(5))
    assert photos._source_available("/hung/share", timeout=0.2) is False
    gate.set()


def test_scan_endpoint_accepts_json_and_query(client, library, unsafe_headers):
    r = client.post("/api/photos/scan", data='{"full": true}', headers=unsafe_headers)
    assert r.status_code == 200 and r.get_json()["ok"] is True


def test_display_cache_stays_within_budget(client, library):
    found = _scan(library)
    for p in found.values():
        if not p.get("bad"):
            client.get(f"/api/photo/{p['id']}")
    cache = photos._display_dir()
    (cache / "deadbeef0000-1.jpg").write_bytes(b"x" * 10)
    assert photos.prune_display_cache(max_bytes=10**9) == 1
    assert not (cache / "deadbeef0000-1.jpg").exists()
    sizes = sorted(f.stat().st_size for f in cache.glob("*.jpg"))
    photos.prune_display_cache(max_bytes=sizes[-1])
    assert sum(f.stat().st_size for f in cache.glob("*.jpg")) <= sizes[-1]
