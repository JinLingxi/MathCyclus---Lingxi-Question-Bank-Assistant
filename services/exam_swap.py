"""Read-only candidate search and reversible single-slot swaps for the exam workspace."""

from __future__ import annotations

from pathlib import Path
from contextlib import closing
from dataclasses import dataclass
import random
import sqlite3

from services import exam_blueprint as bp
from services import task_ratings
from services import taxonomy_service as taxonomy
from services.database_service import DEFAULT_DATABASE_PATH, readonly_database_connection
from services.exam_analysis import check_question
from services.exam_review_flags import exam_review_notes
from services.question_db_service import QuestionListFilters
from services.read_cache_service import cached_database_read
from services.smart_exam_service import (
    SAME_RELATIONS,
    ensure_plan_current,
    inspect_exam_plan,
    load_exam_rows,
    question_ref,
    ref_question_id,
)


@dataclass(frozen=True)
class Rules:
    match: str = "同主板块"
    source: str = ""
    difficulty: str = "不限难度"
    unused: bool = False
    trial: bool = False


@cached_database_read(maxsize=2)
def topic_index(path):
    # Compare canonical identifiers, including separate placements of the same method.
    with closing(
        sqlite3.connect(Path(path).resolve(strict=True).as_uri() + "?mode=ro", uri=True, timeout=1)
    ) as conn:
        conn.row_factory = sqlite3.Row
        nodes = taxonomy.catalog(conn)
        result = {}
        for qid, node in conn.execute("SELECT question_id,node_id FROM taxonomy_classification"):
            n = nodes.get(node)
            if n and n["active"] and n["kind"] in ("knowledge", "method"):
                result.setdefault(qid, {}).setdefault(n["kind"], set()).add(n["method_id"] or node)
        return result


def topics(db=DEFAULT_DATABASE_PATH):
    try:
        return topic_index(db)
    except (OSError, sqlite3.Error):
        return {}


def groups(db):
    parent = {}

    def find(qid):
        while qid in parent:
            qid = parent[qid]
        return qid

    with readonly_database_connection(db) as conn:
        for a, b, kind in conn.execute(
            "SELECT question_id_a,question_id_b,relation_type FROM question_equivalence WHERE review_status='approved'"
        ):
            if kind in SAME_RELATIONS and find(a) != find(b):
                parent[find(a)] = find(b)
    return find


def matches(row, original, rules, tags):
    if row["question_type_id"] != original["question_type_id"]:
        return False
    if rules.unused and row["usage_count"]:
        return False
    if rules.match == "同主板块" and bp.primary(row) != bp.primary(original):
        return False
    if rules.match in ("同知识点", "同方法"):
        key = "method" if rules.match == "同方法" else "knowledge"
        own = tags.get(original["question_id"], {}).get(key, set())
        if not own.intersection(tags.get(row["question_id"], {}).get(key, set())):
            return False
    field = "trial_stars" if rules.trial else "difficulty"
    return grade_match(original.get(field), row.get(field), rules.difficulty)


def grade_match(a, b, level):
    if level == "不限难度":
        return True
    if b is None:
        return False
    if level.endswith("星"):
        return b == int(level[:-1])
    if a is None:
        return False
    return {"更简单": b < a, "更难": b > a, "相同难度": a == b}[level]


def options(db, selected, index, rules, *, excluded=(), seed=0, limit=8):
    origin = selected[index]
    tags = topics(db) if rules.match in ("同知识点", "同方法") else {}
    filters = QuestionListFilters(question_type_id=origin["question_type_id"], paper_series=rules.source)
    find = groups(db)
    blocked = {find(r["question_id"]) for r in selected} | {find(q) for q in excluded}
    stems = {r["stem_tex"].strip() for r in selected}
    signatures = {r["exact_signature"] for r in selected}
    subject = bp.primary(origin)
    # Narrow the set using metadata, never relax a selected constraint.
    eligible = []
    tag_kind = {"同知识点": "knowledge", "同方法": "method"}.get(rules.match)
    origin_tags = tags.get(origin["question_id"], {}).get(tag_kind, set())
    difficulty = rules.difficulty
    estimates = {}
    if rules.trial:
        estimates = task_ratings.grades(db)
        origin = dict(origin, trial_stars=estimates.get(origin["question_id"]))
    with readonly_database_connection(db) as conn:
        allowed = None
        if (difficulty != "不限难度" and not rules.trial) or rules.unused:
            criteria = ["question_type_id IS ?"]
            params = [origin["question_type_id"]]
            if rules.unused:
                criteria.append("coalesce(usage_count,0)=0")
            if difficulty != "不限难度" and not rules.trial:
                op = {"更简单": "<", "更难": ">", "相同难度": "="}.get(difficulty, "=")
                criteria.append("difficulty " + op + " ?")
                params.append(int(difficulty[:-1]) if difficulty.endswith("星") else origin["difficulty"])
            allowed = {
                r[0]
                for r in conn.execute(
                    "SELECT question_id FROM question WHERE " + " AND ".join(criteria), params
                )
            }
    for qid, area, code in bp.candidates(db, filters):
        if (
            code != origin["type_code"]
            or find(qid) in blocked
            or (allowed is not None and qid not in allowed)
        ):
            continue
        if rules.match == "同主板块" and area != subject:
            continue
        if tag_kind and not origin_tags.intersection(tags.get(qid, {}).get(tag_kind, set())):
            continue
        if rules.trial and (
            qid not in estimates or not grade_match(origin["trial_stars"], estimates[qid], difficulty)
        ):
            continue
        eligible.append(qid)
    rng = random.Random(seed)
    rng.shuffle(eligible)
    field = "trial_stars" if rules.trial else "difficulty"
    found = []
    for start in range(0, len(eligible), 32):
        batch = load_exam_rows(db, question_ids=eligible[start : start + 32])
        if rules.trial:
            for item in batch:
                item["trial_stars"] = estimates[item["question_id"]]
        rng.shuffle(batch)
        batch.sort(
            key=lambda r: (
                bp.primary(r) != subject,
                (abs(r[field] - origin[field]) if r[field] is not None and origin[field] is not None else 9),
                r["usage_count"] or 0,
            )
        )
        flagged = exam_review_notes(db, batch)
        doubtful = {q for ids in flagged.values() for q in ids}
        for row in batch:
            qid = row["question_id"]
            if (
                qid in doubtful
                or find(qid) in blocked
                or row["stem_tex"].strip() in stems
                or row["exact_signature"] in signatures
            ):
                continue
            if not matches(row, origin, rules, tags):
                continue
            if check_question(row) or inspect_exam_plan(db, [row], paper=False)["missing_images"]:
                continue
            found.append(row)
            stems.add(row["stem_tex"].strip())
            signatures.add(row["exact_signature"])
            blocked.add(find(qid))
            if len(found) >= limit:
                return found
    return found


