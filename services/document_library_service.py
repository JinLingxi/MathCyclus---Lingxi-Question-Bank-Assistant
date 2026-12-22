"""Catalog local PDFs and expose page-level text for retrieval and citation."""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path, PureWindowsPath
from typing import BinaryIO

import fitz

from services.database_service import existing_database_connection, readonly_database_connection
from services.library_reader_guide import column_ordered_page_text
from services.source_pdf_storage_service import (
    SOURCE_PDF_ROOT,
    protect_source,
    publish_object,
    sha256_file,
    source_object_path,
)


CATEGORIES = ("教材", "教辅", "试卷", "论文", "讲义", "其他")
SORT_OPTIONS = {
    "最近上传": "document_id DESC",
    "下载最多": "download_count DESC, document_id DESC",
    "出版社": "publisher = '', publisher COLLATE NOCASE, title COLLATE NOCASE, document_id DESC",
    "作者": "author = '', author COLLATE NOCASE, title COLLATE NOCASE, document_id DESC",
    "出版年份": "publication_year IS NULL, publication_year DESC, document_id DESC",
    "有出版年份在前": "publication_year IS NULL, document_id DESC",
    "未填出版年份在前": "publication_year IS NOT NULL, document_id DESC",
    "标题": "title COLLATE NOCASE, document_id DESC",
}


