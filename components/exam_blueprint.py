"""Optional target editor, local saved plans and basket comparison."""

from html import escape
import sqlite3
import streamlit as st
from services import exam_blueprint as bp
from services.smart_exam_service import ensure_plan_current, inspect_exam_plan, question_ref
from services.database_service import database_change_token

STYLE = """
<style>
.element-container:has(.mc-blueprint-anchor){display:none!important}
[data-testid="stVerticalBlockBorderWrapper"]:has(>div>[data-testid="stVerticalBlock"]>.element-container .mc-blueprint-anchor){
 background:#fff;border:1px solid #e0d9ee!important;border-radius:16px!important;padding:1rem 1.25rem!important}
.mc-bp-bar{display:flex;gap:.65rem;align-items:center;flex-wrap:wrap;margin:.4rem 0}
.mc-bp-bar strong{font-size:1.06rem;margin-right:auto;color:#34254e}
.mc-bp-bar span{padding:.32rem .68rem;border-radius:8px;background:#f2eefd;color:#583994;font-size:.91rem}
.mc-bp-scroll{overflow-x:auto}
table.mc-bp{width:100%;font-variant-numeric:tabular-nums;border-collapse:collapse;color:#363051}
.mc-bp th,.mc-bp td{padding:.45rem .68rem!important;text-align:center;border:0!important;border-bottom:1px solid #eeeaf7!important;white-space:nowrap;font-size:.9rem}
.mc-bp th{background:#f6f4fc;color:#63557c}
.mc-bp :is(th,td):first-child{text-align:left}
.mc-bp .under{color:#a45718;background:#fff7e8}
.mc-bp .over{color:#b33b62;background:#fff2f6}
.mc-bp .met{color:#16715f;background:#ecfaf5}
.mc-bp .empty{color:#9993ae}
</style>
"""
COLS = ["知识板块", *bp.TYPE_LABELS.values(), "目标分"]


def bar(plan, rows, report, title):
    target = sum(bp.targets(plan).values())
    points = sum(r[6] for r in plan)
    total = str(points) if all(r[6] for r in plan) else "未设全"
    st.markdown(
        f'<div class="mc-bp-bar"><strong>{escape(title)}</strong>'
        f'<span>题量　{len(rows)} / {target}</span><span>缺 {sum(report["missing"].values())} 题</span>'
        f'<span>超 {sum(report["excess"].values())} 题</span>'
        f'<span>估分 / 目标　{sum(report["scores"].values())} / {total}</span></div>',
        unsafe_allow_html=True,
    )


def compare(plan, rows, title):
    report = bp.summarize(plan, rows)
    bar(plan, rows, report, title)
    need = bp.targets(plan)
    scores = {r[0]: r[6] for r in plan}
    areas = list(dict.fromkeys([*scores, *report["scores"]]))

    def cell(got, want):
        if not want and not got:
            return '<td class="empty">—</td>'
        if want is None:
            return f"<td>{got} / —</td>"
        style = "under" if got < want else "over" if got > want else "met"
        return f'<td class="{style}">{got} / {want}</td>'

    parts = ['<div class="mc-bp-scroll"><table class="mc-bp"><thead><tr>']
    parts.extend(f"<th>{h}</th>" for h in [*COLS[:-1], "题量", "分值"])
    parts.append("</tr></thead><tbody>")
    for area in [*areas, None]:
        parts.append(f'<tr><td><b>{escape(area or "合计")}</b></td>')
        keys = areas if area is None else [area]
        actual = target = 0
        for code in bp.TYPES:
            n = sum(report["counts"][k, code] for k in keys)
            m = sum(need.get((k, code), 0) for k in keys)
            parts.append(cell(n, m))
            actual += n
            target += m
        parts.append(cell(actual, target))
        goal = (
            sum(scores.get(k, 0) for k in keys)
            if area
            else (sum(scores.values()) if all(scores.values()) else 0)
        )
        parts.append(cell(sum(report["scores"][k] for k in keys), goal or None))
        parts.append("</tr>")
    st.markdown("".join(parts) + "</tbody></table></div>", unsafe_allow_html=True)
    st.caption("每格为当前 / 目标。优先计入主板块，未指定时取原板块第一项；多出的题可计入不限板块。")
    st.caption(
        "分值按试卷模板估算，单选 5 分、多选 6 分、填空 5 分。标准题序的五道解答题依次为 13、15、15、17、17 分，其他题序的解答题及其他题按 12 分。目标分用于核对，不修改试卷分值。"
    )
    return report


