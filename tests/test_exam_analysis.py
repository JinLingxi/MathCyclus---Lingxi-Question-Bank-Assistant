import unittest
from unittest.mock import patch
from services import exam_analysis as analysis
from services.smart_exam_service import question_ref
from tests import test_smart_exam_service as fixture


class ExamAnalysisTests(unittest.TestCase):
    def test_choices(self):
        row = dict(
            stem_tex="题",
            type_code="single_choice",
            choices_json='["甲","甲",""]',
            answer_tex=r"$\mathrm{D}$",
            solution_tex="故选 A。",
        )
        issues = analysis.check_question(row)
        self.assertEqual([level for level, _ in issues].count("异常"), 3)
        self.assertIn("不一致", issues[-1][1])
        row.update(
            type_code="multiple_choice",
            choices_json='["甲","乙","丙","丁"]',
            answer_tex="AC",
            solution_tex="故选 C、A。",
        )
        self.assertEqual(analysis.check_question(row), [])
        self.assertTrue(analysis.check_question(dict(row, choices_json="bad")))

    def test_non_choice(self):
        self.assertEqual(
            analysis.check_question(
                dict(type_code="solution", stem_tex="证明", answer_tex="", solution_tex="证明过程")
            ),
            [("提示", "独立答案栏为空")],
        )
        self.assertEqual(len(analysis.check_question({})), 3)

    def test_missing_record_and_score(self):
        f = fixture.SmartExamTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        refs = [question_ref(i) for i in ("Q000001", "Q000003", "Q000004")]
        with patch.object(analysis, "_topics", side_effect=FileNotFoundError):
            report = analysis.analyse(f.db, refs, paper=True)
            self.assertFalse(report["topics_available"])
            self.assertEqual(report["total_points"], 22)
            n, counts = analysis.distribution(report["items"], "difficulty")
            self.assertEqual(n, 2)
            self.assertEqual(sum(counts.values()), 2)
            partial = analysis.analyse(f.db, refs + ["legacy.tex", "sqlite:NONEXISTENT"], paper=True)
            self.assertIsNone(partial["total_points"])
            self.assertEqual(len(partial["items"]), 5)
            self.assertFalse(partial["items"][-1]["available"])

    def test_duplicate_and_original_number(self):
        f = fixture.SmartExamTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        refs = ["sqlite:Q000001"] * 2
        with patch.object(analysis, "_topics", return_value={}):
            report = analysis.analyse(f.db, refs, numbers=["8", "10"])
        self.assertIsNone(report["total_points"])
        self.assertTrue(any(i["number"] == "第 10 题" and "一致" in i["message"] for i in report["issues"]))
        self.assertTrue(any("跳到" in i["message"] for i in report["issues"]))

    def test_labels(self):
        n, c = analysis.distribution([dict(method=["A", "B"]), dict(method=["A"]), dict(method=[])], "method")
        self.assertEqual((n, dict(c)), (2, {"A": 2, "B": 1}))
