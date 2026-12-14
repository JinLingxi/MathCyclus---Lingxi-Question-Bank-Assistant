"""Display and edit pilot labels alongside read-only formal question previews."""

from collections import defaultdict
from contextlib import closing
from html import escape
import sqlite3

import streamlit as st

from components.exam_taxonomy_pilot import _open_picker
from services import exam_taxonomy_pilot_service as pilot


PREFIX = "browse_taxonomy"


def _connect():
    conn = sqlite3.connect(pilot.PILOT_DB.resolve(strict=True).as_uri() + "?mode=ro",
                           uri=True, timeout=1)
    conn.row_factory = sqlite3.Row
    return conn


def _scope(conn):
    return {row[0]: [] for row in conn.execute("""
        SELECT DISTINCT question_id FROM pilot_exam_source JOIN pilot_sample USING(question_id)
        WHERE paper_series='G' AND year BETWEEN 2020 AND 2026
    """)}


def _clear(prefix):
    # Missing keys are restored from the previous exam draft on the next run.
    st.session_state[f"{prefix}_knowledge"] = []
    st.session_state[f"{prefix}_method"] = []
    st.session_state[f"{prefix}_mode"] = "全部满足"
    st.session_state[f"{prefix}_part"] = False
    st.session_state[f"{prefix}_reset_page"] = True


def _remove(prefix, key, value):
    st.session_state[key] = [v for v in st.session_state[key] if v != value]
    st.session_state[f"{prefix}_reset_page"] = True


def _remember(key, reset_page):
    st.session_state[key] = st.session_state["_" + key]
    reset_page()


def render_filters(reset_page, *, prefix=PREFIX):
    state = st.session_state
    notice = state.pop(f"{prefix}_notice", None)
    if notice:
        st.toast(notice)
    if state.pop(f"{prefix}_reset_page", False):
        reset_page()
    active = bool(state.get(f"{prefix}_knowledge") or state.get(f"{prefix}_method"))
    try:
        with closing(_connect()) as conn:
            nodes = pilot.catalog(conn)
            scope = _scope(conn)
            if not scope:
                raise ValueError("没有可用的试标题目")
            st.markdown('<div class="mc-db-sidebar-section-label">知识点与方法</div>',
                        unsafe_allow_html=True)
            st.caption("试标范围为 2020—2026 年高考题。未选标签时可浏览全库。")
            for kind, title in (("knowledge", "知识点"), ("method", "方法")):
                key = f"{prefix}_{kind}"
                selected = state.setdefault(key, [])
                names = {x["method_id"] or k: x["path"] for k, x in nodes.items()
                         if x["active"] and (x["kind"] == kind or
                         (kind == "knowledge" and x["kind"] == "module"))}
                if any(v not in names for v in selected):
                    state[key] = selected = [v for v in selected if v in names]
                    reset_page()
                label = "选择" + title + (f"（{len(selected)}）" if selected else "")
                if st.button(label, key=key + "_choose", use_container_width=True):
                    _open_picker(conn, nodes, kind, pilot.label_counts(conn, nodes, scope), prefix=prefix)
                for value in selected:
                    st.button(names[value].split(" › ")[-1] + " ×", key=f"{key}_{value}",
                              help=names[value], on_click=_remove, args=(prefix, key, value))
            knowledge, methods = state[f"{prefix}_knowledge"], state[f"{prefix}_method"]
            if not knowledge and not methods:
                state[f"{prefix}_mode"] = "全部满足"
                state[f"{prefix}_part"] = False
                return None, scope, nodes
            mode, part = f"{prefix}_mode", f"{prefix}_part"
            state["_" + mode] = state.get(mode, "全部满足")
            state["_" + part] = state.get(part, False)
            match = st.radio("标签匹配", ["全部满足", "满足任一"], horizontal=True,
                             key="_" + mode, on_change=_remember, args=(mode, reset_page))
            same = st.checkbox("仅匹配同一小问", key="_" + part, on_change=_remember,
                               args=(part, reset_page), help="只匹配有小问编号的标签。父小问覆盖自己的子问。")
            st.button("清空标签筛选", key=prefix + "_clear", on_click=_clear, args=(prefix,))
            ids = pilot.matching_samples(conn, nodes, scope, knowledge=knowledge, methods=methods,
                                         same_part=same, match_any=match == "满足任一")
            return tuple(sorted(ids)), scope, nodes
    except (OSError, sqlite3.Error, ValueError):
        st.caption("试标库暂不可用。")
        if active:
            st.button("清空标签并浏览全库", on_click=_clear, args=(prefix,))
        return (() if active else None), {}, {}


def page_labels(items, scope, nodes):
    ids = [item["question_id"] for item in items if item["question_id"] in scope]
    labels = defaultdict(lambda: defaultdict(list))
    if not ids:
        return labels
    try:
        with closing(_connect()) as conn:
            for qid, key, part in conn.execute(
                f"""SELECT question_id,node_id,part FROM pilot_classification
                    WHERE question_id IN ({','.join('?' for _ in ids)}) ORDER BY part,node_id""", ids
            ):
                node = nodes.get(key)
                if node and node["active"]:
                    text = part + node["path"].split(" › ")[-1]
                    if text not in labels[qid][node["kind"]]:
                        labels[qid][node["kind"]].append(text)
    except (OSError, sqlite3.Error):
        st.caption("本页试标标签暂不可用。")
    return labels


def render_labels(labels):
    for kind, title in (("knowledge", "知识点"), ("method", "方法")):
        if labels.get(kind):
            text = "　".join(escape(value) for value in labels[kind])
            st.markdown(f'<div class="mc-db-browse-note"><strong>{title} · 试标</strong>　{text}</div>',
                        unsafe_allow_html=True)


def render_editor(qid, scope, question, assets, render_preview, format_stem):
    # Keep the entry point available even after the last label has been removed.
    if qid not in scope or not st.button(
        "编辑知识方法", key=f"{PREFIX}_edit_{qid}",
        help="按整题或小问增删知识点和方法，仅修改试用副本",
    ):
        return
    try:
        with closing(_connect()) as conn:
            nodes = pilot.catalog(conn)
            _open_picker(conn, nodes, "knowledge", pilot.label_counts(conn, nodes, scope),
                         prefix=PREFIX, qid=qid, preview=(question, assets, render_preview, format_stem))
    except (OSError, sqlite3.Error, ValueError) as exc:
        st.error(f"无法打开知识方法编辑器。{exc}")
