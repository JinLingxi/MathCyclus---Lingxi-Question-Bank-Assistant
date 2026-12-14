from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from services.exam_draft_service import capture_exam_workspace, list_exam_drafts, load_exam_draft, restore_exam_workspace, save_exam_draft


class ExamDraftServiceTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "drafts.sqlite3"

    def test_draft_restores_only_exam_taxonomy_and_respects_cleared_filters(self):
        settings = dict(exam_taxonomy_knowledge=["ellipse"], exam_taxonomy_method=["vieta"],
                        exam_taxonomy_mode="全部满足", exam_taxonomy_part=True)
        state = {"browse_taxonomy_method": ["other"]}
        restore_exam_workspace(state, capture_exam_workspace(settings))
        for key, value in settings.items():
            self.assertEqual(state[key], value)
        state.update(exam_taxonomy_knowledge=[], exam_taxonomy_method=[], exam_taxonomy_part=False)
        restored = capture_exam_workspace(state)["settings"]
        self.assertEqual(restored["exam_taxonomy_method"], [])
        self.assertEqual(restored["exam_taxonomy_knowledge"], [])
        self.assertFalse(restored["exam_taxonomy_part"])
        self.assertNotIn("browse_taxonomy_method", restored)

    def test_roundtrip_retains_basket_layout_and_locked_initial_plan(self):
        state = {
            "exam_mode_stage": "typesetting", "exam_theme": "试卷类模板", "exam_q_count_input": 2,
            "exam_selected_qs": ["sqlite:Q2", "sqlite:Q1"], "exam_export_filename": "函数周练",
            "exam_draft_settings": {"smart_exam_range": (1, 4), "smart_exam_seed": 43},
            "exam_blocks": [{"id": "1", "type": "section", "title": "旧标题"},
                            {"id": "2", "type": "question", "path": "cache/Q1.tex", "selection_ref": "sqlite:Q1"}],
            "blk_title_1": "选择题", "blk_content_1": "每题 5 分。",
            "smart_exam_plan": {"locked": ["Q2"], "scope": "scope", "signature": ("scope", 43),
                                "refs": ["sqlite:Q2", "sqlite:Q1"], "operation": "补足当前试题篮", "excluded": [],
                                "result": {"rows": [{"question_id": "Q2", "stem_tex": "不要复制题库内容"}]}},
        }
        self.assertEqual(list_exam_drafts(self.path), [])
        self.assertFalse(self.path.exists())
        workspace = capture_exam_workspace(state)
        self.assertEqual(workspace["blocks"][1]["path"], "sqlite:Q1")
        self.assertNotIn("result", workspace["initial"])
        first = save_exam_draft("周练", workspace, path=self.path)
        draft = load_exam_draft(first["draft_id"], self.path)
        new_state = {"smart_exam_intent": "旧窗口状态", "unrelated": 7}
        restore_exam_workspace(new_state, draft["workspace"])
        self.assertEqual(new_state["exam_selected_qs"], ["sqlite:Q2", "sqlite:Q1"])
        self.assertEqual(new_state["exam_blocks"][0]["title"], "选择题")
        self.assertEqual(new_state["exam_blocks"][0]["content"], "每题 5 分。")
        self.assertEqual(new_state["exam_draft_output_name"], "函数周练")
        self.assertEqual(new_state["smart_exam_range"], (1, 4))
        self.assertEqual(new_state["smart_exam_draft_to_restore"]["locked"], ["Q2"])
        self.assertNotIn("smart_exam_intent", new_state)
        self.assertEqual(new_state["unrelated"], 7)

    def test_copy_and_concurrent_update_leave_the_saved_draft_intact(self):
        workspace = capture_exam_workspace({"exam_selected_qs": ["sqlite:Q1"]})
        first = save_exam_draft("原稿", workspace, path=self.path)
        duplicate = save_exam_draft("副本", workspace, path=self.path)
        self.assertNotEqual(first["draft_id"], duplicate["draft_id"])
        saved = save_exam_draft("已更新", {**workspace, "basket": ["sqlite:Q2"]}, path=self.path,
                                draft_id=first["draft_id"], revision=first["revision"])
        with self.assertRaisesRegex(ValueError, "另一窗口"):
            save_exam_draft("旧窗口", workspace, path=self.path,
                            draft_id=first["draft_id"], revision=first["revision"])
        self.assertEqual(saved["revision"], 2)
        self.assertEqual(load_exam_draft(first["draft_id"], self.path)["workspace"]["basket"], ["sqlite:Q2"])
        self.assertEqual(load_exam_draft(duplicate["draft_id"], self.path)["workspace"]["basket"], ["sqlite:Q1"])
