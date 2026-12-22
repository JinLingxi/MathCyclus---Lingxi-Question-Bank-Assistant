"""Native textbook selection and review inside the library workspace."""

import re
import sqlite3

from services.database_service import readonly_database_connection, database_change_token
import streamlit as st
from streamlit import runtime
from streamlit.runtime.scriptrunner import get_script_run_ctx

from services import smartedu_textbooks as books
from services.document_library_service import save_document


def _back():
    st.session_state["library_textbooks_open"] = False


def _review(db_path, root, open_document):
    heading, refresh = st.columns([2, 1], vertical_alignment="center")
    heading.markdown("#### 下载记录")
    refresh.button("刷新记录", use_container_width=True)
    files = books.inbox_files()
    if not files:
        st.markdown('<div class="mc-book-empty"><strong>暂无下载的教材</strong><br>下载完成后，可在这里核对名称、版本和年份。</div>', unsafe_allow_html=True)
        return
    path = st.selectbox(f"已下载 {len(files)} 册", files, format_func=lambda file: file.name)
    if path is None:
        return
    title = re.sub(r"（[0-9a-f-]{36}）$", "", path.stem)
    with st.form("library_review_" + path.name):
        name = st.text_input("资料名称", title)
        version, edition = st.columns(2)
        folder = version.text_input("教材文件夹", placeholder="如 人教A版")
        revision = edition.text_input("版次", placeholder="如 2026年版")
        publisher, year = st.columns(2)
        press = publisher.text_input("出版社")
        published = year.text_input("出版年份", max_chars=4)
        if not st.form_submit_button("收录到图书馆", type="primary"):
            return
    if published and not re.fullmatch("[0-9]{4}", published):
        st.warning("请填写四位出版年份，或留空。")
        return
    try:
        if path not in books.inbox_files():
            raise ValueError("文件已变化，请刷新记录。")
        with path.open("rb") as file, st.spinner("正在检查并收录教材…"):
            doc_id, added = save_document(db_path, file, path.name, title=name, category="教材",
                                          publisher=press, edition=revision, folder_path=folder,
                                          publication_year=int(published) if published else None, root=root)
    except (OSError, ValueError, sqlite3.Error) as exc:
        st.error(str(exc))
        return
    _back()
    open_document(doc_id)
    st.session_state["library_notice"] = "教材已收录。" if added else "该教材已收录，已打开原条目。"
    st.rerun()


RESOURCES = {
    "国家智慧教育平台 ↗": books.PLATFORM,
    "教材改版对照 ↗": "https://github.com/hellowinter2025/textbook-revision-2024-2026/blob/main/docs/改版对照总览.md",
    "GitHub 教材库 ↗": "https://github.com/TapXWorld/ChinaTextbook#高中数学",
}
# Published text-difference counts for the 2024 vs 2026 comparison, not question counts.
REVISIONS = {
    "人教A版": {"必修第一册": 50, "必修第二册": 51, "选择性必修第一册": 16,
              "选择性必修第二册": 17, "选择性必修第三册": 9},
    "人教B版": {"选择性必修第一册": 2, "选择性必修第二册": 14, "选择性必修第三册": 0},
    "苏教版": {"必修第一册": 8, "必修第二册": 12, "选择性必修第一册": 0, "选择性必修第二册": 3},
    "湘教版": {}, "沪教版": {}, "鄂教版": {}, "北师大版": {},
}


@st.cache_data(show_spinner=False, max_entries=4)
def _inventory(db_path, token):
    with readonly_database_connection(db_path) as conn:
        documents = conn.execute("""
            SELECT f.path, d.document_id FROM library_folder f
            JOIN library_document_folder m USING(folder_id)
            JOIN library_document d USING(document_id)
            WHERE f.category='教材' AND d.category='教材'
        """).fetchall()
        rows = conn.execute("""
            SELECT b.title,b.volume,COUNT(DISTINCT l.question_id)
            FROM book b JOIN book_exercise_question l USING(book_id)
            WHERE b.source_code='JC'
            GROUP BY b.book_id ORDER BY length(b.volume),b.volume
        """).fetchall()
    result = []
    for series, changes in REVISIONS.items():
        ids = {did for path, did in documents if path.split("/")[0] == series and "二期课改" not in path}
        volumes = [(title, vol, count) for title, vol, count in rows if title.startswith(series + "高中数学")]
        result.append((series, len(ids), volumes))
    return result


def render_downloads(db_path, root, open_document, *, render_stem=None):
    title, back = st.columns([5, 1], vertical_alignment="center")
    title.markdown("## 教材资源中心")
    back.button("返回图书馆", on_click=_back, use_container_width=True)
    mode = st.radio("教材工具", ["资源与馆藏", "版本更新与复核"], horizontal=True,
                    label_visibility="collapsed", key="library_textbook_tool")
    if mode == "版本更新与复核":
        from components.textbook_review import render
        render(db_path, root, render_stem=render_stem)
        return
    st.caption("高中数学 · 点击下方入口在新标签页查看原始资料。下载后可返回图书馆上传 PDF。")
    for column, (name, url) in zip(st.columns(3), RESOURCES.items()):
        column.link_button(name, url, use_container_width=True)
    items = _inventory(db_path, database_change_token(db_path))
    with st.container(border=True):
        st.markdown("#### 教材版本与修订记录")
        st.caption("馆藏按 PDF 份数统计，题库按已关联题目的教材册数统计。同一册可能有多份 PDF。")
        rows = []
        for series, copies, volumes in items:
            changes = REVISIONS[series]
            coverage = f"{len(changes)} 册 · {sum(changes.values())} 处" if changes else "未查到逐册对照"
            if series == "人教B版":
                coverage += "（仅选择性必修）"
            rows.append({"教材版本": series, "馆藏 PDF": copies, "题库册数": len(volumes),
                         "关联题数": sum(n for _, _, n in volumes), "2024 → 2026 文字对照": coverage})
        st.dataframe(rows, hide_index=True, use_container_width=True, height=285)
        st.caption("对照数据来自上方 GitHub 改版对照项目，核对日期为 2026 年 12 月 19 日。改动处数包含正文和例题等内容，不能直接换算成受影响的题数。")
    with st.expander("查看各册题数和改动处数"):
        series = st.selectbox("教材版本", list(REVISIONS))
        volumes = next(v for s, _, v in items if s == series)
        if volumes:
            st.dataframe([{"题库教材": title, "册别": vol, "关联题数": n,
                           "文字改动": f"{REVISIONS[series][vol]} 处" if vol in REVISIONS[series] else "缺少对照"}
                          for title, vol, n in volumes], hide_index=True, use_container_width=True)
        else:
            st.caption("暂未关联题目。")
    ctx = get_script_run_ctx()
    client = runtime.get_instance().get_client(ctx.session_id) if ctx else None
    if books.local_session(getattr(getattr(client, "request", None), "remote_ip", None)) and books.inbox_files():
        with st.expander("收录本机已下载的教材"):
            _review(db_path, root, open_document)


