import io
import tempfile
import unittest
from pathlib import Path
from streamlit.testing.v1 import AppTest

from services import textbook_review as svc
from services.database_service import (
    initialize_database,
    existing_database_connection,
    readonly_database_connection,
)
from services.document_library_service import save_document
from services.library_book_service import list_pdf_book_questions
from tests.test_document_library import make_pdf


class ReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(folder.cleanup)
        self.db = initialize_database(Path(folder.name) / "sample.sqlite3")
        self.root = Path(folder.name) / "pdf"
        for title, pages in [("source", ["one", "two"]), ("target", ["one", "new two", "three"])]:
            save_document(
                self.db,
                io.BytesIO(make_pdf(*pages)),
                title + ".pdf",
                title=title,
                category="教材",
                root=self.root,
            )
        with existing_database_connection(self.db) as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS textbook_edition_pdf(book_id TEXT PRIMARY KEY REFERENCES book(book_id) ON DELETE CASCADE,file_sha256 TEXT UNIQUE)"
            )
            c.execute("insert into book(book_id,title,volume) values('s','原册','必修第一册')")
            c.execute("insert into book_section(section_id,book_id,title) values('ss','s','第一章')")
            c.execute(
                "insert into textbook_edition_pdf select 's',file_sha256 from library_document where title='source'"
            )
            for i in range(1, 6):
                c.execute("insert into question(question_id,stem_tex) values(?,?)", (f"Q{i}", f"题{i}"))
                if i <= 3:
                    c.execute(
                        """insert into book_exercise_question(book_exercise_question_id,book_id,
                        section_id,question_id,display_order,source_note) values(?,'s','ss',?,?,?)""",
                        (str(i), f"Q{i}", i, '{"source_pages":[' + str(min(i, 2)) + "]}"),
                    )
        old, docs = svc.inventory(self.db)
        self.old = old[0]
        self.new = next(d for d in docs if d["title"] == "target")
        self.job = svc.analyze(self.db, self.root, self.old, self.new)

    def prepare(self):
        job = self.job
        with readonly_database_connection(self.db) as c:
            for i, action in enumerate(["沿用", "修订", "删除"]):
                row = job["plan"]["items"][i]
                job["decisions"][row["source_link"]] = svc.decision(
                    c, job, row, action, [i + 1], i + 1, str(i + 1), "Q4", "已核"
                )
            item = dict(row, source_link="")
            job["added"]["Q5"] = dict(item, **svc.decision(c, job, item, "新增", [3], 3, "3", "Q5", ""))
        job["checked"] = list(range(len(job["pairs"])))
        svc.save(self.db, job)

    def test_publish(self):
        self.prepare()
        saved = svc.load(self.db, self.old, self.new)
        svc.publish(self.db, self.root, saved, "新版", "第2版")
        self.assertEqual(
            [r["question_id"] for r in list_pdf_book_questions(self.db, self.new)], ["Q1", "Q4", "Q5"]
        )
        self.assertEqual(len(list_pdf_book_questions(self.db, self.old)), 3)
        with self.assertRaises(ValueError):
            svc.publish(self.db, self.root, saved, "新版2", "第2版")

    def test_catalog_shows_linked_version_without_relabeling_pdf(self):
        from services.document_library_service import find_documents
        from components.document_library import _catalog_row, _catalog_tile

        self.prepare()
        svc.publish(self.db, self.root, self.job, "人教A版高中数学（2026年电子教材修订版）", "修订")
        docs, total = find_documents(self.db, category="教材", keyword="2026年")
        self.assertEqual(total, 1)
        self.assertEqual(docs[0]["edition"], self.new["edition"])
        for renderer in (_catalog_row, _catalog_tile):
            self.assertIn("题目 · 2026年电子教材修订版", renderer(docs[0], self.root))

    def test_reference_print_uses_its_own_pages(self):
        from services.library_book_service import get_book_pdf_location, list_pdf_page_questions

        with existing_database_connection(self.db) as c:
            c.execute("CREATE TABLE textbook_pdf_reference(file_sha256 TEXT PRIMARY KEY, page_delta INTEGER)")
            c.execute("INSERT INTO textbook_pdf_reference VALUES(?,-1)", (self.old["file_sha256"],))
            c.execute("""UPDATE book_exercise_question SET source_note='{"source_pages":[2,3]}' WHERE question_id='Q1'""")
        loc = get_book_pdf_location(self.db, "1")
        self.assertEqual(loc["pages"], [1, 2])
        self.assertTrue(loc["reference_print"])
        self.assertEqual([r["question_id"] for r in list_pdf_page_questions(self.db, self.old, 2)], ["Q1"])
        self.assertEqual(list_pdf_book_questions(self.db, self.old)[0]["pages"], [1, 2])
        job = svc.analyze(self.db, self.root, self.old, self.new)
        self.assertEqual(job["plan"]["items"][0]["source_pages"], [1, 2])
        self.assertEqual(svc.reuse_candidates(job), [])

    def test_guard(self):
        svc.save(self.db, self.job)
        stale = svc.load(self.db, self.old, self.new)
        with self.assertRaises(ValueError):
            svc.publish(self.db, self.root, stale, "新版", "第2版")
        self.prepare()
        with self.assertRaises(ValueError):
            svc.save(self.db, stale)
        with existing_database_connection(self.db) as c:
            c.execute("update question set stem_tex='changed' where question_id='Q4'")
        with self.assertRaises(ValueError):
            svc.publish(self.db, self.root, self.job, "新版", "第2版")
        self.assertEqual(len(svc.inventory(self.db)[0]), 1)

    def test_batch_excludes_changed_pages(self):
        pool = svc.reuse_candidates(self.job)
        self.assertEqual([r["question_id"] for r in pool], ["Q1"])
        svc.reuse(self.db, self.job)
        saved = svc.load(self.db, self.old, self.new)
        self.assertEqual(svc.reuse_candidates(saved), [])
        self.assertEqual(svc.pending(saved)[0], 2)
        self.assertTrue(saved["decisions"]["1"]["batch"])

    def test_imprint(self):
        self.assertEqual(svc._imprint(["教材2026", "2019年审定"]), [])
        self.assertEqual(
            svc._imprint(["", "２０１９ 年１１月第１版 2023年6月第6次印刷"]),
            ["PDF 第 2 页 · 2019年11月第1版", "PDF 第 2 页 · 2023年6月第6次印刷"],
        )

    def test_ui(self):
        app = AppTest.from_string(
            f"from components.textbook_review import render\nfrom pathlib import Path\nrender({ascii(str(self.db))},Path({ascii(str(self.root))}))"
        )
        app.run()
        app.selectbox[1].select(self.new).run()
        app.checkbox[0].check().run()
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        self.assertEqual(app.metric[0].value, "3")
        next(b for b in app.button if b.label == "确认本题").click().run()
        self.assertEqual(len(svc.load(self.db, self.old, self.new)["decisions"]), 1)
        next(b for b in app.button if b.label == "撤销本题确认").click().run()
        self.assertEqual(svc.load(self.db, self.old, self.new)["decisions"], {})
