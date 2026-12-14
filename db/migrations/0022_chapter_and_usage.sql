CREATE INDEX IF NOT EXISTS idx_legacy_chapter_question
    ON legacy_question_map(detected_chapter, question_id);

-- A usage counter alone cannot change the search document.
DROP TRIGGER IF EXISTS question_search_question_au;
CREATE TRIGGER question_search_question_au
AFTER UPDATE OF question_id, legacy_id, stem_tex, choices_json, answer_tex,
                solution_tex, tags_json, note, canonical_tex, raw_source_tex ON question
BEGIN
    DELETE FROM question_search WHERE question_id IN (OLD.question_id, NEW.question_id);
    INSERT INTO question_search(question_id, search_text)
    SELECT NEW.question_id, trim(
        coalesce(NEW.question_id, '') || ' ' || coalesce(NEW.legacy_id, '') || ' ' ||
        coalesce(NEW.stem_tex, '') || ' ' || coalesce(NEW.choices_json, '') || ' ' ||
        coalesce(NEW.answer_tex, '') || ' ' || coalesce(NEW.solution_tex, '') || ' ' ||
        coalesce(NEW.tags_json, '') || ' ' || coalesce(NEW.note, '') || ' ' ||
        coalesce(NEW.canonical_tex, '') || ' ' || coalesce(NEW.raw_source_tex, '') || ' ' ||
        coalesce(l.legacy_file_path, '') || ' ' || coalesce(l.detected_chapter, '') || ' ' ||
        coalesce(l.detected_year, '') || ' ' || coalesce(l.detected_source, '') || ' ' ||
        coalesce(l.detected_question_number, '') || ' ' || coalesce(l.detected_topic, '')
    ) FROM (SELECT 1) AS current_question
    LEFT JOIN legacy_question_map l ON l.question_id = NEW.question_id;
END;
