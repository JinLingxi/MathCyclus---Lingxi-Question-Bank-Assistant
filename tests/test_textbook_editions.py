import sqlite3
import tempfile
import unittest
from pathlib import Path

import numpy as np
from services.database_service import initialize_database, existing_database_connection
from services.textbook_editions import plan_edition, materialize, revert
from services.textbook_diff import compare, map_links


class EditionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(folder.cleanup)
        self.db = initialize_database(Path(folder.name)/"test.db")
        with existing_database_connection(self.db) as c:
            c.execute("insert into book(book_id,title) values('old','old')")
            c.execute("insert into book_section(section_id,book_id,title) values('s','old','第一章')")
            for i in range(6):
                c.execute("insert into question(question_id,stem_tex) values(?,?)",(str(i),"题目"+str(i)))
                if i<4:
                    c.execute("""insert into book_exercise_question
                    (book_exercise_question_id,book_id,section_id,question_id,display_order,source_note)
                    values(?,'old','s',?,?,'{"source_pages":[1]}')""",(str(i),str(i),i))
        self.plan=plan_edition(self.db,"old","new","修订")

    def test_full_cycle(self):
        items=self.plan["items"]
        items[1].update(action="移位",source_pages=[7],page_number=4,exercise_number="8")
        items[2].update(action="删除")
        items[3].update(action="修订",question_id="4")
        items.append(dict(items[0],source_link="",question_id="5",action="新增",display_order=5))
        for i in items:
            i["verified"]=True
        target=materialize(self.db,self.plan)
        with existing_database_connection(self.db) as c:
            self.assertEqual([r[0] for r in c.execute("select question_id from book_exercise_question where book_id=? order by display_order",(target,))],list("0145"))
            self.assertEqual(c.execute("select page_number from book_exercise_question where book_id=? and question_id='1'",(target,)).fetchone()[0],4)
            self.assertFalse(c.execute("pragma foreign_key_check").fetchall())
        with self.assertRaises(ValueError):
            materialize(self.db,self.plan)
        revert(self.db,target)
        with existing_database_connection(self.db) as c:
            self.assertEqual(c.execute("select count(*) from book_exercise_question").fetchone()[0],4)
            self.assertEqual(c.execute("select count(*) from question").fetchone()[0],6)
        with self.assertRaises(ValueError):
            revert(self.db,target)

    def test_unreviewed_and_missing_rejected(self):
        with self.assertRaises(ValueError):
            materialize(self.db,self.plan)
        self.plan["items"].pop()
        with self.assertRaises(ValueError):
            materialize(self.db,self.plan,draft=True)

    def test_bad_reference_rolls_back(self):
        self.plan["items"][-1].update(action="修订",question_id="missing")
        with self.assertRaises(sqlite3.IntegrityError):
            materialize(self.db,self.plan,draft=True)
        with existing_database_connection(self.db) as c:
            self.assertEqual(c.execute("select count(*) from book").fetchone()[0],1)

    def test_stale_and_changed(self):
        target=materialize(self.db,self.plan,draft=True)
        with existing_database_connection(self.db) as c:
            c.execute("update book_exercise_question set page_number=8")
        with self.assertRaises(ValueError):
            revert(self.db,target)
        with self.assertRaises(ValueError):
            materialize(self.db,self.plan,draft=True)


class DiffTests(unittest.TestCase):
    def test_insert_and_delete(self):
        pages=np.full((4,212,150),255,dtype=np.uint8)
        for i,p in enumerate(pages):
            p[40*i:40*i+20]=0
        left=dict(pages=pages[[0,2,3]],text=["甲"*60,"乙"*60,"丙"*60])
        right=dict(pages=pages,text=["甲"*60,"新"*60,"乙"*59+"改","丙"*60])
        matches=list(compare(left,right))
        self.assertEqual([(i,j) for i,j,*_ in matches],[(1,1),(None,2),(2,3),(3,4)])
        self.assertEqual(matches[2][2],"文字差异")
        self.assertEqual(list(compare(right,left))[1][2],"候选删除页")
        row=next(map_links([dict(source_link="l",question_id="q",page_number=1,column_name="",exercise_number="",source_pages=[2,3])],matches))
        self.assertEqual(row[6],"3,4")

    def test_image_change(self):
        page=np.zeros((1,212,150),dtype=np.uint8)
        text=["同一段文字"*20]
        self.assertEqual(next(compare(dict(pages=page,text=text),dict(pages=page+100,text=text)))[2],"文字一致，核图")

