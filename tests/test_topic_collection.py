import tempfile
import unittest
from pathlib import Path

from components.topic_collection import _book_ids, merge_basket_ids
from services.smart_exam_service import question_ref
from services.database_service import existing_database_connection, initialize_database
from services.topic_service import (
    add_questions_to_topic,
    count_topic_questions,
    get_topic,
    list_topic_questions,
    save_topic_details,
    upsert_topic,
)


class TopicCollectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(tmp.cleanup)
        self.root_dir = Path(tmp.name)
        self.db = initialize_database(Path(tmp.name) / "test.sqlite3")
        self.tid = upsert_topic(
            self.db, module_name="函数", name="单调性", problem_intro_tex="问题", answer_intro_tex="提示"
        )["topic_id"]
        with existing_database_connection(self.db) as conn:
            conn.execute("INSERT INTO book(book_id,title) VALUES ('b','教材')")
            conn.executemany(
                "INSERT INTO question(question_id,stem_tex) VALUES (?,?)",
                [(f"Q{i}", f"题{i}") for i in range(405)],
            )
            conn.executemany(
                """INSERT INTO book_exercise_question(book_exercise_question_id,book_id,question_id,display_order)
                   VALUES (?,'b',?,?)""",
                [(f"L{i}", f"Q{i}", i) for i in range(405)],
            )

    def test_edit_preserves_links_and_introductions(self):
        add_questions_to_topic(self.db, self.tid, ["Q1"], group_name="A组", topic_note="示例")
        tid = save_topic_details(self.db, self.tid, module_name="导数", name="导数应用", file_name="导数.tex")
        self.assertEqual(tid, self.tid)
        row = get_topic(self.db, tid)
        self.assertEqual((row["module_name"], row["name"]), ("导数", "导数应用"))
        self.assertEqual((row["problem_intro_tex"], row["answer_intro_tex"]), ("问题", "提示"))
        self.assertEqual(list_topic_questions(self.db, tid, "A组")[0]["topic_note"], "示例")
        new = save_topic_details(self.db, None, module_name="函数", name="单调性")
        self.assertNotEqual(tid, new)
        with self.assertRaises(ValueError):
            save_topic_details(self.db, new, module_name="导数", name="导数应用")
        self.assertEqual(get_topic(self.db, new)["name"], "单调性")

    def test_full_book_across_pages(self):
        ids = _book_ids(self.db, "b", "", 405)
        self.assertEqual(ids, [f"Q{i}" for i in range(405)])
        add_questions_to_topic(self.db, self.tid, ids, group_name="B组")
        self.assertEqual(count_topic_questions(self.db, self.tid, "B组"), 405)

    def test_basket_only_appends_new_questions_in_order(self):
        refs = [question_ref(q) for q in ("Q1", "Q3", "Q2", "Q3", "Q4444")]
        original = refs.copy()
        current = "Q1、Q4\n未识别编号"
        merged, added, missing = merge_basket_ids(self.db, self.root_dir, refs, current)
        self.assertEqual((merged, added, missing), (current + "\nQ3，Q2", 2, 1))
        self.assertEqual(merge_basket_ids(self.db, self.root_dir, refs, merged), (merged, 0, 1))
        self.assertEqual(refs, original)
        self.assertEqual(count_topic_questions(self.db, self.tid), 0)

    def test_basket_resolves_legacy_ids_and_paths(self):
        with existing_database_connection(self.db) as conn:
            conn.execute("UPDATE question SET legacy_id='101' WHERE question_id='Q1'")
            conn.execute("""INSERT INTO legacy_question_map(question_id,legacy_id,legacy_file_path)
                            VALUES ('Q2','102','chapters/q2.tex')""")
        refs = [question_ref("Q1"), "chapters/q2.tex", "unknown.tex"]
        self.assertEqual(merge_basket_ids(self.db,self.root_dir,refs,"101"), ("101\nQ2",1,1))
        self.assertEqual(merge_basket_ids(self.db,self.root_dir,[],"101"), ("101",0,0))

