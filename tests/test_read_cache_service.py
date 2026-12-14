from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from services import question_db_service
from services.database_service import SCHEMA_PATH, database_change_token, database_connection, existing_database_connection
from services.read_cache_service import cached_database_read
from services.question_text_format_service import question_display_note


class ReadCacheTests(unittest.TestCase):
    def test_question_bundle_keeps_a_single_snapshot_during_an_attachment(self):
        with tempfile.TemporaryDirectory() as directory:
            db = str(Path(directory) / "test.sqlite3")
            with database_connection(db) as writer:
                writer.executescript(Path(SCHEMA_PATH).read_text(encoding="utf-8"))
                writer.execute("INSERT INTO question(question_id) VALUES ('Q1')")

            get_question = question_db_service.get_question

            def read_then_attach(*args, **kwargs):
                question = get_question(*args, **kwargs)
                with existing_database_connection(db) as writer:
                    writer.execute(
                        "INSERT INTO question_asset(asset_id, question_id, role, file_path) VALUES (?, ?, ?, ?)",
                        ("A1", "Q1", "figure", "assets/a.png"),
                    )
                return question

            with patch.object(question_db_service, "get_question", read_then_attach):
                bundle = question_db_service.get_question_bundle(db, "Q1")
                self.assertEqual(bundle["question"]["question_id"], "Q1")
                self.assertEqual(bundle["assets"], [])

            refreshed = question_db_service.get_question_bundle(db, "Q1")
            self.assertEqual([asset["asset_id"] for asset in refreshed["assets"]], ["A1"])

    def test_unscoped_search_count_agrees_with_page_for_related_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            db = str(Path(directory) / "test.sqlite3")
            with database_connection(db) as writer:
                writer.executescript(Path(SCHEMA_PATH).read_text(encoding="utf-8"))
                writer.executescript("""
                    INSERT INTO question_type(question_type_id, code, name) VALUES (9001, 'T', '数列');
                    INSERT INTO question(question_id, question_type_id, stem_tex) VALUES
                        ('Q1', 9001, '圆'), ('Q2', NULL, ''), ('Q3', NULL, '圆'), ('Q4', NULL, '函数');
                    INSERT INTO knowledge_area(knowledge_area_id, name) VALUES ('K1', '数列');
                    INSERT INTO question_knowledge_area(question_id, knowledge_area_id) VALUES ('Q2', 'K1');
                    INSERT INTO paper(paper_id, paper_name) VALUES ('P1', '圆卷'), ('P2', '数列卷');
                    INSERT INTO paper_question(paper_question_id, paper_id, question_id) VALUES
                        ('PQ1', 'P1', 'Q2'), ('PQ2', 'P2', 'Q3');
                """)

            filters = question_db_service.QuestionListFilters(keyword="数列/圆", limit=2)
            page = question_db_service.list_questions_page(db, filters)
            self.assertEqual(page["total"], 3)
            self.assertEqual([item["question_id"] for item in page["items"]], ["Q1", "Q2"])

    def test_page_count_and_items_share_a_snapshot_during_an_import(self):
        with tempfile.TemporaryDirectory() as directory:
            db = str(Path(directory) / "test.sqlite3")
            with database_connection(db) as writer:
                writer.executescript(Path(SCHEMA_PATH).read_text(encoding="utf-8"))
                writer.execute("INSERT INTO question(question_id) VALUES ('Q1')")

            count_questions = question_db_service.count_questions

            def count_then_import(*args, **kwargs):
                count = count_questions(*args, **kwargs)
                with existing_database_connection(db) as writer:
                    writer.execute("INSERT INTO question(question_id) VALUES ('Q2')")
                return count

            with patch.object(question_db_service, "count_questions", count_then_import):
                page = question_db_service.list_questions_page(db)
            self.assertEqual(page["total"], 1)
            self.assertEqual([item["question_id"] for item in page["items"]], ["Q1"])
            self.assertEqual(question_db_service.list_questions_page(db)["total"], 2)

    def test_read_reuse_wal_invalidation_and_independent_results(self):
        with tempfile.TemporaryDirectory() as directory:
            db = str(Path(directory) / 'test.sqlite3')
            with closing(sqlite3.connect(db)) as c:
                c.execute('PRAGMA journal_mode=WAL')
                c.execute('CREATE TABLE sample(value TEXT)')
                c.execute("INSERT INTO sample VALUES ('first')")
                c.commit()
                calls = []

                @cached_database_read(maxsize=4)
                def read(path):
                    calls.append(path)
                    with closing(sqlite3.connect(path)) as reader:
                        return {'rows': [list(r) for r in reader.execute('SELECT value FROM sample')]}

                self.assertEqual(read(db)['rows'], [['first']])
                read(db)['rows'][0][0] = 'local edit'
                self.assertEqual(read(db)['rows'], [['first']])
                self.assertEqual(len(calls), 1)
                before = database_change_token(db)
                c.execute("UPDATE sample SET value='updated'")
                c.commit()
                self.assertNotEqual(database_change_token(db), before)
                self.assertEqual(read(db)['rows'], [['updated']])
                self.assertEqual(len(calls), 2)
                c.execute('DELETE FROM sample')
                c.commit()
                self.assertEqual(read(db)['rows'], [])

    def test_boilerplate_hidden_but_source_warning_retained(self):
        boilerplate = '对照原书扫描页转写，保留原书答案及解法。'
        self.assertEqual(question_display_note(boilerplate), '')
        self.assertEqual(question_display_note(boilerplate + ' 来源疑点：需复核'), '来源疑点：需复核')
        self.assertEqual(question_display_note('教师备注：第二种解法'), '教师备注：第二种解法')


if __name__ == '__main__':
    unittest.main()
