import csv
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from services.asset_service import collect_asset_reference_issues

out = root / 'reports' / '教材解答复查_20261202'
out.mkdir(exist_ok=True)
c = sqlite3.connect((root / 'data/mathcyclus.sqlite3').as_uri() + '?mode=ro', uri=True)
c.row_factory = sqlite3.Row
c.execute('BEGIN')
books = list(c.execute("SELECT * FROM book WHERE source_code='JC'"))
nums = {s: i for i,s in enumerate('一二三四五六七八九',1)}
books.sort(key=lambda b:(b['title'],b['volume'].startswith('选择性'),next((v for s,v in nums.items() if s+'册' in b['volume']), 99)))
rows = defaultdict(list)
for r in c.execute("""SELECT q.*, e.book_id,e.section_id,e.page_number,e.column_name,e.exercise_number,e.sub_number,e.display_order,s.title AS section
 FROM book b JOIN book_exercise_question e USING(book_id) JOIN question q USING(question_id) LEFT JOIN book_section s USING(section_id)
 WHERE b.source_code='JC' ORDER BY e.book_id,e.page_number,e.display_order,e.question_id"""):
    rows[r['book_id']].append(dict(r))
ids = {r['question_id'] for rr in rows.values() for r in rr}
assets = defaultdict(list)
for a in c.execute('SELECT * FROM question_asset'):
    if a['question_id'] in ids:
        d = dict(a); d.pop('file_hash',None); assets[a['question_id']].append(d)
revisions = defaultdict(list)
for r in c.execute("SELECT question_id,change_source,changed_fields_json,revision_id,note FROM question_revision WHERE change_source<>'draft_commit' ORDER BY created_at,revision_id"):
    if r['question_id'] in ids and {'answer_tex','solution_tex'}.intersection(json.loads(r['changed_fields_json'])):
        revisions[r['question_id']].append(r)
c.close()
previous = {}
for pattern in ('pepa_*remaining_activities.csv', 'shanghai_solution_completion_20261125.csv'):
    for path in out.parent.glob(pattern):
        with path.open(encoding='utf-8-sig',newline='') as f:
            for r in csv.DictReader(f):
                previous[r.get('question_id') or r.get('题库ID')] = r.get('reason') or r.get('说明')

def texnorm(x): return re.sub(r'\s+','',x or '')
def shape(t):
    t = re.sub(r'(?<!\\)%[^\n]*','',t)
    stack=[]; braces=0; dollar=0
    for m in re.finditer(r'\\(begin|end)\s*\{([^}]+)\}|\\[^a-zA-Z]|[{}$]',t):
        tok=m[0]
        if m[1]=='begin': stack.append(m[2])
        elif m[1]=='end':
            if not stack or stack.pop()!=m[2]: return 'TeX 环境不配对'
        elif tok=='{': braces+=1
        elif tok=='}':
            braces-=1
            if braces<0: return 'TeX 花括号不配对'
        elif tok=='$': dollar ^= 1
    return 'TeX 括号或数学定界符不配对' if (stack or braces or dollar) else ''

def env(t,n): return re.findall(r'\\begin\{'+n+r'\}(.*?)\\end\{'+n+r'\}',t,re.S)

def canon_has(c,t,envname):
    if not c.strip(): return False
    return any(texnorm(t) in texnorm(m) for m in env(c,envname)) if t.strip() else True

