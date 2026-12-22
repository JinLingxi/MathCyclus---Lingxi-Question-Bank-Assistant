"""Link library PDFs to question collections and verified PDF page locations."""

import json

from services.book_service import list_book_questions
from services.database_service import readonly_database_connection
from services.read_cache_service import cached_database_read
from services.library_reader_guide import read_reader_index

PEP_A_REQUIRED_ONE = "Bf576496466e401"
PEP_A_REQUIRED_ONE_2026_PDF = "51dd54ceab1c2d37b4dfb0f61a2c7f401dc5e2138a7e1f236f1f9d9927bf662b"
PEP_A_REQUIRED_ONE_PDF = "e22add2979c3327f2d9f40b7aaac53bb4618fba03e4b833c813e81a35c8efb48"
PEP_A_ELECTIVE_ONE = "Ba0d200aef1a361"
PEP_A_ELECTIVE_ONE_PDF = "3c4224b963eac46ce607a68a9087417694e06c131f95ad15c1dcd0d85fa18e70"
PEP_A_ELECTIVE_ONE_2026_PDF = "52a40d8d65cbce83b17707c87c18985065147441faa080491a635c865dd614ae"

# Prefer the copies kept in the library. The alternate files use the same PDF page positions.
TEXTBOOK_PDFS = {
    PEP_A_REQUIRED_ONE: (PEP_A_REQUIRED_ONE_2026_PDF, PEP_A_REQUIRED_ONE_PDF),
    PEP_A_ELECTIVE_ONE: (PEP_A_ELECTIVE_ONE_2026_PDF, PEP_A_ELECTIVE_ONE_PDF),
}
VERIFIED_REGIONS = {
    (PEP_A_REQUIRED_ONE_2026_PDF, "BEQ8e4b507f008adf"): (11, [[0.664552, 0.209059, 0.865729, 0.254988]]),
    (PEP_A_REQUIRED_ONE_2026_PDF, "BEQ51b171366f2754"): (9, [[0.158185, 0.595821, 0.774596, 0.627026]]),
    (PEP_A_REQUIRED_ONE_PDF, "BEQ8e4b507f008adf"): (11, [[0.131, 0.644, 0.551, 0.663]]),
    (PEP_A_REQUIRED_ONE_PDF, "BEQ51b171366f2754"): (9, [[0.152, 0.603, 0.781, 0.625]]),
    (PEP_A_ELECTIVE_ONE_PDF, "BEQ108b4eee6d9cfd"): (7, [[0.354, 0.183, 0.891, 0.349]]),
    (PEP_A_ELECTIVE_ONE_2026_PDF, "BEQ108b4eee6d9cfd"): (7, [[0.400771, 0.174767, 0.771497, 0.203819]]),
}


@cached_database_read(maxsize=8)
def _edition_pdfs(db_path):
    with readonly_database_connection(db_path) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='textbook_edition_pdf'").fetchone():
            return {}
        return dict(conn.execute("SELECT book_id, file_sha256 FROM textbook_edition_pdf"))


@cached_database_read(maxsize=8)
def _reference_prints(db_path):
    with readonly_database_connection(db_path) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='textbook_pdf_reference'").fetchone():
            return {}
        return dict(conn.execute("SELECT file_sha256,page_delta FROM textbook_pdf_reference"))


def reference_delta(db_path, document):
    """Return None for the actual source. A reference print can have a zero shift."""
    return _reference_prints(db_path).get(document["file_sha256"])


def _book_for_document(document, db_path=None):
    digest = document.get("file_sha256")
    if db_path is not None:
        for book_id, sha in _edition_pdfs(db_path).items():
            if digest == sha:
                return book_id
    return next((book_id for book_id, files in TEXTBOOK_PDFS.items() if digest in files), None)


def is_linked_textbook(document, db_path=None):
    return _book_for_document(document, db_path) is not None


