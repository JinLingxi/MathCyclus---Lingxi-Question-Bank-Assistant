"""Create a read-only formal question inventory. All outputs are review suggestions."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.audit_bank_consistency import conclusion_letters, selected_letters
from services.asset_service import asset_aliases
from services.database_service import DEFAULT_DATABASE_PATH, readonly_database_connection
from services.question_similarity_service import normalize_similarity_text

ASSET = re.compile(r"\\questionasset\s*\{([^{}]+)\}")
CROSS = re.compile(r"如上|上题|上例|下图|上图|下表|上表|前题|本题图|前面的|上述|例\s*\d+|接例|续例|本节|所示")
HOLD = re.compile(r"^(?:略|暂无(?:答案|解析)?|待补(?:充)?|待完善|见解答|见详解|见解析|见答案|同上|[?？]+)[。．.]?$")


def text(s):
    return (s or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def unpack(s):
    try:
        val = json.loads(s or "[]")
        if isinstance(val, list) and all(isinstance(v, str) for v in val):
            return [text(v) for v in val]
    except ValueError:
        pass
    return None


def save(folder, name, header, rows):
    with (folder / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        for row in rows:
            if len(row) != len(header):
                raise ValueError(name)
            writer.writerow(row)


def signature(parts, assets):
    """Bind each visible figure to its content hash, preserving position and option order."""
    aliases = defaultdict(list)
    for a in assets:
        for alias in asset_aliases(a):
            aliases[alias].append(a)
    used, problems = set(), set()

    def resolve(m):
        items = aliases[m[1].strip()]
        if len(items) != 1 or not items[0]["file_hash"]:
            problems.add("题图别名待核")
            return m[0]
        used.add(items[0]["asset_id"])
        return "<img:" + items[0]["file_hash"] + ">"

    body = tuple(ASSET.sub(resolve, v) for v in parts)
    for a in assets:
        if a["role"] in ("problem", "stem", "choice") and a["asset_id"] not in used:
            problems.add("另有题图附件")
    if any(r"\includegraphics" in s or r"\input{" in s for s in parts):
        problems.add("外部文件")
    return body, problems


def duplicate_class(rows):
    if any(r["guard"] for r in rows):
        return "核图或上下文"
    if len({r["type"] for r in rows}) > 1:
        return "同文题型不同"
    answers = {r["answer"] for r in rows}
    if len(answers) > 1:
        keys = [selected_letters(r["answer"]) for r in rows]
        if rows[0]["type"] in (1, 2) and all(keys) and len({frozenset(k) for k in keys}) > 1:
            return "同文选项答案冲突"
        if not all(keys) or rows[0]["type"] not in (1, 2):
            return "同文答案写法不同"
    if len({r["solution"] for r in rows}) > 1:
        return "同文解析不同"
    if len({r["assets"] for r in rows}) > 1:
        return "同文附件不同"
    return "正文解答一致" if len(answers) == 1 else "仅选项答案格式不同"


def pilot_info(path):
    result = defaultdict(set)
    if path and path.is_file():
        with readonly_database_connection(path) as c:
            for q, name in c.execute("""SELECT question_id, name FROM pilot_classification
                    JOIN pilot_node USING(node_id) WHERE active=1 AND kind='knowledge'"""):
                result[q].add(name)
    return result


def run(db, out, pilot=None):
    out.mkdir(parents=True, exist_ok=True)
    started = datetime.now().isoformat(timespec="seconds")
    sources, assets, areas, pending, paper_slots = (defaultdict(list) for _ in range(5))
    equivalence, known = [], defaultdict(list)
    with readonly_database_connection(db) as c:
        c.execute("BEGIN")
        revision = c.execute("SELECT revision FROM statistics_cache_revision WHERE singleton_id=1").fetchone()[0]
        types = dict(c.execute("SELECT question_type_id,name FROM question_type"))
        vocabulary = dict(c.execute("SELECT name,knowledge_area_id FROM knowledge_area"))
        for r in c.execute("SELECT * FROM question_asset ORDER BY question_id,sort_order,asset_id"):
            assets[r["question_id"]].append(dict(r))
        for q, name, primary in c.execute("""SELECT question_id,name,is_primary FROM
                question_knowledge_area JOIN knowledge_area USING(knowledge_area_id)"""):
            areas[q].append((name, primary))
        for q, d in c.execute("""SELECT target_question_id,draft_id FROM question_import_draft
                WHERE review_status='needs_review' AND proposed_action='update'"""):
            pending[q].append(d)
        for q, p, y, name, track, n, sub, series in c.execute("""SELECT question_id,paper_id,year,
                paper_name,track,question_number,sub_number,paper_series
                FROM paper_question JOIN paper USING(paper_id) ORDER BY year,paper_id,display_order"""):
            sources[q].append(("试卷", f"{y or ''}{name} {track or ''} 第{n or '?'}{sub or ''}题", y, n, name, series))
            if text(n):
                paper_slots[p, n, sub or ""].append(q)
        for q, name, vol, page, number, kind in c.execute("""SELECT question_id,title,volume,
                page_number,exercise_number,source_code FROM book_exercise_question JOIN book USING(book_id)
                ORDER BY book_id,page_number,display_order"""):
            sources[q].append(("教材" if kind == "JC" else "教辅", f"{name}{vol or ''} P{page or '?'} {number or ''}"))
        for q, name in c.execute("SELECT question_id,name FROM topic_question JOIN topic USING(topic_id)"):
            sources[q].append(("专题", name))
        for a, b, kind, status in c.execute("""SELECT question_id_a,question_id_b,relation_type,
                review_status FROM question_equivalence"""):
            equivalence.append((a, b, kind, status))
            known[a].append((b, status))
            known[b].append((a, status))
        questions = [dict(r) for r in c.execute("""SELECT q.question_id,q.question_type_id,q.stem_tex,
                q.choices_json,q.answer_tex,q.solution_tex,q.tags_json,q.difficulty,q.note,l.detected_year,
                l.detected_source,l.detected_question_number,l.detected_chapter,l.detected_topic
                FROM question q LEFT JOIN legacy_question_map l USING(question_id) ORDER BY q.question_id""")]
        fk = list(c.execute("PRAGMA foreign_key_check"))
    pilots = pilot_info(pilot)
    records = {}
    strict, relaxed = defaultdict(list), defaultdict(list)
    problems, categories, missing, distribution = [], Counter(), [], Counter()
    mapping, figures = [], []
    touched = defaultdict(set)
    for qrow in questions:
        q = qrow["question_id"]
        stem, answer, solution = (text(qrow[k]) for k in ("stem_tex", "answer_tex", "solution_tex"))
        choices = unpack(qrow["choices_json"])
        tags = unpack(qrow["tags_json"])
        typ = qrow["question_type_id"]
        source = " / ".join(r[1] for r in sources[q])
        kind = "、".join(sorted({r[0] for r in sources[q]})) or "无关联"
        chapter = text(qrow["detected_chapter"]) or text(qrow["detected_topic"])
        primary = [n for n, flag in areas[q] if flag]
        hints = [s.strip() for s in re.split("[，,、]", chapter) if s.strip()]
        if primary:
            level = "正式主知识点"
        elif chapter in vocabulary:
            level = "章节单项同名"
        elif hints and all(s in vocabulary for s in hints):
            level = "章节多项同名"
        elif hints:
            level = "章节需映射"
        elif pilots[q]:
            level = "仅试用库有分类"
        elif tags:
            level = "仅有标签"
        else:
            level = "无分类线索"
        categories[level] += 1
        distribution[kind] += 1
        if level == "章节单项同名":
            mapping.append([q, chapter, vocabulary[chapter], source, "、".join(sorted(pilots[q])),
                            ",".join(pending[q]), stem[:90]])

        def flag(group, detail):
            problems.append([q, group, detail, source, ",".join(pending[q]), stem[:100]])
            touched[q].add(group)

        if not stem:
            flag("结构", "题干空")
        if re.search(r"\\begin\{(?:solutions?|answer)\}", stem):
            flag("结构", "题干含解答环境")
        if choices is None or tags is None:
            flag("结构", "选项或标签 JSON 格式异常")
        choices = choices or []
        if typ not in types:
            flag("题型", "无对应题型")
        if typ in (1, 2):
            letters = selected_letters(answer)
            if len(choices) < 2:
                flag("题型", "选择题缺结构化选项")
            elif any(not s for s in choices) or len(set(choices)) != len(choices):
                flag("选项", "选项为空或重复")
            if choices and letters:
                if len(set(letters)) < len(letters) or any(ord(x) - 65 >= len(choices) for x in letters):
                    flag("选项", "答案重复或越界")
                elif (typ == 1) != (len(letters) == 1):
                    flag("题型", "正确选项数量与登记题型需核对")
                end = conclusion_letters(solution, len(choices))
                if end and set(end) != set(letters):
                    flag("解析", "结尾选项不一致")
            elif choices and answer:
                flag("格式", "答案有文字或特殊格式")
        elif choices:
            flag("题型", "非选择题带有独立选项")
        for key, val in [("答案", answer), ("解析", solution)]:
            if not val:
                flag("空字段", key + "字段空")
            elif HOLD.fullmatch(val):
                flag("简写", key + "写作" + val)
        if not sources[q]:
            flag("来源", "未关联试卷、教材或专题")
        papers = [s for s in sources[q] if s[0] == "试卷"]
        year, number = qrow["detected_year"], text(qrow["detected_question_number"])
        if papers and year and not any(s[2] == year for s in papers):
            flag("来源", "旧年份与所有试卷均不同")
        elif papers and number and not any(text(s[3]) == number and (not year or s[2] == year) for s in papers):
            flag("来源", "旧题号与同年试卷均不同")
        if any(not text(s[3]) for s in papers):
            flag("来源", "有试卷题号为空")
        if len(primary) > 1:
            flag("分类", "主知识点不唯一")
        if not chapter and not primary:
            missing.append([q, level, kind, source, year, "、".join(sorted(pilots[q])), stem[:140]])
        body, guard = signature([stem, *choices], assets[q])
        if guard:
            flag("图片", "、".join(sorted(guard)))
            front = set(ASSET.findall("\n".join([stem, *choices])))
            back = set(ASSET.findall(answer + "\n" + solution))
            for a in assets[q]:
                if a["role"] not in ("problem", "stem", "choice"):
                    continue
                aliases = asset_aliases(a)
                if aliases & front:
                    continue
                area = "答案或解析引用" if aliases & back else "正文未见别名"
                figures.append([q, area, a["role"], a["file_path"], source, qrow["note"][:140]])
        if CROSS.search(stem) or len(ASSET.sub("", stem)) < 12:
            guard.add("上下文或短题干")
        rec = dict(type=typ, answer=answer, solution=solution, source=source, kind=kind, stem=stem,
                   chapter=chapter, level=level, guard=guard, choices=choices, difficulty=qrow["difficulty"],
                   tags=tags or [], primary=primary, assets=tuple(sorted((a["role"],a["file_hash"]) for a in assets[q])))
        records[q] = rec
        if stem:
            strict[body].append(q)
            normalized = tuple(normalize_similarity_text(v)[0] for v in body)
            if len(normalized[0]) >= 12:
                relaxed[normalized].append((q, body))
    assert len(records) == len(questions)
    groups, candidates, cluster = [], [], defaultdict(list)
    def add_group(ids, label, prefix):
        code = prefix + hashlib.sha256("|".join(ids).encode()).hexdigest()[:12]
        for q in ids:
            r = records[q]
            cluster[q].append(code)
            candidates.append([code, label, q, types.get(r["type"]), r["source"], r["stem"], " / ".join(r["choices"]),
                               r["answer"], r["solution"][:250], "、".join(sorted(r["guard"])),
                               ",".join(pending[q]), "、".join(b + "/" + s for b, s in known[q] if b in ids)])
        groups.append([code, label, len(ids), "、".join(ids), sum(bool(pending[q]) for q in ids),
                       records[ids[0]]["stem"][:130]])
    for ids in strict.values():
        if len(ids) > 1:
            add_group(ids, duplicate_class([records[q] for q in ids]), "E")
    for members in relaxed.values():
        if len({b for q,b in members}) > 1:
            add_group([q for q,b in members], "相似文本待辨别", "N")
    for slot, ids in paper_slots.items():
        if len(ids) > 1:
            for q in ids:
                problems.append([q,"来源","同卷同题号重复占位",records[q]["source"],",".join(pending[q]),""])
                touched[q].add("来源")
    save(out, "逐题总账", ["题号","来源类别","来源定位","题型","题干开头","答案字段","解析字段","主知识点","旧章节",
        "知识点状态","试用分类","难度","标签","独立附件","待审修订","候选组","质量提示"], (
        [q,r["kind"],r["source"],types.get(r["type"]),r["stem"][:90],bool(r["answer"]),bool(r["solution"]),
         "、".join(r["primary"]),r["chapter"],r["level"],"、".join(sorted(pilots[q])),r["difficulty"],
         "、".join(r["tags"]),len(assets[q]),",".join(pending[q]),",".join(cluster[q]),"、".join(sorted(touched[q]))]
        for q,r in records.items()))
    save(out, "重复分组", ["组号","判定","记录数","题号","待审修订题数","题干开头"], groups)
    save(out, "重复对照", ["组号","判定","题号","题型","来源","题干","选项","答案","解析开头","需核图或上下文","修订","已有组内关系"], candidates)
    save(out, "质量提示", ["题号","类别","提示","来源","待审修订","题干开头"], problems)
    save(out, "无主分类及章节", ["题号","分类状态","来源类别","来源","年份","试用分类","题干开头"], missing)
    save(out, "既有同题关系", ["题号甲","题号乙","类型","审核状态"],equivalence)
    save(out, "同名知识点候选", ["题号","旧章节","候选知识点ID","来源","试用分类","待审修订","题干开头"], mapping)
    save(out, "题图用途核对", ["题号","正文引用","登记用途","路径","来源","备注开头"], figures)
    summary = dict(start=started, revision=revision, total=len(records), sources=distribution,
        formal_links={k:sum(s[0]==k for rows in sources.values() for s in rows) for k in ("试卷","教材","教辅","专题")},
        classification=categories, pilot_knowledge=sum(bool(pilots[q]) for q in records),
        difficulty=sum(r["difficulty"] is not None for r in records.values()), tags=sum(bool(r["tags"]) for r in records.values()),
        issues=Counter(r[1] for r in problems), groups=Counter(r[1] for r in groups),
        grouped_questions=sum(bool(v) for v in cluster.values()), grouped_with_pending=sum(bool(pending[q]) and bool(cluster[q]) for q in records),
        foreign_key_errors=len(fk), conflicting_slots=sum(len(ids)>1 for ids in paper_slots.values()))
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path(DEFAULT_DATABASE_PATH))
    parser.add_argument("--out", type=Path, default=ROOT / "reports/formal_ledger")
    parser.add_argument("--pilot", type=Path, help="Optional independent classification snapshot")
    args = parser.parse_args()
    print(run(args.db, args.out, args.pilot))
