"""Read-only fallback for historical import review pages."""

import re
import sqlite3
from zipfile import BadZipFile

import streamlit as st

from scripts.archived_checkpoint import checkpoint_path
from services.ingestion_review_service import descendants, paper_drafts, task_tree


def _pick(label, choices, key, preferred=None):
    ids = list(choices)
    index = ids.index(preferred) if preferred in choices else 0
    return st.selectbox(label, ids, index=index, key=key,
                        format_func=lambda value: choices.get(value, value))


def _read_page(db, key):
    nodes, roots = task_tree(db)
    if not roots:
        st.info("这份快照没有录题任务。")
        return []
    task = _pick("历史任务", {r["batch_id"]: r["label"] for r in roots},
                 key + "_task", st.session_state.get("ingestion_review_task"))
    scope = descendants(nodes, task)
    papers = [r for r in nodes if r["batch_id"] in scope and r.get("hierarchy_level") == 1]
    if not papers:
        st.info("当前任务没有试卷或分节。")
        return []
    groups = {}
    for paper in papers:
        meta = paper["metadata"]
        group = meta.get("chapter_name") or meta.get("year")
        if not group:
            match = re.search(r"(?:19|20)\d{2}", paper.get("subset_key") or "")
            group = match.group() if match else "其他"
        groups.setdefault(str(group), {})[paper["batch_id"]] = (
            f"{paper['label']} · {paper['draft_count']} 题"
        )
    group = _pick("年份或章节", {g: g for g in groups}, key + "_group",
                  str(st.session_state.get("ingestion_review_year", "")))
    paper_id = _pick("试卷或分节", groups[group], key + "_paper",
                     st.session_state.get("ingestion_review_paper"))
    return paper_drafts(db, nodes, paper_id, with_assets=True)


def render_archived(path, render_preview):
    st.subheader("历史录题复核")
    st.info(f"只读归档 · {path.name}。显示归档时的状态。编辑前请先恢复原阶段库。")
    try:
        with checkpoint_path(path) as db:
            drafts = _read_page(db, "archive_" + path.parent.name + "_" + path.stem)
    except (OSError, sqlite3.Error, BadZipFile, ValueError, KeyError, TypeError) as exc:
        st.error(f"无法读取历史快照，请核对归档与配套文件。{exc}")
        return
    if not drafts:
        return
    st.caption(f"共 {len(drafts)} 道历史草稿")
    for i, draft in enumerate(drafts, 1):
        with st.container(border=True):
            st.caption(f"{i} · {draft['draft_id']} · {draft['review_status']}")
            render_preview(draft)
            with st.expander("查看原始 TeX"):
                st.code(draft.get("raw_source_text") or draft.get("stem_tex") or "", language="latex")
