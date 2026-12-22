import io
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import fitz

from services.database_service import existing_database_connection, initialize_database
from services.document_library_service import (
    assign_document_folders,
    category_counts,
    create_folder,
    document_explorer_path,
    document_path,
    find_documents,
    find_pages,
    folder_counts,
    get_document,
    get_page_text,
    record_download,
    render_page,
    save_document,
    search_library_pages,
)
from services.library_mineru_service import (
    desktop_pages,
    find_parsed_hits,
    middle_pages,
    parsed_page_count,
    restore_parsed_index,
    save_parsed_pages,
    text_match_boxes,
)
from services.library_book_service import PEP_A_REQUIRED_ONE, get_book_pdf_location, list_pdf_page_questions
from services.library_excerpt_service import excerpts_markdown, get_excerpt, list_topic_excerpts, save_excerpt, update_excerpt_details
from services.library_parse_archive import read_archive, to_markdown
from services.library_reader_guide import document_reader_guide, reader_index_path


def make_pdf(*texts):
    with fitz.open() as pdf:
        for text in texts:
            page = pdf.new_page()
            if text:
                page.insert_text((72, 72), text)
        return pdf.tobytes()


class DocumentLibraryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        self.db_path = initialize_database(base / "test.sqlite3")
        self.root = base / "source_pdfs"

    def upload(self, data, *, title="函数专题", category="教辅"):
        return save_document(
            self.db_path, io.BytesIO(data), "函数与图像.pdf", title=title, category=category,
            author="教研组", edition="第二版", publication_year=2026, keywords="高中数学",
            root=self.root,
        )

    def test_catalog_detail_download_preview_and_page_search(self):
        pdf = make_pdf("Introduction", "Quadratic functions and graphs")
        document_id, created = self.upload(pdf)
        document = get_document(self.db_path, document_id)
        self.assertTrue(created)
        self.assertEqual(category_counts(self.db_path), {"教辅": 1})
        self.assertEqual(find_documents(self.db_path, keyword="高中数学")[1], 1)
        self.assertEqual(find_documents(self.db_path, keyword="2026")[1], 1)
        self.assertEqual(find_documents(self.db_path, category="教材")[1], 0)
        self.assertEqual(find_documents(self.db_path, keyword="quadratic")[1], 0)
        self.assertEqual(find_documents(self.db_path, keyword="quadratic", include_text=True)[1], 1)
        self.assertEqual(find_documents(self.db_path, offset=1)[0], [])
        self.assertEqual(find_pages(self.db_path, document_id, "quadratic")[0]["page_number"], 2)
        self.assertEqual(get_page_text(self.db_path, document_id, 2), "Quadratic functions and graphs")

        source = document_path(document, self.root)
        self.assertEqual(source.read_bytes(), pdf)
        self.assertTrue(render_page(source, 2).startswith(b"\x89PNG\r\n\x1a\n"))

    def test_duplicate_uploads_converge_without_replacing_catalog_data(self):
        pdf = make_pdf("Duplicate source")
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: self.upload(pdf), range(2)))
        first_id = results[0][0]
        self.assertCountEqual(results, [(first_id, True), (first_id, False)])
        self.assertEqual(self.upload(pdf, title="另一个标题"), (first_id, False))
        self.assertEqual(get_document(self.db_path, first_id)["title"], "函数专题")
        self.assertEqual(len(list(self.root.glob("*/*.pdf"))), 1)

    def test_scanned_document_has_preview_without_searchable_text(self):
        document_id, _ = self.upload(make_pdf(""))
        document = get_document(self.db_path, document_id)
        self.assertFalse(document["has_text"])
        self.assertEqual(find_pages(self.db_path, document_id, "word"), [])
        self.assertTrue(render_page(document_path(document, self.root), 1))

    def test_book_lookup_uses_bound_file_and_pdf_pages_instead_of_printed_page(self):
        doc_id, _ = self.upload(make_pdf("Cover", "Example start", "Example continuation"))
        verified_id, _ = self.upload(make_pdf("Cover variant", "Example start", "Example continuation"))
        other_id, _ = self.upload(make_pdf("Same book title, different file"))
        document = get_document(self.db_path, doc_id)
        verified_document = get_document(self.db_path, verified_id)
        other_document = get_document(self.db_path, other_id)
        with existing_database_connection(self.db_path) as connection:
            connection.execute("INSERT INTO book(book_id,title) VALUES (?,?)", (PEP_A_REQUIRED_ONE, document["title"]))
            connection.executemany("INSERT INTO question(question_id) VALUES (?)", [("QPilot",), ("QInvalid",)])
            connection.executemany(
                """
                INSERT INTO book_exercise_question
                    (book_exercise_question_id,book_id,question_id,page_number,source_note)
                VALUES (?,?,?,?,?)
                """,
                [
                    ("pilot-link", PEP_A_REQUIRED_ONE, "QPilot", 4, '{"source_pages":[2,3]}'),
                    ("invalid-link", PEP_A_REQUIRED_ONE, "QInvalid", 2, "invalid JSON"),
                ],
            )
        with patch.dict("services.library_book_service.TEXTBOOK_PDFS", {
            PEP_A_REQUIRED_ONE: (document["file_sha256"], verified_document["file_sha256"]),
        }):
            self.assertEqual(list_pdf_page_questions(self.db_path, document, 1), [])
            for page in (2, 3):
                self.assertEqual([row["question_id"] for row in list_pdf_page_questions(self.db_path, document, page)], ["QPilot"])
            self.assertEqual(list_pdf_page_questions(self.db_path, other_document, 1), [])
            self.assertIsNone(get_book_pdf_location(self.db_path, "invalid-link"))
            location = get_book_pdf_location(self.db_path, "pilot-link")
            from services.library_book_service import list_linked_pdf_sources
            self.assertEqual(list_linked_pdf_sources(self.db_path, [
                {"book_id": PEP_A_REQUIRED_ONE, "book_exercise_question_id": "pilot-link"},
                {"book_id": PEP_A_REQUIRED_ONE, "book_exercise_question_id": "invalid-link"},
            ]), [location])
            variant = get_book_pdf_location(self.db_path, "pilot-link", document_id=verified_id)
            self.assertEqual(variant["document_id"], verified_id)
            self.assertEqual(variant["page"], 2)
            self.assertEqual(list_pdf_page_questions(self.db_path, verified_document, 3)[0]["question_id"], "QPilot")
            self.assertIsNone(get_book_pdf_location(self.db_path, "pilot-link", document_id=other_id))
        self.assertEqual((location["document_id"], location["page"], location["printed_page"]), (doc_id, 2, 4))

    def test_explorer_alias_uses_library_title_and_same_pdf_object(self):
        doc_id, _ = self.upload(make_pdf("Named source"), title="教材：版本/第一册")
        document = get_document(self.db_path, doc_id)
        source = document_path(document, self.root)
        alias = document_explorer_path(document, self.root)
        self.assertEqual(alias.name, "教材：版本_第一册.pdf")
        self.assertTrue(alias.samefile(source))
        self.assertEqual(document_explorer_path(document, self.root), alias)

    def test_excerpt_keeps_valid_original_pdf_anchor_and_topic(self):
        document_id, _ = self.upload(make_pdf("First page", "Second page"))
        with existing_database_connection(self.db_path) as connection:
            connection.execute("INSERT INTO topic(topic_id,name) VALUES ('TestTopic','集合备课')")
        options = {"boxes": [[.1, .2, .4, .5]], "note": "例题前的定义", "topic_id": "TestTopic"}
        excerpt_id = save_excerpt(self.db_path, document_id, 2, "集合的定义", **options)
        self.assertEqual(save_excerpt(self.db_path, document_id, 2, "集合的定义", **options), excerpt_id)
        excerpt = get_excerpt(self.db_path, excerpt_id)
        self.assertEqual(excerpt["page_number"], 2)
        self.assertEqual(excerpt["boxes"], options["boxes"])
        self.assertEqual(list_topic_excerpts(self.db_path, "TestTopic"), [excerpt])
        self.assertIn("## PDF 第 2 页", excerpts_markdown("集合资料", [excerpt]))
        with self.assertRaises(ValueError):
            save_excerpt(self.db_path, document_id, 3, "超出原文件")

    def test_reading_note_links_and_export_keep_original_anchor(self):
        document_id, _ = self.upload(make_pdf("First page", "Second page"), title="集合资料")
        boxes = [[.1, .2, .4, .5]]
        excerpt_id = save_excerpt(self.db_path, document_id, 2, "集合的定义", boxes=boxes)
        with existing_database_connection(self.db_path) as connection:
            connection.execute("INSERT INTO question(question_id,stem_tex) VALUES ('QNote1','集合. ')")
            connection.execute("INSERT INTO topic(topic_id,name) VALUES ('NoteTopic','集合备课')")
        update_excerpt_details(self.db_path, excerpt_id, document_id, note="引入集合的例子",
                               topic_id="NoteTopic", question_ids=["QNote1", "QNote1"])
        saved = get_excerpt(self.db_path, excerpt_id)
        self.assertEqual((saved["page_number"], saved["boxes"], saved["question_ids"]), (2, boxes, ["QNote1"]))
        exported = excerpts_markdown("集合资料", [saved])
        for value in ("《集合资料》", "PDF 第 2 页", "QNote1", "集合备课"):
            self.assertIn(value, exported)
        with self.assertRaises(ValueError):
            update_excerpt_details(self.db_path, excerpt_id, document_id, note="无效题号",
                                   topic_id=None, question_ids=["QMissing"])
        self.assertEqual(get_excerpt(self.db_path, excerpt_id), saved)

    def test_library_search_combines_text_sources_and_reuses_formula_coordinates(self):
        first, _ = self.upload(make_pdf("Quadratic function"))
        second, _ = self.upload(make_pdf("Quadratic curves"), category="论文")
        document = get_document(self.db_path, first)
        blocks = desktop_pages([
            {"page_idx": 0, "type": "text", "text": "Quadratic function", "bbox": [100, 150, 560, 250]},
            {"page_idx": 0, "type": "equation", "text": r"$x ^ 2$", "bbox": [150, 300, 450, 350]},
        ], 1)
        save_parsed_pages(self.db_path, document, blocks, "test")
        assign_document_folders(self.db_path, [(first, "研究/代数")])
        hits, count = search_library_pages(self.db_path, "Quadratic")
        self.assertEqual(count, 2)
        self.assertEqual({row["document_id"] for row in hits}, {first, second})
        self.assertEqual(next(row["box"] for row in hits if row["document_id"] == first), [.1, .15, .56, .25])
        self.assertEqual(search_library_pages(self.db_path, "Quadratic", folder_path="研究")[1], 1)
        self.assertEqual(search_library_pages(self.db_path, "Quadratic", category="论文")[0][0]["document_id"], second)
        formula, count = search_library_pages(self.db_path, "$x^2$", formulas=True)
        self.assertEqual(count, 1)
        self.assertEqual(formula[0]["box"], [.15, .3, .45, .35])

    def test_reader_guide_reuses_original_abstract_and_section_page(self):
        ident, _ = self.upload(make_pdf("", ""), category="论文")
        doc = get_document(self.db_path, ident)
        pages = desktop_pages([
            {"page_idx": 0, "type": "text", "text": "摘要：本文讨论集合概念及其在初高中数学教学衔接中的实际应用。关键词：集合",
             "bbox": [110, 120, 730, 300]},
            {"page_idx": 1, "type": "text", "text_level": 2, "text": "1.1 集合的概念", "bbox": [100, 100, 650, 180]},
            {"page_idx": 1, "type": "text", "text": "集合的概念是理解元素与整体之间关系的基础，因此可以用它来组织研究对象。",
             "bbox": [100, 300, 820, 390]},
        ], 2)
        save_parsed_pages(self.db_path, doc, pages, "test")
        guide = document_reader_guide(self.db_path, doc, document_path(doc, self.root))
        self.assertEqual(guide["headings"][0]["page"], 2)
        self.assertEqual(guide["abstract_label"], "原文摘要")
        self.assertEqual(guide["abstract"][0]["text"], "本文讨论集合概念及其在初高中数学教学衔接中的实际应用。")
        self.assertEqual(guide["abstract"][0]["boxes"], [[.11, .12, .73, .3]])
        self.assertEqual(guide["quotes"][0]["page"], 2)
        self.assertEqual(guide["structure"][0]["text"], "1.1 集合的概念")

    def test_reader_guide_prefers_original_abstract_across_pdf_pages(self):
        ident, _ = self.upload(make_pdf("", "", "", "", ""), category="论文")
        doc = get_document(self.db_path, ident)
        index = reader_index_path(self.db_path, doc)
        index.parent.mkdir(parents=True, exist_ok=True)
        index.write_text(json.dumps({"papers": {doc["file_sha256"]: {
            "summary": "这是一份补写的阅读摘要。",
            "root": "集合教学研究", "nodes": [[0, "比较", "两种活动的学习表现", 5]],
        }}}), encoding="utf-8")
        path = document_path(doc, self.root)
        self.assertEqual(document_reader_guide(self.db_path, doc, path)["abstract_label"], "阅读摘要")

        opening = "这项研究比较了两组学生在集合概念学习活动中的课堂表现。"
        ending = "作者在下一页报告研究结果。"
        pages = desktop_pages([
            {"page_idx": 3, "type": "text", "text": "中文摘要"},
            {"page_idx": 3, "type": "text", "text": opening},
            {"page_idx": 4, "type": "text", "text": f"{ending} 关键词 集合教学"},
            {"page_idx": 4, "type": "text", "text": "这是论文的正文。"},
        ], 5)
        save_parsed_pages(self.db_path, doc, pages, "test")
        guide = document_reader_guide(self.db_path, doc, path)
        self.assertEqual(guide["abstract_label"], "原文摘要")
        self.assertEqual([(p["page"], p["text"]) for p in guide["abstract"]], [(4, opening), (5, ending)])
        self.assertEqual(guide["mind_map"], [[0, "比较", "两种活动的学习表现", 5]])

    def test_book_contents_jump_uses_pdf_page_and_merges_chapter_title(self):
        ident, _ = self.upload(make_pdf("", "", "", ""), category="教材")
        doc = get_document(self.db_path, ident)
        blocks = desktop_pages([
            {"page_idx": 2, "type": "text", "text_level": 1, "text": "目 录", "bbox": [100, 100, 340, 190]},
            {"page_idx": 2, "type": "text", "text_level": 2, "text": "第一章", "bbox": [100, 240, 600, 300]},
            {"page_idx": 2, "type": "text", "text_level": 2, "text": "集合与逻辑", "bbox": [110, 320, 600, 410]},
        ], 4)
        save_parsed_pages(self.db_path, doc, blocks, "test")
        guide = document_reader_guide(self.db_path, doc, document_path(doc, self.root))
        self.assertEqual(guide["toc"]["page"], 3)
        self.assertEqual(guide["abstract_label"], "章节概览")
        self.assertEqual(guide["abstract"][0]["text"], "第一章 集合与逻辑")
        self.assertEqual(len(guide["abstract"][0]["boxes"]), 2)

    def test_mineru_pages_keep_original_numbers_and_normalized_boxes(self):
        doc_id, _ = self.upload(make_pdf("", "", "", ""))
        document = get_document(self.db_path, doc_id)
        pages = middle_pages({
            "schema": "docvortex.middle",
            "pages": [
                {"page_idx": 0, "blocks": [{"type": "equation", "content": r"x ^ 2", "bbox": [.1, .2, .3, .4]}]},
                {"page_idx": 1, "blocks": []},
            ],
        }, (2, 4))
        save_parsed_pages(self.db_path, document, pages, "mineru-local-standard")
        save_parsed_pages(self.db_path, document, pages, "mineru-local-standard")
        self.assertEqual(parsed_page_count(self.db_path, doc_id), 2)
        self.assertEqual(find_parsed_hits(self.db_path, doc_id, "x^2", formulas=True), [
            {"page_number": 2, "excerpt": "x ^ 2", "box": [.1, .2, .3, .4]},
        ])
        imported = desktop_pages([
            {"page_idx": 1, "type": "text", "text": "扫描正文", "bbox": [100, 200, 300, 400]},
        ], 4)
        save_parsed_pages(self.db_path, document, imported, "mineru-desktop")
        self.assertEqual(find_parsed_hits(self.db_path, doc_id, "x^2", formulas=True), [])
        self.assertEqual(find_documents(self.db_path, keyword="扫描正文", include_text=True)[1], 1)

    def test_mineru_archive_merges_batches_and_recovers_index(self):
        doc_id, _ = self.upload(make_pdf("", "", "", ""))
        document = get_document(self.db_path, doc_id)
        first = desktop_pages([
            {"type": "header", "page_idx": 2, "text": "测试运行页眉", "bbox": [50, 50, 750, 100]},
            {"type": "text", "text_level": 2, "page_idx": 2, "text": "例题", "bbox": [50, 100, 750, 150]},
            {"type": "equation", "page_idx": 2, "text": r"$$x ^ 2$$", "bbox": [100, 200, 300, 400]},
        ], 4)
        save_parsed_pages(self.db_path, document, first, "mineru-desktop")
        next_pages = middle_pages({
            "schema": "docvortex.middle",
            "pages": [{"page_idx": 0, "blocks": [
                {"type": "text", "content": r"设 \(x>0\)", "bbox": [.1, .2, .3, .4]},
            ]}, {"page_idx": 1, "blocks": []}],
        }, [1, 4])
        save_parsed_pages(self.db_path, document, next_pages, "mineru-local-standard")
        archive = read_archive(self.db_path, document)
        self.assertEqual([page["page_number"] for page in archive["pages"]], [1, 3, 4])
        self.assertEqual(archive["pages"][1]["blocks"][2]["latex"], ["x ^ 2"])
        markdown = to_markdown(archive)
        self.assertIn("设 $x>0$", markdown)
        self.assertIn("## PDF 第 3 页\n\n#### 例题\n\n$$\nx ^ 2\n$$", markdown)
        self.assertNotIn("测试运行页眉", markdown)
        self.assertEqual(find_parsed_hits(self.db_path, doc_id, "测试运行页眉"), [])

        with existing_database_connection(self.db_path) as connection:
            connection.execute("DELETE FROM library_pdf_parsed_page WHERE document_id = ?", (doc_id,))
            connection.execute("DELETE FROM app_meta WHERE key = ?", (f"library_pdf_index:{doc_id}",))
        self.assertEqual(restore_parsed_index(self.db_path, document), 3)
        self.assertEqual(restore_parsed_index(self.db_path, document), 0)
        self.assertEqual(find_parsed_hits(self.db_path, doc_id, "x^2", formulas=True)[0]["page_number"], 3)

    def test_pdf_search_boxes_account_for_native_page_rotation(self):
        with fitz.open(stream=make_pdf("Rotation sample"), filetype="pdf") as pdf:
            original = text_match_boxes(pdf.tobytes(), 1, "Rotation")[0]
            pdf[0].set_rotation(180)
            rotated = text_match_boxes(pdf.tobytes(), 1, "Rotation")[0]
        expected = [1 - original[2], 1 - original[3], 1 - original[0], 1 - original[1]]
        for actual, coordinate in zip(rotated, expected):
            self.assertAlmostEqual(actual, coordinate, places=5)

    def test_invalid_upload_does_not_publish_catalog_rows_or_files(self):
        with self.assertRaises(ValueError):
            self.upload(b"invalid PDF")
        self.assertEqual(find_documents(self.db_path)[1], 0)
        self.assertEqual(list(self.root.glob("*/*.pdf")), [])

    def test_nested_folders_keep_distinct_counts_and_duplicate_placements(self):
        pdf = make_pdf("Quadratic functions")
        parent = "考试院"
        child = parent + "/试题评析"
        grandchild = child + "/全国卷"
        empty = parent + "/空文件夹"
        create_folder(self.db_path, "论文", empty)
        document_id = self.upload(pdf, category="论文")[0]
        assign_document_folders(self.db_path, [(document_id, child)])
        same_id, created = save_document(
            self.db_path, io.BytesIO(pdf), "another.pdf", title="另一个标题",
            category="论文", folder_path=grandchild, root=self.root,
        )
        self.assertEqual((same_id, created), (document_id, False))
        self.assertEqual(folder_counts(self.db_path), {
            ("论文", parent): 1, ("论文", child): 1, ("论文", grandchild): 1, ("论文", empty): 0,
        })
        for path in (parent, child, grandchild):
            rows, count = find_documents(
                self.db_path, category="论文", folder_path=path, keyword="quadratic", include_text=True,
            )
            self.assertEqual(count, 1)
            self.assertEqual([row["document_id"] for row in rows], [document_id])
        self.assertEqual(find_documents(self.db_path, category="教材", folder_path=parent)[1], 0)
        self.assertEqual(find_documents(self.db_path, category="论文", folder_path=empty)[1], 0)
        self.assertEqual(category_counts(self.db_path), {"论文": 1})

    def test_catalog_sort_uses_downloads_and_metadata(self):
        first, _ = self.upload(make_pdf("First"))
        second, _ = save_document(
            self.db_path, io.BytesIO(make_pdf("Second")), "other.pdf",
            title="另一份资料", category="教辅", publisher="有出版社", author="A", root=self.root,
        )
        record_download(self.db_path, first)
        record_download(self.db_path, first)
        record_download(self.db_path, second)
        for sort, expected in (
            ("下载最多", [first, second]),
            ("作者", [second, first]),
            ("出版社", [second, first]),
            ("有出版年份在前", [first, second]),
            ("未填出版年份在前", [second, first]),
        ):
            rows, _ = find_documents(self.db_path, sort=sort)
            self.assertEqual([row["document_id"] for row in rows], expected)
        self.assertEqual(get_document(self.db_path, first)["download_count"], 2)
