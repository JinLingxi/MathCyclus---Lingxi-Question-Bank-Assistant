"""Read-only, position-aware analysis for original papers and active selections."""

import json
import re
import sqlite3
from pathlib import Path
from collections import Counter, defaultdict
from contextlib import closing

from services.database_service import readonly_database_connection
from services.read_cache_service import cached_database_read
from services import taxonomy_service as taxonomy
from services.exam_blueprint import primary
from services.exam_review_flags import exam_review_notes
from services.literacy_service import labels
from services.smart_exam_service import (
    TYPE_LABELS,
    SAME_RELATIONS,
    inspect_exam_plan,
    load_exam_rows,
    ref_question_id,
)


def _letters(value):
    plain = re.sub(r"\\(?:mathrm|text|mathbf)\b", "", value)
    text = re.sub(r"[\s$、,，.。；;（）(){}]", "", plain.upper())
    return text if re.fullmatch("[A-H]+", text) else ""


def check_question(row):
    problems = []
    stem = (row.get("stem_tex") or "").strip()
    answer = (row.get("answer_tex") or "").strip()
    solution = (row.get("solution_tex") or "").strip()
    kind = row.get("type_code")
    choice = kind in ("single_choice", "multiple_choice")
    if not stem:
        problems.append(("异常", "题干为空"))
    if not answer:
        problems.append(("异常" if choice or not solution else "提示", "独立答案栏为空"))
    if not solution:
        problems.append(("异常", "没有解答"))
    if not choice:
        return problems
    try:
        options = json.loads(row.get("choices_json") or "[]")
    except (TypeError, ValueError):
        options = None
    if not isinstance(options, list) or not all(isinstance(v, str) for v in options):
        problems.append(("异常", "选项格式无法读取"))
        return problems
    if len(options) < 2:
        problems.append(
            (
                "提示" if r"\questionasset" in stem or r"\includegraphics" in stem else "异常",
                "独立选项不足两项，核对题干或配图",
            )
        )
    seen = {}
    for i, opt in enumerate(options):
        v = opt.strip()
        if not v:
            problems.append(("异常", f"选项 {chr(65+i)} 为空"))
        elif v in seen:
            problems.append(("异常", f"选项 {seen[v]}、{chr(65+i)} 内容相同"))
        else:
            seen[v] = chr(65 + i)
    keys = _letters(answer)
    if keys:
        if len(keys) != len(set(keys)) or kind == "single_choice" and len(keys) != 1:
            problems.append(("异常", "答案字母数量与题型不符或有重复"))
        if options and any(ord(k) - 65 >= len(options) for k in keys):
            problems.append(("异常", "答案超出选项范围"))
        last = re.search(
            r"(?:故选|所以选|应选|正确答案为)[：:\s]*([$A-Ha-h、，, \t]+)[。．.！!]*\s*$", solution
        )
        if last and _letters(last[1]) and set(keys) != set(_letters(last[1])):
            problems.append(("提示", "答案与解答末尾的选项字母不一致"))
    return problems


@cached_database_read(maxsize=12)
def _formal(db, ids):
    result = {}
    for i in range(0, len(ids), 200):
        for row in load_exam_rows(db, question_ids=ids[i : i + 200]):
            result[row["question_id"]] = row
    with readonly_database_connection(db) as conn:
        pairs = conn.execute(
            """SELECT question_id_a,question_id_b,relation_type,review_status
          FROM question_equivalence WHERE review_status != 'ignored'
          AND question_id_a IN (SELECT value FROM json_each(?))
          AND question_id_b IN (SELECT value FROM json_each(?))""",
            (json.dumps(ids), json.dumps(ids)),
        ).fetchall()
    return result, [tuple(p) for p in pairs]


@cached_database_read(maxsize=16)
def _topics(db, ids):
    with closing(
        sqlite3.connect(Path(db).resolve(strict=True).as_uri() + "?mode=ro", uri=True, timeout=1)
    ) as conn:
        conn.row_factory = sqlite3.Row
        nodes = taxonomy.catalog(conn)
        grouped = defaultdict(lambda: defaultdict(dict))
        for qid, node_id in conn.execute(
            """SELECT question_id,node_id FROM taxonomy_classification
            WHERE question_id IN (SELECT value FROM json_each(?)) ORDER BY node_id""",
            (json.dumps(ids),),
        ):
            n = nodes.get(node_id)
            if n and n["active"] and n["kind"] in ("knowledge", "method"):
                grouped[qid][n["kind"]].setdefault(n["method_id"] or node_id, n["path"])
        return {q: {k: list(names.values()) for k, names in d.items()} for q, d in grouped.items()}


