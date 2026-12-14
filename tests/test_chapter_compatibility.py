import hashlib
import sqlite3
import unittest
from contextlib import nullcontext
from unittest.mock import patch

from services.chapter_groups import chapter_groups
from services.exam_basket_service import upgrade_basket_refs
from services.question_db_service import QuestionListFilters, _build_where


class ChapterCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.row_factory = sqlite3.Row

    def test_permutations_and_exact_mode(self):
        labels = ["甲，乙", "乙，甲", "甲", "甲，甲，乙", "甲，乙，丙"]
        groups = chapter_groups(labels, selected="乙，甲")
        self.assertEqual(groups["乙，甲"], tuple(labels[:2]))
        self.assertEqual(len(groups), 4)
        self.assertEqual(list(chapter_groups(labels, merge=False)), labels)
        self.conn.execute("CREATE TABLE labels(detected_chapter)")
        self.conn.executemany("INSERT INTO labels VALUES (?)", [(v,) for v in labels])
        for variants, count in [(groups["乙，甲"], 2), ((), 1)]:
            where, args = _build_where(QuestionListFilters(chapter="乙，甲", chapter_variants=variants))
            rows = self.conn.execute("SELECT * FROM labels l " + where, args).fetchall()
            self.assertEqual(len(rows), count)

    def test_archive_identity_and_precedence(self):
        self.conn.executescript("""
            CREATE TABLE question(question_id,stem_tex);
            CREATE TABLE legacy_question_map(question_id,legacy_id,legacy_file_path);
            INSERT INTO question VALUES ('Q1','original');
            INSERT INTO legacy_question_map VALUES ('Q1',5,'sqlite_committed/Q1.tex');
        """)
        ref = "chapters/old.tex"
        archive = {ref: ("Q1", "5", hashlib.sha256(b"original").hexdigest())}
        def resolve():
            return upgrade_basket_refs(None, [ref], ".")[0]
        with patch("services.archived_basket_refs.ARCHIVED", archive), patch(
                "services.exam_basket_service.readonly_database_connection", return_value=nullcontext(self.conn)):
            self.assertEqual(resolve(), "sqlite:Q1")
            with patch("services.archived_basket_refs.os.path.lexists", return_value=True):
                self.assertEqual(resolve(), ref)
            self.conn.execute("UPDATE legacy_question_map SET legacy_id=6")
            self.assertEqual(resolve(), ref)
            self.conn.execute("UPDATE legacy_question_map SET legacy_id=5")
            self.conn.execute("UPDATE question SET stem_tex='other'")
            self.assertEqual(resolve(), ref)
            self.conn.execute("UPDATE question SET stem_tex='original'")
            self.conn.execute("INSERT INTO legacy_question_map VALUES ('Q2',6,?)", (ref,))
            self.assertEqual(resolve(), "sqlite:Q2")
            self.conn.execute("INSERT INTO legacy_question_map VALUES ('Q3',7,?)", (ref,))
            self.assertEqual(resolve(), ref)
