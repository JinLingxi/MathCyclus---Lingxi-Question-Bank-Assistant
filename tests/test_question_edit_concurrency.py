import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from services.database_service import SCHEMA_PATH, database_connection
from services.question_db_service import get_question
from services.question_edit_service import (
    QuestionEditError, edit_form_to_question_updates, question_to_edit_form, save_question_edit_form,
)
from services.revision_service import list_question_revisions


class QuestionEditConcurrencyTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.db = str(Path(directory) / "test.sqlite3")
        with database_connection(self.db) as writer:
            writer.executescript(Path(SCHEMA_PATH).read_text(encoding="utf-8"))
            writer.execute(
                "INSERT INTO question(question_id, stem_tex, choices_json) VALUES (?, ?, ?)",
                ("Q1", "Original stem", '["$f(x,y)$","Other choice"]'),
            )
        self.question = get_question(self.db, "Q1")
        self.form = question_to_edit_form(self.question)

    def save(self, **changes):
        return save_question_edit_form(self.db, "Q1", self.question, self.form, self.form | changes)

    def test_stale_form_merges_unrelated_fields_and_regenerates_tex(self):
        self.save(stem_tex="First editor's stem")
        result = self.save(note="Second editor's note")
        after = get_question(self.db, "Q1")

        self.assertEqual(set(result["changed_fields"]), {"note", "canonical_tex"})
        self.assertEqual(result["before"]["stem_tex"], "First editor's stem")
        self.assertEqual(after["stem_tex"], "First editor's stem")
        self.assertEqual(after["note"], "Second editor's note")
        self.assertEqual(after["choices_json"], self.question["choices_json"])
        self.assertIn(after["stem_tex"], after["canonical_tex"])
        self.assertIn(after["note"], after["canonical_tex"])
        self.assertEqual(len(list_question_revisions(self.db, "Q1")), 2)

    def test_conflicting_save_leaves_other_fields_and_revision_untouched(self):
        self.save(stem_tex="First editor's stem")
        with self.assertRaisesRegex(QuestionEditError, "题干"):
            self.save(stem_tex="Second editor's stem", note="Should not be written")

        self.assertEqual(get_question(self.db, "Q1")["note"], "")
        self.assertEqual(get_question(self.db, "Q1")["stem_tex"], "First editor's stem")
        self.assertEqual(len(list_question_revisions(self.db, "Q1")), 1)

    def test_submitting_same_change_from_stale_form_is_a_no_op(self):
        self.save(note="New note")
        self.assertEqual(self.save(note="New note")["changed_fields"], [])
        self.assertEqual(len(list_question_revisions(self.db, "Q1")), 1)

    def test_text_options_keep_commas_and_tags_still_split_on_commas(self):
        choices = [r"{$f(x,y)$}", "{甲，乙}"]
        updates = edit_form_to_question_updates({
            "choices_text": "\n".join(choices), "tags_text": "函数,集合，概率",
        })
        self.assertEqual(json.loads(updates["choices_json"]), choices)
        self.assertEqual(json.loads(updates["tags_json"]), ["函数", "集合", "概率"])

    def test_saving_options_keeps_multiline_items_in_storage_and_tex(self):
        choices = ["{$f(x,y)$\n或其他条件}", r"{$g(x,y)$}"]
        self.save(choices_text=choices)
        question = get_question(self.db, "Q1")
        self.assertEqual(json.loads(question["choices_json"]), choices)
        self.assertEqual(question["canonical_tex"].count(r"\choice{"), 2)
        self.assertIn("\\choice{" + choices[0] + "}", question["canonical_tex"])
