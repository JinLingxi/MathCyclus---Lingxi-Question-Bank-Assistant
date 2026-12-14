CREATE TABLE library_folder (
    folder_id INTEGER PRIMARY KEY,
    category TEXT NOT NULL,
    path TEXT NOT NULL CHECK (path <> ''),
    UNIQUE (category, path)
);

CREATE TABLE library_document_folder (
    folder_id INTEGER NOT NULL REFERENCES library_folder(folder_id) ON DELETE CASCADE,
    document_id INTEGER NOT NULL REFERENCES library_document(document_id) ON DELETE CASCADE,
    PRIMARY KEY (folder_id, document_id)
);

CREATE INDEX idx_library_document_folder_document_id
    ON library_document_folder(document_id);
