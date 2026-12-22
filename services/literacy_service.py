"""Read the independent core literacy annotations without changing question tags."""

import json
from services.database_service import readonly_database_connection
from services.read_cache_service import cached_database_read

SKILLS = ("数学抽象", "逻辑推理", "数学建模", "直观想象", "数学运算", "数据分析")


def available(conn):
    return (
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='question_literacy'").fetchone()
        is not None
    )


@cached_database_read(maxsize=64)
def labels(db, ids):
    if not ids:
        return {}
    with readonly_database_connection(db) as conn:
        if not available(conn):
            return {}
        return {
            r["question_id"]: dict(r)
            for r in conn.execute(
                "SELECT * FROM question_literacy WHERE question_id IN (SELECT value FROM json_each(?))",
                (json.dumps(ids),),
            )
        }


@cached_database_read(maxsize=32)
def matching(db, skill, include_aux, status):
    if not skill and not status:
        return None
    with readonly_database_connection(db) as conn:
        if not available(conn):
            return ()
        conditions = []
        args = []
        if skill:
            conditions.append(
                "(primary_skill=? OR instr(auxiliary,?)>0)" if include_aux else "primary_skill=?"
            )
            args.extend([skill, skill] if include_aux else [skill])
        if status:
            conditions.append("status=?")
            args.append(status)
        return tuple(
            r[0]
            for r in conn.execute(
                "SELECT question_id FROM question_literacy WHERE " + " AND ".join(conditions), args
            )
        )


def combine(existing, matched):
    if matched is None:
        return existing
    if existing is None:
        return matched
    allowed = set(matched)
    return tuple(q for q in existing if q in allowed)