summary=[]; detail=[]; focus=[]; allcnt=Counter(); byversion=defaultdict(Counter)
for b in books:
    rr=rows[b['book_id']]; count=Counter(); groups=defaultdict(list)
    for r in rr:
        groups[(r['section_id'],r['page_number'],r['column_name'],r['exercise_number'])].append(r['question_id'])
    for r in rr:
        q=r['question_id']; a=r['answer_tex'].strip(); s=r['solution_tex'].strip(); stem=r['stem_tex']; canonical=r['canonical_tex']; rs=revisions[q]
        refs=assets[q]; img=sum(x['role'] not in ('solution','answer','analysis') for x in refs)
        ia=collect_asset_reference_issues(r,refs,project_root=root,source_file=r['legacy_file_path'])
        flags=[]
        if not stem.strip(): flags.append('题干为空')
        for name,txt,n in [('答案',a,'answer'),('解答',s,'solutions')]:
            err=shape(txt)
            if err: flags.append(name+'：'+err)
            if txt and not canon_has(canonical,txt,n): flags.append(name+'与导出 TeX 不一致候选')
        # Detect references literally in the stored stem; do not treat these as defects.
        context=bool(re.search(r'上一[问题]|上[一两]小题|上题|前[一两][题问]|上述|如[上左下右]图|见[上左下右]图|如图|下表|上表|见表',stem))
        no_content=bool(s and re.fullmatch(r'[\s。！!；;，,：:、.]*?(?:略|解略|证明略|解析略|解答略|答案略|见解析|见答案|同上|待补充?|暂无解析)[\s。！!；;，,：:、.]*',s))
        if no_content: flags.append('解答仅有占位文字')
        reported=previous.get(q,'') if not s else ''
        state = ('双栏有值' if a else '仅解答栏有值') if s else ('仅答案栏有值' if a else '答案解答均空')
        if not s and not reported:
            if re.search(r'查阅|搜集|收集|实地|调查|测量|活动|自行|开放性|开放题|查找|设计.*实验|上网|自主|数学建模|信息技术',stem+' '+r['column_name']): reported='疑似开放、查资或实测；需读题确认'
            elif img or context: reported='优先核对配图或上下文'
            else: reported='优先逐题复核是否可直接补解'
        for k,n in [('unresolved_questionasset','未匹配图片别名'),('missing_includegraphics','TeX 图片路径待核'),('missing_asset_files','已登记文件缺失')]:
            if ia[k]: flags.append(n+'：'+str(len(ia[k])))
        if re.search(r'题库(?:现有)?题干|(?:原书|原题).{0,9}(?:有误|误写|不一致|题干|漏)',s+' '+a): flags.append('答案或解答提到题干来源疑点，人工核对')
        if q=='Q016317' and '任意实数' not in s: flags.append('已确认：解答漏讨论 b=0 时的逆命题')
        if q=='Q034766' and not s: reported='已确认可直接补：纯数学指数模型，越过阈值前最迟为经过16天时'
        if q=='Q030465' and not s: reported='已核对前题 Q030448：原题要求实测本校高一学生身高和体重，未给样本，可补作图方法'
        if q=='Q019268' and not s: reported='已核对：须另取一页英文小说并统计，原表仅作对比，可补统计步骤'
        if q=='Q037118' and '1545' not in s: flags.append('已复算：两套回归估计来自不同舍入时点，建议解答优先展示未提前舍入结果')
        group=groups[(r['section_id'],r['page_number'],r['column_name'],r['exercise_number'])]
        flag='；'.join(flags)
        rec=[b['title'],b['volume'],r['section'] or '',r['page_number'],r['column_name'],r['exercise_number'],r['sub_number'],q,state,len(a),len(s),len(rs),rs[-1]['revision_id'] if rs else '',rs[-1]['note'] if rs else '',img,'有' if context else '',','.join(group) if len(group)>1 else '',reported or '',flag]
        detail.append(rec)
        count.update({'题目':1,'有答案':bool(a),'有解答':bool(s),'双栏均空':not a and not s,'仅解答有值':bool(s and not a),'有答案解答修订':bool(rs),'结构或资源标记':bool(flags)})
        if not s or flags:
            focus.append(rec+[stem[:400],a[:300],s[:400]])
    byversion[b['title']].update(count); allcnt.update(count)
    pages=[r['page_number'] for r in rr if r['page_number'] is not None]
    summary.append([b['title'],b['volume'],b['book_id'],min(pages,default=''),max(pages,default=''), count['题目'],count['有答案'],count['有解答'],count['双栏均空'],count['仅解答有值'],count['有答案解答修订'],count['结构或资源标记']])

def write(name,h,data):
    with (out/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f); w.writerow(h); w.writerows(data)
head=['教材版本','册次','章节','页码','栏目','原题号','小问号','题库ID','字段状态','答案字符数','解答字符数','入库后答案解答修订次数','最后相关修订ID','最后相关修订说明','登记题干相关资源数','题干含图表或前文提示','同页同栏同原题号ID（分组提示）','空解答复查说明','结构或内容标记']
write('逐题复查.csv',head,detail)
write('优先复核清单.csv',head+['题干摘录','答案摘录','解答摘录'],focus)
write('各册汇总.csv',['教材版本','册次','教材ID','题库首题页','题库末题页','题目位置数','答案非空','解答非空','双栏均空','仅解答栏非空','有答案解答修订','结构或内容标记'],summary)
assert len(detail)==sum(x[5] for x in summary)
assert {x[7] for x in detail}==ids
print(len(books),len(ids),len(detail),dict(allcnt),len(focus))
for b,v in byversion.items(): print(b,dict(v))
print('空解答分类:',Counter(x[17].split('；')[0] if x[17].startswith(('疑似','优先')) else '已有说明' for x in focus if x[10]==0))
print('标记:',Counter(re.sub('：\\d+$','',s) for x in focus for s in x[18].split('；') if s))
print(out)
