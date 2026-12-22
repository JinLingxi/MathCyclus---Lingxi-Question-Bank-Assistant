"""Shortcuts and recent local exam work on the bank home page."""

import sqlite3
from datetime import datetime
from functools import lru_cache
from html import escape
from pathlib import Path

import streamlit as st

from services.exam_draft_service import list_exam_drafts, load_exam_draft
from services.paper_service import recent_admitted_papers


EXAM = "🖨️\n组卷服务"


def _navigate(destination, exam_mode=None):
    st.session_state["pending_main_navigation"] = destination
    if exam_mode:
        st.session_state["exam_service_mode"] = exam_mode


def _recent_exports(folder: Path):
    papers = []
    for pdf in folder.glob("*/*/*/*.pdf"):
        if pdf.stem != pdf.parent.name or not pdf.with_suffix(".tex").is_file():
            continue
        try:
            papers.append((pdf.stat().st_mtime, pdf))
        except OSError:
            continue
    return sorted(papers, reverse=True)[:3]


def _paper_info(column, name, details):
    column.markdown(
        f'<div class="mc-home-paper"><strong title="{escape(name)}">{escape(name)}</strong>'
        f'<small>{escape(details)}</small></div>', unsafe_allow_html=True,
    )


@lru_cache(maxsize=3)
def _recent_pdf_bytes(pdf, modified_ns, created_ns, size):
    return pdf.read_bytes()


def _download_bytes(pdf):
    info = pdf.stat()
    if info.st_size > 8 * 1024 * 1024:
        return pdf.read_bytes()
    return _recent_pdf_bytes(pdf, info.st_mtime_ns, info.st_ctime_ns, info.st_size)


def _render_exports(folder):
    papers = _recent_exports(folder)
    if not papers:
        st.caption("导出试卷后，可在这里下载 PDF。")
    for modified, pdf in papers:
        info, action = st.columns([3.6, 1], gap="small", vertical_alignment="center")
        stamp = datetime.fromtimestamp(modified).strftime("%m-%d %H:%M")
        _paper_info(info, pdf.stem, f"PDF  ·  {stamp}")
        try:
            action.download_button(
                "下载", _download_bytes(pdf), file_name=pdf.name, mime="application/pdf",
                key=f"home_download_{pdf.relative_to(folder)}", use_container_width=True,
                help=f"下载 {pdf.name}",
            )
        except OSError:
            action.caption("暂不可用")


def _render_admissions(show_paper):
    try:
        papers = recent_admitted_papers()
    except sqlite3.Error as exc:
        st.warning(f"读取入库记录失败，{exc}")
        return
    if not papers:
        st.caption("试卷正式入库后会显示在这里。")
    for paper in papers:
        info, action = st.columns([3.6, 1], gap="small", vertical_alignment="center")
        name = paper["paper_name"]
        if paper["year"] and str(paper["year"]) not in name:
            name = f'{paper["year"]} 年 {name}'
        if paper["track"] and paper["track"] not in name:
            name += f'（{paper["track"]}）'
        stamp = (paper["admitted_at"] or "")[5:16]
        _paper_info(info, name, f'{paper["question_count"]} 题  ·  {stamp}')
        if action.button("看题", key=f'home_paper_{paper["paper_id"]}', use_container_width=True):
            show_paper(paper["paper_id"], name)


def _render_actions():
    for title, key, destination, mode in (
        ("筛选试题", "search", "🔍\n全局浏览\n与编辑", None),
        ("录入新题", "note_add", "📝\n录入新题", None),
        ("组卷工作台", "description", EXAM, "🖨️ 试卷排版工作台"),
    ):
        st.button(title, key=f"home_{key}", use_container_width=True,
                  on_click=_navigate, args=(destination, mode))


def _render_drafts():
    try:
        drafts = list_exam_drafts()[:3]
    except (OSError, ValueError, sqlite3.Error) as exc:
        st.warning(f"草稿读取失败，{exc}")
        return
    if not drafts:
        return
    with st.expander("继续编辑组卷草稿"):
        for draft in drafts:
            info, action = st.columns([4, 1], vertical_alignment="center")
            count = draft["initial_count"] if draft["initial_count"] is not None else draft["question_count"]
            stamp = datetime.fromisoformat(draft["updated_at"]).astimezone().strftime("%m-%d %H:%M")
            _paper_info(info, draft["name"], f"{count} 题 · {stamp}")
            if action.button("继续编辑", key=f'home_open_{draft["draft_id"]}', use_container_width=True):
                try:
                    st.session_state["exam_draft_pending_workspace"] = load_exam_draft(draft["draft_id"])
                except (OSError, ValueError, sqlite3.Error) as exc:
                    st.error(f"打开草稿失败，{exc}")
                else:
                    _navigate(EXAM)
                    st.rerun()


def _heading(kind, title):
    st.markdown(f'<div class="mc-home-panel {kind}">{title}</div>', unsafe_allow_html=True)


def render_home_workspace(folder: Path, show_paper):
    st.markdown(_STYLE, unsafe_allow_html=True)
    actions, exports, admissions = st.columns([.78, 1.22, 1.22], gap="medium")
    with actions, st.container():
        _heading("quick", "快速开始")
        _render_actions()
    with exports, st.container():
        st.markdown('<span class="mc-home-export-anchor"></span>', unsafe_allow_html=True)
        heading, history = st.columns([2, 1], gap="small", vertical_alignment="center")
        with heading:
            _heading("exported", "最近导出")
        history.button("组卷历史", key="home_history", use_container_width=True,
                       on_click=_navigate, args=(EXAM, "📂 历史组卷浏览"))
        _render_exports(folder)
    with admissions, st.container():
        _heading("admitted", "最近录入")
        _render_admissions(show_paper)
    _render_drafts()


