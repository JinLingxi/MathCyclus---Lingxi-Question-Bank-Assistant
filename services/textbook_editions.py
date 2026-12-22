"""Reviewable edition plans. Source questions are shared, never copied or edited."""
from __future__ import annotations

import hashlib
import json
from uuid import uuid4

from services.database_service import existing_database_connection, readonly_database_connection


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _snapshot(conn, book_id):
    book = conn.execute("SELECT * FROM book WHERE book_id=? AND source_code='JC'", (book_id,)).fetchone()
    if not book:
        raise ValueError("请指定已有教材")
    sections = [dict(r) for r in conn.execute(
        "SELECT * FROM book_section WHERE book_id=? ORDER BY section_id", (book_id,))]
    links = [dict(r) for r in conn.execute(
        "SELECT * FROM book_exercise_question WHERE book_id=? ORDER BY display_order,book_exercise_question_id",
        (book_id,))]
    return dict(book), sections, links


def plan_edition(db_path, source_id, title, edition):
    """Create an offline plan with every source occurrence pending review."""
    with readonly_database_connection(db_path) as conn:
        conn.execute("BEGIN")
        book, sections, links = _snapshot(conn, source_id)
    if not links or not title.strip() or not edition.strip() or title.strip() == book["title"]:
        raise ValueError("需要有题目的底本和独立的新版名称、版次")
    return dict(source=source_id, source_hash=_hash([book, sections, links]),
                title=title.strip(), edition=edition.strip(), target="B"+uuid4().hex,
                sections=[{k: s[k] for k in ("section_id", "parent_section_id", "title", "section_level",
                                             "page_start", "page_end", "sort_order")} for s in sections],
                items=[dict(source_link=row["book_exercise_question_id"], question_id=row["question_id"],
                            action="沿用", verified=False, section_id=row["section_id"],
                            page_number=row["page_number"], column_name=row["column_name"],
                            exercise_number=row["exercise_number"], sub_number=row["sub_number"],
                            display_order=row["display_order"],
                            source_pages=json.loads(row["source_note"] or "{}").get("source_pages", []))
                       for row in links])


def _validate(plan, links, draft):
    originals = {r["book_exercise_question_id"]: r["question_id"] for r in links}
    seen = set()
    for item in plan["items"]:
        key, qid, action = item["source_link"], item["question_id"], item["action"]
        if not draft and item["verified"] is not True:
            raise ValueError("仍有未核验的来源")
        if action == "新增":
            if key or not qid:
                raise ValueError("新增题须引用已录入的独立题号")
        else:
            if key not in originals or key in seen:
                raise ValueError("旧题关联缺失或重复")
            seen.add(key)
            if action in ("沿用", "移位", "删除"):
                if qid != originals[key]:
                    raise ValueError("替换题号须标为修订")
            elif action != "修订" or qid == originals[key] or not qid:
                raise ValueError("修订题须使用独立题号")
        if action != "删除":
            pages = item["source_pages"]
            if not isinstance(pages, list) or not pages or any(type(p) is not int or p < 1 for p in pages):
                raise ValueError("请核实 PDF 页码")
    if seen != set(originals):
        raise ValueError("不得静默遗漏旧题，请明确标为删除")


def _sections(conn, target, sections):
    pending = {row["section_id"]: row for row in sections}
    if len(pending) != len(sections) or None in pending:
        raise ValueError("章节标识重复或缺失")
    ids, paths = {None: None}, {None: []}
    while pending:
        for key, row in list(pending.items()):
            parent = row["parent_section_id"]
            if parent not in ids:
                continue
            ids[key] = "S" + uuid4().hex
            paths[key] = paths[parent] + [row["title"]]
            conn.execute("""INSERT INTO book_section
                (section_id,book_id,parent_section_id,title,section_level,page_start,page_end,sort_order)
                VALUES(?,?,?,?,?,?,?,?)""", (ids[key], target, ids[parent], row["title"], row["section_level"],
                                             row["page_start"], row["page_end"], row["sort_order"]))
            del pending[key]
        if not any(row["parent_section_id"] in ids for row in pending.values()) and pending:
            raise ValueError("章节父级不存在或循环引用")
    return ids, paths


