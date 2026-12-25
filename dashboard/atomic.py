"""Atomic file writes: write a temp file in the same directory, fsync, then os.replace.

On Windows os.replace can fail briefly with PermissionError while antivirus or the
search indexer holds the target open, so the replace is retried a few times.
"""
import json
import os
import tempfile
import time
from pathlib import Path


def atomic_write_bytes(path, data, mode=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05 * (attempt + 1))
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def atomic_write_text(path, text, mode=None):
    atomic_write_bytes(path, text.encode("utf-8"), mode=mode)


def atomic_write_json(path, obj, indent=2, mode=None):
    atomic_write_text(path, json.dumps(obj, indent=indent, ensure_ascii=False) + "\n", mode=mode)


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)
