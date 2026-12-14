"""Read-only, version-specific review notes for exam editors."""

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from services.database_service import readonly_database_connection
from services.smart_exam_service import ref_question_id


def revision_key(row):
    values = [row["question_type_id"], row["stem_tex"], json.loads(row["choices_json"] or "[]"),
              row["answer_tex"], row["solution_tex"]]
    normalized = [v.strip().replace("\r\n", "\n") if isinstance(v, str) else v for v in values]
    return hashlib.sha256(json.dumps(normalized, ensure_ascii=False).encode()).hexdigest()


@lru_cache(maxsize=1)
def _rules():
    path = Path(__file__).resolve().parents[1] / "templates" / "exam_review_flags.json"
    return json.loads(path.read_text(encoding="utf-8"))


def exam_review_notes(db_path, blocks):
    """Group matching IDs in paper order. Legacy TeX paths have no SQLite revision."""
    ids = dict.fromkeys(block.get("question_id") or ref_question_id(
        block.get("selection_ref") or block.get("path", "")) for block in blocks)
    if not any(ids):
        return {}
    rules = _rules()
    selected = [qid for qid in ids if qid in rules]
    if not selected:
        return {}
    marks = ",".join("?" for _ in selected)
    with readonly_database_connection(db_path) as conn:
        # Advisory checks should not stall the editor behind a busy writer.
        conn.execute("PRAGMA busy_timeout = 250")
        rows = conn.execute(
            "SELECT question_id,question_type_id,stem_tex,choices_json,answer_tex,solution_tex "
            f"FROM question WHERE question_id IN ({marks})", selected)
        keys = {row["question_id"]: revision_key(row) for row in rows}
    notes = {}
    for qid in selected:
        rule = rules[qid]
        if keys.get(qid) in rule["versions"]:
            notes.setdefault(rule["note"], []).append(qid)
    return notes
