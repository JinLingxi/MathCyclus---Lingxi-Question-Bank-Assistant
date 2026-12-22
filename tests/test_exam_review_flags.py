import sqlite3
import unittest
from contextlib import nullcontext
from unittest.mock import patch

from services import exam_review_flags as flags


class ReviewNotesTest(unittest.TestCase):
    def test_only_matching_revisions_in_selection_order(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE question(question_id,question_type_id,stem_tex,"
                     "choices_json,answer_tex,solution_tex)")
        conn.executemany("INSERT INTO question VALUES (?,1,'x','[1, 2]','A','s')",
                         [('Q1',), ('Q2',), ('Q3',)])
        key = flags.revision_key(conn.execute("SELECT * FROM question").fetchone())
        conn.execute("UPDATE question SET answer_tex='B' WHERE question_id='Q2'")
        conn.execute("UPDATE question SET choices_json='[1,2]' WHERE question_id='Q3'")
        conn.execute("PRAGMA query_only=ON")
        rules = {q: dict(note="核准题型", versions=["prior", key]) for q in ("Q1", "Q2", "Q3")}
        blocks = [{"selection_ref": "sqlite:Q3"}, {"question_id": "Q2"},
                  {"question_id": "Q1"}, {"path": "sqlite:Q1"}, {"path": "Q2.tex"}]
        with patch.object(flags, "_rules", return_value=rules), patch.object(
                flags, "readonly_database_connection", return_value=nullcontext(conn)):
            self.assertEqual(flags.exam_review_notes(None, blocks), {"核准题型": ["Q3", "Q1"]})

    def test_legacy_and_unlisted_skip_database(self):
        with patch.object(flags, "readonly_database_connection") as connect:
            for blocks in ([], [{"path": "chapters/Q053521.tex"}], [{"question_id": "other"}]):
                self.assertEqual(flags.exam_review_notes(None, blocks), {})
            connect.assert_not_called()

    def test_disputed_graph_keeps_warning_after_correction(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE question(question_id,question_type_id,stem_tex,"
                     "choices_json,answer_tex,solution_tex)")
        conn.execute("INSERT INTO question VALUES ('Q1',1,'x','[]','A','s')")
        def version():
            return flags.revision_key(conn.execute("SELECT * FROM question").fetchone())
        old = version()
        conn.execute("UPDATE question SET answer_tex='B'")
        rules = {"Q1": dict(note="换题", versions=[old, version()])}
        with patch.object(flags, "_rules", return_value=rules), patch.object(
                flags, "readonly_database_connection", return_value=nullcontext(conn)):
            for answer in ("A", "B"):
                conn.execute("UPDATE question SET answer_tex=?", (answer,))
                self.assertEqual(flags.exam_review_notes(None, [{"question_id": "Q1"}]), {"换题": ["Q1"]})
