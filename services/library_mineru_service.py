"""Normalize and index MinerU results against the original library PDF pages."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from uuid import uuid4

import fitz

from services.database_service import existing_database_connection, readonly_database_connection
from services.library_parse_archive import (
    COORDINATES, RUNNING_TEXT_TYPES, SCHEMA, SCHEMA_VERSION,
    archive_path, read_archive, unpack_latex, write_archive,
)


EQUATION_TYPES = {"equation", "formula", "inline_equation", "interline_equation", "equation_interline"}
INLINE_FORMULA = re.compile(r"(?<!\\)\$\$?(.*?)(?<!\\)\$\$?|\\\((.+?)\\\)|\\\[(.+?)\\\]", re.DOTALL)


def formula_key(text: str) -> str:
    text = unicodedata.normalize("NFKC", unpack_latex(text))
    return re.sub(r"\\(?:left|right)(?![a-zA-Z])|[\s$]", "", text)


def _box(raw, divisor):
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return []
    if not all(isinstance(value, (int, float)) and 0 <= value <= divisor for value in raw):
        return []
    x0, y0, x1, y1 = (value / divisor for value in raw)
    return [x0, y0, x1, y1] if x0 < x1 and y0 < y1 else []


def _text(value):
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = []
        for item in value:
            part = _text(item)
            if part and isinstance(item, dict) and item.get("type") in EQUATION_TYPES:
                part = f"${unpack_latex(part)}$"
            if part:
                parts.append(part)
        return " ".join(parts)
    if isinstance(value, dict):
        return _text(value.get("latex") or value.get("text") or value.get("content"))
    return ""


def _formulas(item, text):
    if item.get("type") in EQUATION_TYPES:
        return [text]
    inline = [next(part for part in match.groups() if part is not None) for match in INLINE_FORMULA.finditer(text)]
    for span in item.get("content") or []:
        if isinstance(span, dict) and span.get("type") in EQUATION_TYPES:
            inline.append(_text(span))
    return inline


def _append_block(target, item, divisor):
    text = _text(item)
    if not text:
        text = " ".join(
            caption for key in ("img_caption", "image_caption", "table_caption", "table_footnote")
            if (caption := _text(item.get(key)))
        )
    if text:
        raw_type = item.get("type")
        level = item.get("text_level") or item.get("level")
        if raw_type in EQUATION_TYPES:
            kind = "formula"
        elif raw_type in {"title", "doc_title", "section_header", "paragraph_title"} or isinstance(level, int):
            kind = "title"
        else:
            kind = raw_type if raw_type in RUNNING_TEXT_TYPES | {"table", "image"} else "text"
        formulas = list(dict.fromkeys(latex for value in _formulas(item, text) if (latex := unpack_latex(value))))
        block = {"type": kind, "text": text, "latex": formulas, "bbox": _box(item.get("bbox"), divisor) or None}
        if kind == "title":
            block["heading_level"] = min(4, max(1, level)) if isinstance(level, int) else 1
        target.append(block)


def desktop_pages(payload, page_count):
    """Read the normalized 0–1000 content_list from MinerU Desktop."""
    if not isinstance(payload, list) or not payload:
        raise ValueError("MinerU 桌面结果缺少 content_list。")
    pages = defaultdict(list)
    for item in payload:
        index = item.get("page_idx")
        if not isinstance(index, int) or not 0 <= index < page_count:
            raise ValueError("MinerU 结果页码与原 PDF 不一致。")
        _append_block(pages[index + 1], item, 1000)
    if not any(pages.values()):
        raise ValueError("MinerU 结果没有可检索的内容。")
    return pages


def middle_pages(payload, original_pages):
    """Read DocVortex Middle JSON from a local MinerU 4.x page batch."""
    if not isinstance(payload, dict) or payload.get("schema") != "docvortex.middle":
        raise ValueError("请使用 MinerU 4.x 的 Middle JSON 结果。")
    pages = {}
    for page in payload.get("pages") or []:
        index = page.get("page_idx")
        if not isinstance(index, int) or not 0 <= index < len(original_pages):
            raise ValueError("MinerU 返回了批次范围外的页码。")
        number = original_pages[index]
        if number in pages:
            raise ValueError("MinerU 返回了重复页码。")
        blocks = pages[number] = []
        for item in page.get("blocks") or []:
            _append_block(blocks, item, 1)
            if item.get("type") not in EQUATION_TYPES:
                for span in item.get("content") or []:
                    if isinstance(span, dict) and span.get("type") in EQUATION_TYPES and _box(span.get("bbox"), 1):
                        _append_block(blocks, span, 1)
    if len(pages) != len(original_pages):
        raise ValueError("MinerU 返回的页数不完整。")
    return pages


def _indexed_revision(connection, document_id):
    row = connection.execute(
        "SELECT value FROM app_meta WHERE key = ?", (f"library_pdf_index:{document_id}",),
    ).fetchone()
    return row[0] if row else None


def _replace_index_pages(connection, document_id, pages, revision, *, full=False):
    if full:
        connection.execute("DELETE FROM library_pdf_parsed_page WHERE document_id = ?", (document_id,))
    else:
        connection.executemany(
            "DELETE FROM library_pdf_parsed_page WHERE document_id = ? AND page_number = ?",
            ((document_id, page["page_number"]) for page in pages),
        )
    connection.executemany(
        "INSERT INTO library_pdf_parsed_page(document_id, page_number, engine) VALUES (?, ?, ?)",
        ((document_id, page["page_number"], page["engine"]) for page in pages),
    )
    connection.executemany(
        "INSERT INTO library_pdf_block VALUES (?, ?, ?, ?, ?, ?)",
        ((document_id, page["page_number"], index, block["text"],
          "\n".join(formula_key(as_latex) for as_latex in block["latex"]), json.dumps(block["bbox"] or []))
         for page in pages for index, block in enumerate(page["blocks"]) if block["type"] not in RUNNING_TEXT_TYPES),
    )
    connection.execute(
        """INSERT INTO app_meta(key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP""",
        (f"library_pdf_index:{document_id}", revision),
    )


def _legacy_pages(connection, document_id):
    pages = {}
    rows = connection.execute(
        """SELECT p.page_number, p.engine, b.content, b.formula_key, b.bbox
        FROM library_pdf_parsed_page AS p LEFT JOIN library_pdf_block AS b USING(document_id, page_number)
        WHERE document_id = ? ORDER BY p.page_number, b.block_index""",
        (document_id,),
    )
    for row in rows:
        page = pages.setdefault(row["page_number"], {
            "page_number": row["page_number"], "engine": row["engine"], "blocks": [],
        })
        if row["content"] is not None:
            kind = "equation" if row["formula_key"] and formula_key(row["content"]) == row["formula_key"] else "text"
            _append_block(page["blocks"], {"type": kind, "text": row["content"], "bbox": json.loads(row["bbox"])}, 1)
    return pages


def save_parsed_pages(db_path, document, pages, engine):
    if not pages or any(not 1 <= number <= document["page_count"] for number in pages):
        raise ValueError("待保存的解析页超出原 PDF 范围。")
    document_id = document["document_id"]
    pending = [
        {"page_number": number, "engine": engine, "blocks": blocks}
        for number, blocks in pages.items()
    ]
    with existing_database_connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        previous = read_archive(db_path, document)
        records = ({page["page_number"]: page for page in previous["pages"]}
                   if previous else _legacy_pages(connection, document_id))
        records.update((page["page_number"], page) for page in pending)
        archive = {
            "schema": SCHEMA, "schema_version": SCHEMA_VERSION,
            "pdf_sha256": document["file_sha256"], "title": document["title"],
            "file_name": document["file_name"], "page_count": document["page_count"],
            "coordinates": COORDINATES, "revision": uuid4().hex,
            "pages": [records[number] for number in sorted(records)],
        }
        full = not previous or previous["revision"] != _indexed_revision(connection, document_id)
        _replace_index_pages(connection, document_id, archive["pages"] if full else pending, archive["revision"], full=full)
        # Publish before committing. A retry can rebuild an index left behind
        # by a crash after publishing the complete JSON.
        return write_archive(db_path, document, archive)


def restore_parsed_index(db_path, document, *, force=False):
    if not archive_path(db_path, document).is_file():
        return 0
    document_id = document["document_id"]
    with existing_database_connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        archive = read_archive(db_path, document)
        if not archive or (not force and _indexed_revision(connection, document_id) == archive["revision"]):
            return 0
        _replace_index_pages(connection, document_id, archive["pages"], archive["revision"], full=True)
        return len(archive["pages"])


def parsed_page_count(db_path, document_id):
    with readonly_database_connection(db_path) as connection:
        return connection.execute(
            "SELECT count(*) FROM library_pdf_parsed_page WHERE document_id = ?", (document_id,)
        ).fetchone()[0]


def find_parsed_hits(db_path, document_id, keyword, *, formulas=False, limit=21):
    needle = formula_key(keyword) if formulas else keyword.strip()
    if not needle:
        return []
    field = "formula_key" if formulas else "lower(content)"
    with readonly_database_connection(db_path) as connection:
        rows = connection.execute(
            f"""
            SELECT page_number, content, bbox, instr({field}, ?) AS hit
            FROM library_pdf_block
            WHERE document_id = ? AND hit > 0
            ORDER BY page_number, block_index LIMIT ?
            """,
            (needle if formulas else needle.lower(), document_id, limit),
        )
        return [
            {"page_number": row["page_number"], "excerpt": row["content"][max(0, row["hit"] - 45):][:160],
             "box": json.loads(row["bbox"])}
            for row in rows
        ]


def text_match_boxes(pdf, page_number, keyword):
    """Map native text hits into coordinates relative to the displayed PDF page."""
    with fitz.open(stream=pdf, filetype="pdf") as document:
        page = document[page_number - 1]
        width, height = page.rect.width, page.rect.height
        boxes = []
        for match in page.search_for(keyword):
            x0, y0, x1, y1 = match * page.rotation_matrix & page.rect
            if x0 < x1 and y0 < y1:
                boxes.append([x0 / width, y0 / height, x1 / width, y1 / height])
        return boxes
