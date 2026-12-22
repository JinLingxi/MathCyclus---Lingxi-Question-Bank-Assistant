import unittest
from unittest.mock import patch
from tests import test_smart_exam_service as fixture
from services import exam_swap as swap
from services.smart_exam_service import question_ref


class ExamSwapTests(unittest.TestCase):
    def setUp(self):
        f = fixture.SmartExamTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        self.f = f
        self.db = f.db
        for qid, level in [("Q10", None), ("Q11", 2), ("Q12", 3)]:
            f.add(qid, 1, level, "集合", 2024, choices='["a","b"]')
        with f.connection() as con:
            con.execute(
                "UPDATE question SET solution_tex='故选 A。',answer_tex='A' WHERE question_id like 'Q1%'"
            )
            con.execute("UPDATE question SET usage_count=2 WHERE question_id='Q12'")
        old = question_ref("Q000001")
        refs = [old, question_ref("Q000002")]
        self.state = dict(
            exam_selected_qs=refs,
            exam_mode_stage="typesetting",
            exam_blocks=[
                dict(type="chapter", title="第一章", id="ch"),
                dict(type="question", id="other", selection_ref=refs[1], path="/cache/old"),
                dict(type="section", title="集合", id="section"),
                dict(type="question", id="slot", selection_ref=old, path="/cache/path", score=5),
            ],
        )
        self.rows = swap.bp.selection(self.db, tuple(refs))
        self.sig = swap.signature(self.state)

    def find(self, rules=swap.Rules(), **kwargs):
        return swap.options(self.db, self.rows, 0, rules, **kwargs)

    def test_rules(self):
        self.assertEqual({r["question_id"] for r in self.find()}, {"Q10", "Q11", "Q12"})
        self.assertEqual(
            [r["question_id"] for r in self.find(swap.Rules(difficulty="更难", unused=True))], ["Q11"]
        )
        self.assertEqual(self.find(swap.Rules(difficulty="更简单")), [])
        self.assertEqual(self.find(swap.Rules(source="G")), [])
        self.assertEqual(self.find(excluded=["Q10", "Q11", "Q12"]), [])
        with patch.object(
            swap, "topics", return_value={"Q000001": {"method": {"m1"}}, "Q11": {"method": {"m1"}}}
        ):
            self.assertEqual(self.find(swap.Rules("同方法"))[0]["question_id"], "Q11")
            self.assertFalse(self.find(swap.Rules("同知识点")))

    def test_slot_and_undo(self):
        candidate = self.find()[0]
        swap.replace(self.state, self.db, self.sig, self.rows, 0, candidate, swap.Rules())
        blocks = self.state["exam_blocks"]
        self.assertEqual(blocks[2]["title"], "集合")
        self.assertEqual(blocks[1]["path"], "/cache/old")
        self.assertEqual(blocks[3]["score"], 5)
        self.assertEqual(blocks[3]["selection_ref"], question_ref(candidate["question_id"]))
        swap.undo(self.state)
        self.assertEqual(self.sig, swap.signature(self.state))
        self.assertNotIn("exam_swap_undo", self.state)

    def test_stale(self):
        candidate = self.find()[0]
        with self.f.connection() as c:
            c.execute("UPDATE question SET stem_tex='修改' WHERE question_id=?", (candidate["question_id"],))
        with self.assertRaises(ValueError):
            swap.replace(self.state, self.db, self.sig, self.rows, 0, candidate, swap.Rules())
        self.assertEqual(self.sig, swap.signature(self.state))

    def test_duplicate_guard(self):
        with self.f.connection() as c:
            c.execute(
                "INSERT INTO question_equivalence(equivalence_id,question_id_a,question_id_b,relation_type,review_status) VALUES ('r','Q000002','Q11','same_question','approved')"
            )
            c.execute("UPDATE question SET stem_tex='题目 Q000001' WHERE question_id='Q12'")
        self.assertEqual([r["question_id"] for r in self.find()], ["Q10"])

    def test_reorder_blocks_undo(self):
        swap.replace(self.state, self.db, self.sig, self.rows, 0, self.find()[0], swap.Rules())
        self.state["exam_blocks"].reverse()
        with self.assertRaises(ValueError):
            swap.undo(self.state)
