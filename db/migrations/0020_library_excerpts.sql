CREATE TABLE library_excerpt (
    excerpt_id TEXT PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES library_document(document_id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK (page_number > 0),
    content TEXT NOT NULL CHECK (content <> ''),
    boxes TEXT NOT NULL DEFAULT '[]',
    note TEXT NOT NULL DEFAULT '',
    topic_id TEXT REFERENCES topic(topic_id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX library_excerpt_document ON library_excerpt(document_id, page_number);
CREATE INDEX library_excerpt_topic ON library_excerpt(topic_id);
