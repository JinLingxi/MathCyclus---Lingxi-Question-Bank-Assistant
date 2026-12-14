import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zipfile

from scripts.archived_checkpoint import checkpoint_path


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.relative = 'data/backups/example.sqlite3'
        self.source = self.root / self.relative
        self.source.parent.mkdir(parents=True)
        folder = self.root / 'data/archive/storage_20261214/backup'
        folder.mkdir(parents=True)
        self.archive = folder / (hashlib.sha256(self.relative.encode()).hexdigest()[:24] + '.zip')
        with zipfile.ZipFile(self.archive, 'w') as bundle:
            bundle.writestr(self.relative, b'old')
        record = dict(source=self.relative, archive=self.archive.relative_to(self.root).as_posix(),
                      sha256=hashlib.sha256(self.archive.read_bytes()).hexdigest(),
                      files={'': dict(bytes=3, sha256=hashlib.sha256(b'old').hexdigest())})
        (folder / 'index.json').write_text(json.dumps([record]), encoding='utf8')

    def test_use_existing_first(self):
        self.source.write_bytes(b'new')
        with checkpoint_path(self.source, root=self.root) as path:
            self.assertEqual(path, self.source)
        self.assertEqual(self.source.read_bytes(), b'new')

    def test_archived_copy_released_even_on_failure(self):
        with self.assertRaises(RuntimeError):
            with checkpoint_path(self.source, root=self.root) as path:
                self.assertEqual(path.read_bytes(), b'old')
                self.assertFalse(self.source.exists())
                raise RuntimeError('simulated audit failure')
        self.assertFalse(path.exists())

    def test_reject_corruption(self):
        self.archive.write_bytes(b'invalid')
        with self.assertRaises(ValueError), checkpoint_path(self.source, root=self.root):
            self.fail()

    def test_do_not_ignore_wal(self):
        Path(str(self.source) + '-wal').write_bytes(b'pending')
        with self.assertRaises(ValueError), checkpoint_path(self.source, root=self.root):
            self.fail()

    def test_import_snapshot_uses_exact_relative_path_and_empty_wal_only(self):
        relative = 'data/imports/year_a/prepared.sqlite3'
        folder = self.root / 'data/archive/storage_20261214/import'
        folder.mkdir()
        archive = folder / (hashlib.sha256(relative.encode()).hexdigest()[:24] + '.zip')
        with zipfile.ZipFile(archive, 'w') as bundle:
            bundle.writestr(relative, b'stage')
        record = dict(source=relative, archive=archive.relative_to(self.root).as_posix(),
                      sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                      files={'': dict(bytes=5, sha256=hashlib.sha256(b'stage').hexdigest()),
                             '-wal': dict(bytes=0)})
        index = folder / 'index.json'
        index.write_text(json.dumps([record]), encoding='utf8')
        with checkpoint_path(relative, root=self.root) as path:
            self.assertEqual(path.read_bytes(), b'stage')
        self.assertFalse(path.exists())
        self.assertFalse((self.root / relative).exists())
        with self.assertRaises(FileNotFoundError), checkpoint_path(
                'data/imports/year_b/prepared.sqlite3', root=self.root):
            self.fail()
        record['files']['-wal']['bytes'] = 17
        index.write_text(json.dumps([record]), encoding='utf8')
        with self.assertRaises(ValueError), checkpoint_path(relative, root=self.root):
            self.fail()
