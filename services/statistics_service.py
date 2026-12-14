"""Statistics helpers for the question-bank dashboard.

The dashboard should prefer the structured SQLite database once it exists, but
older local installs may still only have the CSV index or the legacy TeX tree.
This module keeps that fallback chain outside the Streamlit page.
"""

from __future__ import annotations

import csv
import datetime as _datetime
import json
import os
import re
import sqlite3
import sys
from collections import Counter
from services.formal_read_cache import cache_path, read_cache, write_cache
from pathlib import Path
from typing import Any

from services.database_service import (
    DEFAULT_DATABASE_PATH,
    database_change_token,
    readonly_database_connection,
    resolve_database_path,
)
from utils.core_config import CHAPTERS_DIR


def empty_statistics() -> dict[str, Any]:
    return {
        "total_questions": 0,
        "total_tikz": 0,
        "today_new_questions": 0,
        "today_mod_questions": 0,
        "today_new_tikz": 0,
        "today_mod_tikz": 0,
        "daily_activity": {},
        "hourly_activity_by_day": {},
        "subject_counts": {},
        "subject_coverage_counts": {},
        "type_counts": {},
        "difficulty_dist": {},
        "tag_counts": {},
        "year_counts": {},
        "source_series_counts": {},
        "track_counts": {},
        "revision_source_counts": {},
        "topic_counts": {},
        "book_counts": {},
        "paper_relation_count": 0,
        "paper_count": 0,
        "paper_linked_questions": 0,
        "topic_count": 0,
        "topic_link_count": 0,
        "topic_linked_questions": 0,
        "book_count": 0,
        "textbook_count": 0,
        "supplementary_book_count": 0,
        "book_link_count": 0,
        "book_linked_questions": 0,
        "asset_count": 0,
        "asset_linked_questions": 0,
        "total_difficulty": 0.0,
        "difficulty_count": 0,
        "source": "empty",
        "source_label": "暂无数据源",
        "source_detail": "",
        "source_priority": "SQLite -> CSV -> legacy TeX",
        "sqlite_primary": False,
        "fallback_used": False,
        "fallback_error": "",
    }


def _parse_datetime(value: Any) -> _datetime.datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    normalized = text.replace("Z", "+00:00")
    for parser in (
        lambda item: _datetime.datetime.fromisoformat(item),
        lambda item: _datetime.datetime.strptime(item, "%Y-%m-%d %H:%M:%S"),
        lambda item: _datetime.datetime.strptime(item, "%Y-%m-%d"),
    ):
        try:
            parsed = parser(normalized)
            if parsed.tzinfo:
                parsed = parsed.astimezone().replace(tzinfo=None)
            return parsed
        except ValueError:
            continue
    return None


def _add_activity(stats: dict[str, Any], when: _datetime.datetime | None, count: int = 1) -> None:
    if when is None:
        return
    event_date = when.date().isoformat()
    event_hour = f"{when.hour:02d}"
    stats["daily_activity"][event_date] = stats["daily_activity"].get(event_date, 0) + count
    hourly_counts = stats["hourly_activity_by_day"]
    if event_date not in hourly_counts:
        hourly_counts[event_date] = {f"{hour:02d}": 0 for hour in range(24)}
    hourly_counts[event_date][event_hour] += count


