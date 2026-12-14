"""Read-only query helpers for the structured SQLite question bank."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterator

from services.database_service import database_change_token, readonly_database_connection, resolve_database_path, row_to_dict
from services.book_service import BOOK_SECTION_DESCENDANTS_SQL
from services.read_cache_service import cached_database_read
from utils.core_config import SOURCE_KIND_OPTIONS, book_source_code


_SEARCH_FIELDS = (
    "q.question_id",
    "q.legacy_id",
    "q.stem_tex",
    "q.answer_tex",
    "q.solution_tex",
    "q.tags_json",
    "q.note",
    "q.canonical_tex",
    "q.raw_source_tex",
    "l.legacy_file_path",
    "l.detected_chapter",
    "l.detected_source",
    "l.detected_topic",
)

_SEARCH_RELATIONS = (
    (
        "q.question_type_id", "qt.question_type_id", "question_type qt",
        "qt.code LIKE ? OR qt.name LIKE ?", 2,
    ),
    (
        "q.question_id", "qka.question_id",
        "question_knowledge_area qka JOIN knowledge_area ka USING (knowledge_area_id)",
        "ka.name LIKE ?", 1,
    ),
    (
        "q.question_id", "pq.question_id", "paper_question pq JOIN paper p USING (paper_id)",
        """
        p.paper_name LIKE ?
        OR p.source_name LIKE ?
        OR p.track LIKE ?
        OR p.paper_series LIKE ?
        OR CAST(p.year AS TEXT) LIKE ?
        OR pq.question_number LIKE ?
        OR pq.sub_number LIKE ?
        """,
        7,
    ),
)

_KEYWORD_PREFIX_PATTERN = re.compile(
    r"^(?:id|ID|题目ID|旧ID|标签|tag|tags|知识点|来源|试卷|题号)\s*[:：]\s*(?P<term>.+)$"
)


@dataclass(frozen=True)
class QuestionListFilters:
    keyword: str = ""
    year: int | None = None
    chapter: str = ""
    source_kind: str = ""
    paper_series: str = ""
    source: str = ""
    question_number: str = ""
    question_type_id: int | None = None
    difficulty: int | None = None
    limit: int = 20
    offset: int = 0
    book_id: str = ""
    book_section_id: str = ""
    book_title: str = ""
    # None leaves the scope unrestricted. An empty selection must match nothing.
    question_ids: tuple[str, ...] | None = None
    chapter_variants: tuple[str, ...] = ()


def _safe_limit(value: int) -> int:
    return max(1, min(int(value or 20), 100))


def _safe_offset(value: int) -> int:
    return max(0, int(value or 0))


def _fts_query(value: str) -> str:
    """Quote a term for FTS5 while keeping punctuation literal."""
    return '"' + str(value).replace('"', '""') + '"'


def get_question_bank_availability(db_path: str | None = None) -> dict[str, Any]:
    """Return whether a SQLite database can serve question browse pages."""
    target = Path(resolve_database_path(db_path))
    if not target.exists():
        return {
            "status": "missing",
            "path": str(target),
            "exists": False,
            "has_schema": False,
            "question_count": 0,
            "ready_for_browse": False,
        }
    if target.stat().st_size <= 0:
        return {
            "status": "empty_file",
            "path": str(target),
            "exists": True,
            "has_schema": False,
            "question_count": 0,
            "ready_for_browse": False,
        }

    try:
        with readonly_database_connection(str(target)) as conn:
            has_question_table = bool(
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'question'"
                ).fetchone()
            )
            if not has_question_table:
                return {
                    "status": "missing_question_table",
                    "path": str(target),
                    "exists": True,
                    "has_schema": False,
                    "question_count": 0,
                    "ready_for_browse": False,
                }
            question_count = int(conn.execute("SELECT COUNT(*) FROM question").fetchone()[0])
    except Exception as exc:
        return {
            "status": "error",
            "path": str(target),
            "exists": True,
            "has_schema": False,
            "question_count": 0,
            "ready_for_browse": False,
            "error": str(exc),
        }

    return {
        "status": "ready" if question_count > 0 else "empty",
        "path": str(target),
        "exists": True,
        "has_schema": True,
        "question_count": question_count,
        "ready_for_browse": question_count > 0,
    }


def _split_keyword_terms(keyword: str) -> list[str]:
    """Split exact-search text into non-empty terms; slash means AND."""
    normalized = str(keyword or "").replace("／", "/")
    terms: list[str] = []
    for raw_term in normalized.split("/"):
        term = raw_term.strip()
        if not term:
            continue
        prefix_match = _KEYWORD_PREFIX_PATTERN.match(term)
        if prefix_match:
            term = prefix_match.group("term").strip()
        if term:
            terms.append(term)
    return terms


def _where_with_extra_condition(where_sql: str, condition: str) -> str:
    if where_sql:
        return f"{where_sql} AND ({condition})"
    return f"WHERE ({condition})"


def _build_where(filters: QuestionListFilters, *, for_count: bool = False) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if filters.question_ids is not None:
        clauses.append("q.question_id IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(filters.question_ids))

    if filters.year is not None:
        clauses.append("l.detected_year = ?")
        params.append(filters.year)

    source_code = book_source_code(filters.source_kind)
    series_code = book_source_code(filters.paper_series)
    if source_code and series_code and source_code != series_code:
        clauses.append("0")
    book_code = source_code or series_code
    if filters.source_kind and not source_code:
        source_kind_exists = {
            "试卷": "EXISTS (SELECT 1 FROM paper_question pq WHERE pq.question_id = q.question_id)",
            "专题": "EXISTS (SELECT 1 FROM topic_question tq WHERE tq.question_id = q.question_id)",
            "未标记来源": (
                "NOT EXISTS (SELECT 1 FROM paper_question pq WHERE pq.question_id = q.question_id) "
                "AND NOT EXISTS (SELECT 1 FROM book_exercise_question beq WHERE beq.question_id = q.question_id) "
                "AND NOT EXISTS (SELECT 1 FROM topic_question tq WHERE tq.question_id = q.question_id)"
            ),
            "其他": (
                "NOT EXISTS (SELECT 1 FROM paper_question pq WHERE pq.question_id = q.question_id) "
                "AND NOT EXISTS (SELECT 1 FROM book_exercise_question beq WHERE beq.question_id = q.question_id) "
                "AND NOT EXISTS (SELECT 1 FROM topic_question tq WHERE tq.question_id = q.question_id)"
            ),
        }.get(filters.source_kind)
        if source_kind_exists:
            clauses.append(source_kind_exists)

    if filters.paper_series and not series_code:
        if filters.paper_series == "__UNMARKED_SOURCE__":
            clauses.append("NOT EXISTS (SELECT 1 FROM paper_question pq WHERE pq.question_id = q.question_id)")
        else:
            clauses.append(
                "EXISTS (SELECT 1 FROM paper_question pq JOIN paper p ON p.paper_id = pq.paper_id "
                "WHERE pq.question_id = q.question_id AND p.paper_series = ?)"
            )
            params.append(filters.paper_series)

    if filters.chapter and filters.chapter_variants:
        marks = ",".join("?" for _ in filters.chapter_variants)
        clauses.append(f"l.detected_chapter IN ({marks})")
        params.extend(filters.chapter_variants)
    elif filters.chapter:
        clauses.append("l.detected_chapter = ?")
        params.append(filters.chapter)

    if filters.source:
        clauses.append("l.detected_source = ?")
        params.append(filters.source)

    if book_code or filters.book_id or filters.book_title:
        book_conditions = ["beq.question_id = q.question_id"]
        if book_code:
            book_conditions.append("b.source_code = ?")
            params.append(book_code)
        if filters.book_id:
            book_conditions.append("beq.book_id = ?")
            params.append(filters.book_id)
            if filters.book_section_id:
                book_conditions.append(f"beq.section_id IN ({BOOK_SECTION_DESCENDANTS_SQL})")
                params.append(filters.book_section_id)
        elif filters.book_title:
            book_conditions.append("b.title = ?")
            params.append(filters.book_title)
        clauses.append(
            "EXISTS (SELECT 1 FROM book_exercise_question beq JOIN book b USING(book_id) "
            f"WHERE {' AND '.join(book_conditions)})"
        )

    if filters.question_number:
        clauses.append("l.detected_question_number = ?")
        params.append(filters.question_number)

    if filters.question_type_id is not None:
        clauses.append("q.question_type_id = ?")
        params.append(filters.question_type_id)

    if filters.difficulty is not None:
        clauses.append("q.difficulty = ?")
        params.append(filters.difficulty)

    # For an unfiltered count, compute each relation's matching IDs once.
    # Scoped queries and paginated reads benefit from the indexed lookups in EXISTS.
    collect_related_ids = for_count and not clauses
    for term in _split_keyword_terms(filters.keyword):
        like = f"%{term}%"
        if len(term) >= 3:
            term_clauses = [
                "q.question_id IN (SELECT qs.question_id FROM question_search qs "
                "WHERE qs.search_text MATCH ?)",
            ]
            params.append(_fts_query(term))
        else:
            term_clauses = [f"{field} LIKE ?" for field in _SEARCH_FIELDS]
            params.extend([like] * len(_SEARCH_FIELDS))

        for outer_key, inner_key, tables, condition, placeholder_count in _SEARCH_RELATIONS:
            if collect_related_ids:
                term_clauses.append(f"{outer_key} IN (SELECT {inner_key} FROM {tables} WHERE {condition})")
            else:
                term_clauses.append(f"EXISTS (SELECT 1 FROM {tables} WHERE {inner_key} = {outer_key} AND ({condition}))")
            params.extend([like] * placeholder_count)
        clauses.append(" OR ".join(term_clauses))

    if not clauses:
        return "", params
    return "WHERE " + " AND ".join(f"({clause})" for clause in clauses), params


def list_questions(
    db_path: str | None = None,
    filters: QuestionListFilters | None = None,
    *,
    _connection: sqlite3.Connection | None = None,
) -> list[dict]:
    """Return paginated question summaries from SQLite."""
    return list(iter_question_summaries(db_path, filters, _connection=_connection))


def iter_question_summaries(
    db_path: str | None = None,
    filters: QuestionListFilters | None = None,
    *,
    max_rows: int | None = None,
    _connection: sqlite3.Connection | None = None,
) -> Iterator[dict]:
    """Stream ordered summaries, optionally overriding the page size for bulk reads."""
    filters = filters or QuestionListFilters()
    where_sql, params = _build_where(filters)
    # SQLite uses a negative limit for an uncapped result set.
    limit = _safe_limit(filters.limit) if max_rows is None else max_rows
    params.extend([limit if limit > 0 else -1, _safe_offset(filters.offset)])

    sql = f"""
        SELECT
            q.question_id,
            q.legacy_id,
            q.question_type_id,
            q.difficulty,
            q.tags_json,
            q.note,
            q.usage_count,
            q.stem_tex,
            q.choices_json,
            q.answer_tex,
            q.solution_tex,
            q.created_at,
            q.updated_at,
            l.legacy_file_path,
            l.detected_chapter,
            l.detected_year,
            l.detected_source,
            l.detected_question_number,
            l.detected_topic
        FROM question q
        LEFT JOIN legacy_question_map l ON l.question_id = q.question_id
        {where_sql}
        ORDER BY q.question_id
        LIMIT ? OFFSET ?
    """
    with readonly_database_connection(db_path, connection=_connection) as conn:
        for row in conn.execute(sql, params):
            yield dict(row)


def count_questions(
    db_path: str | None = None,
    filters: QuestionListFilters | None = None,
    *,
    _connection: sqlite3.Connection | None = None,
) -> int:
    """Count questions matching filters."""
    filters = filters or QuestionListFilters()
    where_sql, params = _build_where(filters, for_count=True)
    sql = f"""
        SELECT COUNT(*)
        FROM question q
        LEFT JOIN legacy_question_map l ON l.question_id = q.question_id
        {where_sql}
    """
    with readonly_database_connection(db_path, connection=_connection) as conn:
        return int(conn.execute(sql, params).fetchone()[0])


@cached_database_read(maxsize=8)
def _keyword_ids(db_path, keyword):
    """Collect IDs in browse order once for pagination and keyword-only facets."""
    from services.short_keyword_cache import matching_ids

    fast = matching_ids(db_path, _split_keyword_terms(keyword))
    if fast is not None:
        return fast
    where_sql, params = _build_where(QuestionListFilters(keyword=keyword), for_count=True)
    with readonly_database_connection(db_path) as conn:
        return tuple(row[0] for row in conn.execute(
            f"SELECT q.question_id FROM question q LEFT JOIN legacy_question_map l "
            f"ON l.question_id = q.question_id {where_sql} ORDER BY q.question_id", params
        ))


def _matching_ids(db_path, filters, conn):
    if not filters or not filters.keyword or not _split_keyword_terms(filters.keyword):
        return None
    # A wildcard may match the entire bank. Keep it on the paginated path.
    if "%" in filters.keyword or "_" in filters.keyword:
        return None
    if replace(filters, limit=20, offset=0) != QuestionListFilters(keyword=filters.keyword):
        return None
    token = database_change_token(db_path)
    ids = _keyword_ids(db_path, filters.keyword)
    # Pin the page's read snapshot before accepting IDs from a separate read.
    conn.execute("SELECT question_id FROM question LIMIT 1").fetchone()
    return ids if token == database_change_token(db_path) else None


@cached_database_read(maxsize=128)
def list_questions_page(
    db_path: str | None = None,
    filters: QuestionListFilters | None = None,
) -> dict:
    """Return a page object for UI pagination."""
    filters = filters or QuestionListFilters()
    safe_limit = _safe_limit(filters.limit)
    safe_offset = _safe_offset(filters.offset)
    normalized_filters = QuestionListFilters(
        keyword=filters.keyword,
        year=filters.year,
        chapter=filters.chapter,
        chapter_variants=filters.chapter_variants,
        source_kind=filters.source_kind,
        paper_series=filters.paper_series,
        source=filters.source,
        question_number=filters.question_number,
        question_type_id=filters.question_type_id,
        difficulty=filters.difficulty,
        limit=safe_limit,
        offset=safe_offset,
        book_id=filters.book_id,
        book_section_id=filters.book_section_id,
        book_title=filters.book_title,
        question_ids=filters.question_ids,
    )
    with readonly_database_connection(db_path) as conn:
        conn.execute("BEGIN")
        ids = _matching_ids(db_path, normalized_filters, conn)
        if ids is None:
            total = count_questions(db_path, normalized_filters, _connection=conn)
            page_filters = normalized_filters
        else:
            total = len(ids)
            page_filters = QuestionListFilters(
                question_ids=ids[safe_offset:safe_offset + safe_limit], limit=safe_limit
            )
        items = list_questions(db_path, page_filters, _connection=conn)
    page_count = (total + safe_limit - 1) // safe_limit if total else 0
    return {
        "total": total,
        "limit": safe_limit,
        "offset": safe_offset,
        "page": safe_offset // safe_limit + 1 if total else 0,
        "page_count": page_count,
        "items": items,
    }


@cached_database_read(maxsize=64)
def list_question_navigation_ids(db_path: str, filters: QuestionListFilters) -> list[str]:
    """Return IDs in browse order so navigation uses the same pagination."""
    where_sql, params = _build_where(filters)
    with readonly_database_connection(db_path) as conn:
        return [row[0] for row in conn.execute(f"""
            SELECT q.question_id FROM question q
            LEFT JOIN legacy_question_map l ON l.question_id = q.question_id
            {where_sql}
            ORDER BY q.question_id
        """, params)]


_FILTER_QUESTIONS = """
    FROM question q
    LEFT JOIN legacy_question_map l ON l.question_id = q.question_id
