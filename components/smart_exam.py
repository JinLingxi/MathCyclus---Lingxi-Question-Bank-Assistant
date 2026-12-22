"""Candidate inspection before committing an initial exam to the session basket."""
import hashlib
import json
from collections import Counter
from dataclasses import asdict, replace

import streamlit as st

from services.database_service import DEFAULT_DATABASE_PATH, database_change_token
from services.knowledge_service import list_knowledge_areas
from services.question_db_service import QuestionListFilters
from services.smart_exam_service import (CandidateOptions, TYPE_LABELS, build_candidate_pool,
    plan_selection, replace_plan_question, inspect_exam_plan, ensure_plan_current, load_exam_rows, ref_question_id, question_ref)
from services.exam_selection_service import expand_selected_subjects
from utils.core_config import book_source_code


def inherited_filters(state):
    def text(key):
        value = str(state.get(key) or "")
        return "" if value.startswith("全部") else value
    def number(key):
        value = state.get(key)
        return int(value) if str(value).isdigit() else None
    source_kind = text("db_browse_source_kind")
    scope = (
        dict(book_title=text("db_browse_book_title"), book_id=text("db_browse_book_id"),
             book_section_id=text("db_browse_book_section_id"))
        if book_source_code(source_kind) else
        dict(year=number("db_browse_year"), paper_series=text("db_browse_paper_series"),
             source=text("db_browse_source"), question_number=text("db_browse_source_question_number"))
    )
    return QuestionListFilters(keyword=str(state.get("db_browse_keyword") or ""),
        chapter=text("db_browse_chapter"), source_kind=source_kind, **scope,
        question_type_id=number("db_browse_type_id"), difficulty=number("db_browse_difficulty"))


