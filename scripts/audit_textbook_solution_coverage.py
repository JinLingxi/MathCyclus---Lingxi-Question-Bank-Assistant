import csv
import json
import random
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
db = ROOT / 'data/mathcyclus.sqlite3'
con = sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row
rows = con.execute('''
SELECT q.question_id, q.stem_tex, q.answer_tex, q.solution_tex, q.choices_json,
       b.title, b.volume, s.title AS section_title, beq.page_number,
       beq.column_name, beq.exercise_number,
       EXISTS(SELECT 1 FROM question_asset a WHERE a.question_id=q.question_id
              AND a.role NOT IN ('answer','solution','analysis')) AS has_asset
FROM book_exercise_question beq JOIN book b USING(book_id)
JOIN question q USING(question_id) LEFT JOIN book_section s USING(section_id)
ORDER BY q.question_id
''').fetchall()

def category(name):
    if name in ('例', '例题'):
        return '例题'
    if '复习' in name or name in ('回顾与思考', '本章测试'):
        return '复习与章测试'
    if name.startswith('习题'):
        return '习题'
    if name.startswith('练习'):
        return '练习'
    return '其他栏目'

counts = defaultdict(Counter)
missing = defaultdict(list)
for row in rows:
    kind = category(row['column_name'])
    counts[(row['title'], kind)]['total'] += 1
    present = bool((row['solution_tex'] or '').strip())
    counts[(row['title'], kind)]['solution'] += int(present)
    if not present:
        counts[(row['title'], kind)]['answer_only'] += int(bool((row['answer_tex'] or '').strip()))
        counts[(row['title'], kind)]['asset'] += int(row['has_asset'])
        missing[kind].append(row)

out = ROOT / 'reports/textbook_solution_coverage_20261124.csv'
out.parent.mkdir(exist_ok=True)
with out.open('w', encoding='utf-8-sig', newline='') as f:
    w = csv.writer(f)
    w.writerow(['教材版本', '栏目分类', '题目数', '解答非空', '解答为空', '空解答但有答案', '空解答且有题干图片'])
    for (book, kind), v in sorted(counts.items()):
        w.writerow([book, kind, v['total'], v['solution'], v['total']-v['solution'], v['answer_only'], v['asset']])

print('coverage', out)
for kind in ['例题','复习与章测试','习题','练习','其他栏目']:
    v = Counter()
    for (book, k), counts_row in counts.items():
        if k == kind: v.update(counts_row)
    print(kind, dict(v), 'missing', len(missing[kind]))
    rng = random.Random(621 + len(kind))
    for row in rng.sample(missing[kind], min(15, len(missing[kind]))):
        print('SAMPLE', row['question_id'], row['title'], row['column_name'], 'image', row['has_asset'], 'stem', repr((row['stem_tex'] or '')[:300]))
