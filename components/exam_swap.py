"""Review a single replacement without committing changes to the bank."""

from __future__ import annotations

import random
import sqlite3
import streamlit as st

from services import exam_swap as swap
from services import exam_blueprint as bp
from services.database_service import DEFAULT_DATABASE_PATH as DB, database_change_token
from services.exam_analysis import _topics
from services.literacy_service import labels
from services.smart_exam_service import TYPE_LABELS, ref_question_id

SOURCES = {
    "": "全部来源",
    "G": "高考题",
    "M": "模拟题",
    "JC": "教材",
    "JF": "教辅",
    "JS": "竞赛",
    "QJ": "强基等",
}
STYLE = """
<style>
[role="dialog"]:has(.mc-swap-top){width:min(1200px,95vw)!important;max-width:95vw!important}
.mc-swap-top{color:#635478;line-height:1.6;font-size:.92rem}
[data-testid="stVerticalBlockBorderWrapper"]:has(>div>[data-testid="stVerticalBlock"]> .element-container .mc-swap-side){
    background:#fcfbff;border-color:#ddd5f3!important;border-radius:12px!important;
    padding:1rem!important;max-height:39vh;overflow:auto;}
.mc-swap-side {color:#5c3baa;font-weight:700}
.mc-swap-side.new {color:#157969}
.mc-swap-change {display:flex;gap:.5rem;flex-wrap:wrap;margin:.35rem 0;}
.mc-swap-change span{font-size:.9rem;background:#f1edf9;color:#523888;border-radius:6px;padding:.28rem .65rem}
</style>"""


def stars(row):
    return str(row["difficulty"]) + " 星" if row["difficulty"] is not None else "未标注"


def short(row):
    return " · ".join(
        str(v)
        for v in [row["question_id"], row.get("year"), row.get("source"), bp.primary(row), stars(row)]
        if v
    )


def compare(rows, index, new):
    from html import escape

    old = rows[index]
    ids = (old["question_id"], new["question_id"])
    skills = labels(DB, ids)
    parts = []
    for label, a, b in (
        ("主板块", bp.primary(old), bp.primary(new)),
        ("难度", stars(old), stars(new)),
        ("主素养", *(skills.get(q, {}).get("primary_skill", "未标注") for q in ids)),
    ):
        parts.append(f"<span>{label}　{escape(a)}" + (f" → {escape(b)}" if a != b else " · 不变") + "</span>")
    st.markdown('<div class="mc-swap-change">' + "".join(parts) + "</div>", unsafe_allow_html=True)
    active = st.session_state.get("exam_blueprint")
    if active:
        before = bp.summarize(active["rows"], rows)
        after = bp.summarize(active["rows"], rows[:index] + [new] + rows[index + 1 :])

        def stats(report):
            return (
                sum(report["missing"].values()),
                sum(report["excess"].values()),
                sum(abs(report["scores"][r[0]] - r[6]) for r in active["rows"] if r[6]),
            )

        b, a = stats(before), stats(after)
        message = f"细目表　缺题 {b[0]} → {a[0]}　超额 {b[1]} → {a[1]}　各板块分值偏差合计 {b[2]} → {a[2]} 分"
        (st.warning if any(x > y for x, y in zip(a, b)) else st.caption)(message)
    try:
        topics = _topics(DB, ids)
    except (sqlite3.Error, OSError):
        topics = {}
    for kind, label in (("knowledge", "知识点"), ("method", "方法")):
        original = set(topics.get(ids[0], {}).get(kind, []))
        proposed = set(topics.get(ids[1], {}).get(kind, []))
        if original or proposed:

            def display(values):
                return "、".join(sorted({v.split(" › ")[-1] for v in values})) or "未标注"

            st.caption(f"{label}　{display(original)} → {display(proposed)}")


def undo_button(key):
    state = st.session_state
    last = state.get("exam_swap_undo")
    if not last:
        return
    if last[0] != swap.signature(state):
        state.pop("exam_swap_undo", None)
        return
    if st.button(
        "撤销上次换题",
        key=key,
        use_container_width=True,
        help=f"{ref_question_id(last[1])} → {ref_question_id(last[2])}",
    ):
        swap.undo(state)
        st.toast("已恢复原题")
        st.rerun()


def open_swap(ref, preview, *, layout=False):
    state = st.session_state
    refs = (
        tuple(swap.slot_ref(b) for b in state.get("exam_blocks", []) if b["type"] == "question")
        if layout
        else tuple(state.get("exam_selected_qs", []))
    )
    if ref not in refs:
        st.warning("请先在试题篮中选择要换的题目。")
        return
    state["_swap_context"] = (swap.signature(state), refs, refs.index(ref), random.randrange(2**31))
    state.pop("_swap_batch", None)
    _dialog(preview)


@st.dialog("智能换题", width="large")
def _dialog(preview):
    try:
        _review(preview)
    except (ValueError, KeyError, sqlite3.Error, OSError) as exc:
        st.error(f"未完成换题。{exc}")


