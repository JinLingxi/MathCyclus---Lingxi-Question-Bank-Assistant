"""Display and edit taxonomy labels alongside read-only formal question previews."""

from collections import defaultdict
from contextlib import closing
from html import escape
import sqlite3

import streamlit as st

from components.exam_taxonomy_pilot import _open_picker
from services import taxonomy_service as taxonomy
from services.database_service import connect_existing_database


PREFIX = "browse_taxonomy"


def _connect():
    return connect_existing_database(readonly=True)


def _scope(conn):
    return {row[0]: () for row in conn.execute("SELECT question_id FROM question")}


def _clear(prefix):
    # Missing keys are restored from the previous exam draft on the next run.
    st.session_state[f"{prefix}_coverage"] = "全部"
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
    active = bool(state.get(f"{prefix}_coverage", "全部") != "全部" or state.get(f"{prefix}_knowledge") or state.get(f"{prefix}_method"))
    try:
        with closing(_connect()) as conn:
            nodes = taxonomy.catalog(conn)
            scope = _scope(conn)
            if not scope:
                raise ValueError("暂无题目")
            st.markdown('<div class="mc-db-sidebar-section-label">知识点与方法</div>',
                        unsafe_allow_html=True)
            status = st.selectbox("知识方法标注状态", taxonomy.COVERAGE_OPTIONS, key=f"{prefix}_coverage",
                                  on_change=reset_page, help="按启用中的标签筛选。部分标签由规则初标。")
            scope = taxonomy.coverage_scope(conn, nodes, scope, status)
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
                    _open_picker(conn, nodes, kind, taxonomy.label_counts(conn, nodes, scope), prefix=prefix)
                for value in selected:
                    st.button(names[value].split(" › ")[-1] + " ×", key=f"{key}_{value}",
                              help=names[value], on_click=_remove, args=(prefix, key, value))
            knowledge, methods = state[f"{prefix}_knowledge"], state[f"{prefix}_method"]
            if not knowledge and not methods:
                state[f"{prefix}_mode"] = "全部满足"
                state[f"{prefix}_part"] = False
                if status != "全部":
                    st.button("清空标签筛选", key=prefix + "_clear", on_click=_clear, args=(prefix,))
                    return tuple(scope), scope, nodes
                return None, scope, nodes
            if status == "未标注":
                st.caption("未标注题目没有可匹配的标签。请移除已选标签或切换标注状态。")
            mode, part = f"{prefix}_mode", f"{prefix}_part"
            state["_" + mode] = state.get(mode, "全部满足")
            state["_" + part] = state.get(part, False)
            match = st.radio("标签匹配", ["全部满足", "满足任一"], horizontal=True,
                             key="_" + mode, on_change=_remember, args=(mode, reset_page))
            same = st.checkbox("仅匹配同一小问", key="_" + part, on_change=_remember,
                               args=(part, reset_page), help="只匹配有小问编号的标签。父小问覆盖自己的子问。")
            st.button("清空标签筛选", key=prefix + "_clear", on_click=_clear, args=(prefix,))
            ids = taxonomy.matching_questions(conn, nodes, scope, knowledge=knowledge, methods=methods,
                                         same_part=same, match_any=match == "满足任一")
            return tuple(sorted(ids)), scope, nodes
    except (OSError, sqlite3.Error, ValueError):
        st.caption("知识方法目录暂不可用。")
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
                f"""SELECT question_id,node_id,part FROM taxonomy_classification
                    WHERE question_id IN ({','.join('?' for _ in ids)}) ORDER BY part,node_id""", ids
            ):
                node = nodes.get(key)
                if node and node["active"]:
                    text = part + node["path"].split(" › ")[-1]
                    if text not in labels[qid][node["kind"]]:
                        labels[qid][node["kind"]].append(text)
    except (OSError, sqlite3.Error):
        st.caption("本页标签暂不可用。")
    return labels


def render_labels(labels):
    for kind, title in (("knowledge", "知识点"), ("method", "方法")):
        if labels.get(kind):
            text = "　".join(escape(value) for value in labels[kind])
            st.markdown(f'<div class="mc-db-browse-note"><strong>{title}</strong>　{text}</div>',
                        unsafe_allow_html=True)


def render_editor(qid, scope, question, assets, render_preview, format_stem):
    # Keep the entry point available even after the last label has been removed.
    if qid not in scope or not st.button(
        "编辑知识方法", key=f"{PREFIX}_edit_{qid}",
        help="按整题或小问增删知识点和方法，保存到正式题库",
    ):
        return
    try:
        with closing(_connect()) as conn:
            nodes = taxonomy.catalog(conn)
            _open_picker(conn, nodes, "knowledge", taxonomy.label_counts(conn, nodes, scope),
                         prefix=PREFIX, qid=qid, preview=(question, assets, render_preview, format_stem))
    except (OSError, sqlite3.Error, ValueError) as exc:
        st.error(f"无法打开知识方法编辑器。{exc}")
