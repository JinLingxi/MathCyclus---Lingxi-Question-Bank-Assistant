CREATE TABLE library_pdf_parsed_page (
    document_id INTEGER NOT NULL REFERENCES library_document(document_id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK (page_number > 0),
    engine TEXT NOT NULL,
    parsed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (document_id, page_number)
);

CREATE TABLE library_pdf_block (
    document_id INTEGER NOT NULL,
    page_number INTEGER NOT NULL,
    block_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    formula_key TEXT NOT NULL DEFAULT '',
    bbox TEXT NOT NULL,
    PRIMARY KEY (document_id, page_number, block_index),
    FOREIGN KEY (document_id, page_number)
        REFERENCES library_pdf_parsed_page(document_id, page_number) ON DELETE CASCADE
);
