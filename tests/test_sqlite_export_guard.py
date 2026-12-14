import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services import exam_basket_service as basket
from services import export_service as export
from services import handout_export_service as handout
from services.smart_exam_service import question_ref


class SQLiteExportGuardTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.q = dict(question_id="Q123456", stem_tex="题干\r\n第二行",
                      choices_json=json.dumps(["A\r\nB", "C"]),
                      answer_tex="甲\r乙", solution_tex="$$\r\nx=1\r\n$$\r\n\r\n解析")

    def test_newlines_preserve_paragraphs_and_canonical_input(self):
        original = self.q.copy()
        tex = export.question_to_export_tex(self.q)
        self.assertNotIn("\r", tex)
        for part in ["题干\n第二行", "A\nB", "甲\n乙", "$$\nx=1\n$$\n\n解析"]:
            self.assertIn(part, tex)
        self.assertEqual(self.q, original)
        self.assertIn("题干\r\n第二行", export.question_to_legacy_tex(self.q))

    def test_embedded_answers_are_rejected_even_if_unclosed(self):
        for env in ("answer", "answers", "solution", "solutions", "solution*"):
            for fragment in ["\\begin {" + env + "}", "\\begin%\r\n{" + env + "}"]:
                with self.subTest(fragment=fragment):
                    with self.assertRaisesRegex(ValueError, "Q123456.*题干"):
                        export.question_to_export_tex(dict(self.q, stem_tex=fragment))
                    with self.assertRaisesRegex(ValueError, "Q123456.*选项 2"):
                        export.question_to_export_tex(dict(
                            self.q, choices_json=json.dumps(["正常", fragment])))

    def test_tex_comments_and_legitimate_answer_fields(self):
        q = dict(self.q, stem_tex="求解 % 请勿放入\\begin{solution}\n第二行",
                 solution_tex=r"\begin{solution}推导\end{solution}")
        self.assertIn("推导", export.question_to_export_tex(q))
        with self.assertRaises(ValueError):
            export.question_to_export_tex(dict(q, stem_tex=r"比例 5\% \begin{answer}A"))

    def test_glyph_substitution_is_export_only(self):
        q = dict(self.q, stem_tex="① 条件", answer_tex="②③", solution_tex="结论。\r\n$$\r\nx=1。\r\n$$")
        raw = export.question_to_legacy_tex(q)
        tex = export.question_to_export_tex(q)
        for number in "123":
            self.assertIn(r"\circled{" + number + "}", tex)
        self.assertIn("结论。\n$$\nx=1.\n$$", tex)
        self.assertIn("① 条件", raw)
        self.assertIn("x=1。", raw)

    def test_glyphs_do_not_change_paths_comments_or_literal_tex(self):
        stem = (r"\questionasset{图①}\includegraphics[width=2cm]{图②.png}"
                r"\verb|③|\label{④}" + "\n% ⑤\n" + r"⑥ \circled{7}")
        tex = export.question_to_export_tex(dict(self.q, stem_tex=stem))
        self.assertIn(stem.split("⑥")[0], tex)
        self.assertIn(r"\circled{6}", tex)
        self.assertIn(r"\circled{7}", tex)

    def test_single_and_basket_file_bytes(self):
        with patch.object(export, "get_question", return_value=self.q), \
             patch.object(basket, "get_question", return_value=self.q), \
             patch.object(export, "list_assets", return_value=[]):
            paths = [
                export.export_question_to_tex("unused", "Q123456", self.root / "single.tex"),
                basket.materialize_sqlite_question("unused", "Q123456", self.root, self.root),
            ]
            for path in paths:
                data = Path(path).read_bytes()
                self.assertNotIn(b"\r\r\n", data)
                self.assertIn(b"$$\nx=1\n$$", data.replace(b"\r\n", b"\n"))

    def test_existing_unsafe_cache_not_reused(self):
        import sqlite3
        q = dict(self.q, stem_tex=r"问题\begin{solution}答案\end{solution}")
        digest = hashlib.sha256(json.dumps(
            [q, []], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
        prior = self.root / "Q123456" / digest / "Q123456.tex"
        prior.parent.mkdir(parents=True)
        prior.write_text("stale", encoding="utf-8")
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE question_type(question_type_id,code)")
        with patch.object(basket, "readonly_database_connection", return_value=db), \
             patch.object(basket, "get_question", return_value=q), \
             patch.object(basket, "list_assets", return_value=[]):
            with self.assertRaisesRegex(ValueError, "Q123456"):
                basket.materialize_exam_blocks("unused", [
                    dict(type="question", selection_ref=question_ref("Q123456"))
                ], self.root, self.root)
        self.assertEqual(prior.read_text(), "stale")

    def test_batch_rejected_before_copying_figures(self):
        bad = dict(self.q, question_id="Q654321", stem_tex=r"\begin{answer}C")
        bundle = dict(source_kind="paper", items=[
            dict(question_id=q["question_id"], question=q) for q in (self.q, bad)])
        target = self.root / "batch.tex"
        with patch.object(export, "get_source_export_bundle", return_value=bundle), \
             patch.object(export, "get_filtered_export_bundle", return_value=bundle), \
             patch.object(export, "copy_graphics_for_export") as copy:
            with self.assertRaisesRegex(ValueError, "Q654321"):
                export.export_source_to_tex("unused", "paper", "P1", target, copy_graphics=True)
            with self.assertRaisesRegex(ValueError, "Q654321"):
                export.export_filtered_questions_to_tex("unused", None, target, copy_graphics=True)
            copy.assert_not_called()
            self.assertFalse(target.exists())

    def test_unsafe_exports_do_not_publish(self):
        q = dict(self.q, stem_tex=r"问题\begin{solution}答案\end{solution}")
        existing = self.root / "single.tex"
        existing.write_text("existing")
        with patch.object(export, "get_question", return_value=q), \
             patch.object(handout, "get_question", return_value=q):
            with self.assertRaisesRegex(ValueError, "Q123456"):
                export.export_question_to_tex("unused", "Q123456", existing)
            with self.assertRaisesRegex(ValueError, "Q123456"):
                handout.export_handout(self.root / "handout", question_ids=["Q123456"])
        self.assertEqual(existing.read_text(), "existing")
        self.assertFalse((self.root / "handout").exists())
