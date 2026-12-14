-- The dashboard reads only these tables from the formal database.
-- Give each relevant write a fresh token so restored snapshots can diverge safely.
CREATE TABLE statistics_cache_revision (
    singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
    revision TEXT NOT NULL
);

INSERT INTO statistics_cache_revision VALUES (1, lower(hex(randomblob(16))));

CREATE TRIGGER statistics_revision_question_insert
AFTER INSERT ON question BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_question_update
AFTER UPDATE ON question BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_question_delete
AFTER DELETE ON question BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_question_type_insert
AFTER INSERT ON question_type BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_question_type_update
AFTER UPDATE ON question_type BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_question_type_delete
AFTER DELETE ON question_type BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_legacy_question_map_insert
AFTER INSERT ON legacy_question_map BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_legacy_question_map_update
AFTER UPDATE ON legacy_question_map BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_legacy_question_map_delete
AFTER DELETE ON legacy_question_map BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_knowledge_area_insert
AFTER INSERT ON knowledge_area BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_knowledge_area_update
AFTER UPDATE ON knowledge_area BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_knowledge_area_delete
AFTER DELETE ON knowledge_area BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_question_knowledge_area_insert
AFTER INSERT ON question_knowledge_area BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_question_knowledge_area_update
AFTER UPDATE ON question_knowledge_area BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_question_knowledge_area_delete
AFTER DELETE ON question_knowledge_area BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_question_revision_insert
AFTER INSERT ON question_revision BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_question_revision_update
AFTER UPDATE ON question_revision BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_question_revision_delete
AFTER DELETE ON question_revision BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_question_asset_insert
AFTER INSERT ON question_asset BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_question_asset_update
AFTER UPDATE ON question_asset BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_question_asset_delete
AFTER DELETE ON question_asset BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_paper_insert
AFTER INSERT ON paper BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_paper_update
AFTER UPDATE ON paper BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_paper_delete
AFTER DELETE ON paper BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_paper_question_insert
AFTER INSERT ON paper_question BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_paper_question_update
AFTER UPDATE ON paper_question BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_paper_question_delete
AFTER DELETE ON paper_question BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_topic_insert
AFTER INSERT ON topic BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_topic_update
AFTER UPDATE ON topic BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_topic_delete
AFTER DELETE ON topic BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_topic_question_insert
AFTER INSERT ON topic_question BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_topic_question_update
AFTER UPDATE ON topic_question BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_topic_question_delete
AFTER DELETE ON topic_question BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_book_insert
AFTER INSERT ON book BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_book_update
AFTER UPDATE ON book BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_book_delete
AFTER DELETE ON book BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_book_exercise_question_insert
AFTER INSERT ON book_exercise_question BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_book_exercise_question_update
AFTER UPDATE ON book_exercise_question BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

CREATE TRIGGER statistics_revision_book_exercise_question_delete
AFTER DELETE ON book_exercise_question BEGIN
    UPDATE statistics_cache_revision SET revision = lower(hex(randomblob(16))) WHERE singleton_id = 1;
END;