def slot_ref(block):
    return block.get("selection_ref") or block["path"]


def signature(state):
    return (
        tuple(state.get("exam_selected_qs", [])),
        tuple(
            (b.get("id"), slot_ref(b) if b["type"] == "question" else b["type"])
            for b in state.get("exam_blocks", [])
        ),
    )


def exchange(state, old, new):
    # Replace the reference in both representations. The basket and typesetting
    # workspace may have different orders. Keep block IDs, scores and headings.
    refs = list(state.get("exam_selected_qs", []))
    blocks = list(state.get("exam_blocks", []))
    positions = [i for i, b in enumerate(blocks) if b["type"] == "question" and slot_ref(b) == old]
    if (
        refs.count(old) != 1
        or new in refs
        or len(positions) > 1
        or any(b["type"] == "question" and slot_ref(b) == new for b in blocks)
    ):
        raise ValueError("选题已变化，请重新打开换题窗口。")
    if state.get("exam_mode_stage") == "typesetting" and len(positions) != 1:
        raise ValueError("该题已不在当前排版中。")
    refs[refs.index(old)] = new
    for i in positions:
        block = dict(blocks[i], selection_ref=new, path=new, question_id=ref_question_id(new))
        block.pop("question_type_code", None)
        blocks[i] = block
    state.update(exam_selected_qs=refs, exam_blocks=blocks, exam_expanded_q=new, ai_exam_modified=True)
    for key in ("bp_preview", "smart_exam_plan", "smart_exam_draft_to_restore"):
        state.pop(key, None)


def replace(state, db, expected, selected, index, candidate, rules):
    if signature(state) != expected:
        raise ValueError("试题篮或排版已变化，请重新选择。")
    original = selected[index]
    qid = candidate["question_id"]
    if rules.trial:
        estimates = task_ratings.grades(db)
        original = dict(original, trial_stars=estimates.get(original["question_id"]))
        if qid not in estimates or estimates[qid] != candidate.get("trial_stars"):
            raise ValueError("候选试标已变化，请重新选择。")
    if not matches(candidate, original, rules, topics(db) if rules.match in ("同方法", "同知识点") else {}):
        raise ValueError("候选题不再符合当前条件。")
    # Only check relationships involving the replacement. Existing pairs may be
    # intentional (e.g. a comparison worksheet) and must not prevent a swap.
    ensure_plan_current(db, [original, candidate])
    find = groups(db)
    if any(find(r["question_id"]) == find(qid) for r in selected):
        raise ValueError("候选题与已有题目相同，请重新选择。")
    if rules.source:
        filters = QuestionListFilters(
            question_type_id=original["question_type_id"], paper_series=rules.source
        )
        if not any(key == qid for key, _, _ in bp.candidates(db, filters)):
            raise ValueError("候选来源发生变化，请重新选择。")
    if any(
        candidate["exact_signature"] == r["exact_signature"]
        or candidate["stem_tex"].strip() == r["stem_tex"].strip()
        for r in selected
    ):
        raise ValueError("候选题与卷内题干重复。")
    if rules.unused:
        with readonly_database_connection(db) as conn:
            if conn.execute("SELECT usage_count FROM question WHERE question_id=?", (qid,)).fetchone()[0]:
                raise ValueError("候选题已有使用记录，请重新选择。")
    if (
        check_question(candidate)
        or exam_review_notes(db, [candidate])
        or inspect_exam_plan(db, [candidate], paper=False)["missing_images"]
    ):
        raise ValueError("候选题未通过质量检查，请换一题。")
    old, new = question_ref(original["question_id"]), question_ref(qid)
    exchange(state, old, new)
    state["exam_swap_undo"] = (signature(state), new, old)


def undo(state):
    entry = state.get("exam_swap_undo")
    if not entry or entry[0] != signature(state):
        raise ValueError("题序或选题已变化，无法撤销上次换题。")
    exchange(state, entry[1], entry[2])
    state.pop("exam_swap_undo", None)