def materialize(db_path, plan, *, draft=False):
    """Apply to a review database; only fully verified plans may be published."""
    from pathlib import Path
    from services.database_service import DEFAULT_DATABASE_PATH, resolve_database_path

    if draft and Path(DEFAULT_DATABASE_PATH).exists() and Path(resolve_database_path(db_path)).samefile(DEFAULT_DATABASE_PATH):
        raise ValueError("未核验版本只能在独立演练库生成")
    with existing_database_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        return _materialize_conn(conn, plan, draft=draft)


def _materialize_conn(conn, plan, *, draft=False, sampled=False):
    """Caller owns the transaction across all books and revisions."""
    target = plan["target"]
    if sampled:
        checked = [r for r in plan["items"] if r["action"] == "沿用" and r["verified"] is True]
        if (draft or len(checked) < 30 or not plan.get("sample_report_sha256")
                or any(r["verified"] is not True and r["action"] != "沿用" for r in plan["items"])):
            raise ValueError("本册缺少抽查记录，或修订及移位条目未完成检查")
    book, sections, links = _snapshot(conn, plan["source"])
    if not plan["title"].strip() or not plan["edition"].strip() or not plan["items"]:
        raise ValueError("版本或来源为空")
    if not draft and ("待核验" in plan["edition"] or "候选" in plan["title"]):
        raise ValueError("请确认版次并填写正式版本名称")
    if _hash([book, sections, links]) != plan["source_hash"]:
        raise ValueError("底本关联已变化，请重新核对")
    _validate(plan, links, draft or sampled)
    if conn.execute("SELECT 1 FROM book WHERE title=? AND volume=?", (plan["title"], book["volume"])).fetchone():
        raise ValueError("此版本已存在")
    conn.execute("""CREATE TABLE IF NOT EXISTS textbook_version_log(
        target TEXT PRIMARY KEY, source TEXT NOT NULL, plan TEXT NOT NULL, fingerprint TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP, reverted_at TEXT)""")
    conn.execute("""INSERT INTO book(book_id,title,publisher,edition,grade,volume,curriculum_version,description,source_code)
        VALUES(?,?,?,?,?,?,?,?,'JC')""", (target, plan["title"], book["publisher"], plan["edition"],
        book["grade"], book["volume"], book["curriculum_version"],
            ("待核验 · " if draft else "抽查通过，沿用题未逐题核验 · " if sampled else "已核验 · ") + "底本 " + plan["source"]
            + (" · " + plan["edition_note"] if plan.get("edition_note") else "")))
    ids, paths = _sections(conn, target, plan["sections"])
    original_notes = {row["book_exercise_question_id"]: json.loads(row["source_note"] or "{}") for row in links}
    for item in plan["items"]:
        if item["action"] == "删除":
            continue
        section = item["section_id"]
        note = dict(group_name=original_notes.get(item["source_link"], {}).get("group_name", ""),
                    source_pages=item["source_pages"], section_path=paths[section],
                    source_link=item["source_link"], revision_action=item["action"],
                    verified=item["verified"])
        conn.execute("""INSERT INTO book_exercise_question
            (book_exercise_question_id,book_id,section_id,question_id,page_number,column_name,
             exercise_number,sub_number,display_order,source_note) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            ("L"+uuid4().hex, target, ids[section], item["question_id"], item["page_number"],
             item["column_name"], item["exercise_number"], item["sub_number"], item["display_order"],
             json.dumps(note, ensure_ascii=False)))
    fingerprint = _hash(_snapshot(conn, target))
    conn.execute("INSERT INTO textbook_version_log(target,source,plan,fingerprint) VALUES(?,?,?,?)",
                 (target, plan["source"], json.dumps(plan, ensure_ascii=False), fingerprint))
    return target


def revert(db_path, target):
    """Undo the exact generated edition, retaining its history and all question rows."""
    with existing_database_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        record = conn.execute("SELECT * FROM textbook_version_log WHERE target=? AND reverted_at IS NULL",
                              (target,)).fetchone()
        if not record or _hash(_snapshot(conn, target)) != record["fingerprint"]:
            raise ValueError("新版不存在、已撤销或已被另行修改")
        if conn.execute("SELECT 1 FROM textbook_version_log WHERE source=? AND reverted_at IS NULL",
                        (target,)).fetchone():
            raise ValueError("已有后续版本引用本册")
        conn.execute("DELETE FROM book WHERE book_id=?", (target,))
        conn.execute("UPDATE textbook_version_log SET reverted_at=CURRENT_TIMESTAMP WHERE target=?", (target,))

