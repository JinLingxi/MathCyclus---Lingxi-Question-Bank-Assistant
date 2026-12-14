ALTER TABLE book ADD COLUMN source_code TEXT NOT NULL DEFAULT 'JC'
    CHECK (source_code IN ('JC', 'JF'));
