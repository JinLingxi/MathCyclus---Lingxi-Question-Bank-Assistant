from pathlib import Path
from threading import Event
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from services import formal_read_cache as files
from services import short_keyword_cache as short
from services import statistics_service as stats
from services.database_service import SCHEMA_PATH, database_connection
from services.schema_migration_service import apply_pending_migrations


class FormalReadCacheTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "bank.sqlite3"
        self.enterContext(patch.object(files, "TARGET", self.db))
        self.enterContext(patch.object(files, "CACHE", self.db.parent / "cache"))
        self.addCleanup(short._load.cache_clear)
        with database_connection(self.db) as conn:
            conn.executescript(Path(SCHEMA_PATH).read_text(encoding="utf-8"))
        apply_pending_migrations(self.db, apply=True, backup=False, allow_external_database=True)
        with database_connection(self.db) as conn:
            conn.executescript("""
                INSERT INTO question(question_id,stem_tex,answer_tex) VALUES
                    ('Q1','圆','柱'),('Q2','圆柱与数列',''),('Q3','数、列','');
                INSERT INTO paper(paper_id,paper_name) VALUES ('P1','北京卷');
                INSERT INTO paper_question(paper_question_id,paper_id,question_id)
                    VALUES ('PQ1','P1','Q3');
            """)

    def test_field_boundaries_and_relationships(self):
        self.assertTrue(short.build_index(self.db))
        self.assertEqual(short.matching_ids(self.db, ["圆柱"]), ("Q2",))
        self.assertEqual(short.matching_ids(self.db, ["数列", "圆"]), ("Q2",))
        self.assertEqual(short.matching_ids(self.db, ["北京"]), ("Q3",))
        self.assertEqual(short.matching_ids(self.db, ["无"]), ())
        for term in ("123", "等差数列", "_", "a", "圆%"):
            self.assertIsNone(short.matching_ids(self.db, [term]))

    def test_draft_reuse_and_formal_invalidation(self):
        self.assertTrue(short.build_index(self.db))
        first = stats.get_statistics_from_sqlite(self.db)
        token = stats.statistics_change_token(self.db)
        with database_connection(self.db) as conn:
            conn.execute("INSERT INTO import_batch(batch_id,import_type) VALUES ('B','manual')")
            conn.execute("INSERT INTO question_import_draft(draft_id,batch_id) VALUES ('D','B')")
        with patch.object(stats, "_formal_statistics", side_effect=AssertionError):
            self.assertEqual(stats.get_statistics_from_sqlite(self.db), first)
        self.assertEqual(short.matching_ids(self.db, ["圆"]), ("Q1", "Q2"))
        with database_connection(self.db) as conn:
            conn.execute("INSERT INTO question(question_id,stem_tex) VALUES ('Q4','圆')")
        with patch.object(short, "_refresh_stale_index") as refresh:
            self.assertIsNone(short.matching_ids(self.db, ["圆"]))
            refresh.assert_called_once_with(self.db)
        with self.assertRaises(stats.StatisticsSnapshotChanged):
            stats.get_statistics_from_sqlite(self.db, expected_token=token)
        self.assertEqual(stats.get_statistics_from_sqlite(self.db)["total_questions"], 4)

    def test_corrupt_files_are_ignored(self):
        short.build_index(self.db)
        stats.get_statistics_from_sqlite(self.db)
        for name in ("statistics", "short_keywords"):
            files.cache_path(self.db, name).write_bytes(b"broken")
        with patch.object(short, "_refresh_stale_index"):
            self.assertIsNone(short.matching_ids(self.db, ["圆"]))
        self.assertEqual(stats.get_statistics_from_sqlite(self.db)["total_questions"], 3)

    def test_only_one_refresh_during_concurrent_reads(self):
        entered, finish = Event(), Event()

        def wait_for_release(_db):
            entered.set()
            return finish.wait(5)

        with patch.object(short, "build_index", side_effect=wait_for_release) as build:
            try:
                short._refresh_stale_index(self.db)
                self.assertTrue(entered.wait(3))
                short._refresh_stale_index(self.db)
                self.assertEqual(build.call_count, 1)
            finally:
                finish.set()
                self.assertTrue(short._refresh_lock.acquire(timeout=5))
                short._refresh_lock.release()
