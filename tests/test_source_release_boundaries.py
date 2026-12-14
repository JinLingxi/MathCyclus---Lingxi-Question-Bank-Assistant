from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import build_source_release_package as release


class ReleaseBoundaries(unittest.TestCase):
    def test_nested_private_files_are_never_candidates(self):
        for name in ("utils/题库索引表.csv", "scripts/.env", "docs/old/.env.local",
                     "utils/secrets.toml", "scripts/key.pem", "docs/backup.zip",
                     "services/local.sqlite3-wal", "components/node_modules/lib/index.js",
                     "scripts/../secret.txt"):
            with self.subTest(name=name):
                self.assertTrue(release.is_denied(name))

    def test_offline_copy_respects_local_filenames(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for folder in ("scripts", "docs/ai"):
                path = root / folder
                path.mkdir(parents=True)
                (path / ".gitignore").write_text("# local only\n/private.py\n", encoding="utf8")
                (path / "private.py").touch()
                (path / "public.py").touch()
            with patch.object(release, "PROJECT_ROOT", root):
                manifest = release.build_manifest()
            for folder in ("scripts", "docs/ai"):
                self.assertIn(folder + "/private.py", manifest["excluded_candidates"])
                self.assertIn(folder + "/public.py", manifest["included_files"])

    def test_git_checkout_excludes_ignored_files_and_stops_on_git_error(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / ".git").mkdir()
            with patch.object(release, "PROJECT_ROOT", root), patch.object(subprocess, "run") as git:
                git.return_value = subprocess.CompletedProcess([], 0, b"scripts/private.py\0")
                self.assertIn("scripts/private.py", release.ignored_candidates(["scripts/private.py"]))
                self.assertIn("--no-index", git.call_args.args[0])
                git.return_value = subprocess.CompletedProcess([], 128)
                with self.assertRaises(RuntimeError):
                    release.ignored_candidates(["scripts/private.py"])
