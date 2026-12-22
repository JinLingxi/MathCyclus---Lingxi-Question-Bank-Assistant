from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import fitz

from services import smartedu_textbooks as books
from services.database_service import initialize_database
from services.document_library_service import save_document, category_counts


class TextbooksTest(unittest.TestCase):
    def setUp(self):
        self.uid = str(uuid4())
        self.url = "https://r1-ndr.ykt.cbern.com.cn/a/title.pdf"
        folder = tempfile.TemporaryDirectory(dir=books.ROOT)
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.enterContext(patch.object(books, "INBOX", self.base / "教材下载"))

    def test_local_and_official_only(self):
        self.assertTrue(books.local_session("::1"))
        self.assertFalse(books.local_session("10.0.0.1"))
        self.assertEqual(books.resource_id(books.book_url(self.uid)), self.uid)
        with self.assertRaises(ValueError):
            books.book_url("https://example.org/tchMaterial/detail?contentId=" + self.uid)
        for url in ["http://localhost/doc.pdf", "https://r1-ndr-private.ykt.cbern.com.cn/a.pdf"]:
            with self.assertRaises(ValueError):
                books.download_pdf(self.uid, "数学", url)

    @patch.object(books, "_read_catalog")
    def test_selection(self, catalog):
        catalog.side_effect = [{"data_url": "part_1.json,part_2.json"},
                               [{"id": self.uid, "title": "高中数学", "provider_list": [{"name": "出版社"}],
                                 "ti_items": [{"lc_ti_format": "pdf", "ti_storages": [self.url]}]}], []]
        self.assertEqual(books.fetch_catalog()[self.uid], ("高中数学", "出版社", self.url))

    @patch.object(books.requests, "get")
    def test_download_and_collect(self, request):
        response = request.return_value.__enter__.return_value
        response.status_code = 200
        with fitz.open() as pdf:
            pdf.new_page()
            response.iter_content.return_value = [pdf.tobytes()]
        path = books.download_pdf(self.uid, "数学/必修", self.url)
        self.assertEqual(books.inbox_files(), [path])
        self.assertEqual(books.download_pdf(self.uid, "数学/必修", self.url), path)
        request.assert_called_once()
        db = initialize_database(self.base / "test.sqlite3")
        for expected in (True, False):
            with path.open("rb") as file:
                _, created = save_document(db, file, path.name, title="数学", category="教材",
                                           folder_path="人教A版", root=self.base / "source")
                self.assertEqual(created, expected)
        self.assertEqual(category_counts(db), {"教材": 1})

    @patch.object(books.requests, "get")
    def test_reject_login_page(self, request):
        response = request.return_value.__enter__.return_value
        response.status_code = 200
        response.iter_content.return_value = [b"<html>Login</html>"]
        with self.assertRaises((RuntimeError, ValueError)):
            books.download_pdf(self.uid, "数学", self.url)
        self.assertEqual(list(books.INBOX.iterdir()), [])
