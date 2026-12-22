"""End-to-end checks for the official catalog, without a pilot database."""
from pathlib import Path
import tempfile
import unittest

from services import taxonomy_service as tax, exam_swap, exam_analysis
from services.database_service import connect_database


class FormalTaxonomyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = str(Path(folder.name) / 'bank.sqlite3')
        self.c = c = connect_database(self.path)
        self.addCleanup(c.close)
        c.executescript("""
            CREATE TABLE question(question_id TEXT PRIMARY KEY, stem_tex TEXT);
            INSERT INTO question VALUES ('A','题一'),('B','题二'),('C','题三');
            CREATE TABLE paper(paper_id, paper_series, year, paper_name);
            CREATE TABLE paper_question(paper_id,question_id);
            INSERT INTO paper VALUES (1,'G',2005,'旧卷');
            INSERT INTO paper_question VALUES (1,'A');
            CREATE TABLE book(book_id,source_code,title,volume);
            CREATE TABLE book_exercise_question(book_id,question_id,page_number);
            INSERT INTO book VALUES (2,'JF','书','一');
            INSERT INTO book_exercise_question VALUES (2,'B',6);
        """)
        c.executescript((Path(__file__).resolve().parents[1]/'db/migrations/0023_question_taxonomy.sql').read_text(encoding='utf8'))
        self.root = tax.add_node(c,'module','数列')
        self.k = tax.add_node(c,'knowledge','求和',self.root)
        self.p = tax.add_node(c,'pattern','数列求和',self.root)
        self.m = tax.add_node(c,'method','分组',self.p)
        self.mid = tax.catalog(c)[self.m]['method_id']

    def test_source_and_parts(self):
        sources=tax.list_sources(self.c)
        self.assertEqual({k:v[0]['paper_series'] for k,v in sources.items()}, {'A':'G','B':'JF','C':'other'})
        for q,part in [('A','（1）（i）'),('B','（2）'),('C','')]:
            tax.save_label(self.c,q,self.k,'（1）')
            tax.save_label(self.c,q,self.m,part)
        args=dict(knowledge=[self.root],methods=[self.mid])
        nodes=tax.catalog(self.c)
        self.assertEqual(set(tax.matching_questions(self.c,nodes,sources,**args)),set('ABC'))
        self.assertEqual(tax.matching_questions(self.c,nodes,sources,same_part=True,**args),['A'])

    def test_shared_rename_and_cache(self):
        other=tax.add_node(self.c,'pattern','递推',self.root)
        peer=tax.add_node(self.c,'method','分组',other)
        tax.save_label(self.c,'A',self.m,'')
        tax.save_label(self.c,'B',peer,'')
        self.assertEqual(exam_swap.topics(self.path)['B']['method'],{self.mid})
        self.assertTrue(exam_analysis._topics(self.path,('A',))['A']['method'][0].endswith('分组'))
        tax.rename_label(self.c,self.mid,'分组求和',method=True)
        for q in 'AB':
            self.assertTrue(exam_analysis._topics(self.path,(q,))[q]['method'][0].endswith('分组求和'))
        tax.remove_label(self.c,'A',self.m,'')
        self.assertNotIn('A',exam_swap.topics(self.path))
        self.assertIn('B',exam_swap.topics(self.path))

    def test_edit_and_stale_form(self):
        row=dict(id=self.k,part='（2）',evidence='按定义')
        tax.save_question_labels(self.c,'C',{},[row],[])
        with self.assertRaises(ValueError):
            tax.save_question_labels(self.c,'C',{},[],[])
        with self.assertRaises(ValueError):
            tax.remove_empty_catalog_node(self.c,self.k)
        self.assertEqual(tax.question_labels(self.c,'C')[0]['part'],'（2）')
        tax.save_question_labels(self.c,'C',{(self.k,'（2）'):'按定义'},[],[])
        tax.remove_empty_catalog_node(self.c,self.k)
        self.assertNotIn(self.k,tax.catalog(self.c))
        self.assertEqual(self.c.execute('SELECT count(*) FROM question').fetchone()[0],3)

    def test_merge_and_move(self):
        peer=tax.add_node(self.c,'knowledge','通项',self.root)
        tax.save_label(self.c,'A',self.k,'（1）')
        tax.merge_catalog_labels(self.c,self.k,peer)
        self.assertEqual(tax.question_labels(self.c,'A')[0]['node_id'],peer)
        other=tax.add_node(self.c,'module','函数')
        tax.move_catalog_node(self.c,peer,other)
        self.assertTrue(tax.catalog(self.c)[peer]['path'].startswith('函数'))
        self.assertFalse(self.c.execute('pragma foreign_key_check').fetchall())


    def test_coverage_scope_respects_source_and_active_branches(self):
        c = self.c
        scope = tax.list_sources(c)
        tax.save_label(c, 'A', self.k, '（1）')
        tax.save_label(c, 'A', self.m, '（1）')
        tax.save_label(c, 'B', self.m, '')

        def ids(status, selection=scope):
            return set(tax.coverage_scope(c, tax.catalog(c), selection, status))

        self.assertEqual(ids('全部'), {'A','B','C'})
        self.assertEqual(ids('未标注'), {'C'})
        self.assertEqual(ids('仅标一类'), {'B'})
        self.assertEqual(ids('知识点和方法都有'), {'A'})
        self.assertEqual(ids('有小问标签'), {'A'})
        self.assertEqual(ids('未标注', {'A':scope['A']}), set())
        tax.set_node_active(c, self.p, False)
        self.assertEqual(ids('未标注'), {'B','C'})
        self.assertEqual(ids('仅标一类'), {'A'})
        self.assertEqual(ids('知识点和方法都有'), set())
