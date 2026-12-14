import hashlib
import json
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from services.database_service import SCHEMA_PATH
from services.export_layout_service import apply_export_layout, limit_export_images, _layout
from services.export_layout_service import apply_paragraph_layout, paragraph_digest
from services.import_service import _guard_new_paper_position, _upsert_paper_link_from_draft_conn


class SourceFinishTests(unittest.TestCase):
    def test_strict_layout_choices_and_sequence_keep_question_data(self):
        question = dict(question_id="Q1", stem_tex="$1,2,3,4$")
        base = "\\begin{problem}{}{}{}{}{}\n$1,2,3,4$\n\\begin{choices}\n"
        profile = dict(sha256=paragraph_digest(question), stretch="small")
        with patch("services.export_layout_service._paragraph_profiles", return_value={"Q1": profile}):
            profile["layout"] = "two_columns"
            self.assertIn(r"\begin{choices}[2]", apply_paragraph_layout(question, base))
            profile["layout"] = "sequence"
            result = apply_paragraph_layout(question, base)
            self.assertEqual(result.count(r"\allowbreak"), 3)
            self.assertNotIn(r"\begin{choices}[2]", result)
            self.assertIn(question["stem_tex"], result.replace(r"\allowbreak ", ""))

    def test_paragraph_layout_is_local_and_preserves_metadata(self):
        question = dict(question_id="Q1", answer_tex="$(1,2),(3,4)$")
        header = "% label (a),(b)\n"
        source = "\\begin{problem}{(a),(b)}{}{}{}{}\n"
        tex = header + source + question["answer_tex"] + "\n\\end{problem}\n"
        profile = dict(sha256=paragraph_digest(question), stretch="medium", layout="tuples")
        with patch("services.export_layout_service._paragraph_profiles", return_value={"Q1": profile}):
            result = apply_paragraph_layout(question, tex)
            self.assertTrue(result.startswith(header))
            self.assertIn(source, result)
            self.assertIn(r"\begingroup\emergencystretch=6em", result)
            self.assertIn(r"$(1,2),\allowbreak (3,4)$", result)
            self.assertTrue(result.endswith("\\par\\endgroup\n"))
            self.assertEqual(apply_paragraph_layout(dict(question, answer_tex="changed"), tex), tex)
            self.assertEqual(apply_paragraph_layout(dict(question, question_id="Q2"), tex), tex)

    def test_natural_size_images_are_bounded_without_losing_aliases_or_adjacent_text(self):
        image = r"\questionasset{table_1}"
        tex = limit_export_images("前" + image + "如图" + image + "。")
        self.assertEqual(tex.count(image), 2)
        self.assertIn(r"\hfilneg{}如图", tex)
        self.assertIn(r"\ifdim\wd0>.88\linewidth", tex)
        self.assertIn(r"\ifdim\ht0>.65\textheight", tex)
        self.assertEqual(limit_export_images(tex), tex)
        for prefix in (r"\resizebox{2cm}{!}", r"\scalebox{.5}", r"\adjustbox{width=3cm}"):
            custom = prefix + "{" + image + "}"
            self.assertEqual(limit_export_images(custom), custom)

    def test_corrected_tex_fields(self):
        items = "$" + ",".join(str(i) for i in range(30)) + "$"
        wrapped = _layout(items, "enumeration_breaks")
        self.assertIn(r"\allowbreak", wrapped)
        self.assertEqual(wrapped.replace(r"\allowbreak ", ""), items)
        self.assertEqual(_layout("$" + items + "$", "enumeration_breaks"), "$" + items + "$")
        self.assertEqual(_layout(r"$S_{\mathrm{侧}}$", "math_labels"), r"$S_{{\text{侧}}}$")
        self.assertEqual(_layout("值，$2，3$。", "math_marks"), "值，$2,3$。")
        self.assertEqual(_layout("$$a$$", "inline_arrays"), "$a$")
        self.assertEqual(_layout(r"$a_\parallel$", "direction_indices"), r"$a_{\parallel}$")
        self.assertEqual(_layout("3∶7", "ratio_choices"), "3:7")
        code = _layout("\\begin{verbatim}\nx_y = {1}\n\\end{verbatim}", "python_example")
        self.assertIn(r"x\_y~=~\{1\}", code)
        self.assertNotIn("verbatim", code)

    def test_insert_rechecks_position_inside_current_transaction(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        conn.executescript(Path(SCHEMA_PATH).read_text(encoding="utf-8"))
        conn.execute("INSERT INTO question(question_id,stem_tex) VALUES ('Q1','test')")
        conn.execute("INSERT INTO paper_standard_catalog(paper_standard_id,year,paper_series,paper_name) VALUES ('S1',2026,'G','paper')")
        extra = dict(source_kind="试卷", paper_standard_id="S1", detected_question_number="1")
        draft = {"extra_json": json.dumps(extra)}
        conn.commit()
        _guard_new_paper_position(conn, draft)
        self.assertTrue(conn.in_transaction)
        _upsert_paper_link_from_draft_conn(conn, "Q1", draft)
        with self.assertRaisesRegex(ValueError, "Q1"):
            _guard_new_paper_position(conn, draft)
        _guard_new_paper_position(conn, {"extra_json": json.dumps(dict(extra, sub_number="2"))})
        conn.rollback()
        _guard_new_paper_position(conn, draft)
        self.assertEqual(conn.execute("SELECT count(*) FROM paper_question").fetchone()[0], 0)

    def test_layout_is_scoped_to_exact_version_and_preserves_figures(self):
        stem = r"\questionasset{main}" + "".join(
            rf"\circled{{{i}}}\questionasset{{img{i}}}" for i in range(1, 5)
        )
        rule = dict(layout="figure_row", sha256=hashlib.sha256(stem.encode()).hexdigest())
        question = dict(question_id="Q1", stem_tex=stem, solution_tex="original")
        with patch("services.export_layout_service._profiles", return_value={"Q1": {"stem_tex": rule}}):
            result = apply_export_layout(question)
            self.assertEqual(question["stem_tex"], stem)
            self.assertEqual(result["solution_tex"], "original")
            self.assertEqual(result["stem_tex"].count(r"\resizebox"), 5)
            for i in range(1, 5):
                self.assertEqual(result["stem_tex"].count(rf"\questionasset{{img{i}}}"), 1)
            for other in (dict(question, stem_tex=stem + "typo"), dict(question, question_id="Q2")):
                self.assertIs(apply_export_layout(other), other)
