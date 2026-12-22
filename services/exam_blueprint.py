"""Optional exam blueprint: one primary area and one question type per slot."""

import json
import random
from itertools import permutations
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from services.database_service import BASE_DIR, readonly_database_connection
from services.question_db_service import _build_where
from services.read_cache_service import cached_database_read
from services.smart_exam_service import (
    TYPE_LABELS,
    STANDARD_EXAM_TYPE_ORDER,
    OBJECTIVE_EXAM_POINTS,
    SAME_RELATIONS,
    exam_solution_points,
    load_exam_rows,
    ref_question_id,
)

PATH = Path(BASE_DIR) / "data" / "exam_blueprints.sqlite3"
ANY = "不限板块"
TYPES = tuple(TYPE_LABELS)
PRESETS = {
    "新高考结构示例 · 19 题": [
        ("集合", 1, 0, 0, 0, 0, 5),
        ("复数", 1, 0, 0, 0, 0, 5),
        ("向量", 1, 0, 0, 0, 0, 5),
        ("三角函数", 1, 0, 1, 1, 0, 23),
        ("立体几何", 1, 1, 0, 1, 0, 26),
        ("数列", 1, 0, 1, 1, 0, 25),
        ("概率", 1, 1, 0, 0, 0, 11),
        ("圆锥曲线", 1, 0, 0, 1, 0, 22),
        ("导数", 0, 1, 1, 1, 0, 28),
    ],
    "只限题型 · 19 题": [(ANY, 8, 3, 3, 5, 0, 150)],
    "函数与导数 · 10 题": [("函数", 3, 1, 1, 1, 0, 38), ("导数", 1, 0, 1, 2, 0, 34)],
    "课堂小测 · 6 题": [(ANY, 3, 0, 2, 1, 0, 37)],
    "自定义": [(ANY, 0, 0, 0, 0, 0, 0)],
}


def normalize(rows):
    result = []
    seen = set()
    for row in rows:
        area = str(row[0] or "").strip()
        if not area:
            if not any(row[1:]):
                continue
            raise ValueError("请为每行选择知识板块。")
        if area in seen:
            raise ValueError(f"「{area}」出现了两次，请合并这两行。")
        seen.add(area)
        if len(row) != 7 or any(
            not isinstance(n, (int, float)) or not 0 <= n <= 9999 or int(n) != n for n in row[1:]
        ):
            raise ValueError("题量与目标分须为非负整数。")
        if sum(row[1:6]) == 0 and row[6]:
            raise ValueError(f"「{area}」设置了分值，请先填写题量。")
        if sum(row[1:6]):
            result.append([area, *map(int, row[1:])])
    if not 1 <= sum(sum(r[1:6]) for r in result) <= 200:
        raise ValueError("请设置 1 至 200 道题。")
    return result


def saved(path=PATH):
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        return {n: json.loads(v) for n, v in conn.execute("SELECT name, body FROM blueprint ORDER BY name")}


def write(name, rows, *, previous=None, path=PATH):
    name = name.strip()
    if not name or len(name) > 60 or name in PRESETS or name == "本次已启用":
        raise ValueError("请另取一个 1 至 60 字的方案名。")
    body = json.dumps(normalize(rows), ensure_ascii=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        con.execute("CREATE TABLE IF NOT EXISTS blueprint(name TEXT PRIMARY KEY, body TEXT NOT NULL)")
        row = con.execute("SELECT body FROM blueprint WHERE name=?", (name,)).fetchone()
        if (json.loads(row[0]) if row else None) != previous:
            raise ValueError("同名方案已存在或已在其他窗口修改，请重新选择或另存。")
        con.execute(
            "INSERT INTO blueprint VALUES(?,?) ON CONFLICT(name) DO UPDATE SET body=excluded.body",
            (name, body),
        )


def remove(name, previous, *, path=PATH):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True)) as con, con:
        if not con.execute(
            "DELETE FROM blueprint WHERE name=? AND body=?", (name, json.dumps(previous, ensure_ascii=False))
        ).rowcount:
            raise ValueError("方案已变化，请重新选择。")


def area_of(name):
    return (name or "").replace(",", "，").split("，")[0].strip() or "未分类"


@cached_database_read(maxsize=3)
def areas(db):
    with readonly_database_connection(db) as conn:
        return sorted(
            {
                area_of(r[0])
                for r in conn.execute(
                    "SELECT DISTINCT detected_chapter FROM legacy_question_map UNION SELECT name FROM knowledge_area"
                )
            }
        )


def primary(row):
    return area_of(next(iter(row.get("primary_knowledge") or []), row.get("detected_chapter")))


def targets(plan):
    return {(r[0], code): n for r in plan for code, n in zip(TYPES, r[1:6]) if n}


