"""Daily SQLite baseline and guarded undo records for exam usage counters."""

from contextlib import closing, contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

from services.database_service import (
    existing_database_connection, readonly_database_connection, resolve_database_path,
)


_KEY = "exam_usage_v1"


def _state(conn):
    row = conn.execute("SELECT value FROM app_meta WHERE key=?", (_KEY,)).fetchone()
    return json.loads(row[0]) if row else {}


def _save(conn, state):
    conn.execute("""INSERT INTO app_meta(key,value) VALUES (?,?)
                    ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=CURRENT_TIMESTAMP""",
                 (_KEY, json.dumps(state)))


def _baseline(database, directory):
    today = datetime.now().strftime("%Y%m%d")
    with readonly_database_connection(database) as source:
        info = _state(source).get("baseline", {})
        if info.get("day") == today:
            path = directory / Path(info["name"]).name
            if path.is_file() and path.stat().st_size == info["size"]:
                return info
        # Never hold the writer lock while copying the whole bank.
        path = directory / f"before_exam_usage_{today}_{uuid4().hex}.sqlite3"
        partial = path.with_suffix(".partial")
        try:
            with closing(sqlite3.connect(partial)) as target:
                source.backup(target)
                target.execute("PRAGMA journal_mode=DELETE")
            partial.replace(path)
        finally:
            partial.unlink(missing_ok=True)
    return {"day": today, "name": path.name, "size": path.stat().st_size}


def _counts(conn, ids):
    rows = conn.execute("""SELECT question_id,usage_count FROM question
                           WHERE question_id IN (SELECT value FROM json_each(?))""",
                        (json.dumps(ids),))
    counts = dict(rows)
    for qid in ids:
        if qid not in counts:
            raise ValueError("引用计数目标不存在：" + qid)
    return counts


def _journal(directory, digest):
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("引用计数记录编号无效")
    return directory / "exam_usage" / (digest + ".json")


@contextmanager
def _usage_lock(directory):
    """Serialize first-use snapshots without holding the question bank write lock."""
    with (directory / "exam_usage.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            deadline = time.monotonic() + 60
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except PermissionError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        # Closing this descriptor also releases the lock after an exception.
        yield


def record_usage(db_path, ids):
    database = Path(resolve_database_path(db_path))
    directory = database.parent / "backups"
    directory.mkdir(exist_ok=True)
    with _usage_lock(directory):
        return _record_locked(database, directory, ids)


def _record_locked(database, directory, ids):
    baseline = _baseline(database, directory)
    with existing_database_connection(database) as conn:
        conn.execute("BEGIN IMMEDIATE")
        state = _state(conn)
        before = _counts(conn, ids)
        data = json.dumps(dict(before=before, previous=state.get("head"),
                               created=datetime.now().isoformat(), nonce=uuid4().hex)).encode()
        digest = hashlib.sha256(data).hexdigest()
        path = _journal(directory, digest)
        path.parent.mkdir(exist_ok=True)
        # Only the digest committed with the counters is authoritative after a crash.
        with path.open("xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        conn.executemany("UPDATE question SET usage_count=usage_count+1 WHERE question_id=?",
                         [(qid,) for qid in before])
        _save(conn, dict(head=digest, baseline=baseline))
    return len(before)


def review_latest_usage(db_path, *, undo_digest=None):
    """Preview by default. Undo only the explicitly selected, unchanged latest batch."""
    database = Path(resolve_database_path(db_path))
    connect = readonly_database_connection if undo_digest is None else existing_database_connection
    with connect(database) as conn:
        conn.execute("BEGIN" if undo_digest is None else "BEGIN IMMEDIATE")
        state = _state(conn)
        head = state.get("head")
        if not head or (undo_digest is not None and head != undo_digest):
            raise ValueError("没有可撤销的批次，或最新批次已变化。")
        data = _journal(database.parent / "backups", head).read_bytes()
        if hashlib.sha256(data).hexdigest() != head:
            raise ValueError("引用计数记录校验失败。")
        record = json.loads(data)
        before = record["before"]
        if _counts(conn, list(before)) != {k: v + 1 for k, v in before.items()}:
            raise ValueError("题目引用次数已变化，已停止撤销。")
        if undo_digest is not None:
            conn.executemany("UPDATE question SET usage_count=? WHERE question_id=?",
                             [(v, k) for k, v in before.items()])
            state["head"] = record["previous"]
            _save(conn, state)
        return dict(digest=head, created=record["created"], before=before)
