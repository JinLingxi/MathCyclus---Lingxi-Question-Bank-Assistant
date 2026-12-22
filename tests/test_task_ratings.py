import unittest
import sqlite3
from pathlib import Path
import tempfile

from services import task_ratings as ratings
from services import exam_swap


class RatingTests(unittest.TestCase):
    def setUp(self):
        f = tempfile.TemporaryDirectory()
        self.addCleanup(f.cleanup)
        self.path = str(Path(f.name) / "test.sqlite3")
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript(
            (Path(__file__).resolve().parents[1] / "db/schema.sql").read_text(encoding="utf8")
        )
        self.db.executemany(
            "INSERT INTO question(question_id,difficulty) VALUES(?,?)", [("Q1", 2), ("Q2", None)]
        )
        self.db.executemany(
            "INSERT INTO question_task_rating VALUES(?,?,3,1,1,2,'模型初标','依据',?,'v','digest')",
            [("Q1", 4, ""), ("Q2", 4, "题面存疑")],
        )
        self.db.commit()

    def test_scopes(self):
        self.assertIsNone(ratings.matching(self.path, (0, 0, 0, 0, 0), ""))
        self.assertEqual(ratings.matching(self.path, (4, 3, 1, 0, 0), ""), ("Q1",))
        self.assertEqual(ratings.matching(self.path, (4, 2, 1, 0, 0), ""), ())
        self.assertEqual(ratings.matching(self.path, (0, 0, 0, 0, 0), "只看存疑"), ("Q2",))
        self.assertEqual(len(ratings.matching(self.path, (4, 3, 0, 0, 0), "含存疑")), 2)
        self.assertEqual(ratings.read(self.path, ("Q1",))["Q1"]["stars"], 4)
        self.assertEqual(
            self.db.execute("SELECT difficulty FROM question WHERE question_id='Q1'").fetchone()[0], 2
        )

    def test_invalidate_only_on_content_change(self):
        self.db.execute("UPDATE question SET usage_count=usage_count+1")
        self.db.commit()
        self.assertEqual(ratings.grades(self.path), {"Q1": 4})
        self.db.execute("UPDATE question SET stem_tex='修订' WHERE question_id='Q1'")
        self.db.commit()
        self.assertEqual(ratings.grades(self.path), {})
        self.assertIn("修改", ratings.read(self.path, ("Q1",))["Q1"]["caution"])

    def test_swap(self):
        before = dict(question_type_id=1, trial_stars=4, difficulty=1)
        after = dict(question_type_id=1, trial_stars=3, difficulty=2)
        self.assertTrue(
            exam_swap.matches(after, before, exam_swap.Rules("仅同题型", difficulty="更简单", trial=True), {})
        )
        self.assertFalse(
            exam_swap.matches(after, before, exam_swap.Rules("仅同题型", difficulty="更简单"), {})
        )
        self.assertFalse(exam_swap.grade_match(None, 2, "更难"))

    def test_textbook_scope(self):
        with self.db:
            self.db.execute("UPDATE question_task_rating SET origin='教材初标' WHERE question_id='Q1'")
        self.assertEqual(ratings.matching(self.path, (0, 0, 0, 0, 0), "教材初标"), ("Q1",))
        self.assertEqual(ratings.matching(self.path, (4, 0, 0, 0, 0), "模拟题初标"), ())

    def test_mock_trial_scope(self):
        with self.db:
            self.db.execute("UPDATE question_task_rating SET origin='模拟题初标' WHERE question_id='Q1'")
        self.assertEqual(ratings.matching(self.path, (4, 0, 0, 0, 0), "模拟题初标"), ("Q1",))
        self.assertEqual(ratings.matching(self.path, (0, 0, 0, 0, 0), "模型初标"), ())
        self.assertEqual(ratings.matching(self.path, (3, 0, 0, 0, 0), "模拟题初标"), ())