_STYLE = """
<style>
:is([data-testid="element-container"],[data-testid="stElementContainer"]):has(.mc-home-export-anchor) {display:none}
body:has(.mc-home-heading) [data-testid="stAppViewContainer"] .block-container {
    padding-top: .85rem !important;
}
[data-testid="stVerticalBlock"]:has(> [data-testid="element-container"] .mc-home-heading) {
    gap: 0 !important;
}
[data-testid="stHorizontalBlock"]:has(.mc-home-panel.quick) {
    margin: 1.4rem 0 .5rem;
}
body:has(.mc-home-heading) div[data-testid="stMetric"] {
    border-radius: 16px !important;
}
body:has(.mc-home-heading) .mc-home-heading {
    margin-bottom: 1.25rem !important;
}
[data-testid="stMarkdownContainer"]:has(> :is(.mc-home-panel, .mc-home-paper)) {
    margin-bottom: 0 !important;
}
:is([data-testid="element-container"],[data-testid="stElementContainer"]):has(.mc-home-panel:is(.quick,.admitted)),
[data-testid="stHorizontalBlock"]:has(.mc-home-panel.exported):not(:has(.mc-home-panel.quick)) {
    padding-bottom: .75rem;
    border-bottom: 1px solid #e4ddf0;
}
.mc-home-panel {
    display: flex;
    align-items: center;
    gap: .65rem;
    min-height: 2.5rem;
    font-size: 1.15rem;
    font-weight: 700;
    color: var(--mc-text, #292639);
}
.mc-home-panel::before {
    display: grid;
    place-items: center;
    border-radius: 10px;
    width: 2.1rem;
    height: 2.1rem;
    font: bold 1.3rem/1 "Segoe UI Symbol", sans-serif;
}
.mc-home-panel.quick::before {content:"↗";color:#7144ce;background:#eee7ff}
.mc-home-panel.exported::before {content:"↓";color:#306bbb;background:#e6f1ff}
.mc-home-panel.admitted::before {content:"＋";color:#14866d;background:#ddf7ee}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) :is(.mc-home-panel.quick,.mc-home-panel.admitted,.mc-home-export-anchor)) {
    padding: 1.2rem 1.3rem;
    border: 1px solid var(--mc-border, #e4dff0);
    background: var(--mc-surface, #fff);
    border-radius: 18px;
    box-shadow: 0 4px 14px #39256206;
    gap: .75rem !important;
    min-height: 19rem;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .mc-home-panel)
> :is([data-testid="element-container"],[data-testid="stElementContainer"]) {
    max-width: 100% !important;
}
[data-testid="stHorizontalBlock"]:has(.mc-home-panel.quick) :is([data-testid="stButton"],[data-testid="stDownloadButton"]) {
    max-width: 100% !important;
}
[data-testid="stHorizontalBlock"]:has(.mc-home-panel.quick) button {
    border: 0;
    background: #f2edfc;
    color: #6540b0;
    border-radius: 9px;
    padding: .4rem;
    min-height: 2.1rem !important;
    font-weight: 600;
}
[data-testid="stHorizontalBlock"]:has(.mc-home-panel.quick) button:hover {
    background:#e7dcfc;
    color:#4b248e;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .mc-home-panel.quick) [data-testid="stButton"] button {
    justify-content: flex-start;
    padding: 0 1rem;
    min-height: 3.95rem !important;
    border-radius: 12px !important;
    background: #f6f3fd !important;
    border: 1px solid #ece5fc !important;
    color: #432b71 !important;
    width: 100% !important;
    transition: background .15s;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .mc-home-panel.quick) button:hover {
    background: #eae1ff !important;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .mc-home-panel.quick) button::after {
    content: "→";
    margin-left: auto;
    color: #8054c7;
    font-size: 1.2rem;
}
[data-testid="stHorizontalBlock"]:has(.mc-home-paper):not(:has(.mc-home-panel)) {
    min-height: 3.95rem !important;
}
[data-testid="stHorizontalBlock"]:has(.mc-home-paper) + [data-testid="stHorizontalBlock"]:has(.mc-home-paper) {
    position: relative;
}
[data-testid="stHorizontalBlock"]:has(.mc-home-paper) + [data-testid="stHorizontalBlock"]:has(.mc-home-paper)::before {
    content: "";
    position: absolute;
    inset: -.375rem 0 auto;
    border-top: 1px solid #ede9f5;
}
.mc-home-paper { min-width:0; overflow-wrap:anywhere; }
.mc-home-paper strong {
    display:-webkit-box;
    -webkit-line-clamp:2;
    -webkit-box-orient:vertical;
    overflow:hidden;
    font-size:.96rem;
    line-height:1.4;
    font-weight:650;
}
.mc-home-paper small {display:block;font-size:.8rem;color:var(--mc-muted,#746b80);margin-top:.25rem;font-variant-numeric:tabular-nums}
@media (max-width:1100px) {
    [data-testid="stHorizontalBlock"]:has(> :is([data-testid="column"],[data-testid="stColumn"]) .mc-home-panel.quick) {
        flex-wrap:wrap;
    }
    [data-testid="stHorizontalBlock"]:has(.mc-home-panel.quick) > :is([data-testid="column"],[data-testid="stColumn"]) {
        flex:1 1 19rem;
        min-width:0;
    }
}
</style>
"""