def save_document(
    db_path,
    file: BinaryIO,
    file_name: str,
    *,
    title: str,
    category: str,
    author: str = "",
    publisher: str = "",
    edition: str = "",
    publication_year: int | None = None,
    keywords: str = "",
    folder_path: str = "",
    root: Path = SOURCE_PDF_ROOT,
) -> tuple[int, bool]:
    """Store a PDF and its searchable pages. Return its ID and whether it was added."""
    file_name = PureWindowsPath(file_name).name
    if Path(file_name).suffix.lower() != ".pdf":
        raise ValueError("请选择 PDF 文件。")
    if category not in CATEGORIES:
        raise ValueError("请选择一种资料分类。")
    folder_path = normalize_folder_path(folder_path)
    if publication_year is not None and not 1 <= publication_year <= 9999:
        raise ValueError("出版年份须在 1 到 9999 之间。")
    title = title.strip() or Path(file_name).stem

    with tempfile.TemporaryDirectory(prefix="mathcyclus-library-") as temporary:
        source = Path(temporary) / "upload.pdf"
        with source.open("wb") as output:
            shutil.copyfileobj(file, output)
        digest = sha256_file(source)

        with readonly_database_connection(db_path) as connection:
            previous = connection.execute(
                "SELECT document_id, category FROM library_document WHERE file_sha256 = ?", (digest,)
            ).fetchone()
        if previous:
            protect_source(publish_object(source, digest, root))
            if folder_path and previous["category"] == category:
                with existing_database_connection(db_path) as connection:
                    _assign_to_folder(connection, previous["document_id"], category, folder_path)
            return previous["document_id"], False

        try:
            with fitz.open(source) as pdf:
                if not pdf.is_pdf or pdf.page_count < 1:
                    raise ValueError("这个文件没有可阅读的 PDF 页面。")
                if pdf.needs_pass:
                    raise ValueError("这个 PDF 需要密码。请上传已解锁的副本。")
                page_count = pdf.page_count
                pages = []
                for number, page in enumerate(pdf, start=1):
                    page_text = " ".join(page.get_text(sort=True).split())
                    if page_text and category == "论文":
                        page_text = column_ordered_page_text(page, page_text) or page_text
                    if page_text:
                        pages.append((number, page_text))
        except (fitz.FileDataError, RuntimeError) as exc:
            raise ValueError("PDF 无法读取。请确认原文件可以正常打开。") from exc

        protect_source(publish_object(source, digest, root))
        with existing_database_connection(db_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO library_document (
                    file_sha256, file_name, title, category, author, publisher,
                    edition, publication_year, keywords, page_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_sha256) DO NOTHING
                """,
                (digest, file_name, title, category, author.strip(), publisher.strip(),
                 edition.strip(), publication_year, keywords.strip(), page_count),
            )
            if cursor.rowcount == 0:
                previous = connection.execute(
                    "SELECT document_id, category FROM library_document WHERE file_sha256 = ?", (digest,)
                ).fetchone()
                if folder_path and previous["category"] == category:
                    _assign_to_folder(connection, previous["document_id"], category, folder_path)
                return previous["document_id"], False
            document_id = cursor.lastrowid
            connection.executemany(
                "INSERT INTO library_document_page VALUES (?, ?, ?)",
                ((document_id, number, content) for number, content in pages),
            )
            if folder_path:
                _assign_to_folder(connection, document_id, category, folder_path)
            return document_id, True


def normalize_folder_path(path: str) -> str:
    path = path.strip().replace("\\", "/")
    if not path:
        return ""
    parts = tuple(part.strip() for part in path.split("/"))
    if any(not part or part in (".", "..") or ":" in part for part in parts):
        raise ValueError("请填写相对文件夹路径，层级之间用 / 分隔。")
    return "/".join(parts)


def _folder_prefixes(path):
    parts = path.split("/")
    return ("/".join(parts[:depth]) for depth in range(1, len(parts) + 1))


def _ensure_folder(connection, category, path):
    connection.executemany(
        "INSERT INTO library_folder(category, path) VALUES (?, ?) ON CONFLICT(category, path) DO NOTHING",
        ((category, prefix) for prefix in _folder_prefixes(path)),
    )


def _assign_to_folder(connection, document_id, category, path):
    _ensure_folder(connection, category, path)
    connection.execute(
        """
        INSERT INTO library_document_folder(folder_id, document_id)
        SELECT folder_id, ? FROM library_folder WHERE category = ? AND path = ?
        ON CONFLICT(folder_id, document_id) DO NOTHING
        """,
        (document_id, category, path),
    )


def create_folder(db_path, category: str, path: str) -> str:
    path = normalize_folder_path(path)
    if category not in CATEGORIES or not path:
        raise ValueError("请选择分类并填写文件夹名称。")
    with existing_database_connection(db_path) as connection:
        _ensure_folder(connection, category, path)
    return path


def assign_document_folders(db_path, assignments) -> None:
    """Add existing documents to folders in their respective categories."""
    with existing_database_connection(db_path) as connection:
        for document_id, path in assignments:
            path = normalize_folder_path(path)
            if not path:
                continue
            document = connection.execute(
                "SELECT category FROM library_document WHERE document_id = ?", (document_id,)
            ).fetchone()
            if document is None:
                raise ValueError(f"找不到资料 {document_id}。")
            _assign_to_folder(connection, document_id, document["category"], path)


def textbook_edition_label(edition: str) -> str:
    """Keep approval and edition years distinct from the publication date."""
    text = (edition or "").strip()
    match = re.search(r"(?<!\d)((?:19|20)\d{2})(?!\d)\s*年?\s*(审定|版)?", text)
    if not match:
        return ""
    year = match.group(1)
    return year + ("年审定" if match.group(2) == "审定" or "审定" in text else "年版")


def _linked_titles(connection):
    if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='textbook_edition_pdf'").fetchone():
        return {}
    return dict(connection.execute(
        "SELECT e.file_sha256,b.title FROM textbook_edition_pdf e JOIN book b USING(book_id)"
    ))


def question_edition(title):
    """The question collection may be newer than the PDF's approval year."""
    match = re.search(r"（([0-9]{4}年[^（）]*版)）$", title or "")
    return match[1] if match else ""


def folder_catalog(db_path, *, show_question_editions=False):
    memberships = {}
    editions = {}
    with readonly_database_connection(db_path) as connection:
        titles = _linked_titles(connection) if show_question_editions else {}
        rows = connection.execute(
            """
            SELECT f.category, f.path, m.document_id, d.edition, d.file_sha256 FROM library_folder AS f
            LEFT JOIN library_document_folder AS m USING (folder_id)
            LEFT JOIN library_document AS d USING (document_id)
            """
        )
        for category, path, document_id, edition, digest in rows:
            for prefix in _folder_prefixes(path):
                documents = memberships.setdefault((category, prefix), set())
                if document_id is not None:
                    documents.add(document_id)
                    if category == "教材":
                        label = question_edition(titles.get(digest))
                        if label and label != textbook_edition_label(edition) and not label.endswith("年版"):
                            label = label[:4] + "题目" + ("对照版" if "对照" in label else "修订版")
                        else:
                            label = textbook_edition_label(edition)
                        editions.setdefault(prefix, set()).add(label)
    return {node: len(documents) for node, documents in memberships.items()}, editions


def folder_counts(db_path) -> dict[tuple[str, str], int]:
    return folder_catalog(db_path)[0]


def category_counts(db_path) -> dict[str, int]:
    with readonly_database_connection(db_path) as connection:
        return dict(connection.execute("SELECT category, count(*) FROM library_document GROUP BY category"))


def _document_scope(category, folder_path):
    clauses, parameters = [], []
    if category:
        clauses.append("category = ?")
        parameters.append(category)
    if folder_path:
        folder_path = normalize_folder_path(folder_path)
        prefix = folder_path + "/"
        clauses.append(
            """EXISTS (
                SELECT 1 FROM library_document_folder AS m JOIN library_folder AS f USING (folder_id)
                WHERE m.document_id = d.document_id AND f.category = d.category
                  AND (f.path = ? OR substr(f.path, 1, ?) = ?)
            )"""
        )
        parameters.extend((folder_path, len(prefix), prefix))
    return clauses, parameters


def find_documents(
    db_path, *, category="", folder_path="", keyword="", include_text=False, sort="最近上传", limit=15, offset=0,
) -> tuple[list[dict], int]:
    clauses, parameters = _document_scope(category, folder_path)
    if keyword.strip():
        matches = [
            "instr(lower(title || ' ' || author || ' ' || publisher || ' ' || edition || ' ' || "
            "coalesce(publication_year, '') || ' ' || keywords || ' ' || file_name), lower(?)) > 0"
        ]
        parameters.append(keyword.strip())
        if include_text:
            matches.append(
                "EXISTS (SELECT 1 FROM library_document_page AS p "
                "WHERE p.document_id = d.document_id AND instr(lower(p.page_text), lower(?)) > 0)"
            )
            parameters.append(keyword.strip())
            matches.append(
                "EXISTS (SELECT 1 FROM library_pdf_block AS b "
                "WHERE b.document_id = d.document_id AND instr(lower(b.content), lower(?)) > 0)"
            )
            parameters.append(keyword.strip())
    order_by = SORT_OPTIONS[sort]
    with readonly_database_connection(db_path) as connection:
        connection.execute("BEGIN")
        titles = _linked_titles(connection) if category in ("", "教材") else {}
        if keyword.strip():
            matched = [sha for sha, title in titles.items() if keyword.strip().casefold() in title.casefold()]
            if matched:
                matches.append("(d.category='教材' AND d.file_sha256 IN (" + ",".join("?" for _ in matched) + "))")
                parameters.extend(matched)
            clauses.append("(" + " OR ".join(matches) + ")")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        total = connection.execute("SELECT count(*) FROM library_document AS d" + where, parameters).fetchone()[0]
        rows = connection.execute(
            f"SELECT d.* FROM library_document AS d{where} ORDER BY {order_by} LIMIT ? OFFSET ?",
            (*parameters, limit, offset),
        )
        return [dict(row, question_edition=question_edition(titles.get(row["file_sha256"]))) for row in rows], total


def search_library_pages(db_path, keyword, *, category="", folder_path="", formulas=False, limit=15, offset=0):
    """Find one representative anchored match per PDF page across the catalog."""
    from services.library_mineru_service import formula_key

    needle = formula_key(keyword) if formulas else keyword.strip().lower()
    if not needle:
        return [], 0
    clauses, scope_arguments = _document_scope(category, folder_path)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    field = "b.formula_key" if formulas else "lower(b.content)"
    native = "" if formulas else """
        UNION ALL
        SELECT p.document_id, p.page_number, p.page_text, '[]', 2, 0, instr(lower(p.page_text), ?)
        FROM library_document_page p JOIN scoped d USING(document_id)
    """
    query = f"""
        WITH scoped AS (
            SELECT d.document_id, d.title, d.category FROM library_document d {where}
        ), hits(document_id,page_number,content,bbox,priority,block_index,hit) AS (
            SELECT b.document_id, b.page_number, b.content, b.bbox,
                   CASE WHEN b.bbox='[]' THEN 1 ELSE 0 END, b.block_index, instr({field}, ?)
            FROM library_pdf_block b JOIN scoped d USING(document_id)
            {native}
        ), chosen AS (
            SELECT *, row_number() OVER (
                PARTITION BY document_id,page_number ORDER BY priority, length(content), block_index
            ) AS rank FROM hits WHERE hit>0
        )
        SELECT h.document_id, h.page_number, d.title, d.category, h.bbox,
               substr(h.content, max(1, h.hit-42), 160) AS excerpt, count(*) OVER () AS total
        FROM chosen h JOIN scoped d USING(document_id) WHERE rank=1
        ORDER BY d.title COLLATE NOCASE,h.document_id,h.page_number
        LIMIT ? OFFSET ?
    """
    args = (*scope_arguments, needle, limit, offset) if formulas else (*scope_arguments, needle, needle, limit, offset)
    with readonly_database_connection(db_path) as connection:
        rows = connection.execute(query, args).fetchall()
    return [
        {"document_id": row["document_id"], "page_number": row["page_number"], "title": row["title"],
         "category": row["category"], "excerpt": row["excerpt"], "box": json.loads(row["bbox"])}
        for row in rows
    ], rows[0]["total"] if rows else 0


def get_document(db_path, document_id: int) -> dict | None:
    with readonly_database_connection(db_path) as connection:
        row = connection.execute(
            """
            SELECT d.*, EXISTS (SELECT 1 FROM library_document_page AS p
                WHERE p.document_id = d.document_id) AS has_text
            FROM library_document AS d WHERE d.document_id = ?
            """,
            (document_id,),
        ).fetchone()
        return dict(row) if row else None


def document_path(document: dict, root: Path = SOURCE_PDF_ROOT) -> Path:
    return source_object_path(document["file_sha256"], root)


def document_explorer_path(document: dict, root: Path = SOURCE_PDF_ROOT) -> Path:
    """Expose a title-based Windows name for the immutable PDF object."""
    source = document_path(document, root)
    title = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", document["title"]).strip()
    if title.lower().endswith(".pdf"):
        title = title[:-4]
    filename = f"{title[:100].rstrip(' .') or '资料'}.pdf"
    if PureWindowsPath(filename).is_reserved():
        filename = f"资料-{filename}"
    folder = Path(root).parent / "library_explorer" / f"{int(document['document_id']):06d}-{source.stem[:12]}"
    folder.mkdir(parents=True, exist_ok=True)
    alias = folder / filename
    try:
        os.link(source, alias)
    except FileExistsError:
        if not os.path.samefile(source, alias):
            raise ValueError("书名对应的展示文件已存在。")
    protect_source(alias)
    return alias


def show_document_in_explorer(path: Path) -> None:
    """Open the Windows folder containing the stored PDF and select it."""
    if sys.platform != "win32":
        raise OSError("此操作需要 Windows 文件资源管理器。")
    path = path.resolve()
    if not path.is_file():
        raise FileNotFoundError(path)

    item = ctypes.c_void_p()
    ctypes.oledll.ole32.CoInitialize(None)
    try:
        shell = ctypes.oledll.shell32
        shell.SHParseDisplayName(ctypes.c_wchar_p(str(path)), None, ctypes.byref(item), 0, None)
        # With zero child items, Explorer selects the item identified by the full PIDL.
        shell.SHOpenFolderAndSelectItems(item, 0, None, 0)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(item)
        ctypes.windll.ole32.CoUninitialize()


def record_download(db_path, document_id: int) -> None:
    with existing_database_connection(db_path) as connection:
        connection.execute(
            "UPDATE library_document SET download_count = download_count + 1 WHERE document_id = ?",
            (document_id,),
        )


def get_page_text(db_path, document_id: int, page_number: int) -> str:
    with readonly_database_connection(db_path) as connection:
        row = connection.execute(
            "SELECT page_text FROM library_document_page WHERE document_id = ? AND page_number = ?",
            (document_id, page_number),
        ).fetchone()
        return row[0] if row else ""


def find_pages(db_path, document_id: int, keyword: str, *, limit=21) -> list[dict]:
    keyword = keyword.strip()
    if not keyword:
        return []
    with readonly_database_connection(db_path) as connection:
        rows = connection.execute(
            """
            SELECT page_number, substr(page_text, max(1, match_start - 44), 140) AS excerpt
            FROM (
                SELECT page_number, page_text, instr(lower(page_text), lower(?)) AS match_start
                FROM library_document_page WHERE document_id = ?
            )
            WHERE match_start > 0 ORDER BY page_number LIMIT ?
            """,
            (keyword, document_id, limit),
        )
        return [dict(row) for row in rows]


def render_page(
    path: Path, page_number: int, *, max_dimension: int = 1350, image_format: str = "png",
) -> bytes:
    with fitz.open(path) as pdf:
        page = pdf[page_number - 1]
        scale = min(2.5, max_dimension / max(page.rect.width, page.rect.height))
        return page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).tobytes(image_format)
