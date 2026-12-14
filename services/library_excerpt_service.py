"""Store source-page excerpts from the library and expose their citations."""

from __future__ import annotations

import hashlib
import json

from services.database_service import existing_database_connection, readonly_database_connection


def _boxes(values):
    return [
        [float(value) for value in box]
        for box in values
        if isinstance(box, (list, tuple)) and len(box) == 4
        and all(isinstance(value, (float, int)) and 0 <= value <= 1 for value in box)
        and box[0] < box[2] and box[1] < box[3]
    ]


def _validate_links(connection, topic_id, question_ids):
    if topic_id and not connection.execute("SELECT 1 FROM topic WHERE topic_id=?", (topic_id,)).fetchone():
        raise ValueError("所选专题已找不到。")
    for question_id in question_ids:
        if not connection.execute("SELECT 1 FROM question WHERE question_id=?", (question_id,)).fetchone():
            raise ValueError(f"题库中找不到 {question_id}。")


def _add_questions(connection, excerpt_id, question_ids):
    connection.executemany(
        """INSERT INTO library_excerpt_question(excerpt_id,question_id)
        VALUES (?,?) ON CONFLICT(excerpt_id,question_id) DO NOTHING""",
        ((excerpt_id, question_id) for question_id in question_ids),
    )


def save_excerpt(db_path, document_id, page_number, content, *, boxes=(), note="", topic_id=None, question_ids=()):
    content, note = content.strip(), note.strip()
    if not content:
        raise ValueError("请填写要保存的原文。")
    coordinates = json.dumps(_boxes(boxes), separators=(",", ":"))
    identity = (document_id, page_number, content, coordinates, note, topic_id)
    excerpt_id = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode("utf-8")).hexdigest()[:24]
    with existing_database_connection(db_path) as c:
        row = c.execute("SELECT page_count FROM library_document WHERE document_id=?", (document_id,)).fetchone()
        if row is None or type(page_number) is not int or not 1 <= page_number <= row["page_count"]:
            raise ValueError("摘录页码超出原 PDF 范围。")
        _validate_links(c, topic_id, question_ids)
        c.execute(
            """INSERT INTO library_excerpt(excerpt_id,document_id,page_number,content,boxes,note,topic_id)
            VALUES (?,?,?,?,?,?,?) ON CONFLICT(excerpt_id) DO NOTHING""",
            (excerpt_id, *identity),
        )
        if question_ids:
            _add_questions(c, excerpt_id, question_ids)
    return excerpt_id


def update_excerpt_details(db_path, excerpt_id, document_id, *, note, topic_id, question_ids):
    with existing_database_connection(db_path) as c:
        c.execute("BEGIN IMMEDIATE")
        _validate_links(c, topic_id, question_ids)
        changed = c.execute(
            "UPDATE library_excerpt SET note=?,topic_id=? WHERE excerpt_id=? AND document_id=?",
            (note.strip(), topic_id, excerpt_id, document_id),
        )
        if not changed.rowcount:
            raise ValueError("这条笔记已找不到。")
        c.execute("DELETE FROM library_excerpt_question WHERE excerpt_id=?", (excerpt_id,))
        _add_questions(c, excerpt_id, question_ids)


def _read_excerpts(db_path, predicate, arguments):
    with readonly_database_connection(db_path) as c:
        rows = c.execute(
            f"""SELECT e.*, d.title AS document_title, d.author AS document_author, t.name AS topic_name,
                (SELECT json_group_array(question_id)
                 FROM library_excerpt_question WHERE excerpt_id=e.excerpt_id) AS question_ids
            FROM library_excerpt e JOIN library_document d USING(document_id)
            LEFT JOIN topic t USING(topic_id)
            WHERE {predicate}
            ORDER BY d.title,e.page_number,e.created_at,e.excerpt_id""", arguments,
        )
        return [{**dict(row), "boxes": json.loads(row["boxes"]),
                 "question_ids": sorted(json.loads(row["question_ids"]))} for row in rows]


def list_document_excerpts(db_path, document_id):
    return _read_excerpts(db_path, "e.document_id=?", (document_id,))


def list_topic_excerpts(db_path, topic_id):
    return _read_excerpts(db_path, "e.topic_id=?", (topic_id,))


def get_excerpt(db_path, excerpt_id):
    rows = _read_excerpts(db_path, "e.excerpt_id=?", (excerpt_id,))
    return rows[0] if rows else None


def excerpts_markdown(title, excerpts):
    lines = [f"# {title} · 读书笔记"]
    for item in excerpts:
        lines.extend([
            "",
            f"## PDF 第 {item['page_number']} 页",
            "",
            "\n".join(f"> {line}" for line in item["content"].splitlines()),
        ])
        source = [f"《{item.get('document_title') or title}》", item.get("document_author"),
                  f"PDF 第 {item['page_number']} 页"]
        lines.extend(["", "出处　" + " · ".join(filter(None, source))])
        if item["note"]:
            lines.extend(["", f"笔记　{item['note']}"])
        if item.get("topic_name"):
            lines.extend(["", f"专题　{item['topic_name']}"])
        if item.get("question_ids"):
            lines.extend(["", "关联题目　" + "、".join(item["question_ids"])])
    return "\n".join(lines) + "\n"