def _merge_legacy_calendar_activity(stats: dict[str, Any], log_path=None, *,
                                    index_path=None, local_path=None, operation_path=None,
                                    archive_index_path=None) -> None:
    """Add pre-migration history and fill dates without formal activity."""
    formal_days = {day for day, count in stats["daily_activity"].items() if count}
    counts: dict[str, dict[str, int]] = {}
    covered: set[tuple[str, str]] = set()
    seen: set[tuple[str, str, str]] = set()

    def csv_rows(path):
        if not path:
            return []
        try:
            with open(path, encoding="utf-8-sig", newline="") as source:
                return list(csv.DictReader(source))
        except (OSError, UnicodeError, csv.Error):
            return []

    def db_rows(path, sql, params=()):
        if not path:
            return []
        from contextlib import closing
        try:
            with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as conn:
                return conn.execute(sql, params).fetchall()
        except (OSError, sqlite3.Error):
            return []

    def record(timestamp, path, kind, source, *, covered_days=None):
        path = str(path or "").strip().replace("\\", "/").casefold().lstrip("/")
        path = path.rsplit("/chapters/", 1)[-1] if "/chapters/" in path else path.removeprefix("chapters/")
        when = _parse_datetime(timestamp)
        if not when or not path.endswith(".tex") or "-wk-" in path:
            return
        day = when.date().isoformat()
        if day in formal_days or (covered_days is not None and (day, path) in covered_days):
            return
        key = (when.isoformat(), kind, path)
        if key in seen:
            return
        seen.add(key)
        covered.add((day, path))
        daily = counts.setdefault(day, {})
        daily[source] = daily.get(source, 0) + 1

    for row in csv_rows(log_path):
        action = (row.get("Action") or "").strip()
        if action in {"已新建", "已覆盖"}:
            record(row.get("Timestamp"), row.get("FilePath") or row.get("FileName"),
                   "new" if action == "已新建" else "edit", "旧录题日志")
    for when, path in db_rows(operation_path, """
        SELECT created_at, path FROM operation_events
        WHERE status='success' AND action IN ('update_question_content', 'update_question_meta')
        """):
        record(when, path, "edit", "旧操作日志")

    logged = covered.copy()
    for when, path, kind in db_rows(local_path, """
        SELECT datetime(created_at, 'unixepoch', 'localtime'), relative_path, event_type
        FROM activity_events WHERE event_type IN ('new_question', 'modified_question')"""):
        record(when, path, "new" if kind == "new_question" else "edit", "旧题库活动", covered_days=logged)

    for row in csv_rows(index_path):
        path = row.get("相对文件路径")
        created = row.get("初次录入的时间")
        modified = row.get("最后修改时间")
        record(created, path, "index", "旧索引时间", covered_days=covered)
        record(modified, path, "index", "旧索引时间", covered_days=covered)

    for row in csv_rows(archive_index_path):
        record(row.get("Date"), row.get("Path"), "index", "历史索引备份", covered_days=covered)

    stats["daily_activity"].update({day: sum(items.values()) for day, items in counts.items()})
    stats["legacy_activity_days"] = sorted(counts)
    stats["legacy_activity_sources"] = counts


def _json_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value or "").strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, list):
        return [str(item).strip() for item in parsed if str(item).strip()]
    return [item.strip() for item in re.split(r"[，,;；\n]+", text) if item.strip()]


def _subject_labels(value: Any) -> list[str]:
    labels = [item.strip() for item in re.split(r"[，,]", str(value or "")) if item.strip()]
    return list(dict.fromkeys(labels)) or ["未分类"]


_STATISTICS_QUESTION_FILTER = """
    COALESCE(l.legacy_file_path, q.legacy_file_path, '') NOT LIKE '%-WK-%'
    AND (
        q.question_id IS NULL OR q.question_id NOT IN (
            SELECT pq.question_id
            FROM paper p
            JOIN paper_question pq ON pq.paper_id = p.paper_id
            WHERE p.paper_series = 'WK' AND pq.question_id IS NOT NULL
        )
    )
"""

_STATISTICS_QUESTION_IDS = "SELECT question_id FROM temp.statistics_question_scope"


def _store_statistics_question_scope(conn: sqlite3.Connection, rows: list[dict[str, Any]]) -> None:
    # The main database is open with mode=ro. Allow writes only while building
    # the connection-local, in-memory table used by the related queries.
    conn.execute("PRAGMA query_only = OFF")
    try:
        conn.execute("""
            CREATE TEMP TABLE statistics_question_scope (
                question_id TEXT PRIMARY KEY
            ) WITHOUT ROWID
        """)
        conn.executemany(
            "INSERT INTO temp.statistics_question_scope VALUES (?)",
            ((row["question_id"],) for row in rows if row["question_id"] is not None),
        )
    finally:
        conn.execute("PRAGMA query_only = ON")


