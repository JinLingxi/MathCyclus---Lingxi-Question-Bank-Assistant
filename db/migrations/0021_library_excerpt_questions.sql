CREATE TABLE library_excerpt_question (
    excerpt_id TEXT NOT NULL REFERENCES library_excerpt(excerpt_id) ON DELETE CASCADE,
    question_id TEXT NOT NULL REFERENCES question(question_id) ON DELETE CASCADE,
    PRIMARY KEY (excerpt_id, question_id)
);