def _source_pages(note, page_count):
    try:
        detail = json.loads(note)
    except (TypeError, ValueError):
        return []
    pages = detail.get("source_pages") if isinstance(detail, dict) else None
    if not isinstance(pages, list):
        return []
    return sorted({page for page in pages if type(page) is int and 1 <= page <= page_count})


def _display_link(row, page_count, delta=0):
    return {
        "id": row["book_exercise_question_id"],
        "question_id": row["question_id"],
        "printed_page": row["page_number"],
        "column": row["column_name"],
        "exercise": row["exercise_number"],
        "sub_number": row["sub_number"],
        "pages": [p + delta for p in _source_pages(row["source_note"], page_count - delta)
                  if 1 <= p + delta <= page_count],
    }


def list_pdf_page_questions(db_path, document, page):
    book_id = _book_for_document(document, db_path)
    if not book_id or type(page) is not int or not 1 <= page <= document["page_count"]:
        return []
    delta = reference_delta(db_path, document) or 0
    with readonly_database_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT e.* FROM book_exercise_question e
            WHERE e.book_id = ? AND EXISTS (
                SELECT 1 FROM json_each(CASE WHEN json_valid(e.source_note)
                    THEN json_extract(e.source_note, '$.source_pages') END) p
                WHERE p.type = 'integer' AND p.value = ?
            )
            ORDER BY e.display_order, e.book_exercise_question_id
            """,
            (book_id, page - delta),
        )
        return [_display_link(row, document["page_count"], delta) for row in rows]


def list_pdf_book_questions(db_path, document):
    verified_book = _book_for_document(document, db_path)
    book_id = verified_book or read_reader_index(db_path, document).get("book_questions", {}).get(document["file_sha256"])
    if book_id is None:
        return []
    page_count = document["page_count"] if verified_book else 0
    delta = (reference_delta(db_path, document) or 0) if verified_book else 0
    size = 200
    offset = 0
    rows = []
    while True:
        page = list_book_questions(db_path, book_id, limit=size, offset=offset)
        rows.extend({
            **_display_link(row, page_count, delta),
            "section": row["section_title"] or "其他",
            "stem_preview": row["stem_preview"],
        } for row in page)
        if len(page) < size:
            return rows
        offset += size


@cached_database_read(maxsize=256)
def get_book_pdf_location(db_path, link_id, *, document_id=None):
    with readonly_database_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM book_exercise_question WHERE book_exercise_question_id = ?", (link_id,),
        ).fetchone()
        editions = _edition_pdfs(db_path)
        files = TEXTBOOK_PDFS.get(row["book_id"], ()) if row else ()
        if row and row["book_id"] in editions:
            files = (editions[row["book_id"]],)
        else:
            files = tuple(file for file in files if file not in editions.values())
        if not files:
            return None
        placeholders = ",".join("?" for _ in files)
        documents = {
            doc["file_sha256"]: doc
            for doc in conn.execute(
                f"SELECT document_id, file_sha256, page_count FROM library_document WHERE file_sha256 IN ({placeholders})",
                files,
            )
            if document_id is None or doc["document_id"] == document_id
        }
    document = next((documents[digest] for digest in files if digest in documents), None)
    if document is None:
        return None
    delta = reference_delta(db_path, document)
    location = _display_link(row, document["page_count"], delta or 0)
    if delta is not None:
        location["reference_print"] = True
    if not location["pages"]:
        return None
    page, boxes = VERIFIED_REGIONS.get((document["file_sha256"], link_id), (location["pages"][0], []))
    if page not in location["pages"]:
        page, boxes = location["pages"][0], []
    return {**location, "document_id": document["document_id"], "page": page, "boxes": boxes}


def list_linked_pdf_sources(db_path, book_links):
    if not book_links:
        return []
    editions = _edition_pdfs(db_path)
    return [
        source
        for link in book_links
        if (link.get("book_id") in TEXTBOOK_PDFS or link.get("book_id") in editions)
        and (source := get_book_pdf_location(db_path, link["book_exercise_question_id"]))
    ]
