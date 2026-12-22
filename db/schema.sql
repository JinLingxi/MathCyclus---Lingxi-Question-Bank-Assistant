PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS schema_migration (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    checksum TEXT NOT NULL DEFAULT '',
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS question_type (
    question_type_id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS question (
    question_id TEXT PRIMARY KEY,
    question_type_id INTEGER REFERENCES question_type(question_type_id),
    stem_tex TEXT NOT NULL DEFAULT '',
    choices_json TEXT NOT NULL DEFAULT '[]',
    answer_tex TEXT NOT NULL DEFAULT '',
    solution_tex TEXT NOT NULL DEFAULT '',
    difficulty INTEGER,
    tags_json TEXT NOT NULL DEFAULT '[]',
    note TEXT NOT NULL DEFAULT '',
    official_flag INTEGER NOT NULL DEFAULT 0,
    canonical_tex TEXT NOT NULL DEFAULT '',
    raw_source_tex TEXT NOT NULL DEFAULT '',
    normalized_status TEXT NOT NULL DEFAULT 'raw',
    legacy_id TEXT,
    legacy_file_path TEXT,
    usage_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_manual_edit_at TEXT
);

CREATE TABLE IF NOT EXISTS question_analysis (
    question_id TEXT PRIMARY KEY REFERENCES question(question_id) ON DELETE CASCADE,
    target_tex TEXT NOT NULL DEFAULT '',
    production_tex TEXT NOT NULL DEFAULT '',
    evaluation_tex TEXT NOT NULL DEFAULT '',
    marking_data_tex TEXT NOT NULL DEFAULT '',
    warning_tex TEXT NOT NULL DEFAULT '',
    reference_text TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS question_task_rating (
    question_id TEXT PRIMARY KEY REFERENCES question(question_id) ON DELETE CASCADE,
    stars INTEGER NOT NULL CHECK(stars BETWEEN 1 AND 5),
    thinking INTEGER NOT NULL CHECK(thinking BETWEEN 1 AND 3),
    calculation INTEGER NOT NULL CHECK(calculation BETWEEN 1 AND 3),
    integration INTEGER NOT NULL CHECK(integration BETWEEN 1 AND 3),
    information INTEGER NOT NULL CHECK(information BETWEEN 1 AND 3),
    origin TEXT NOT NULL,
    evidence TEXT NOT NULL,
    caution TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL,
    content_digest TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS rating_invalidate_on_edit
AFTER UPDATE OF stem_tex,choices_json,solution_tex,question_type_id ON question
WHEN OLD.stem_tex IS NOT NEW.stem_tex OR OLD.choices_json IS NOT NEW.choices_json
    OR OLD.solution_tex IS NOT NEW.solution_tex OR OLD.question_type_id IS NOT NEW.question_type_id
BEGIN
    UPDATE question_task_rating SET caution='题面、题型或解析已修改，请重新试标。' WHERE question_id=NEW.question_id;
END;

CREATE TABLE IF NOT EXISTS question_literacy (
    question_id TEXT PRIMARY KEY REFERENCES question(question_id) ON DELETE CASCADE,
    primary_skill TEXT NOT NULL,
    performance TEXT NOT NULL,
    auxiliary TEXT NOT NULL DEFAULT '',
    evidence TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('已标注', '存疑')),
    source_status TEXT NOT NULL,
    review_note TEXT NOT NULL DEFAULT '',
    source_file TEXT NOT NULL,
    source_row INTEGER NOT NULL,
    source_year INTEGER NOT NULL,
    source_paper TEXT NOT NULL,
    source_number TEXT NOT NULL,
    source_question_id TEXT NOT NULL,
    source_sha256 TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_area (
    knowledge_area_id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    parent_id TEXT REFERENCES knowledge_area(knowledge_area_id) ON DELETE SET NULL,
    description TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS question_knowledge_area (
    question_id TEXT NOT NULL REFERENCES question(question_id) ON DELETE CASCADE,
    knowledge_area_id TEXT NOT NULL REFERENCES knowledge_area(knowledge_area_id) ON DELETE CASCADE,
    source TEXT NOT NULL DEFAULT 'migration',
    confidence REAL,
    is_primary INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(question_id, knowledge_area_id)
);

CREATE TABLE IF NOT EXISTS question_equivalence (
    equivalence_id TEXT PRIMARY KEY,
    question_id_a TEXT NOT NULL REFERENCES question(question_id) ON DELETE CASCADE,
    question_id_b TEXT NOT NULL REFERENCES question(question_id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL DEFAULT 'same_stem',
    confidence REAL,
    review_status TEXT NOT NULL DEFAULT 'pending',
    note TEXT NOT NULL DEFAULT '',
    relation_source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT '',
    UNIQUE(question_id_a, question_id_b, relation_type),
    CHECK(question_id_a != question_id_b)
);

CREATE TABLE IF NOT EXISTS question_equivalence_event (
    event_id TEXT PRIMARY KEY,
    equivalence_id TEXT NOT NULL,
    action TEXT NOT NULL,
    before_status TEXT NOT NULL DEFAULT '',
    after_status TEXT NOT NULL DEFAULT '',
    before_relation_type TEXT NOT NULL DEFAULT '',
    after_relation_type TEXT NOT NULL DEFAULT '',
    relation_source TEXT NOT NULL DEFAULT '',
    operator TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS paper (
    paper_id TEXT PRIMARY KEY,
    year INTEGER,
    paper_series TEXT NOT NULL DEFAULT '',
    track TEXT NOT NULL DEFAULT '',
    paper_name TEXT NOT NULL,
    source_name TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(year, paper_series, track, paper_name)
);

CREATE TABLE IF NOT EXISTS paper_question (
    paper_question_id TEXT PRIMARY KEY,
    paper_id TEXT NOT NULL REFERENCES paper(paper_id) ON DELETE CASCADE,
    question_id TEXT NOT NULL REFERENCES question(question_id) ON DELETE CASCADE,
    question_number TEXT NOT NULL DEFAULT '',
    sub_number TEXT NOT NULL DEFAULT '',
    display_order INTEGER NOT NULL DEFAULT 0,
    origin_tex TEXT NOT NULL DEFAULT '',
    location_tex TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(paper_id, question_id, question_number, sub_number)
);

CREATE TABLE IF NOT EXISTS paper_standard_catalog (
    paper_standard_id TEXT PRIMARY KEY,
    paper_id TEXT UNIQUE REFERENCES paper(paper_id) ON DELETE SET NULL,
    year INTEGER,
    paper_series TEXT NOT NULL,
    track TEXT NOT NULL DEFAULT '',
    paper_name TEXT NOT NULL,
    source_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'confirmed',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(year, paper_series, track, paper_name)
);

CREATE TABLE IF NOT EXISTS paper_alias (
    paper_alias_id TEXT PRIMARY KEY,
    paper_standard_id TEXT NOT NULL REFERENCES paper_standard_catalog(paper_standard_id) ON DELETE CASCADE,
    alias_name TEXT NOT NULL,
    alias_type TEXT NOT NULL DEFAULT 'historical',
    source TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(paper_standard_id, alias_name)
);

CREATE TABLE IF NOT EXISTS paper_match_review (
    paper_match_review_id TEXT PRIMARY KEY,
    batch_id TEXT,
    draft_id TEXT,
    recognized_year INTEGER,
    recognized_series TEXT NOT NULL DEFAULT '',
    recognized_track TEXT NOT NULL DEFAULT '',
    recognized_name TEXT NOT NULL DEFAULT '',
    suggested_standard_id TEXT REFERENCES paper_standard_catalog(paper_standard_id) ON DELETE SET NULL,
    suggested_score REAL,
    decision TEXT NOT NULL DEFAULT 'pending',
    confirmed_standard_id TEXT REFERENCES paper_standard_catalog(paper_standard_id) ON DELETE SET NULL,
    confirmed_year INTEGER,
    confirmed_series TEXT NOT NULL DEFAULT '',
    confirmed_track TEXT NOT NULL DEFAULT '',
    confirmed_name TEXT NOT NULL DEFAULT '',
    operator TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS book (
    book_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    publisher TEXT NOT NULL DEFAULT '',
    edition TEXT NOT NULL DEFAULT '',
    grade TEXT NOT NULL DEFAULT '',
    volume TEXT NOT NULL DEFAULT '',
    curriculum_version TEXT NOT NULL DEFAULT '',
    source_code TEXT NOT NULL DEFAULT 'JC' CHECK (source_code IN ('JC', 'JF')),
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS book_section (
    section_id TEXT PRIMARY KEY,
    book_id TEXT NOT NULL REFERENCES book(book_id) ON DELETE CASCADE,
    parent_section_id TEXT REFERENCES book_section(section_id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    section_level INTEGER NOT NULL DEFAULT 1,
    page_start INTEGER,
    page_end INTEGER,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS book_exercise_question (
    book_exercise_question_id TEXT PRIMARY KEY,
    book_id TEXT NOT NULL REFERENCES book(book_id) ON DELETE CASCADE,
    section_id TEXT REFERENCES book_section(section_id) ON DELETE SET NULL,
    question_id TEXT NOT NULL REFERENCES question(question_id) ON DELETE CASCADE,
    page_number INTEGER,
    column_name TEXT NOT NULL DEFAULT '',
    exercise_number TEXT NOT NULL DEFAULT '',
    sub_number TEXT NOT NULL DEFAULT '',
    display_order INTEGER NOT NULL DEFAULT 0,
    source_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS topic_module (
    module_id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS topic (
    topic_id TEXT PRIMARY KEY,
    module_id TEXT REFERENCES topic_module(module_id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    file_name TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    problem_intro_tex TEXT NOT NULL DEFAULT '',
    answer_intro_tex TEXT NOT NULL DEFAULT '',
    export_note TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(module_id, name)
);

CREATE TABLE IF NOT EXISTS topic_question (
    topic_question_id TEXT PRIMARY KEY,
    topic_id TEXT NOT NULL REFERENCES topic(topic_id) ON DELETE CASCADE,
    question_id TEXT NOT NULL REFERENCES question(question_id) ON DELETE CASCADE,
    group_name TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    topic_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(topic_id, question_id, group_name)
);

CREATE TABLE IF NOT EXISTS question_asset (
    asset_id TEXT PRIMARY KEY,
    question_id TEXT NOT NULL REFERENCES question(question_id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    file_path TEXT NOT NULL,
    original_file_name TEXT NOT NULL DEFAULT '',
    mime_type TEXT NOT NULL DEFAULT '',
    width INTEGER,
    height INTEGER,
    file_hash TEXT NOT NULL DEFAULT '',
    caption TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS question_revision (
    revision_id TEXT PRIMARY KEY,
    question_id TEXT NOT NULL REFERENCES question(question_id) ON DELETE CASCADE,
    change_source TEXT NOT NULL,
    changed_fields_json TEXT NOT NULL DEFAULT '[]',
    before_json TEXT NOT NULL DEFAULT '{}',
    after_json TEXT NOT NULL DEFAULT '{}',
    operator TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS import_batch (
    batch_id TEXT PRIMARY KEY,
    import_type TEXT NOT NULL,
    source_path TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL DEFAULT 'dry_run',
    task_id TEXT NOT NULL DEFAULT '',
    parent_batch_id TEXT REFERENCES import_batch(batch_id) ON DELETE CASCADE,
    hierarchy_level INTEGER NOT NULL DEFAULT 0,
    subset_key TEXT NOT NULL DEFAULT '',
    subset_label TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT,
    summary TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS question_import_draft (
    draft_id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES import_batch(batch_id) ON DELETE CASCADE,
    source_item_id TEXT NOT NULL DEFAULT '',
    source_label TEXT NOT NULL DEFAULT '',
    proposed_action TEXT NOT NULL DEFAULT 'insert',
    target_question_id TEXT REFERENCES question(question_id) ON DELETE SET NULL,
    review_status TEXT NOT NULL DEFAULT 'needs_review',
    review_reason TEXT NOT NULL DEFAULT '',
    question_type_id INTEGER REFERENCES question_type(question_type_id),
    stem_tex TEXT NOT NULL DEFAULT '',
    choices_json TEXT NOT NULL DEFAULT '[]',
    answer_tex TEXT NOT NULL DEFAULT '',
    solution_tex TEXT NOT NULL DEFAULT '',
    difficulty INTEGER,
    tags_json TEXT NOT NULL DEFAULT '[]',
    note TEXT NOT NULL DEFAULT '',
    official_flag INTEGER NOT NULL DEFAULT 0,
    raw_source_text TEXT NOT NULL DEFAULT '',
    normalized_tex TEXT NOT NULL DEFAULT '',
    confidence_json TEXT NOT NULL DEFAULT '{}',
    validation_json TEXT NOT NULL DEFAULT '{}',
    extra_json TEXT NOT NULL DEFAULT '{}',
    content_hash TEXT NOT NULL DEFAULT '',
    approved_content_hash TEXT NOT NULL DEFAULT '',
    approved_by TEXT NOT NULL DEFAULT '',
    approved_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS question_import_draft_asset (
    draft_asset_id TEXT PRIMARY KEY,
    draft_id TEXT NOT NULL REFERENCES question_import_draft(draft_id) ON DELETE CASCADE,
    role TEXT NOT NULL DEFAULT 'problem',
    source_path TEXT NOT NULL DEFAULT '',
    planned_file_path TEXT NOT NULL DEFAULT '',
    original_file_name TEXT NOT NULL DEFAULT '',
    mime_type TEXT NOT NULL DEFAULT '',
    file_hash TEXT NOT NULL DEFAULT '',
    caption TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    review_status TEXT NOT NULL DEFAULT 'needs_review',
    note TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS import_report_item (
    item_id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES import_batch(batch_id) ON DELETE CASCADE,
    source_file TEXT NOT NULL DEFAULT '',
    question_id TEXT REFERENCES question(question_id) ON DELETE SET NULL,
    status TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS draft_review_event (
    event_id TEXT PRIMARY KEY,
    draft_id TEXT NOT NULL REFERENCES question_import_draft(draft_id) ON DELETE CASCADE,
    batch_id TEXT NOT NULL REFERENCES import_batch(batch_id) ON DELETE CASCADE,
    stage TEXT NOT NULL DEFAULT 'human_review',
    from_status TEXT NOT NULL DEFAULT '',
    to_status TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL DEFAULT '',
    operator TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS legacy_question_map (
    question_id TEXT PRIMARY KEY REFERENCES question(question_id) ON DELETE CASCADE,
    legacy_id TEXT,
    legacy_file_path TEXT NOT NULL UNIQUE,
    content_hash TEXT NOT NULL DEFAULT '',
    detected_chapter TEXT NOT NULL DEFAULT '',
    detected_year INTEGER,
    detected_source TEXT NOT NULL DEFAULT '',
    detected_question_number TEXT NOT NULL DEFAULT '',
    detected_topic TEXT NOT NULL DEFAULT '',
    scan_status TEXT NOT NULL DEFAULT 'pending',
    scan_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_question_legacy_id ON question(legacy_id);
CREATE INDEX IF NOT EXISTS idx_question_difficulty ON question(difficulty);
CREATE INDEX IF NOT EXISTS idx_question_updated_at ON question(updated_at);
CREATE INDEX IF NOT EXISTS idx_legacy_question_filters ON legacy_question_map(detected_year, detected_chapter, detected_source, detected_question_number);
CREATE INDEX IF NOT EXISTS idx_question_knowledge_area_area ON question_knowledge_area(knowledge_area_id);
CREATE INDEX IF NOT EXISTS idx_question_knowledge_area_question ON question_knowledge_area(question_id, knowledge_area_id);
CREATE INDEX IF NOT EXISTS idx_question_equivalence_a ON question_equivalence(question_id_a);
CREATE INDEX IF NOT EXISTS idx_question_equivalence_b ON question_equivalence(question_id_b);
CREATE INDEX IF NOT EXISTS idx_question_equivalence_event_relation
    ON question_equivalence_event(equivalence_id, created_at);
CREATE INDEX IF NOT EXISTS idx_question_equivalence_source
    ON question_equivalence(relation_source, review_status);
CREATE INDEX IF NOT EXISTS idx_paper_year ON paper(year);
CREATE INDEX IF NOT EXISTS idx_paper_question_question ON paper_question(question_id);
CREATE INDEX IF NOT EXISTS idx_paper_question_paper_order ON paper_question(paper_id, display_order, question_number, sub_number);
CREATE INDEX IF NOT EXISTS idx_paper_standard_lookup ON paper_standard_catalog(year, paper_series, track, paper_name);
CREATE INDEX IF NOT EXISTS idx_paper_alias_name ON paper_alias(alias_name);
CREATE INDEX IF NOT EXISTS idx_paper_match_review_decision ON paper_match_review(decision, updated_at);
CREATE INDEX IF NOT EXISTS idx_book_exercise_question ON book_exercise_question(question_id);
CREATE INDEX IF NOT EXISTS idx_topic_question_question ON topic_question(question_id);
CREATE INDEX IF NOT EXISTS idx_question_asset_question ON question_asset(question_id);
CREATE INDEX IF NOT EXISTS idx_question_revision_question ON question_revision(question_id);
CREATE INDEX IF NOT EXISTS idx_import_report_batch ON import_report_item(batch_id);
CREATE INDEX IF NOT EXISTS idx_import_batch_task ON import_batch(task_id, hierarchy_level, started_at);
CREATE INDEX IF NOT EXISTS idx_import_batch_parent ON import_batch(parent_batch_id, started_at);
CREATE INDEX IF NOT EXISTS idx_draft_review_event_draft ON draft_review_event(draft_id, created_at);
CREATE INDEX IF NOT EXISTS idx_draft_review_event_batch ON draft_review_event(batch_id, created_at);
CREATE INDEX IF NOT EXISTS idx_question_import_draft_batch ON question_import_draft(batch_id);
CREATE INDEX IF NOT EXISTS idx_question_import_draft_status ON question_import_draft(review_status);
CREATE INDEX IF NOT EXISTS idx_draft_batch_status_updated ON question_import_draft(batch_id, review_status, updated_at);
CREATE INDEX IF NOT EXISTS idx_question_import_draft_target ON question_import_draft(target_question_id);
CREATE INDEX IF NOT EXISTS idx_question_import_draft_asset_draft ON question_import_draft_asset(draft_id);

INSERT OR IGNORE INTO question_type(question_type_id, code, name, description) VALUES
    (1, 'single_choice', '单选题', '含 A/B/C/D 等选项的选择题'),
    (2, 'multiple_choice', '多选题', '含多个正确选项的选择题'),
    (3, 'fill_blank', '填空题', '填空、求值或简答型非解答题'),
    (4, 'solution', '解答题', '需要完整过程书写的解答题'),
    (5, 'other', '其他', '暂不能归类的题型'),
    (6, 'true_false', '判断题', '判断命题正误的题目');

INSERT OR IGNORE INTO app_meta(key, value) VALUES
    ('app_name', 'MathCyclus'),
    ('schema_version', '12'),
    ('schema_baseline', '20260903');

INSERT OR IGNORE INTO schema_migration(version, name, checksum) VALUES
    (1, 'schema_version_baseline', ''),
    (2, 'topic_intro_fields', ''),
    (3, 'paper_catalog_matching', ''),
    (4, 'draft_asset_crop_metadata', '767bc1ff13350fb250eca2099c087aaa1efacc4c38a35e35fa7ef24071a1fd09'),
    (5, 'runtime_query_indexes', ''),
    -- The FTS5 table and triggers are created by migration 0006, not by this schema.
    (7, 'judgement_question_type', '2953b195ca0484c4daaf642959726108ff5ed37220b3971e1ef83b9c51000e77'),
    (8, 'draft_review_gate', '6938dbe0f3acf8de3ac7ab514022e10024cdfb2c6805144eb74492d4eb50e018'),
    (9, 'equivalence_relation_audit', '2b91ea10a1b41c8c357f439ed58040826a87d8fc7f8e91a1995e093dc4815241'),
    (11, 'import_batch_hierarchy', ''),
    (12, 'book_source_codes', '');
