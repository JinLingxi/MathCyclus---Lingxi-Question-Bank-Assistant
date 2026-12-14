import sqlite3
import tempfile
import unittest
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from services.exam_basket_service import increment_sqlite_exam_usage
from services.exam_usage_service import review_latest_usage


class UsageRecovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "bank.sqlite3"
        self.backups = self.db.parent / "backups"
        with closing(sqlite3.connect(self.db)) as c:
            c.executescript("""
                CREATE TABLE app_meta(key TEXT PRIMARY KEY,value TEXT,updated_at TEXT);
                CREATE TABLE question(question_id TEXT PRIMARY KEY, usage_count INTEGER);
                INSERT INTO question VALUES ('q',2),('r',5);
            """)

    def count(self):
        with closing(sqlite3.connect(self.db)) as c:
            return dict(c.execute("SELECT * FROM question"))

    def test_concurrent_first_use_has_one_baseline_and_two_records(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: increment_sqlite_exam_usage(self.db, ["q"]), range(2)))
        self.assertEqual(results, [1, 1])
        self.assertEqual(self.count()["q"], 4)
        self.assertEqual(len(list(self.backups.glob("*.sqlite3"))), 1)
        self.assertEqual(len(list((self.backups / "exam_usage").glob("*.json"))), 2)

    def test_missing_snapshot_is_replaced(self):
        increment_sqlite_exam_usage(self.db, ["q"])
        original, = self.backups.glob("*.sqlite3")
        original.unlink()
        increment_sqlite_exam_usage(self.db, ["r"])
        replacement, = self.backups.glob("*.sqlite3")
        self.assertNotEqual(original, replacement)
        with closing(sqlite3.connect(replacement)) as conn:
            self.assertEqual(dict(conn.execute("SELECT * FROM question")), {"q": 3, "r": 5})

    def test_reuse_preview_and_reverse_in_order(self):
        increment_sqlite_exam_usage(self.db, ["q", "q"])
        first = review_latest_usage(self.db)["digest"]
        increment_sqlite_exam_usage(self.db, ["q", "r"])
        second = review_latest_usage(self.db)["digest"]
        self.assertEqual(len(list(self.backups.glob("*.sqlite3"))), 1)
        with self.assertRaises(ValueError):
            review_latest_usage(self.db, undo_digest=first)
        self.assertEqual(self.count(), {"q": 4, "r": 6})
        review_latest_usage(self.db, undo_digest=second)
        review_latest_usage(self.db, undo_digest=first)
        self.assertEqual(self.count(), {"q": 2, "r": 5})
        with self.assertRaises(ValueError):
            review_latest_usage(self.db, undo_digest=first)

    def test_missing_or_changed_counts_do_not_partially_apply(self):
        increment_sqlite_exam_usage(self.db, ["q", "r"])
        head = review_latest_usage(self.db)["digest"]
        with self.assertRaises(ValueError):
            increment_sqlite_exam_usage(self.db, ["q", "missing"])
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("UPDATE question SET usage_count=9 WHERE question_id='r'")
            c.commit()
        with self.assertRaises(ValueError):
            review_latest_usage(self.db, undo_digest=head)
        self.assertEqual(self.count(), {"q": 3, "r": 9})

    def test_write_failure_and_damaged_record(self):
        with patch("services.exam_usage_service.os.fsync", side_effect=OSError):
            with self.assertRaises(OSError):
                increment_sqlite_exam_usage(self.db, ["q"])
        self.assertEqual(self.count()["q"], 2)
        increment_sqlite_exam_usage(self.db, ["q"])
        head = review_latest_usage(self.db)["digest"]
        (self.backups / "exam_usage" / (head + ".json")).write_bytes(b"{}")
        with self.assertRaises(ValueError):
            review_latest_usage(self.db, undo_digest=head)
        self.assertEqual(self.count()["q"], 3)


class ChapterAndSearchMigration(unittest.TestCase):
    def test_only_searchable_updates_rebuild_search(self):
        root = Path(__file__).resolve().parents[1] / "db"
        with closing(sqlite3.connect(":memory:")) as conn:
            for path in ("schema.sql", "migrations/0006_question_fts.sql",
                         "migrations/0022_chapter_and_usage.sql"):
                conn.executescript((root / path).read_text(encoding="utf-8-sig"))
            conn.execute("INSERT INTO question(question_id,stem_tex) VALUES ('q','oldstem')")
            conn.execute("INSERT INTO legacy_question_map(question_id,legacy_file_path,detected_source) "
                         "VALUES ('q','q.tex','origintext')")
            def matches(term):
                return conn.execute("SELECT count(*) FROM question_search WHERE question_search MATCH ?",
                                    (term,)).fetchone()[0]
            conn.commit()
            invoked = set()
            def trace(action, table, column, database, trigger):
                invoked.add(trigger)
                return sqlite3.SQLITE_OK
            conn.set_authorizer(trace)
            conn.execute("UPDATE question SET usage_count=1")
            self.assertNotIn("question_search_question_au", invoked)
            conn.execute("UPDATE question SET stem_tex='newstem'")
            self.assertIn("question_search_question_au", invoked)
            self.assertEqual([matches(term) for term in ("oldstem", "newstem", "origintext")], [0, 1, 1])
            cols = conn.execute("PRAGMA index_info(idx_legacy_chapter_question)")
            self.assertEqual([row[2] for row in cols], ["detected_chapter", "question_id"])
