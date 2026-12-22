"""Read-only catalogue and paper-to-workspace conversion."""

import uuid
from collections import Counter
from services.database_service import readonly_database_connection
from services.read_cache_service import cached_database_read
from services.smart_exam_service import question_ref
from services.exam_draft_service import capture_exam_workspace

SERIES = dict(G="高考", M="模拟", JS="竞赛", QJ="强基等", XK="学考", XS="线上联考", W="外国题")


def numbering(rows):
    values = [str(r["question_number"] or "").strip() for r in rows]
    if not values:
        return "未关联"
    if len(values) == 1:
        return "仅收录 1 题"
    if not all(v.isdecimal() and len(v) <= 6 for v in values):
        return "特殊题号"
    nums = [int(v) for v in values]
    if len(set(nums)) != len(nums):
        return "题号重复"
    if sorted(nums) != list(range(1, len(nums) + 1)):
        return "题号有缺口"
    return "题号连续" if nums == sorted(nums) else "题序待核"


@cached_database_read(maxsize=3)
def catalogue(db):
    with readonly_database_connection(db) as conn:
        papers = [
            dict(r)
            for r in conn.execute(
                """
          SELECT paper_id, year, paper_name, source_name, paper_series, track
          FROM paper WHERE paper_series NOT IN ('JY','JC','JF','BK')
          ORDER BY year DESC, paper_series, paper_name, track, paper_id"""
            )
        ]
        grouped = {}
        for r in conn.execute(
            """
          SELECT paper_id, question_number, length(trim(solution_tex))>0 AS solved
          FROM paper_question JOIN question USING(question_id)
          ORDER BY paper_id,display_order,question_number,sub_number,question_id"""
        ):
            grouped.setdefault(r["paper_id"], []).append(r)
    for p in papers:
        rows = grouped.get(p["paper_id"], [])
        p.update(count=len(rows), solved=sum(bool(r["solved"]) for r in rows), status=numbering(rows))
    return papers


@cached_database_read(maxsize=24)
def paper_rows(db, paper_id):
    with readonly_database_connection(db) as conn:
        return [
            dict(r)
            for r in conn.execute(
                """
          SELECT pq.question_id, pq.question_number, pq.sub_number, q.difficulty,
                 coalesce(t.name,'其他') AS kind, l.detected_chapter AS chapter,
                 length(q.stem_tex)+length(q.choices_json) AS size,
                 length(trim(q.solution_tex))>0 AS solved,
                 length(trim(q.answer_tex))>0 AS answered
          FROM paper_question pq JOIN question q USING(question_id)
          LEFT JOIN question_type t USING(question_type_id)
          LEFT JOIN legacy_question_map l USING(question_id)
          WHERE pq.paper_id=? ORDER BY pq.display_order,pq.question_number,pq.sub_number,pq.question_id
        """,
                (paper_id,),
            )
        ]


def paper_workspace(rows):
    refs = [question_ref(r["question_id"]) for r in rows]
    if not refs or not all(refs) or len(refs) != len(set(refs)):
        raise ValueError("卷内存在空题目或重复编号，请先核对题目。")
    blocks = [dict(type="question", id=str(uuid.uuid4()), path=r, selection_ref=r) for r in refs]
    return capture_exam_workspace(
        dict(
            exam_theme="试卷类模板",
            exam_mode_stage="typesetting",
            exam_selection_source="SQLite 试用题库",
            exam_selected_qs=refs,
            exam_blocks=blocks,
            exam_q_count_input=len(refs),
        )
    )
