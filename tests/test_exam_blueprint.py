import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from services import exam_blueprint as bp
from services.exam_draft_service import capture_exam_workspace, restore_exam_workspace
from services.question_db_service import QuestionListFilters
from tests import test_smart_exam_service as fixture


class BlueprintTests(unittest.TestCase):
    def test_standard(self):
        plan = bp.normalize(next(iter(bp.PRESETS.values())))
        rows = [
            dict(detected_chapter=area, type_code=code)
            for (area, code), n in bp.targets(plan).items()
            for _ in range(n)
        ]
        rows.sort(key=lambda r: bp.TYPES.index(r["type_code"]))
        report = bp.summarize(plan, rows)
        self.assertEqual([r[6] for r in plan], [report["scores"][r[0]] for r in plan])
        self.assertEqual(sum(report["scores"].values()), 150)
        self.assertFalse(report["missing"] or report["excess"])

    def test_invalid(self):
        for rows in (
            [("集合", 0, 0, 0, 0, 0, 5)],
            [("集合", 1.1, 0, 0, 0, 0, 0)],
            [("集合", 1, 0, 0, 0, 0, 0)] * 2,
            [("集合", 201, 0, 0, 0, 0, 0)],
            [],
        ):
            with self.assertRaises(ValueError):
                bp.normalize(rows)

    def test_count_once(self):
        plan = bp.normalize([("导数", 1, 0, 0, 0, 0, 5), (bp.ANY, 1, 0, 0, 0, 0, 0)])
        q = dict(detected_chapter="函数，导数", primary_knowledge=["导数"], type_code="single_choice")
        report = bp.summarize(plan, [q, q])
        self.assertEqual(dict(report["scores"]), {"导数": 5, bp.ANY: 5})
        self.assertEqual(sum(bp.summarize(plan, [q] * 3)["excess"].values()), 1)
        self.assertEqual(bp.primary(dict(detected_chapter="函数，导数")), "函数")

    def test_named_and_draft(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "blueprints.sqlite3"
            p = bp.normalize(bp.PRESETS["课堂小测 · 6 题"])
            bp.write("随堂", p, path=path)
            self.assertEqual(bp.saved(path)["随堂"], p)
            with self.assertRaises(ValueError):
                bp.write("随堂", p, path=path)
            active = dict(name="随堂", rows=p)
            draft = capture_exam_workspace({"exam_blueprint": active})
            updated = bp.normalize(bp.PRESETS["只限题型 · 19 题"])
            bp.write("随堂", updated, previous=p, path=path)
            with self.assertRaises(ValueError):
                bp.remove("随堂", p, path=path)
            bp.remove("随堂", updated, path=path)
            self.assertEqual(bp.saved(path), {})
            state = {}
            restore_exam_workspace(state, draft)
            self.assertEqual(state["exam_blueprint"], active)
            draft.pop("blueprint")
            restore_exam_workspace(state, draft)
            self.assertIsNone(state["exam_blueprint"])

    def test_fill(self):
        f = fixture.SmartExamTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        plan = bp.normalize([("集合", 1, 0, 0, 0, 0, 5), ("函数", 0, 1, 0, 1, 0, 18)])
        filters = QuestionListFilters(year=2024)
        picked = bp.selection(f.db, ("sqlite:Q000001",))
        rows = bp.fill(f.db, filters, plan, picked)
        self.assertEqual([r["question_id"] for r in rows], ["Q000001", "Q000002", "Q000004"])
        self.assertEqual(sum(bp.summarize(plan, rows)["scores"].values()), 23)
        short = bp.fill(f.db, QuestionListFilters(question_ids=()), plan, picked)
        self.assertEqual(short, picked)
        self.assertEqual(sum(bp.summarize(plan, short)["missing"].values()), 2)
        with f.connection() as conn:
            conn.execute(
                "INSERT INTO question_equivalence(equivalence_id,question_id_a,question_id_b,relation_type,review_status) VALUES ('e','Q000001','Q000002','same_question','approved')"
            )
        rows = bp.fill(f.db, filters, plan, picked)
        self.assertEqual(len(rows), 2)