"""
_FILTER_PAPER_QUESTIONS = """
    FROM paper_question pq
    JOIN paper p ON p.paper_id = pq.paper_id
    JOIN question q ON q.question_id = pq.question_id
    LEFT JOIN legacy_question_map l ON l.question_id = q.question_id
"""
_FILTER_OPTION_QUERIES = {
    "years": ("l.detected_year", _FILTER_QUESTIONS, "l.detected_year IS NOT NULL", "l.detected_year DESC", int),
    "chapters": ("l.detected_chapter", _FILTER_QUESTIONS, "l.detected_chapter != ''", "l.detected_chapter", str),
    "sources": ("l.detected_source", _FILTER_QUESTIONS, "l.detected_source != ''", "l.detected_source", str),
    "paper_series": ("p.paper_series", _FILTER_PAPER_QUESTIONS, "p.paper_series != ''", "p.paper_series", str),
    "difficulties": ("q.difficulty", _FILTER_QUESTIONS, "q.difficulty IS NOT NULL", "q.difficulty", int),
}
_UNFILTERED_OPTION_QUERIES = {
    "years": """
        SELECT DISTINCT detected_year FROM legacy_question_map
        WHERE detected_year IS NOT NULL ORDER BY detected_year DESC
    """,
    "chapters": """
        SELECT DISTINCT detected_chapter FROM legacy_question_map
        WHERE detected_chapter != '' ORDER BY detected_chapter
    """,
    "sources": """
        SELECT DISTINCT detected_source FROM legacy_question_map
        WHERE detected_source != '' ORDER BY detected_source
    """,
    "paper_series": """
        SELECT DISTINCT p.paper_series FROM paper p
        WHERE p.paper_series != '' AND EXISTS (
            SELECT 1 FROM paper_question pq WHERE pq.paper_id = p.paper_id
        )
        ORDER BY p.paper_series
    """,
    "difficulties": """
        SELECT DISTINCT difficulty FROM question
        WHERE difficulty IS NOT NULL ORDER BY difficulty
    """,
}
_FILTER_OPTION_FIELDS = (
    "years", "chapters", "sources", "source_kinds", "paper_series", "difficulties",
    "question_types", "all_question_types", "page_size_options",
)


@cached_database_read(maxsize=128)
def list_question_filter_options(
    db_path: str | None = None,
    filters: QuestionListFilters | None = None,
    *,
    fields: tuple[str, ...] | None = None,
) -> dict:
    """Read requested facets, defaulting to the complete set for existing callers."""
    requested = set(_FILTER_OPTION_FIELDS if fields is None else fields)
    unknown = requested.difference(_FILTER_OPTION_FIELDS)
    if unknown:
        raise ValueError(f"Unknown question filter fields: {sorted(unknown)}")

    where_sql, params = _build_where(filters or QuestionListFilters())
    options = {}
    with readonly_database_connection(db_path) as conn:
        if filters and filters.keyword:
            conn.execute("BEGIN")
            ids = _matching_ids(db_path, filters, conn)
            if ids is not None:
                where_sql, params = _build_where(QuestionListFilters(question_ids=ids))
        for name, (column, tables, condition, order, convert) in _FILTER_OPTION_QUERIES.items():
            if name in requested:
                sql = _UNFILTERED_OPTION_QUERIES.get(name) if not where_sql else None
                if sql is None:
                    filtered_where = _where_with_extra_condition(where_sql, condition)
                    sql = f"SELECT DISTINCT {column} {tables} {filtered_where} ORDER BY {order}"
                options[name] = [convert(row[0]) for row in conn.execute(sql, params)]

        if "question_types" in requested:
            type_where = _where_with_extra_condition(where_sql, "q.question_type_id IS NOT NULL")
            type_sources = _FILTER_QUESTIONS if where_sql else """
                FROM (SELECT DISTINCT question_type_id FROM question) q
            """
            options["question_types"] = [
                dict(row)
                for row in conn.execute(
                    f"""
                    SELECT DISTINCT
                        q.question_type_id,
                        COALESCE(qt.code, '') AS code,
                        COALESCE(qt.name, CAST(q.question_type_id AS TEXT)) AS name
                    {type_sources}
                    LEFT JOIN question_type qt ON qt.question_type_id = q.question_type_id
                    {type_where}
                    ORDER BY q.question_type_id
                    """,
                    params,
                )
            ]
        if "all_question_types" in requested:
            options["all_question_types"] = [
                dict(row)
                for row in conn.execute("SELECT question_type_id, code, name FROM question_type ORDER BY question_type_id")
            ]

    if "source_kinds" in requested:
        options["source_kinds"] = list(SOURCE_KIND_OPTIONS)
    if "page_size_options" in requested:
        options["page_size_options"] = [5, 10, 15, 20]
    return {name: options[name] for name in _FILTER_OPTION_FIELDS if name in requested}


def get_question(
    db_path: str | None,
    question_id: str,
    *,
    _connection: sqlite3.Connection | None = None,
) -> dict:
    """Return one full question with analysis fields."""
    sql = """
        SELECT
            q.*,
            qa.target_tex,
            qa.production_tex,
            qa.evaluation_tex,
            qa.marking_data_tex,
            qa.warning_tex,
            qa.reference_text,
            l.legacy_file_path,
            l.detected_chapter,
            l.detected_year,
            l.detected_source,
            l.detected_question_number,
            l.detected_topic,
            pq.question_number,
            pq.sub_number,
            p.paper_series,
            p.track,
            p.paper_name
        FROM question q
        LEFT JOIN question_analysis qa ON qa.question_id = q.question_id
        LEFT JOIN legacy_question_map l ON l.question_id = q.question_id
        LEFT JOIN paper_question pq ON pq.question_id = q.question_id
        LEFT JOIN paper p ON p.paper_id = pq.paper_id
        WHERE q.question_id = ?
        ORDER BY p.year, p.paper_name, pq.display_order
        LIMIT 1
    """
    with readonly_database_connection(db_path, connection=_connection) as conn:
        row = conn.execute(sql, (question_id,)).fetchone()
        result = row_to_dict(row)
        if result and not result.get("paper_series"):
            from services.book_service import list_question_book_links
            links = list_question_book_links(db_path, question_id, _connection=conn)
            if links:
                from services.export_service import _apply_source_context
                result = _apply_source_context("book", result, links[0], links[0])
    return result


def list_question_assets(
    db_path: str | None, question_id: str, *, _connection: sqlite3.Connection | None = None,
) -> list[dict]:
    """Return assets attached to a question."""
    sql = """
        SELECT *
        FROM question_asset
        WHERE question_id = ?
        ORDER BY role, sort_order, asset_id
    """
    with readonly_database_connection(db_path, connection=_connection) as conn:
        rows = conn.execute(sql, (question_id,)).fetchall()
    return [dict(row) for row in rows]


def list_question_papers(
    db_path: str | None, question_id: str, *, _connection: sqlite3.Connection | None = None,
) -> list[dict]:
    """Return papers linked to a question."""
    sql = """
        SELECT
            p.paper_id,
            p.year,
            p.paper_series,
            p.track,
            p.paper_name,
            pq.question_number,
            pq.sub_number,
            pq.display_order
        FROM paper_question pq
        JOIN paper p ON p.paper_id = pq.paper_id
        WHERE pq.question_id = ?
        ORDER BY p.year, p.paper_name, pq.display_order
    """
    with readonly_database_connection(db_path, connection=_connection) as conn:
        rows = conn.execute(sql, (question_id,)).fetchall()
    return [dict(row) for row in rows]


@cached_database_read(maxsize=256)
def get_question_bundle(db_path: str | None, question_id: str) -> dict:
    """Return one question with all source links and assets for future UI cards."""
    from services.book_service import list_question_book_links
    from services.topic_service import list_question_topic_links
    from services.knowledge_service import list_question_knowledge_areas

    with readonly_database_connection(db_path) as conn:
        conn.execute("BEGIN")
        return {
            "question": get_question(db_path, question_id, _connection=conn),
            "assets": list_question_assets(db_path, question_id, _connection=conn),
            "paper_links": list_question_papers(db_path, question_id, _connection=conn),
            "book_links": list_question_book_links(db_path, question_id, _connection=conn),
            "knowledge_areas": list_question_knowledge_areas(db_path, question_id, _connection=conn),
            "topic_links": list_question_topic_links(db_path, question_id, _connection=conn),
        }
