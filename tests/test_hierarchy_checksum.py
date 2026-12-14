import hashlib
from pathlib import Path
import unittest

from services.schema_migration_service import MigrationFile, _matches_applied_checksum


class HierarchyChecksumTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(__file__).resolve().parents[1] / "db/migrations/0011_import_batch_hierarchy.sql"
        self.lf = self.path.read_bytes().replace(b"\r\n", b"\n")
        self.crlf = self.lf.replace(b"\n", b"\r\n")

    def matches(self, current, recorded, path=None):
        entry = MigrationFile(11, "import_batch_hierarchy", path or self.path,
                              hashlib.sha256(current).hexdigest())
        return _matches_applied_checksum(entry, hashlib.sha256(recorded).hexdigest())

    def test_both_historical_forms(self):
        self.assertTrue(self.matches(self.lf, self.crlf))
        self.assertTrue(self.matches(self.crlf, self.lf))

    def test_other_bytes_and_names_remain_blocked(self):
        self.assertFalse(self.matches(self.lf + b" ", self.crlf))
        self.assertFalse(self.matches(self.lf, self.lf + b"-- other"))
        self.assertFalse(self.matches(self.crlf, self.lf, self.path.with_name("0011_other.sql")))
