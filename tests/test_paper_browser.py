import sqlite3
import tempfile
import unittest
from pathlib import Path

from services.exam_draft_service import restore_exam_workspace
from services.paper_browser import catalogue, numbering, paper_rows, paper_workspace
from services.smart_exam_service import ref_question_id


class PaperBrowserTests(unittest.TestCase):
    def test_numbering_is_not_proof_of_completeness(self):
        for values, expected in [
            ([], "未关联"), ([1], "仅收录 1 题"), ([1, 2], "题号连续"),
            ([2, 1], "题序待核"), ([1, 3], "题号有缺口"), ([2, 2], "题号重复"),
            (["1A", "1B"], "特殊题号"),
        ]:
            self.assertEqual(numbering([dict(question_number=n) for n in values]), expected)

    def test_duplicate_question_cannot_be_silently_dropped(self):
        with self.assertRaises(ValueError):
            paper_workspace([dict(question_id="Q000001")] * 2)

    def test_catalogue_and_independent_ordered_copy(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "test.sqlite3"
            db = sqlite3.connect(path)
            try:
                db.executescript("""
                    CREATE TABLE paper(paper_id,year,paper_name,source_name,paper_series,track);
                    CREATE TABLE paper_question(paper_id,question_id,display_order,question_number,sub_number);
                    CREATE TABLE question(question_id,stem_tex,choices_json,solution_tex,answer_tex,difficulty,question_type_id);
                    CREATE TABLE question_type(question_type_id,name);
                    CREATE TABLE legacy_question_map(question_id,detected_chapter);
                    INSERT INTO paper VALUES ('a',2025,'测试卷','','G',''),('b',2025,'讲义','','JY','');
                    INSERT INTO question VALUES ('Q000001','x','[]','','',NULL,1),('Q000002','y','[]','y','',2,1);
                    INSERT INTO paper_question VALUES ('a','Q000001',2,'2',''),('a','Q000002',1,'1','');
                """)
            finally:
                db.close()
            papers = catalogue(str(path))
            self.assertEqual([(p['paper_id'], p['count'], p['solved']) for p in papers], [('a', 2, 1)])
            rows = paper_rows(str(path), "a")
            state = {}
            restore_exam_workspace(state, paper_workspace(rows))
            self.assertEqual([ref_question_id(r) for r in state["exam_selected_qs"]], ["Q000002", "Q000001"])
            state["exam_blocks"].reverse()
            self.assertEqual(paper_rows(str(path), "a")[0]["question_id"], "Q000002")