def choose():
    s = st.session_state
    s.pop("bp_edit_seed", None)
    s.pop("bp_edited", None)
    s.pop("bp_name", None)
    s["bp_revision"] = s.get("bp_revision", 0) + 1


def refresh(name):
    st.session_state["bp_next"] = name
    st.rerun()


def editor(db):
    import pandas as pd

    state = st.session_state
    saved = bp.saved()
    plans = {**bp.PRESETS, **saved}
    current = state.get("exam_blueprint")
    if current:
        plans["本次已启用"] = current["rows"]
    if "bp_next" in state:
        state["bp_pick"] = state.pop("bp_next")
        choose()
    if "bp_pick" not in state and state.get("bp_last") in plans:
        state["bp_pick"] = state["bp_last"]
    if state.get("bp_pick") not in plans:
        state["bp_pick"] = "本次已启用" if current else next(iter(plans))
        choose()
    a, b = st.columns([1, 1])
    selected = a.selectbox("从方案开始", list(plans), key="bp_pick", on_change=choose)
    state["bp_last"] = selected
    state.setdefault("bp_name", selected if selected in saved else "")
    name = b.text_input(
        "保存名称", placeholder="临时使用可留空，填写名称后可保存复用", key="bp_name", max_chars=60
    ).strip()
    key = "bp_grid_" + str(state.get("bp_revision", 0))
    if key not in state and state.get("bp_edited") is not None:
        state["bp_edit_seed"] = state["bp_edited"]
    base = state.setdefault("bp_edit_seed", plans[selected])
    available = list(dict.fromkeys([bp.ANY, *[r[0] for r in base if r[0]], *bp.areas(db)]))
    config = {COLS[0]: st.column_config.SelectboxColumn(options=available, width="medium", required=True)}
    for c in COLS[1:]:
        config[c] = st.column_config.NumberColumn(
            min_value=0, max_value=9999 if c == "目标分" else 200, step=1, default=0
        )
    frame = st.data_editor(
        pd.DataFrame(base, columns=COLS),
        key=key,
        column_config=config,
        hide_index=True,
        num_rows="dynamic",
        use_container_width=True,
        height=min(406, len(base) * 36 + 80),
    )
    frame[COLS[0]] = frame[COLS[0]].fillna("")
    edited = frame.fillna(0).values.tolist()
    state["bp_edited"] = edited
    st.caption("点击单元格编辑，表尾可加行。题量填 0 表示不选该类题，目标分填 0 表示不限制分值。")
    try:
        plan = bp.normalize(edited)
    except ValueError as exc:
        plan = None
        st.caption(str(exc))
    if plan:
        counts = bp.targets(plan)
        total = sum(counts.values())
        st.markdown(
            f"**共 {total} 题**　"
            + "　".join(
                f"{label} {sum(n for (area,c),n in counts.items() if c==code)}"
                for code, label in bp.TYPE_LABELS.items()
            )
        )
    use, save, off, *other = st.columns(4 if selected in saved else 3)
    if use.button(
        "应用到本次组卷", key="bp_use", type="primary", disabled=not plan, use_container_width=True
    ):
        title = name or (current["name"] if selected == "本次已启用" else selected)
        state["exam_blueprint"] = {"name": title, "rows": plan}
        state["exam_pending_count"] = max(total, len(state.get("exam_selected_qs", [])))
        state.pop("bp_preview", None)
        refresh("本次已启用")
    update = name == selected and selected in saved
    if save.button(
        "更新当前方案" if update else "保存为方案",
        key="bp_save",
        disabled=not (name and plan),
        use_container_width=True,
    ):
        bp.write(name, plan, previous=saved[name] if update else None)
        state["bp_message"] = "已保存。点击「应用到本次组卷」后才会改变本卷目标。"
        refresh(name)
    if off.button("停用本次目标", key="bp_off", disabled=not current, use_container_width=True):
        state.pop("exam_blueprint", None)
        state.pop("bp_preview", None)
        refresh(next(iter(plans)))
    if selected in saved:
        with other[0].popover("删除方案", use_container_width=True):
            st.write(f"删除「{selected}」？已应用的目标和草稿都会保留。")
            if st.button("确认删除", key="bp_remove"):
                bp.remove(selected, saved[selected])
                refresh(next(iter(plans)))
    if plan and current and current["rows"] != plan:
        st.caption("表格里的修改尚未应用，下方仍按当前已启用的目标核对。")


