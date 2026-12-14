from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from services import question_db_service as bank
from services.database_service import SCHEMA_PATH, database_connection, readonly_database_connection


class KeywordReuseTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / "bank.sqlite3")
        with database_connection(self.path) as c:
            c.executescript(Path(SCHEMA_PATH).read_text(encoding="utf-8"))
            c.executescript("""
                INSERT INTO question_type(question_type_id,code,name) VALUES (101,'seq','数列');
                INSERT INTO question(question_id,stem_tex,question_type_id) VALUES
                    ('Q1','圆',101),('Q2','圆',NULL),('Q3','函数',NULL);
                INSERT INTO paper(paper_id,paper_name) VALUES ('P1','圆卷');
                INSERT INTO paper_question(paper_question_id,paper_id,question_id)
                    VALUES ('L1','P1','Q3');
            """)
        self.filters = bank.QuestionListFilters(keyword="圆", limit=1)

    def test_reuse_across_pages_and_facets(self):
        # The first read can create an empty WAL and invalidate the initial token.
        with readonly_database_connection(self.path) as conn:
            conn.execute("SELECT 1 FROM question LIMIT 1").fetchone()
        with patch.object(bank, "_build_where", wraps=bank._build_where) as build:
            self.assertEqual(bank.list_questions_page(self.path, self.filters)["total"], 3)
            second = bank.list_questions_page(self.path, replace(self.filters, offset=1))
            self.assertEqual(second["items"][0]["question_id"], "Q2")
            facets = bank.list_question_filter_options(self.path, self.filters, fields=("question_types",))
            self.assertEqual(facets["question_types"][0]["name"], "数列")
            self.assertEqual(sum(call.kwargs.get("for_count", False) for call in build.call_args_list), 1)

    def test_concurrent_write_between_match_and_page_falls_back(self):
        original = bank._keyword_ids

        def change(*args):
            ids = original(*args)
            with database_connection(self.path) as writer:
                writer.execute("UPDATE question SET stem_tex='三角' WHERE question_id='Q1'")
            return ids

        with patch.object(bank, "_keyword_ids", side_effect=change):
            page = bank.list_questions_page(self.path, self.filters)
        self.assertEqual(page["total"], 2)
        self.assertEqual(page["items"][0]["question_id"], "Q2")

    def test_empty_and_restricted_scope(self):
        empty = bank.list_questions_page(self.path, replace(self.filters, keyword="无"))
        self.assertEqual((empty["items"], empty["total"]), ([], 0))
        with patch.object(bank, "_keyword_ids", side_effect=AssertionError):
            for scope in (dict(question_ids=()), dict(year=2020), dict(difficulty=3)):
                page = bank.list_questions_page(self.path, replace(self.filters, **scope))
                self.assertEqual(page["total"], 0)
            self.assertEqual(bank.list_questions_page(
                self.path, replace(self.filters, keyword="%")
            )["total"], 3)