def render(theme, target_count, *, preview_question, sync_blocks, polish_intent, selection_filters=None):
    from html import escape
    from utils.smart_exam_layout import SMART_EXAM_CSS

    db = DEFAULT_DATABASE_PATH
    current_refs = list(st.session_state.get("exam_selected_qs", []))
    paper = "试卷" in str(theme)
    st.markdown(SMART_EXAM_CSS, unsafe_allow_html=True)
    presets = {"不限": ((0, 6), 3.0), "基础为主": ((0, 2), 1.5),
               "适中为主": ((2, 4), 3.0), "提升为主": ((4, 6), 5.0)}

    def apply_preset():
        selected = st.session_state["smart_exam_difficulty_preset"]
        if selected in presets:
            bounds, goal = presets[selected]
            st.session_state["smart_exam_range"] = bounds
            st.session_state["smart_exam_difficulty"] = goal

    def use_custom_range():
        st.session_state["smart_exam_difficulty_preset"] = "自定义范围"

    def reshuffle():
        st.session_state["smart_exam_seed"] = (int(st.session_state.get("smart_exam_seed", 42)) + 1) % 1000000
        request_plan()

    def request_plan():
        st.session_state["smart_exam_generate_requested"] = True

    def toggle_lock(question_id):
        locked = st.session_state["smart_exam_plan"]["locked"]
        if question_id in locked:
            locked.remove(question_id)
        else:
            locked.append(question_id)

    def toggle_preview(question_id):
        key = "smart_exam_plan_preview"
        st.session_state[key] = "" if st.session_state.get(key) == question_id else question_id

    def request_replacement(index):
        st.session_state["smart_exam_replace_index"] = index

    def sync_target_count():
        value = int(st.session_state["smart_exam_target_count"])
        st.session_state["exam_q_count_input"] = value
        st.session_state["_count_widget"] = value

    if "smart_exam_difficulty_preset" not in st.session_state:
        st.session_state["smart_exam_difficulty_preset"] = (
            "不限" if tuple(st.session_state.get("smart_exam_range", (0, 6))) == (0, 6) else "自定义范围")

    with st.container(border=True):
        st.markdown('<span class="mc-smart-exam-root"></span>', unsafe_allow_html=True)
        header = st.empty()
        available = [r["name"] for r in list_knowledge_areas(db)]
        quota_mode = st.session_state.get("smart_exam_use_quotas", paper)
        common_columns = st.columns([2, 1], gap="medium") if quota_mode else st.columns([2, 1, .8], gap="medium")
        col_subjects, col_difficulty = common_columns[:2]
        with col_subjects:
            subjects = st.multiselect("知识板块", ["高考范围"] + available,
                placeholder="选择板块，留空表示全部", key="smart_exam_subjects")
        with col_difficulty:
            preset = st.selectbox("难度偏好", list(presets) + ["自定义范围"],
                key="smart_exam_difficulty_preset", on_change=apply_preset)
        if not quota_mode:
            with common_columns[2]:
                target_count = st.number_input("目标题数", min_value=1, value=int(target_count),
                    key="smart_exam_target_count", on_change=sync_target_count)
        inherit = st.checkbox("沿用左侧当前筛选", value=True, key="smart_exam_inherit")
        filters = QuestionListFilters()
        if inherit:
            filters = (replace(selection_filters, offset=0, limit=20) if selection_filters is not None
                       else inherited_filters(st.session_state))
        active = {k: v for k, v in asdict(filters).items()
                  if k not in {"offset", "limit", "question_ids", "chapter_variants"} and v not in ("", None)}
        if filters.chapter_variants:
            active["chapter"] = " / ".join(filters.chapter_variants)
        if filters.question_ids is not None:
            active["知识方法与核心素养"] = f"标签命中 {len(filters.question_ids)} 题"
        elif not inherit and selection_filters is not None and selection_filters.question_ids is not None:
            st.caption("未沿用左侧筛选，智能组卷不受所选标签限制。")
        labels = {"keyword":"关键词", "year":"年份", "chapter":"板块", "source_kind":"来源类型",
                  "paper_series":"卷别", "source":"试卷来源", "question_number":"题号",
                  "question_type_id":"题型编号", "difficulty":"难度"}
        if active:
            st.caption("当前筛选：" + "；".join(f"{labels.get(k,k)}：{v}" for k, v in active.items()))
        if current_refs:
            operation = st.radio("已有选题", ["补足当前试题篮", "重新生成整套"],
                format_func=lambda value: "保留手选并补足" if value == "补足当前试题篮" else "重新生成整套",
                key="smart_exam_operation", horizontal=True)
            replace_confirmed = operation != "重新生成整套" or st.checkbox(
                f"确认替换当前 {len(current_refs)} 道手选题", key="smart_exam_confirm_replace")
        else:
            operation, replace_confirmed = "补足当前试题篮", True
        quotas_on = st.checkbox("指定题型数量", value=paper, key="smart_exam_use_quotas",
            help="可分别设置单选、多选、填空和解答题数量；不勾选时使用页面上方的总题量。")
        quotas = None
        if quotas_on:
            quotas = {}
            defaults = {"single_choice": 8, "multiple_choice": 3, "fill_blank": 3, "solution": 5, "other": 0} if paper else {
                "single_choice": int(target_count), "multiple_choice": 0, "fill_blank": 0, "solution": 0, "other": 0}
            for code, col in zip(TYPE_LABELS, st.columns(5)):
                with col:
                    quotas[code] = int(st.number_input(TYPE_LABELS[code], 0, 200, defaults[code], key="smart_exam_quota_" + code))
            requested = sum(quotas.values())
            st.caption(f"本次目标 {requested} 题，以以上题型配额为准。")
        else:
            requested = int(target_count)
        with st.expander("补充选题想法（选填）"):
            intent = st.text_area("组卷意图（用于排序）", key="smart_exam_intent",
                placeholder="例如：侧重函数与导数，适合作为巩固练习。", height=80, label_visibility="collapsed")
            st.caption("文字帮助排序；题型数量、年份等必须满足的条件，请通过筛选项设置。")
            if st.button("AI 润色想法", key="smart_exam_polish"):
                if intent.strip():
                    result = polish_intent(intent)
                    if result.startswith("❌"):
                        st.error(result)
                    else:
                        st.session_state["smart_exam_polished"] = result
                else:
                    st.info("请先填写选题想法。")
            if st.session_state.get("smart_exam_polished"):
                st.write(st.session_state["smart_exam_polished"])
                def adopt():
                    st.session_state["smart_exam_intent"] = st.session_state["smart_exam_polished"]
                st.button("采用润色建议", key="smart_exam_adopt", on_click=adopt)
        with st.expander("高级设置", expanded=preset == "自定义范围"):
            unknown = st.checkbox("包含未标注难度的题目", value=True, key="smart_exam_unknown",
                help="未标注的题目保持未知，不会被当成低难度题。")
            col_match, col_unknown_limit = st.columns(2)
            with col_match:
                primary = st.selectbox("板块匹配口径", ["全部关联板块", "仅主板块"], key="smart_exam_basis") == "仅主板块"
            with col_unknown_limit:
                unknown_limit = st.number_input("未标注难度题的数量上限", 0, 200, min(int(target_count), 200),
                    key="smart_exam_unknown_limit") if unknown else 0
                if not unknown:
                    st.caption("本次已排除未标注难度的题目。")
            col_range, col_goal = st.columns(2)
            with col_range:
                difficulty = st.slider("已标注难度范围", 0, 6, (0, 6), key="smart_exam_range",
                    on_change=use_custom_range)
            with col_goal:
                target_difficulty = st.number_input("优先接近的星级", 0.0, 6.0, 3.0, .5, key="smart_exam_difficulty")
                st.caption("用于排序，不作为整卷平均难度保证。")
            col_budget, col_seed = st.columns(2)
            with col_budget:
                limit = st.selectbox("候选题数量", [200, 500, 1000, "全部"], index=1, key="smart_exam_limit")
            with col_seed:
                seed = st.number_input("抽题编号", 0, 999999, 42, key="smart_exam_seed",
                    help="相同条件与编号可复现选题；生成候选池后也可点击“换一批候选”。")
        options = CandidateOptions(tuple(expand_selected_subjects(subjects)), primary, difficulty[0],
            difficulty[1], unknown, float(target_difficulty), intent, int(seed))
        scope = hashlib.sha256(json.dumps(
            [theme, asdict(filters), {**asdict(options), "seed": 0}, quotas, requested, limit, int(unknown_limit)],
            ensure_ascii=False, sort_keys=True,
        ).encode()).hexdigest()
        signature = (scope, int(seed))
        db_token = database_change_token(db)
        stored = st.session_state.get("smart_exam_pool")
        plan = st.session_state.get("smart_exam_plan")
        saved_plan = st.session_state.get("smart_exam_draft_to_restore")
        if saved_plan:
            if (tuple(saved_plan.get("signature") or ()) != signature or saved_plan["refs"] != current_refs
                    or saved_plan["operation"] != operation):
                st.session_state.pop("smart_exam_draft_to_restore", None)
                st.info("草稿里的初选与当前组卷条件不同，请重新生成初选方案。")
            else:
                try:
                    ids = saved_plan["question_ids"]
                    manual_ids = [ref_question_id(ref) for ref in current_refs] if operation == "补足当前试题篮" else []
                    with st.spinner("正在恢复初选并重新检查题库…"):
                        pool = build_candidate_pool(db, filters=filters, options=options,
                            limit=0 if limit == "全部" else int(limit), quotas=quotas, pinned_ids=ids)
                        by_id = {row["question_id"]: row for row in load_exam_rows(db, question_ids=ids)}
                    rows = [by_id[qid] for qid in ids if qid in by_id]
                    result = plan_selection({**pool, "rows": []}, target_count=requested, pinned_rows=rows,
                                            quotas=quotas, unknown_limit=int(unknown_limit))
                    result["kept_count"] = sum(qid in by_id for qid in manual_ids)
                    missing = [qid for qid in dict.fromkeys(ids + manual_ids) if qid not in by_id]
                    if missing:
                        result["errors"].append("题库已移除以下草稿题目，请核对并重新选题：" + "、".join(missing))
                        result["ready"] = False
                    eligible = set(pool["eligible_ids"])
                    if any(qid not in eligible for qid in ids if qid not in manual_ids):
                        result["errors"].append("初选里有题目已不符合保存的筛选条件，请重新生成初选。")
                        result["ready"] = False
                    options_ids = {row["question_id"] for row in pool["rows"]}
                    excluded = [qid for qid in saved_plan["excluded"] if qid in options_ids]
                    st.session_state["smart_exam_excluded"] = excluded
                    plan = {"result": result, "refs": current_refs, "excluded": excluded, "operation": operation,
                            "signature": signature, "scope": scope, "locked": [qid for qid in saved_plan["locked"] if qid in by_id],
                            "retired_by_slot": {}}
                    stored = {"signature": signature, "refs": current_refs, "db_token": db_token, "pool": pool}
                    st.session_state["smart_exam_plan"] = plan
                    st.session_state["smart_exam_pool"] = stored
                    st.session_state.pop("smart_exam_draft_to_restore", None)
                except (KeyError, ValueError, OSError) as exc:
                    st.error(f"无法恢复初选方案：{exc}")
        same_scope = bool(plan and plan.get("scope") == scope and plan["refs"] == current_refs
                          and plan["operation"] == operation)
        pool_current = bool(stored and stored["signature"] == signature and stored["refs"] == current_refs
                            and stored.get("db_token") == db_token)
        if st.session_state.pop("smart_exam_generate_requested", False):
            try:
                if not 1 <= requested <= 200:
                    raise ValueError("本次目标题量须为 1—200。")
                kept = current_refs if operation == "补足当前试题篮" else []
                manual_ids = [ref_question_id(ref) for ref in kept]
                if any(not qid for qid in manual_ids):
                    raise ValueError("试题篮含无法映射到正式题ID的旧文件题，请先核对该题，或明确选择重新生成整套。")
                locked = set(plan["locked"]) if same_scope else set()
                lock_slots = [(index, row["question_id"]) for index, row in enumerate(plan["result"]["rows"])
                              if row["question_id"] in locked] if locked else []
                pin_ids = manual_ids + [qid for _, qid in lock_slots]
                pinned_by_id = {row["question_id"]: row for row in load_exam_rows(db, question_ids=pin_ids)}
                if any(qid not in pinned_by_id for qid in manual_ids):
                    raise ValueError("部分手选题已不在正式库中，请先检查试题篮。")
                lock_slots = [(index, qid) for index, qid in lock_slots if qid in pinned_by_id]
                pinned = [pinned_by_id[qid] for qid in manual_ids + [qid for _, qid in lock_slots]]
                if not pool_current:
                    with st.spinner("正在按条件检索全库并生成初选…"):
                        pool = build_candidate_pool(db, filters=filters, options=options,
                            limit=0 if limit == "全部" else int(limit), quotas=quotas, pinned_ids=pin_ids)
                    stored = {"signature": signature, "refs": current_refs, "db_token": db_token, "pool": pool}
                    st.session_state["smart_exam_pool"] = stored
                    eligible = {row["question_id"] for row in pool["rows"]}
                    for key in ("smart_exam_excluded", "smart_exam_preview"):
                        if key == "smart_exam_excluded" and same_scope and key in st.session_state:
                            st.session_state[key] = [qid for qid in st.session_state[key] if qid in eligible]
                        else:
                            st.session_state.pop(key, None)
                else:
                    pool = stored["pool"]
                excluded = list(st.session_state.get("smart_exam_excluded", []))
                result = plan_selection(pool, target_count=requested, pinned_rows=pinned, quotas=quotas,
                                        excluded_ids=excluded, unknown_limit=int(unknown_limit))
                if lock_slots:
                    picked = [row for row in result["rows"] if row["question_id"] not in locked]
                    for index, qid in lock_slots:
                        picked.insert(index, pinned_by_id[qid])
                    result["rows"] = picked
                result["kept_count"] = len(manual_ids)
                if locked - set(pinned_by_id):
                    result["warnings"].append("部分锁定题已从正式题库移除，本次从剩余候选中补选。")
                plan = {"result": result, "refs": current_refs, "excluded": excluded, "operation": operation,
                        "signature": signature, "scope": scope, "locked": [qid for _, qid in lock_slots],
                        "retired_by_slot": {}}
                st.session_state["smart_exam_plan"] = plan
                st.session_state.pop("smart_exam_draft_to_restore", None)
                st.session_state.pop("smart_exam_plan_preview", None)
                st.session_state.pop("smart_exam_plan_page", None)
            except (ValueError, OSError) as exc:
                st.error(str(exc))

        valid_plan = bool(plan and plan.get("signature") == signature and plan["refs"] == current_refs
                          and plan["operation"] == operation
                          and plan["excluded"] == list(st.session_state.get("smart_exam_excluded", [])))
        stage = '<span class="complete">设置条件</span><span aria-hidden="true">›</span><span class="current">初选与预检</span>' if valid_plan else (
            '<span class="current">设置条件</span><span aria-hidden="true">›</span><span>初选与预检</span>')
        header.markdown(
            '<div class="mc-smart-exam-header"><div><h3>组卷条件</h3><div class="mc-smart-exam-progress">'
            + stage + '</div></div>' + f'<div class="mc-smart-exam-target"><strong>{requested}</strong>题'
            + f'<small>已手选 {len(current_refs)} 题</small></div></div>', unsafe_allow_html=True)

        summary = ("沿用当前筛选" if active else "全库") + " · " + (
            "、".join(subjects[:3]) + ("等" if len(subjects) > 3 else "") if subjects else "全部板块")
        summary += f" · {'难度不限' if difficulty == (0, 6) else str(difficulty[0])+'—'+str(difficulty[1])+'星'}"
        if unknown:
            summary += " · 包含未标注难度" if unknown_limit else " · 不使用未标注难度"
        col_summary, col_generate = st.columns([2.2, 1], gap="medium")
        with col_summary:
            st.markdown(f'<div class="mc-smart-exam-summary">{escape(summary)}</div>', unsafe_allow_html=True)
        with col_generate:
            st.button("生成初选方案", type="primary", key="smart_exam_plan_button",
                      use_container_width=True, on_click=request_plan)
        if not stored:
            return
        if stored["signature"] != signature or stored["refs"] != current_refs:
            st.info("试题篮或条件已变化，请重新生成初选方案。")
            return
        pool = stored["pool"]
        rows_by_id = {row["question_id"]: row for row in pool["rows"]}

        def candidate_label(qid):
            row = rows_by_id[qid]
            return f"{qid} · {row.get('year') or ''} {row.get('source') or ''} 第{row.get('paper_number') or ''}题"

        with st.expander("候选池与入选依据"):
            st.caption(f"全库匹配 {pool['matched_count']:,} 题 · 同题去重后 {pool['distinct_count']:,} 题 · 当前候选 {len(pool['rows']):,} 题")
            st.button("换一批候选", key="smart_exam_reshuffle", on_click=reshuffle)
            excluded = st.multiselect("排除不想使用的题目", list(rows_by_id), format_func=candidate_label,
                                       placeholder="选择后重新生成初选方案", key="smart_exam_excluded")
            st.dataframe([{"题目ID": row["question_id"], "题型": TYPE_LABELS[row["type_code"]],
                "板块": "、".join(row["knowledge"]), "难度": str(row["difficulty"]) if row["difficulty"] is not None else "未知",
                "来源": f"{row.get('year') or ''} {row.get('source') or ''}", "依据": row["reason"]} for row in pool["rows"]],
                use_container_width=True, hide_index=True, height=260)
            if rows_by_id:
                preview_id = st.selectbox("预览候选题", ["__none__"] + list(rows_by_id),
                    format_func=lambda qid: "选择后预览" if qid == "__none__" else candidate_label(qid),
                    key="smart_exam_preview")
                if preview_id != "__none__":
                    preview_question(preview_id)
        replacement_index = st.session_state.pop("smart_exam_replace_index", None)
        if not valid_plan or plan["excluded"] != list(excluded):
            st.info("请根据当前条件生成初选方案。")
            return

        result = plan["result"]
        locked = set(plan["locked"])
        if replacement_index is not None:
            try:
                outgoing = result["rows"][replacement_index]["question_id"]
                if outgoing in locked:
                    raise ValueError("这道题已锁定，请先解锁。")
                retired = plan["retired_by_slot"].setdefault(replacement_index, [])
                result = replace_plan_question(
                    pool, result, replacement_index, excluded_ids=(*excluded, *retired),
                    unknown_limit=int(unknown_limit),
                )
                retired.append(outgoing)
                plan["result"] = result
                if st.session_state.get("smart_exam_plan_preview") == outgoing:
                    st.session_state["smart_exam_plan_preview"] = result["rows"][replacement_index]["question_id"]
            except (ValueError, IndexError) as exc:
                st.warning(str(exc))

        st.markdown('<div class="mc-smart-exam-result"><h3>初选方案</h3></div>', unsafe_allow_html=True)
        st.write(f"初选 {len(result['rows'])} / {requested} 题 · 保留手选 {result['kept_count']} 题 · 难度未知 {result['unknown_count']} 题")
        rows = result["rows"]
        if rows:
            page_size = 10
            page_count = (len(rows) + page_size - 1) // page_size
            page = st.number_input("初选页码", 1, page_count, key="smart_exam_plan_page") if page_count > 1 else 1
            offset = (page - 1) * page_size
            for index, row in enumerate(rows[offset:offset + page_size], offset):
                qid = row["question_id"]
                manual = index < result["kept_count"]
                previewing = st.session_state.get("smart_exam_plan_preview") == qid
                item_col, view_col, lock_col, replace_col = st.columns([4.6, 1, 1, 1.25], gap="small", vertical_alignment="center")
                with item_col:
                    st.markdown(f"**{index + 1}. {TYPE_LABELS[row['type_code']]} · {qid}**" + (" · 手选题" if manual else ""))
                    details = [str(row.get("year") or ""), row.get("source") or "", "、".join(row["knowledge"])]
                    st.caption(" · ".join(filter(None, details)))
                view_col.button("收起预览" if previewing else "预览", key=f"smart_exam_view_{qid}",
                                on_click=toggle_preview, args=(qid,), use_container_width=True)
                lock_col.button("手选锁定" if manual else ("解锁" if qid in locked else "锁定"),
                                key=f"smart_exam_lock_{qid}", on_click=toggle_lock, args=(qid,),
                                disabled=manual, use_container_width=True)
                replace_col.button("只换这道", key=f"smart_exam_replace_{index}", on_click=request_replacement,
                                   args=(index,), disabled=manual or qid in locked or bool(result["errors"]),
                                   use_container_width=True)
                if previewing:
                    preview_question(qid)

        st.markdown("#### 入篮前预检")
        counts = Counter(row["type_code"] for row in rows)
        if quotas:
            st.dataframe([{"题型": TYPE_LABELS[code], "已选": counts[code], "目标": target}
                          for code, target in quotas.items() if target or counts[code]],
                         use_container_width=True, hide_index=True)
        elif counts:
            st.caption("题型：" + "、".join(f"{TYPE_LABELS[code]} {n} 题" for code, n in counts.items()))
        for error in result["errors"]:
            st.error(error)
        for shortage in result["shortages"]:
            st.warning(f"{shortage['type']}还缺 {shortage['missing']} 道。调整条件后可重新生成。")
        for warning in result["warnings"]:
            st.warning(warning)

        report = inspect_exam_plan(db, rows, paper=paper)
        from components.exam_review_flags import show_exam_review_notes
        show_exam_review_notes(db, rows)
        for issue in report["missing_images"]:
            st.error(f"{issue['question_id']} 缺少配图：{'、'.join(issue['references'])}")
        if rows and not report["missing_images"]:
            st.caption("配图引用检查通过。")
        if paper and rows:
            if report["standard_order"]:
                st.caption(f"模板默认分值合计 {report['total_points']} 分，排版时仍可核对分节。")
            else:
                st.warning(f"按当前题型和导出默认规则估算 {report['total_points']} 分。题型、题量或顺序与标准模板有差异，请在排版台核对分节和分值。")
            with st.expander("查看逐题分值"):
                st.dataframe([{"题号": index, "题目ID": row["question_id"], "分值": points}
                              for index, (row, points) in enumerate(zip(rows, report["points"]), 1)],
                             use_container_width=True, hide_index=True, height=250)

        accepted = True
        if result["warnings"]:
            acknowledgement = hashlib.sha256(json.dumps([result["warnings"], [r["question_id"] for r in rows]],
                ensure_ascii=False).encode()).hexdigest()[:12]
            accepted = st.checkbox("已核对上述范围或相似关系提醒", key="smart_exam_acknowledge_" + acknowledgement)
        apply_summary, apply_action = st.columns([2.2, 1], gap="medium")
        if operation == "补足当前试题篮":
            apply_summary.caption(f"保留手选 {result['kept_count']} 题，补入 {max(0, len(rows) - result['kept_count'])} 题。")
        else:
            apply_summary.caption(f"确认后将用这 {len(rows)} 题替换当前试题篮。")
        if apply_action.button("确认放入试题篮", type="primary", key="smart_exam_apply", use_container_width=True,
                               disabled=not (result["ready"] and replace_confirmed and accepted and not report["missing_images"])):
            try:
                ensure_plan_current(db, rows)
                refs = [question_ref(row["question_id"]) for row in rows]
                st.session_state["exam_selected_qs"] = refs
                st.session_state["exam_expanded_q"] = refs[0]
                st.session_state["exam_basket_open"] = True
                st.session_state["exam_q_count_input"] = len(refs)
                st.session_state["exam_pending_count"] = len(refs)
                sync_blocks(refs)
                st.session_state.pop("smart_exam_plan", None)
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