def summarize(plan, rows):
    need = targets(plan)
    counts = Counter()
    scores = Counter()
    order = [r["type_code"] for r in rows]
    standard = order == STANDARD_EXAM_TYPE_ORDER
    # Match specific cells first. A wildcard can absorb excess questions.
    for pos, row in enumerate(rows, 1):
        code = row["type_code"]
        cell = primary(row), code
        if counts[cell] >= need.get(cell, 0) and (ANY, code) in need:
            cell = (ANY, code)
        counts[cell] += 1
        scores[cell[0]] += OBJECTIVE_EXAM_POINTS.get(code, exam_solution_points(pos, standard_order=standard))
    missing = Counter(need) - counts
    excess = counts - Counter(need)
    return dict(counts=counts, scores=scores, missing=missing, excess=excess, standard=standard)


@cached_database_read(maxsize=8)
def selection(db, refs):
    if len(refs) > 200:
        raise ValueError("细目表最多支持 200 道题。")
    ids = [ref_question_id(ref) for ref in refs]
    if not all(ids):
        raise ValueError("试题篮里有未关联正式编号的题，暂时无法按板块核对。")
    mapped = {r["question_id"]: r for r in load_exam_rows(db, question_ids=ids)} if ids else {}
    if len(mapped) != len(ids):
        raise ValueError("试题篮含重复或失效的编号，请先检查。")
    return [mapped[i] for i in ids]


@cached_database_read(maxsize=8)
def candidates(db, filters):
    sql, args = _build_where(filters)
    with readonly_database_connection(db) as conn:
        override = {}
        for qid, name in conn.execute(
            """SELECT question_id,name FROM question_knowledge_area
            JOIN knowledge_area USING(knowledge_area_id) WHERE is_primary=1 ORDER BY name"""
        ):
            override.setdefault(qid, name)
        entries = conn.execute(
            """SELECT q.question_id,l.detected_chapter,qt.code
          FROM question q LEFT JOIN legacy_question_map l ON q.question_id=l.question_id
          LEFT JOIN question_type qt ON qt.question_type_id=q.question_type_id """
            + sql,
            args,
        )
        return [
            (qid, area_of(override.get(qid, chapter)), t if t in TYPES else "other")
            for qid, chapter, t in entries
        ]


def fill(db, filters, plan, current):
    remaining = summarize(plan, current)["missing"].copy()
    grouped = defaultdict(list)
    for qid, area, code in candidates(db, filters):
        if (area, code) in remaining:
            grouped[area, code].append(qid)
        if (ANY, code) in remaining:
            grouped[ANY, code].append(qid)
    parent = {}

    def find(q):
        while q in parent:
            q = parent[q]
        return q

    with readonly_database_connection(db) as conn:
        for a, b, kind in conn.execute(
            "SELECT question_id_a,question_id_b,relation_type FROM question_equivalence WHERE review_status='approved'"
        ):
            if kind in SAME_RELATIONS and find(a) != find(b):
                parent[find(a)] = find(b)
    used = {find(r["question_id"]) for r in current}
    signatures = {r["exact_signature"] for r in current}
    if len(used) != len(current) or len(signatures) != len(current):
        raise ValueError("已有选题中存在同题，先核对后再补题。")
    result = list(current)
    # Only fetch full TeX for a small batch at a time. Keep searching after deduplication.
    for cell in sorted(remaining, key=lambda c: c[0] == ANY):
        options = grouped[cell]
        random.shuffle(options)
        batch_size = min(200, max(8, remaining[cell] * 2))
        while options and remaining[cell]:
            ids = options[:batch_size]
            del options[:batch_size]
            batch = load_exam_rows(db, question_ids=ids)
            random.shuffle(batch)
            for row in batch:
                group = find(row["question_id"])
                if group in used or row["exact_signature"] in signatures:
                    continue
                if row["type_code"] != cell[1] or cell[0] not in (ANY, primary(row)):
                    continue
                result.append(row)
                used.add(group)
                signatures.add(row["exact_signature"])
                remaining[cell] -= 1
                if not remaining[cell]:
                    break
    result.sort(key=lambda r: TYPES.index(r["type_code"]))
    if [r["type_code"] for r in result] == STANDARD_EXAM_TYPE_ORDER and any(r[6] for r in plan):
        # Standard scores depend on question position. Search only the five
        # solution slots, keeping the other questions in their existing order.
        def deviation(order):
            scores = summarize(plan, result[:14] + list(order))["scores"]
            return sum(abs(scores[row[0]] - row[6]) for row in plan if row[6])

        result[14:] = min(permutations(result[14:]), key=deviation)
    return result
