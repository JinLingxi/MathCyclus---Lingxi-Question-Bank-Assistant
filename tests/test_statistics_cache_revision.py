from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from services.database_service import SCHEMA_PATH, database_change_token, database_connection
from services.schema_migration_service import apply_pending_migrations
from services.statistics_service import (
    StatisticsSnapshotChanged,
    get_statistics_from_sqlite,
    get_statistics_headline_from_sqlite,
    statistics_change_token,
)


class StatisticsCacheRevisionTests(unittest.TestCase):
    def test_draft_writes_reuse_revision_and_formal_writes_refresh_statistics(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / "questions.sqlite3"
            with database_connection(database) as writer:
                writer.executescript(Path(SCHEMA_PATH).read_text(encoding="utf-8"))
            migration = apply_pending_migrations(database, apply=True, backup=False, allow_external_database=True)
            self.assertEqual(migration["status"], "ok")
            initial = statistics_change_token(database)
            self.assertEqual(initial[0], "tracked")
            file_token = database_change_token(database)

            with database_connection(database) as writer:
                writer.execute("INSERT INTO import_batch(batch_id, import_type) VALUES ('B1', 'manual')")
                writer.execute("INSERT INTO question_import_draft(draft_id, batch_id) VALUES ('D1', 'B1')")
            with database_connection(database) as writer:
                writer.execute("UPDATE question_import_draft SET stem_tex = 'draft edit' WHERE draft_id = 'D1'")
            self.assertNotEqual(database_change_token(database), file_token)
            self.assertEqual(statistics_change_token(database), initial)
            self.assertEqual(get_statistics_headline_from_sqlite(database, expected_token=initial)["total_questions"], 0)

            with database_connection(database) as writer:
                writer.execute("INSERT INTO question(question_id) VALUES ('Q1')")
                self.assertEqual(statistics_change_token(database), initial)
            formal = statistics_change_token(database)
            self.assertNotEqual(formal, initial)
            with self.assertRaises(StatisticsSnapshotChanged):
                get_statistics_from_sqlite(database, expected_token=initial)
            self.assertEqual(get_statistics_from_sqlite(database, expected_token=formal)["total_questions"], 1)

            with database_connection(database) as writer:
                writer.execute("INSERT INTO paper(paper_id, year, paper_name) VALUES ('P1', 2026, 'Test paper')")
                writer.execute("INSERT INTO paper_question(paper_question_id, paper_id, question_id) VALUES ('PQ1', 'P1', 'Q1')")
            associated = statistics_change_token(database)
            self.assertNotEqual(associated, formal)
            self.assertEqual(get_statistics_from_sqlite(database, expected_token=associated)["year_counts"], {"2026": 1})

            with database_connection(database) as writer:
                writer.execute("DELETE FROM question WHERE question_id = 'Q1'")
                writer.rollback()
            self.assertEqual(statistics_change_token(database), associated)
            with database_connection(database) as writer:
                writer.execute("DELETE FROM question WHERE question_id = 'Q1'")
            self.assertNotEqual(statistics_change_token(database), associated)
            self.assertEqual(get_statistics_headline_from_sqlite(database)["total_questions"], 0)

    def test_legacy_database_uses_file_change_token(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / "legacy.sqlite3"
            with database_connection(database) as writer:
                writer.executescript(Path(SCHEMA_PATH).read_text(encoding="utf-8"))
            self.assertEqual(statistics_change_token(database), ("file", database_change_token(database)))


if __name__ == "__main__":
    unittest.main()
