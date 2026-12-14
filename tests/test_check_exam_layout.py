import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from scripts import check_exam_layout as audit


class LayoutCheckTests(unittest.TestCase):
    def test_strict_templates(self):
        pre = audit.preambles(None)
        self.assertIn(r"\def\solutionmode{0}", pre["teacher"])
        self.assertIn(r"\def\solutionmode{3}", pre["student"])
        self.assertTrue(all(audit.STRICT in s for s in pre.values()))

    def test_log_includes_all_overflows_not_just_first_three(self):
        log = "Missing character: x\n! bad\n" + "".join(
            f"Overfull \\hbox ({n}pt too wide) in paragraph\n" for n in (0.3, 4, 5, 32)
        )
        row = audit.parse_chunk("Q1", "teacher", log)
        self.assertEqual(row[2:7], ["错误", 1, 1, 4, 32.0])

    def test_cache_responds_to_changes_removals_and_blocked_questions(self):
        questions = [dict(question_id="Q1", stem_tex="text"), dict(question_id="Q2", stem_tex="ok")]
        pre = {"student": "A", "teacher": "B"}

        def fake(mode, ids, *_):
            return [audit.parse_chunk(q, mode, "") for q in ids]

        with tempfile.TemporaryDirectory() as directory, \
                patch.object(audit, "snapshot", return_value=(questions, audit.defaultdict(list))), \
                patch.object(audit, "preambles", return_value=pre), \
                patch.object(audit.subprocess, "check_output", return_value=b"xelatex"), \
                patch.object(audit, "compile_batch", side_effect=fake):
            args = Namespace(db=None, out=Path(directory), templates=None, full=False, jobs=1)
            self.assertEqual(audit.run_check(args)["compiled_versions"], 4)
            self.assertEqual(audit.run_check(args)["compiled_versions"], 0)
            questions[0]["answer_tex"] = "changed"
            self.assertEqual(audit.run_check(args)["compiled_versions"], 2)
            pre["student"] = "other"
            self.assertEqual(audit.run_check(args)["compiled_versions"], 2)
            questions.pop()
            questions[0]["stem_tex"] = r"\begin{solutions}secret\end{solutions}"
            result = audit.run_check(args)
            self.assertEqual(result["questions"], 1)
            self.assertEqual(result["modes"]["student"]["errors_or_blocked"], 1)
            self.assertNotIn("Q2", (args.out / "全部记录.csv").read_text(encoding="utf-8-sig"))

    def test_missing_image_is_not_a_pass(self):
        with self.assertRaisesRegex(ValueError, "缺少图片"):
            audit.render(dict(question_id="Q1", stem_tex=r"\questionasset{missing}"), [])