def suggest(db, filters, plan, rows, refs, report, sync):
    state = st.session_state
    if report["excess"]:
        st.info("已有选题超出部分配额，请调整目标或试题篮。系统不会自动删题。")
        return
    if not report["missing"]:
        if any(row[6] and report["scores"][row[0]] != row[6] for row in plan):
            st.warning("题量已达标，部分板块分值还有差异。请核对题序和目标分。")
        else:
            st.success("各板块的题型数量均已达到目标。")
        return
    st.caption(
        "新增题沿用下方筛选条件。保留手选题并按题型排序，标准结构下会调整解答题顺序以接近目标分。章节位置不变。"
    )
    signature = (database_change_token(db), filters, plan, refs)
    if st.button("按细目表预选补题", key="bp_generate", type="primary"):
        with st.spinner("正在匹配板块、题型和筛选条件…"):
            proposed = bp.fill(db, filters, plan, rows)
            state["bp_preview"] = (signature, proposed)
    previous, candidate = state.get("bp_preview", (None, None))
    if previous != signature:
        if previous is not None:
            st.caption("筛选条件、题库或试题篮已变更，请重新预选。")
        state.pop("bp_preview", None)
        return
    after = compare(plan, candidate, "预选结果 · 尚未加入")
    if after["missing"]:
        st.warning("部分题型没有足够的匹配题目，请放宽筛选条件或修改目标。本次未改变试题篮。")
        return
    if any(r[6] and after["scores"][r[0]] != r[6] for r in plan):
        st.warning("预选题量已满足，部分分值与目标不一致，请核对后再放入试题篮。")
    issues = inspect_exam_plan(db, candidate, paper=True)["missing_images"]
    if issues:
        st.error("图片缺失，请重新预选或检查这些题目：" + "、".join(i["question_id"] for i in issues))
        return
    st.dataframe(
        [
            {
                "序号": i,
                "题号": r["question_id"],
                "板块": bp.primary(r),
                "题型": bp.TYPE_LABELS[r["type_code"]],
                "来源": r["source"] or "未标注",
                "选题": "已保留" if question_ref(r["question_id"]) in refs else "新增",
                "题干节选": r["stem_tex"][:80],
            }
            for i, r in enumerate(candidate, 1)
        ],
        hide_index=True,
        use_container_width=True,
    )
    if st.button("确认放入试题篮", type="primary", key="bp_apply"):
        ensure_plan_current(db, candidate)
        selected = [question_ref(r["question_id"]) for r in candidate]
        state["exam_selected_qs"] = selected
        state["exam_expanded_q"] = selected[0]
        state["exam_pending_count"] = len(selected)
        sync(selected)
        state.pop("bp_preview", None)
        state.pop("smart_exam_plan", None)
        state["bp_message"] = "已按细目表更新试题篮。"
        st.rerun()


def render(db, filters, sync):
    # Use the filters from the latest browse run even when the editor reruns alone.
    st.session_state["_bp_current_filters"] = filters
    _render(db, sync)


@st.fragment
def _render(db, sync):
    state = st.session_state
    filters = state["_bp_current_filters"]
    st.markdown(STYLE, unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown('<span class="mc-blueprint-anchor"></span>', unsafe_allow_html=True)
        try:
            if message := state.pop("bp_message", None):
                st.success(message)
            active = state.get("exam_blueprint")
            if filters is not None:
                with st.expander("编辑双向细目表与组卷方案", expanded=not active):
                    editor(db)
            if active:
                refs = tuple(state.get("exam_selected_qs", []))
                if filters is None:
                    refs = tuple(
                        b.get("selection_ref") or b["path"]
                        for b in state.get("exam_blocks", [])
                        if b["type"] == "question"
                    )
                rows = bp.selection(db, refs)
                report = compare(active["rows"], rows, active["name"])
                if filters is not None:
                    suggest(db, filters, active["rows"], rows, refs, report, sync)
        except (ValueError, sqlite3.Error, OSError) as exc:
            st.error(str(exc))