def _review(preview):
    state = st.session_state
    expected, refs, index, token = state["_swap_context"]
    if swap.signature(state) != expected:
        st.warning("选题已经变化，请关闭后重新打开。")
        return
    if len(refs) > 200 or not all(ref_question_id(r) for r in refs):
        st.info("智能换题支持最多 200 道均已关联正式题库编号的题目。")
        return
    rows = bp.selection(DB, refs)
    old = rows[index]
    qid = old["question_id"]
    key = f"swap_{token}_"
    st.markdown(
        STYLE
        + f'<div class="mc-swap-top">第 {index+1} 题　·　{qid}　·　保留{TYPE_LABELS[old["type_code"]]}及原位置，只替换当前题。</div>',
        unsafe_allow_html=True,
    )
    from services import task_ratings

    match, basis, diff, source = st.columns([1.15, 1, 1, 1])
    trial = basis.selectbox("难度依据", ["原库难度", "任务试标"], key=key + "basis") == "任务试标"
    grade = task_ratings.grades(DB).get(qid) if trial else old["difficulty"]
    known = swap.topics(DB).get(qid, {})
    modes = ["同主板块", "仅同题型"]
    if known.get("knowledge"):
        modes.append("同知识点")
    if known.get("method"):
        modes.append("同方法")
    mode = match.selectbox("匹配方式", modes, key=key + "mode")
    choices = ["不限难度"]
    if grade is not None:
        choices += ["相同难度", "更简单", "更难"]
    level = diff.selectbox("难度条件", choices + [f"{i} 星" for i in range(1, 6)], key=key + "level")
    series = source.selectbox("候选来源", list(SOURCES), format_func=SOURCES.get, key=key + "source")
    a, b = st.columns([3, 1], vertical_alignment="center")
    unused = a.checkbox("只选组卷使用次数为 0 的题", key=key + "unused")
    another = b.button("换一批候选", use_container_width=True, key=key + "more")
    tips = ["仅用非存疑试标，模型星级供参考"] if trial else []
    if mode in ("同知识点", "同方法"):
        tips.append("按至少一个相同的标签匹配")
    if not known:
        tips.append("原题暂无知识点或方法标签")
    if grade is None:
        tips.append("原题未标难度，可指定候选星级")
    if tips:
        st.caption("。".join(tips) + "。")
    rules = swap.Rules(mode, series, level, unused, trial)
    excluded = tuple(state.get("smart_exam_excluded") or [])
    signature = (token, rules, excluded, database_change_token(DB))
    saved = state.get("_swap_batch")
    if saved and saved[0][:3] == signature[:3] and saved[0] != signature:
        st.warning("题库或试标数据已更新，本批候选已刷新，请再次核对。")
    if not saved or saved[0] != signature or another:
        prior = saved[2] if saved and saved[0] == signature else ()
        with st.spinner("正在筛选并检查候选题…"):
            found = swap.options(
                DB, rows, index, rules, excluded=excluded + prior, seed=random.randrange(2**31)
            )
        if not found and prior:
            st.info("已看完当前条件的候选题，保留上一批。")
        else:
            state["_swap_batch"] = (signature, found, prior + tuple(r["question_id"] for r in found))
    _, pool, seen = state["_swap_batch"]
    if not pool:
        st.info("没有符合条件且通过检查的同题型候选。可调整板块、难度或来源条件。")
        return
    pos = st.selectbox(
        f"候选题 · 本批 {len(pool)} 道",
        range(len(pool)),
        format_func=lambda i: short(pool[i]) + (f" · 试标 {pool[i]['trial_stars']} 星" if trial else ""),
        key=key + "pick_" + str(len(seen)),
    )
    candidate = pool[pos]
    compare(rows, index, candidate)
    if trial:
        st.caption(f"试标星级　{grade or '未标注'} → {candidate['trial_stars']} 星")
    show = st.checkbox("对照答案与解答", key=key + "answers")
    for col, row, title, cls in zip(st.columns(2), [old, candidate], ["当前题目", "替换候选"], ["", "new"]):
        with col.container(border=True):
            st.markdown(f'<div class="mc-swap-side {cls}">{title}</div>', unsafe_allow_html=True)
            st.caption(short(row))
            preview(row["question_id"], show)
    confirm, cancel = st.columns([2, 1])
    if confirm.button(
        "确认替换第 " + str(index + 1) + " 题",
        key=key + "apply_" + candidate["question_id"] + "_" + candidate["fingerprint"],
        type="primary",
        use_container_width=True,
    ):
        swap.replace(state, DB, expected, rows, index, candidate, rules)
        state.pop("_swap_batch", None)
        st.toast(f"第 {index+1} 题已替换为 {candidate['question_id']}")
        st.rerun()
    if cancel.button("取消", key=key + "cancel", use_container_width=True):
        state.pop("_swap_batch", None)
        st.rerun()
