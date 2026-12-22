"""Optional task estimates, deliberately independent from original difficulty ratings."""

import json
from services.database_service import readonly_database_connection
from services.read_cache_service import cached_database_read

FIELDS = {
    "stars": "试标星级",
    "thinking": "思维要求",
    "calculation": "运算要求",
    "integration": "知识综合",
    "information": "信息处理",
}


def available(c):
    return (
        c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='question_task_rating'").fetchone()
        is not None
    )


@cached_database_read(maxsize=24)
def read(db, ids):
    if not ids:
        return {}
    with readonly_database_connection(db) as c:
        if not available(c):
            return {}
        return {
            r["question_id"]: dict(r)
            for r in c.execute(
                "SELECT * FROM question_task_rating WHERE question_id IN (SELECT value FROM json_each(?))",
                (json.dumps(ids),),
            )
        }


@cached_database_read(maxsize=40)
def matching(db, values, scope):
    if not any(values) and not scope:
        return None
    clauses = []
    params = []
    for key, value in zip(FIELDS, values):
        if value:
            clauses.append(key + "=?")
            params.append(int(value))
    if scope == "只看存疑":
        clauses.append("caution<>''")
    elif scope != "含存疑":
        clauses.append("caution=''")
    if scope in ("样题试标", "模型初标", "模拟题初标", "教材初标", "甲种本初标", "教辅初标"):
        clauses.append("origin=?")
        params.append(scope)
    with readonly_database_connection(db) as c:
        if not available(c):
            return ()
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        return tuple(r[0] for r in c.execute("SELECT question_id FROM question_task_rating" + where, params))


@cached_database_read(maxsize=3)
def grades(db):
    with readonly_database_connection(db) as c:
        if not available(c):
            return {}
        return dict(c.execute("SELECT question_id,stars FROM question_task_rating WHERE caution=''"))
