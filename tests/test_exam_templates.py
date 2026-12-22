import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from services import exam_templates as templates


class TemplateTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in (templates.EXERCISE, templates.BOOK, templates.PAPER, templates.HANDOUT):
            folder = templates.folder(self.root) / name
            folder.mkdir(parents=True)
            (folder / (name + ".tex")).write_text(
                r"\documentclass{article}\begin{document}\section{测试}\end{document}", encoding="utf-8"
            )

    def test_presets(self):
        self.assertEqual(len(templates.names(self.root)), 12)
        for n in templates.names(self.root):
            p = templates.profile(self.root, n)
            templates.validate(p)
            self.assertEqual(templates.base_of(self.root, n), p["base"])

    def test_customize(self):
        cfg = templates.settings(self.root)
        p = templates.profile(self.root, "周测模板")
        p["heading"] = "练习"
        updated = templates.update(self.root, cfg, name="周测1", p=p)
        with self.assertRaises(ValueError):
            templates.update(self.root, cfg, name="旧页面", p=p)
        default = templates.update(self.root, updated, default="周测1")
        new = templates.update(self.root, default, name="周测2", rename="周测1", p=p)
        self.assertEqual(new["default"], "周测2")
        self.assertEqual(new["aliases"]["周测1"], "周测2")
        self.assertEqual(templates.profile(self.root, "周测2"), p)
        self.assertNotEqual(templates.profile(self.root, "周测模板")["heading"], p["heading"])
        for name in ("周测模板", "../bad", "", templates.EXERCISE):
            with self.assertRaises(ValueError):
                templates.update(self.root, new, name=name, p=p)

    def test_modes(self):
        p = templates.profile(self.root, "专题训练模板")
        src, body = templates.transform(p["tex"], p, "BODY")
        self.assertIn("mcendnotes", body)
        self.assertIn("gappto", src)
        p.update(columns=2, solution="隐藏", answer="隐藏")
        src, body = templates.transform(p["tex"], p, "BODY")
        self.assertNotIn("mcendnotes", body)
        self.assertIn(r"\begin{multicols}", body)
        self.assertIn(r"\RenewDocumentEnvironment{solutions}", src)

    def test_invalid(self):
        p = templates.profile(self.root, "课堂小测模板")
        p["tex"] = r"\begin{document}\end{document}"
        with self.assertRaises(ValueError):
            templates.update(self.root, templates.settings(self.root), name="空白", p=p)

    def test_student_and_teacher_versions(self):
        p = templates.profile(self.root, "周测模板")
        body = r"\begin{problem}题干\end{problem}\begin{answer}答案\end{answer}\begin{solutions}解析\end{solutions}"
        _, student = templates.transform(p["tex"], templates.variant(p, "学生版"), body)
        _, teacher = templates.transform(p["tex"], templates.variant(p, "教师版"), body)
        self.assertIn("题干", student)
        self.assertNotIn("答案", student)
        self.assertNotIn("解析", student)
        self.assertIn("解析", teacher)
        self.assertEqual(p["answer"], "隐藏")
        with self.assertRaises(ValueError):
            templates.student_body(r"\begin{solutions}未结束")
