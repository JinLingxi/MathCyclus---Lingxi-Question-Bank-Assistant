"""Integration checks for the ID scope used by global taxonomy filters."""

from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from services.question_db_service import (
    QuestionListFilters, list_question_navigation_ids, list_questions_page,
)


class BrowseTaxonomyScopeTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = str(Path(folder.name) / "browse.sqlite3")
        conn = sqlite3.connect(self.db)
        try:
            conn.executescript("""
                CREATE TABLE question (
                    question_id TEXT PRIMARY KEY, legacy_id, question_type_id, difficulty,
                    tags_json, note, usage_count, stem_tex, choices_json, answer_tex,
                    solution_tex, created_at, updated_at
                );
                CREATE TABLE legacy_question_map (
                    question_id TEXT, legacy_file_path, detected_chapter, detected_year INTEGER,
                    detected_source, detected_question_number, detected_topic
                );
                INSERT INTO question(question_id) VALUES ('A'),('B'),('C'),('D');
                INSERT INTO legacy_question_map(question_id,detected_year,detected_source)
                VALUES ('A',2025,'甲'),('B',2025,'乙'),('C',2025,'甲'),('D',2024,'甲');
            """)
        finally:
            conn.close()

    def test_empty_filter_is_not_full_bank(self):
        self.assertEqual(list_questions_page(self.db)["total"], 4)
        empty = QuestionListFilters(question_ids=())
        self.assertEqual(list_questions_page(self.db, empty)["total"], 0)
        self.assertEqual(list_question_navigation_ids(self.db, empty), [])

    def test_scope_precedes_pagination_and_combines_with_source(self):
        ids = ("D", "C", "B", "A", "A") + tuple(map(str, range(1500)))
        filters = QuestionListFilters(question_ids=ids, source="甲", year=2025, limit=1)
        self.assertEqual(list_question_navigation_ids(self.db, filters), ["A", "C"])
        for offset, expected in enumerate(("A", "C")):
            page = list_questions_page(self.db, replace(filters, offset=offset))
            self.assertEqual((page["total"], page["page_count"]), (2, 2))
            self.assertEqual([row["question_id"] for row in page["items"]], [expected])
