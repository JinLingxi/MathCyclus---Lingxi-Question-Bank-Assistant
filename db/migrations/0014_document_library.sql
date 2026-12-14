CREATE TABLE IF NOT EXISTS library_document (
    document_id INTEGER PRIMARY KEY,
    file_sha256 TEXT NOT NULL UNIQUE,
    file_name TEXT NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    publisher TEXT NOT NULL DEFAULT '',
    edition TEXT NOT NULL DEFAULT '',
    publication_year INTEGER CHECK (publication_year BETWEEN 1 AND 9999),
    keywords TEXT NOT NULL DEFAULT '',
    page_count INTEGER NOT NULL CHECK (page_count > 0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_library_document_category_id
    ON library_document(category, document_id DESC);

CREATE TABLE IF NOT EXISTS library_document_page (
    document_id INTEGER NOT NULL REFERENCES library_document(document_id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK (page_number > 0),
    page_text TEXT NOT NULL,
    PRIMARY KEY (document_id, page_number)
);
