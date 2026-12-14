"""Disposable, revision-bound read caches for the local question bank."""

import gzip
import json
import os
from pathlib import Path
import tempfile
import zlib
from contextlib import suppress

from services.database_service import BASE_DIR, resolve_database_path


CACHE = Path(BASE_DIR) / "data" / "cache" / "browse"
TARGET = Path(BASE_DIR) / "data" / "mathcyclus.sqlite3"


def cache_path(db_path, name):
    # Do not mix snapshots, external/test databases or independent installations.
    if Path(resolve_database_path(db_path)) != TARGET:
        return None
    return CACHE / (name + ".json.gz")


def read_cache(path, key):
    if path is None:
        return None
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            if f.readline().strip() != json.dumps(key):
                return None
            return json.load(f)
    except (OSError, ValueError, EOFError, zlib.error):
        return None


def write_cache(path, key, value):
    if path is None:
        return False
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            with gzip.GzipFile(fileobj=f, mode="wb", compresslevel=2) as compressed:
                compressed.write((json.dumps(key) + "\n").encode())
                compressed.write(json.dumps(value, ensure_ascii=False, allow_nan=False).encode())
        os.replace(tmp, path)
        return True
    except (OSError, ValueError, TypeError):
        return False
    finally:
        if tmp is not None:
            with suppress(OSError):
                tmp.unlink(missing_ok=True)