def analyse(db, refs, *, numbers=None, paper=False):
    # Original exam numbers belong to the paper link. Never infer its scores from current templates.
    keys = [ref_question_id(ref) for ref in refs]
    ids = tuple(sorted(set(keys) - {""}))
    by_id, pairs = _formal(db, ids) if ids else ({}, [])
    ordered = [by_id.get(q) for q in keys]
    usable = [r for r in ordered if r]
    all_present = len(usable) == len(ordered)
    report = inspect_exam_plan(db, usable, paper=paper and all_present)
    assets = {r["question_id"]: r["references"] for r in report["missing_images"]}
    notices = {}
    try:
        for message, questions in exam_review_notes(db, [{"question_id": qid} for qid in ids]).items():
            for qid in questions:
                notices[qid] = message
    except (OSError, ValueError, sqlite3.Error):
        notices = None
    try:
        topics = _topics(db, ids) if ids else {}
    except (OSError, sqlite3.Error):
        topics = None
    skills = labels(db, ids)
    items = []
    issues = []
    stems = {}
    signatures = {}
    positions = {}
    seen_numbers = set()
    previous_number = 0
    for i, (qid, row) in enumerate(zip(keys, ordered)):
        num = str(numbers[i] or "—") if numbers is not None else str(i + 1)
        loc = f"第 {num} 题"

        def add(level, message):
            issues.append(dict(level=level, number=loc, qid=qid or "本地 TeX", message=message, index=i))

        if numbers is not None:
            if num in seen_numbers:
                add("提示", "题号重复，请核对卷源或小问")
            if num == "—":
                add("提示", "没有原卷题号")
            if num.isdecimal() and len(num) < 7:
                number = int(num)
                if previous_number and number > previous_number + 1:
                    add("提示", f"题号从 {previous_number} 跳到 {number}，请核对是否漏题")
                if previous_number and number < previous_number:
                    add("提示", "原卷题号逆序，请核对卷源顺序")
                previous_number = number
            else:
                previous_number = 0
            seen_numbers.add(num)
        positions[qid] = i
        item = dict(
            number=loc,
            qid=qid,
            kind="未识别",
            chapter="未分类",
            knowledge=[],
            method=[],
            difficulty=None,
            year="未登记",
            source="未登记",
            skill="",
            status="",
            points=None,
            answered=False,
            solved=False,
            available=bool(row),
        )
        items.append(item)
        if not row:
            add(
                "异常" if qid else "提示",
                "正式库中找不到此编号" if qid else "旧 TeX 题目未关联正式编号，未检查内容",
            )
            continue
        skill = skills.get(qid, {})
        item.update(
            kind=TYPE_LABELS[row["type_code"]],
            chapter=primary(row),
            difficulty=row["difficulty"],
            year=str(row["year"] or "未登记"),
            source=row["source"] or "未登记",
            skill=skill.get("primary_skill", ""),
            status=skill.get("status", ""),
            points=report["points"][i] if report["points"] else None,
            answered=bool((row.get("answer_tex") or "").strip()),
            solved=bool((row.get("solution_tex") or "").strip()),
            **(topics or {}).get(qid, {}),
        )
        for level, message in check_question(row):
            add(level, message)
        if qid in assets:
            add("异常", "图片引用缺失：" + "、".join(assets[qid]))
        if qid in (notices or {}):
            add("提示", notices[qid])
        sig = row["exact_signature"]
        stem = row["stem_tex"].strip()
        if sig in signatures:
            add("异常", f"与{signatures[sig]}的题干、选项、题型及图片签名一致")
        elif stem and stem in stems:
            add("提示", f"与{stems[stem]}题干相同，请核对选项或图片")
        signatures.setdefault(sig, loc)
        stems.setdefault(stem, loc)
    for a, b, kind, status in pairs:
        i = max(positions[a], positions[b])
        other = items[min(positions[a], positions[b])]
        same = kind in SAME_RELATIONS and status == "approved"
        if a in by_id and b in by_id and by_id[a]["exact_signature"] == by_id[b]["exact_signature"]:
            continue
        msg = "已登记同题关系" if same else "存在关联记录，建议对照题干"
        issues.append(
            dict(
                level="异常" if same else "提示",
                number=items[i]["number"],
                qid=keys[i],
                message=f'与{other["number"]}（{other["qid"]}）{msg}',
                index=i,
            )
        )
    return dict(
        items=items,
        issues=issues,
        topics_available=topics is not None,
        notes_available=notices is not None,
        total_points=report["total_points"] if report["points"] else None,
        standard=report["standard_order"],
    )


def distribution(items, field):
    hits = Counter()
    covered = 0
    for item in items:
        val = item[field]
        if val is None or val == "" or val == []:
            continue
        covered += 1
        hits.update(val if isinstance(val, list) else [val])
    return covered, hits