def _sqlite_subject_coverage_counts(
    conn: sqlite3.Connection,
    rows: list[dict[str, Any]],
) -> dict[str, int]:
    if not rows or not _table_exists(conn, "question_knowledge_area") or not _table_exists(conn, "knowledge_area"):
        return {}

    linked: dict[str, list[str]] = {}
    for row in conn.execute(
        f"""
        SELECT qka.question_id, ka.name
        FROM question_knowledge_area qka
        JOIN knowledge_area ka ON ka.knowledge_area_id = qka.knowledge_area_id
        WHERE qka.question_id IN ({_STATISTICS_QUESTION_IDS})
        ORDER BY qka.question_id, qka.is_primary DESC, qka.created_at, ka.sort_order, ka.name
        """
    ):
        linked.setdefault(str(row["question_id"]), []).append(str(row["name"]))

    counts: dict[str, int] = {}
    for question in rows:
        question_id = str(question.get("question_id") or "")
        labels = list(dict.fromkeys(linked.get(question_id, [])))
        if not labels:
            labels = _subject_labels(question.get("subject_name"))
        for label in labels:
            counts[label] = counts.get(label, 0) + 1
    return counts


def _numeric_difficulty(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _difficulty_label(value: float) -> str:
    if value <= 2.0:
        return "0-2星 (基础)"
    if value <= 4.0:
        return "3-4星 (中档)"
    return "5-6星 (压轴)"


def _is_wk_csv_row(row: dict[str, Any]) -> bool:
    return (row.get("试卷类型", "") or "").strip() == "WK"


def _is_wk_tex_path(path: str) -> bool:
    normalized = str(path or "").replace("\\", "/")
    return "-WK-" in normalized


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


class StatisticsSnapshotChanged(RuntimeError):
    """The dashboard cache key no longer identifies the read snapshot."""


def _tracked_statistics_token(conn: sqlite3.Connection) -> tuple[str, int, str] | None:
    if not _table_exists(conn, "statistics_cache_revision"):
        return None
    row = conn.execute("SELECT revision FROM statistics_cache_revision WHERE singleton_id = 1").fetchone()
    if not row:
        return None
    schema_version = conn.execute("PRAGMA schema_version").fetchone()[0]
    return ("tracked", schema_version, row[0])


def statistics_change_token(db_path: str | os.PathLike[str] | None = None) -> tuple:
    """Key statistics on formal content, with a file fallback for older databases."""
    with readonly_database_connection(db_path) as conn:
        conn.execute("BEGIN")
        token = _tracked_statistics_token(conn)
    return token or ("file", database_change_token(db_path))


def _check_statistics_snapshot(conn: sqlite3.Connection, expected_token: tuple | None) -> None:
    if expected_token and expected_token[0] == "tracked" and _tracked_statistics_token(conn) != expected_token:
        raise StatisticsSnapshotChanged("读取统计期间题库已有更新。")


def _sqlite_question_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    if not _table_exists(conn, "question"):
        raise RuntimeError("SQLite 数据库缺少 question 表")

    sql = f"""
        SELECT
            q.question_id,
            q.difficulty,
            q.tags_json,
            (
                INSTR(q.canonical_tex, :tikz) > 0
                OR INSTR(q.stem_tex, :tikz) > 0
                OR INSTR(q.answer_tex, :tikz) > 0
                OR INSTR(q.solution_tex, :tikz) > 0
            ) AS has_tikz,
            q.created_at,
            q.updated_at,
            COALESCE(qt.name, '未知') AS question_type_name,
            COALESCE(primary_ka.name, l.detected_chapter, '未分类') AS subject_name
        FROM question q
        LEFT JOIN question_type qt ON qt.question_type_id = q.question_type_id
        LEFT JOIN legacy_question_map l ON l.question_id = q.question_id
        LEFT JOIN (
            SELECT
                qka.question_id,
                MIN(ka.name) AS name
            FROM question_knowledge_area qka
            JOIN knowledge_area ka ON ka.knowledge_area_id = qka.knowledge_area_id
            WHERE qka.is_primary = 1
            GROUP BY qka.question_id
        ) primary_ka ON primary_ka.question_id = q.question_id
        WHERE {_STATISTICS_QUESTION_FILTER}
        ORDER BY q.question_id
    """
    return [dict(row) for row in conn.execute(sql, {"tikz": r"\begin{tikzpicture}"})]


def _sqlite_revision_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    if not _table_exists(conn, "question_revision"):
        return []
    # The dashboard reads nearly every revision. Walking the question_id
    # index would fetch large snapshot rows in random order.
    rows = conn.execute(
        f"""
        SELECT question_id, COALESCE(NULLIF(change_source, ''), '未标注') AS source, created_at
        FROM question_revision NOT INDEXED
        WHERE question_id IN ({_STATISTICS_QUESTION_IDS})
        """
    ).fetchall()
    return [dict(row) for row in rows]


def _group_counts(
    conn: sqlite3.Connection,
    sql: str,
    params: tuple[Any, ...] = (),
    *,
    empty_label: str = "未标注",
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in conn.execute(sql, params).fetchall():
        label = str(row[0] or "").strip() or empty_label
        counts[label] = int(row[1] or 0)
    return counts


def _scalar_count(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> int:
    row = conn.execute(sql, params).fetchone()
    return int(row[0] or 0) if row else 0


def _sqlite_link_counts(conn: sqlite3.Connection, table: str) -> tuple[int, int]:
    relation_count, question_count = conn.execute(
        f"""
        SELECT COUNT(*), COUNT(DISTINCT question_id)
        FROM {table}
        WHERE question_id IN ({_STATISTICS_QUESTION_IDS})
        """
    ).fetchone()
    return relation_count, question_count


_SQLITE_STATISTICS_SOURCE = {
    "source": "sqlite",
    "source_label": "SQLite 正式库",
    "source_detail": "读取 data/mathcyclus.sqlite3 的结构化字段",
    "sqlite_primary": True,
    "fallback_used": False,
}


def _sqlite_headline_counts(conn: sqlite3.Connection, total_questions: int) -> dict[str, int]:
    stats = {
        "total_questions": total_questions,
        "paper_count": 0,
        "book_count": 0,
        "textbook_count": 0,
        "supplementary_book_count": 0,
        "topic_count": 0,
    }
    if not total_questions:
        return stats

    if _table_exists(conn, "paper") and _table_exists(conn, "paper_question"):
        stats["paper_count"] = _scalar_count(
            conn, "SELECT COUNT(*) FROM paper WHERE COALESCE(paper_series, '') <> 'WK'",
        )
    if _table_exists(conn, "topic") and _table_exists(conn, "topic_question"):
        stats["topic_count"] = _scalar_count(conn, "SELECT COUNT(*) FROM topic")
    if _table_exists(conn, "book"):
        stats["book_count"] = _scalar_count(conn, "SELECT COUNT(*) FROM book")
        if any(column[1] == "source_code" for column in conn.execute("PRAGMA table_info(book)")):
            counts = _group_counts(conn, "SELECT source_code, COUNT(*) FROM book GROUP BY source_code")
            stats["textbook_count"] = counts.get("JC", 0)
            stats["supplementary_book_count"] = counts.get("JF", 0)
        else:
            stats["textbook_count"] = stats["book_count"]
    return stats


def get_statistics_headline_from_sqlite(
    db_path: str | os.PathLike[str] | None = None, *, expected_token: tuple | None = None,
) -> dict[str, Any]:
    """Read the dashboard totals without pulling question bodies or activity."""
    with readonly_database_connection(db_path) as conn:
        conn.execute("BEGIN")
        _check_statistics_snapshot(conn, expected_token)
        # A complete legacy map with no WK exclusions lets SQLite use only
        # covering indexes, avoiding the large question and revision bodies.
        if (
            not conn.execute("SELECT 1 FROM paper WHERE paper_series='WK' LIMIT 1").fetchone()
            and not conn.execute(
                "SELECT 1 FROM legacy_question_map "
                "WHERE legacy_file_path IS NULL OR legacy_file_path LIKE '%-WK-%' LIMIT 1"
            ).fetchone()
            and not conn.execute(
                "SELECT 1 FROM question q WHERE NOT EXISTS "
                "(SELECT 1 FROM legacy_question_map l WHERE l.question_id=q.question_id) LIMIT 1"
            ).fetchone()
        ):
            total = _scalar_count(conn, "SELECT COUNT(*) FROM question")
            return {**_SQLITE_STATISTICS_SOURCE, **_sqlite_headline_counts(conn, total)}
        total = _scalar_count(
            conn,
            f"""
            SELECT COUNT(*)
            FROM question q
            LEFT JOIN legacy_question_map l ON l.question_id = q.question_id
            WHERE {_STATISTICS_QUESTION_FILTER}
            """,
        )
        return {**_SQLITE_STATISTICS_SOURCE, **_sqlite_headline_counts(conn, total)}


def _sqlite_relation_statistics(conn: sqlite3.Connection) -> dict[str, Any]:
    stats: dict[str, Any] = {}

    if _table_exists(conn, "paper") and _table_exists(conn, "paper_question"):
        stats["paper_relation_count"], stats["paper_linked_questions"] = _sqlite_link_counts(conn, "paper_question")
        stats["year_counts"] = _group_counts(
            conn,
            f"""
            SELECT COALESCE(CAST(p.year AS TEXT), ''), COUNT(DISTINCT pq.question_id)
            FROM paper_question pq
            JOIN paper p ON p.paper_id = pq.paper_id
            WHERE pq.question_id IN ({_STATISTICS_QUESTION_IDS})
              AND COALESCE(p.paper_series, '') <> 'WK'
            GROUP BY p.year
            ORDER BY p.year DESC
            """,
        )
        stats["source_series_counts"] = _group_counts(
            conn,
            f"""
            SELECT COALESCE(NULLIF(p.paper_series, ''), '未标注'), COUNT(DISTINCT pq.question_id)
            FROM paper_question pq
            JOIN paper p ON p.paper_id = pq.paper_id
            WHERE pq.question_id IN ({_STATISTICS_QUESTION_IDS})
              AND COALESCE(p.paper_series, '') <> 'WK'
            GROUP BY COALESCE(NULLIF(p.paper_series, ''), '未标注')
            ORDER BY COUNT(DISTINCT pq.question_id) DESC
            """,
        )
        stats["track_counts"] = _group_counts(
            conn,
            f"""
            SELECT COALESCE(NULLIF(p.track, ''), '未标注'), COUNT(DISTINCT pq.question_id)
            FROM paper_question pq
            JOIN paper p ON p.paper_id = pq.paper_id
            WHERE pq.question_id IN ({_STATISTICS_QUESTION_IDS})
              AND COALESCE(p.paper_series, '') <> 'WK'
            GROUP BY COALESCE(NULLIF(p.track, ''), '未标注')
            ORDER BY COUNT(DISTINCT pq.question_id) DESC
            """,
        )

    if _table_exists(conn, "topic") and _table_exists(conn, "topic_question"):
        stats["topic_link_count"], stats["topic_linked_questions"] = _sqlite_link_counts(conn, "topic_question")
        stats["topic_counts"] = _group_counts(
            conn,
            f"""
            SELECT t.name, COUNT(tq.question_id)
            FROM topic_question tq
            JOIN topic t ON t.topic_id = tq.topic_id
            WHERE tq.question_id IN ({_STATISTICS_QUESTION_IDS})
            GROUP BY t.topic_id, t.name
            ORDER BY COUNT(tq.question_id) DESC, t.name
            """,
        )

    if _table_exists(conn, "book") and _table_exists(conn, "book_exercise_question"):
        stats["book_link_count"], stats["book_linked_questions"] = _sqlite_link_counts(conn, "book_exercise_question")
        stats["book_counts"] = _group_counts(
            conn,
            f"""
            SELECT b.title, COUNT(beq.question_id)
            FROM book_exercise_question beq
            JOIN book b ON b.book_id = beq.book_id
            WHERE beq.question_id IN ({_STATISTICS_QUESTION_IDS})
            GROUP BY b.book_id, b.title
            ORDER BY COUNT(beq.question_id) DESC, b.title
            """,
        )

    if _table_exists(conn, "question_asset"):
        stats["asset_count"], stats["asset_linked_questions"] = _sqlite_link_counts(conn, "question_asset")

    return stats


def get_statistics_from_sqlite(
    db_path: str | os.PathLike[str] | None = None, *,
    expected_token: tuple | None = None,
    legacy_activity_log: str | os.PathLike[str] | None = None,
    legacy_activity_index: str | os.PathLike[str] | None = None,
    legacy_activity_local_db: str | os.PathLike[str] | None = None,
    legacy_operation_log: str | os.PathLike[str] | None = None,
    legacy_activity_archive: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    # Keep the legacy calendar outside the persistent cache. It has its own
    # files and can change independently of the formal database revision.
    path = cache_path(db_path, "statistics")
    key = None
    stats = None
    if path is not None:
        token = statistics_change_token(db_path)
        if expected_token is not None and token != expected_token:
            raise StatisticsSnapshotChanged("读取统计期间题库已有更新。")
        if token[0] == "tracked":
            key = (1, token, _datetime.date.today().isoformat())
            cached = read_cache(path, key)
            if isinstance(cached, dict) and empty_statistics().keys() <= cached.keys():
                stats = cached
    if stats is None:
        stats = _formal_statistics(db_path, expected_token)
        if key and statistics_change_token(db_path) == key[1]:
            write_cache(path, key, stats)
    if any((legacy_activity_log, legacy_activity_index, legacy_activity_local_db,
            legacy_operation_log, legacy_activity_archive)):
        _merge_legacy_calendar_activity(
            stats, legacy_activity_log, index_path=legacy_activity_index,
            local_path=legacy_activity_local_db, operation_path=legacy_operation_log,
            archive_index_path=legacy_activity_archive,
        )
    return stats


def _formal_statistics(db_path, expected_token):
    stats = empty_statistics()
    stats.update(_SQLITE_STATISTICS_SOURCE)

    with readonly_database_connection(db_path) as conn:
        # Bound the read-only dashboard's mapping to the file size on 64-bit
        # Windows. SQLite can use ordinary reads for the remainder of the file.
        if sys.platform == "win32" and sys.maxsize > 2**32:
            try:
                size = min(os.path.getsize(resolve_database_path(db_path)), 2**31 - 65536)
                conn.execute(f"PRAGMA mmap_size = {size}").fetchone()
            except (OSError, sqlite3.OperationalError):
                pass
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.execute("BEGIN")
        _check_statistics_snapshot(conn, expected_token)
        rows = _sqlite_question_rows(conn)
        stats.update(_sqlite_headline_counts(conn, len(rows)))
        revision_rows = []
        relation_stats = {}
        subject_coverage_counts = {}
        if rows:
            _store_statistics_question_scope(conn, rows)
            revision_rows = _sqlite_revision_rows(conn)
            relation_stats = _sqlite_relation_statistics(conn)
            subject_coverage_counts = _sqlite_subject_coverage_counts(conn, rows)

    stats.update(relation_stats)
    # Reuse the same snapshot used for the activity calendar.
    counts = Counter(row["source"] for row in revision_rows)
    stats["revision_source_counts"] = {
        str(label).strip() or "未标注": n for label, n in counts.most_common()
    }
    stats["subject_coverage_counts"] = subject_coverage_counts
    today = _datetime.date.today()
    tikz_question_ids: set[str] = set()
    created_today_tikz: set[str] = set()
    modified_today_tikz: set[str] = set()
    created_dates: dict[str, _datetime.date] = {}
    revision_today_question_ids: set[str] = set()

    for row in rows:
        question_id = str(row.get("question_id") or "")
        if row["has_tikz"]:
            tikz_question_ids.add(question_id)

        subject = _subject_labels(row.get("subject_name"))[0]
        stats["subject_counts"][subject] = stats["subject_counts"].get(subject, 0) + 1

        question_type = str(row.get("question_type_name") or "未知").strip() or "未知"
        stats["type_counts"][question_type] = stats["type_counts"].get(question_type, 0) + 1

        diff_value = _numeric_difficulty(row.get("difficulty"))
        if diff_value is not None:
            stats["total_difficulty"] += diff_value
            stats["difficulty_count"] += 1
            label = _difficulty_label(diff_value)
            stats["difficulty_dist"][label] = stats["difficulty_dist"].get(label, 0) + 1

        for tag in _json_list(row.get("tags_json")):
            stats["tag_counts"][tag] = stats["tag_counts"].get(tag, 0) + 1

        created_at = _parse_datetime(row.get("created_at"))
        updated_at = _parse_datetime(row.get("updated_at"))
        if created_at:
            created_dates[question_id] = created_at.date()
            _add_activity(stats, created_at)
            if created_at.date() == today:
                stats["today_new_questions"] += 1
                if question_id in tikz_question_ids:
                    created_today_tikz.add(question_id)
        if updated_at and (not created_at or updated_at.replace(microsecond=0) > created_at.replace(microsecond=0)):
            if not created_at or updated_at.date() != created_at.date():
                _add_activity(stats, updated_at)

    for revision in revision_rows:
        question_id = str(revision.get("question_id") or "")
        created_at = _parse_datetime(revision.get("created_at"))
        if not created_at:
            continue
        _add_activity(stats, created_at)
        if created_at.date() == today:
            revision_today_question_ids.add(question_id)
            if question_id in tikz_question_ids and created_dates.get(question_id) != today:
                modified_today_tikz.add(question_id)

    if revision_today_question_ids:
        stats["today_mod_questions"] = sum(
            1
            for question_id in revision_today_question_ids
            if created_dates.get(question_id) != today
        )
    else:
        stats["today_mod_questions"] = sum(
            1
            for row in rows
            if (
                (updated_at := _parse_datetime(row.get("updated_at")))
                and updated_at.date() == today
                and created_dates.get(str(row.get("question_id") or "")) != today
            )
        )

    stats["total_tikz"] = len(tikz_question_ids)
    stats["today_new_tikz"] = len(created_today_tikz)
    stats["today_mod_tikz"] = len(modified_today_tikz)
    return stats


def _csv_rows_for_statistics() -> list[dict[str, Any]]:
    from utils.csv_ops import read_csv_index

    return [row for row in read_csv_index() if not _is_wk_csv_row(row)]


def get_statistics_from_csv() -> dict[str, Any]:
    from utils.local_stats import sync_question_activity

    stats = empty_statistics()
    stats.update(
        {
            "source": "csv",
            "source_label": "CSV 索引缓存",
            "source_detail": "SQLite 不可用时读取 utils/题库索引表.csv",
            "sqlite_primary": False,
            "fallback_used": True,
        }
    )
    csv_data = _csv_rows_for_statistics()
    stats["total_questions"] = len(csv_data)
    stats.update(sync_question_activity(csv_data))

    for row in csv_data:
        if row.get("包含TikZ绘图") == "是":
            stats["total_tikz"] += 1

        subjects = _subject_labels(row.get("知识板块"))
        subject = subjects[0]
        stats["subject_counts"][subject] = stats["subject_counts"].get(subject, 0) + 1
        for label in subjects:
            stats["subject_coverage_counts"][label] = stats["subject_coverage_counts"].get(label, 0) + 1

        question_type = row.get("题型", "未知") or "未知"
        stats["type_counts"][question_type] = stats["type_counts"].get(question_type, 0) + 1

        diff_value = _numeric_difficulty(row.get("难度星级", ""))
        if diff_value is not None:
            stats["total_difficulty"] += diff_value
            stats["difficulty_count"] += 1
            label = _difficulty_label(diff_value)
            stats["difficulty_dist"][label] = stats["difficulty_dist"].get(label, 0) + 1

        for tag in _json_list(row.get("标签", "")):
            stats["tag_counts"][tag] = stats["tag_counts"].get(tag, 0) + 1

    return stats


def get_statistics_from_legacy_tex(chapters_dir: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    stats = empty_statistics()
    stats.update(
        {
            "source": "legacy_tex",
            "source_label": "旧 TeX 扫描兜底",
            "source_detail": "SQLite 和 CSV 均不可用时扫描 chapters 目录",
            "sqlite_primary": False,
            "fallback_used": True,
        }
    )
    root_dir = os.fspath(chapters_dir or CHAPTERS_DIR)
    today_start = _datetime.datetime.combine(_datetime.date.today(), _datetime.time.min).timestamp()
    if not os.path.exists(root_dir):
        return stats

    for root, _, files in os.walk(root_dir):
        is_tikz_dir = "相关图" in root
        for file_name in files:
            if not file_name.endswith(".tex"):
                continue
            if file_name.startswith("content_"):
                continue
            file_path = os.path.join(root, file_name)
            relative_path = os.path.relpath(file_path, root_dir)
            if _is_wk_tex_path(relative_path):
                continue
            try:
                stat_info = os.stat(file_path)
            except OSError:
                continue

            created_at = _datetime.datetime.fromtimestamp(stat_info.st_ctime)
            updated_at = _datetime.datetime.fromtimestamp(stat_info.st_mtime)
            _add_activity(stats, created_at)
            if updated_at.date() != created_at.date():
                _add_activity(stats, updated_at)

            is_today_created = stat_info.st_ctime >= today_start
            is_today_modified = stat_info.st_mtime >= today_start and not is_today_created
            if is_tikz_dir or " 图" in file_name:
                stats["total_tikz"] += 1
                if is_today_created:
                    stats["today_new_tikz"] += 1
                elif is_today_modified:
                    stats["today_mod_tikz"] += 1
            else:
                stats["total_questions"] += 1
                if is_today_created:
                    stats["today_new_questions"] += 1
                elif is_today_modified:
                    stats["today_mod_questions"] += 1
    return stats


def get_statistics_sqlite_first(db_path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Return dashboard statistics with SQLite -> CSV -> legacy TeX fallback."""
    target_db = Path(resolve_database_path(db_path or DEFAULT_DATABASE_PATH))
    sqlite_error = ""
    if target_db.exists() and target_db.stat().st_size > 0:
        try:
            return get_statistics_from_sqlite(str(target_db))
        except Exception as exc:
            sqlite_error = str(exc)

    return get_statistics_fallback(sqlite_error)


def get_statistics_fallback(sqlite_error: str = "") -> dict[str, Any]:
    """Read compatibility sources with the original fallback diagnostics."""
    try:
        stats = get_statistics_from_csv()
        if sqlite_error:
            stats["fallback_error"] = f"SQLite 统计失败，已回退 CSV：{sqlite_error}"
        return stats
    except Exception as csv_exc:
        stats = get_statistics_from_legacy_tex()
        if sqlite_error:
            stats["fallback_error"] = f"SQLite 统计失败：{sqlite_error}；CSV 统计失败：{csv_exc}"
        else:
            stats["fallback_error"] = f"CSV 统计失败，已回退旧 TeX 扫描：{csv_exc}"
        return stats
