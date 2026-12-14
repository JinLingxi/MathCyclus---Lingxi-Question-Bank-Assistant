import hashlib
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from scripts.check_bank_health import check_files, run
from services.schema_migration_service import apply_pending_migrations


class BankHealthTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "test.sqlite3"

    def create_bank(self):
        source = Path(__file__).resolve().parents[1] / "db/schema.sql"
        conn = sqlite3.connect(self.db)
        try:
            conn.executescript(source.read_text(encoding="utf-8-sig"))
        finally:
            conn.close()
        apply_pending_migrations(self.db, apply=True, backup=False, allow_external_database=True)

    def test_missing_database_stays_missing(self):
        self.assertEqual(run(self.db)["status"], "error")
        self.assertFalse(self.db.exists())

    def test_invalid_database_is_reported(self):
        self.db.write_bytes(b"bad data")
        self.assertEqual(run(self.db)["status"], "error")
        self.assertEqual(self.db.read_bytes(), b"bad data")

    def test_empty_database_full_check_is_read_only(self):
        self.create_bank()
        before = self.db.read_bytes()
        report = run(self.db, full=True)
        self.assertNotEqual(report["status"], "error", report)
        self.assertEqual(before, self.db.read_bytes())
        counts = next(row for row in report["checks"] if row["name"] == "题库")
        self.assertEqual(counts["questions"], 0)

    def test_mismatched_migration_is_blocked(self):
        self.create_bank()
        conn = sqlite3.connect(self.db)
        try:
            conn.execute("UPDATE schema_migration SET checksum='bad' WHERE version=1")
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(run(self.db)["status"], "error")

    def test_new_bank_full_text_search_tracks_edits(self):
        self.create_bank()
        conn = sqlite3.connect(self.db)
        try:
            conn.execute("INSERT INTO question(question_id,stem_tex) VALUES ('Q1','等差数列')")
            search = "SELECT question_id FROM question_search WHERE question_search MATCH ?"
            self.assertEqual(conn.execute(search, ("等差数列",)).fetchall(), [("Q1",)])
            conn.execute("UPDATE question SET stem_tex='等比数列' WHERE question_id='Q1'")
            self.assertFalse(conn.execute(search, ("等差数列",)).fetchall())
            self.assertEqual(conn.execute(search, ("等比数列",)).fetchall(), [("Q1",)])
            conn.execute("DELETE FROM question WHERE question_id='Q1'")
            self.assertFalse(conn.execute(search, ("等比数列",)).fetchall())
        finally:
            conn.close()

    def test_resource_hash_and_absence(self):
        data = self.root / "figure.png"
        data.write_bytes(b"sample")
        sha = hashlib.sha256(data.read_bytes()).hexdigest()
        rows = [("Q1", data.name, sha), ("Q2", data.name, "bad"), ("Q3", "absent", ""),
                ("Q4", str(data), "")]
        self.assertEqual(check_files(rows, self.root), (4, 2, ["Q2", "Q3"]))
