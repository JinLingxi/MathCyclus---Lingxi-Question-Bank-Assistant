"""Question and excerpt views for one library document."""

import re
from html import escape
from uuid import uuid4

import streamlit as st

from components.library_mind_map import render_mind_map
from services.library_book_service import list_pdf_book_questions
from services.library_excerpt_service import excerpts_markdown, list_document_excerpts, save_excerpt, update_excerpt_details
from services.library_parse_archive import RUNNING_TEXT_TYPES, archive_path, read_archive
from services.library_reader_guide import document_reader_guide, native_page_snippets, reader_index_path
from services.question_db_service import get_question_bundle
from services.topic_service import TopicListFilters, list_topics
from utils.latex_ops import latex_to_markdown

QUESTION_PAGE_SIZE = 12
QUESTION_START = re.compile(r"^\s*(?:例(?:题)?\s*\d+|第\s*\d+\s*题|思考题)\s*[：:、.．]?\s*\S")
CONTENT_LABELS = {"title": "标题", "formula": "公式", "table": "表格文字", "image": "图注"}
ABSTRACT_TRANSITION = re.compile(
    r"^(?:本(?:文|研究|文的研究)|基于(?:分析|研究|调查)|根据(?:分析|研究|调查)|"
    r"(?:研究|调查|分析|结果)表明|研究发现|最后|综上|本研究成果|作者(?:提出|建议))"
)
ABSTRACT_FOCUS = re.compile(
    r"数学建模素养|数学核心素养|空间向量基本定理|贝叶斯公式|批判性思维|关键能力|"
    r"基于分析结果|研究发现|结果表明|研究表明|调查发现|"
    r"\d{4}\s*[—–-]\s*\d{4}\s*年?"
)


def _abstract_paragraphs(text):
    paragraph = ""
    parts = re.split(r"(?<=[。！？])|(?<=[．.])(?=\s*[\u4e00-\u9fff])", text)
    for sentence in filter(None, map(str.strip, parts)):
        if paragraph and (ABSTRACT_TRANSITION.match(sentence) or len(paragraph) >= 140):
            yield paragraph
            paragraph = ""
        paragraph += sentence
    if paragraph:
        yield paragraph


def _abstract_markup(text):
    def format_paragraph(paragraph):
        parts = ABSTRACT_FOCUS.split(paragraph)
        matches = iter(ABSTRACT_FOCUS.findall(paragraph))
        return escape(parts[0]) + "".join(
            f"<strong>{escape(match)}</strong>{escape(rest)}" for match, rest in zip(matches, parts[1:])
        )

    return '<div class="mc-library-abstract">' + "".join(
        f"<p>{format_paragraph(paragraph)}</p>" for paragraph in _abstract_paragraphs(text)
    ) + "</div>"


def _page_label(pages):
    if not pages:
        return ""
    value = f"{pages[0]}–{pages[-1]}" if len(pages) > 1 and pages[-1] - pages[0] + 1 == len(pages) else "、".join(map(str, pages))
    return f"PDF 第 {value} 页"


def _load_recognition(db_path, document):
    try:
        return read_archive(db_path, document)
    except (OSError, ValueError):
        st.caption("这份资料的解析归档暂时无法读取。")
        return None


@st.cache_data(show_spinner=False, max_entries=48)
def _cached_reader_guide(db_path, document, path, pdf_stamp, archive_stamp, index_stamp):
    return document_reader_guide(db_path, document, path)


def _guide_jump(label, item, *, key, locate, primary=False, full_width=False):
    if st.button(label, key=key, type="primary" if primary else "secondary", use_container_width=full_width):
        locate(item)
        st.rerun()


@st.fragment
def render_reading_guide(db_path, document, path, *, locate):
    document_id = document["document_id"]
    stored = archive_path(db_path, document)
    stamp = stored.stat().st_mtime_ns if stored.is_file() else 0
    index = reader_index_path(db_path, document)
    index_stamp = index.stat().st_mtime_ns if index.is_file() else 0
    guide = _cached_reader_guide(db_path, document, path, path.stat().st_mtime_ns, stamp, index_stamp)
    book = document["category"] in {"教材", "教辅"}
    if book:
        toc = guide["toc"]
        if toc:
            _guide_jump(f'查看目录 · 第 {toc["page"]} 页', toc, key=f"reader_toc_{document_id}",
                        locate=locate, primary=True, full_width=True)
        else:
            st.caption("目录页待核对")
    if document["category"] == "教辅" and guide["body_index"]:
        tabs = ("正文索引", "思维导图", "摘句")
        guide = {**guide, "mind_map": [[0, "", item["text"], item["page"]] for item in guide["body_index"]]}
    elif book:
        tabs = ("章节导览", "章节概览", "摘句")
    else:
        tabs = ("思维导图", "正文索引", "摘要", "摘句")
    with st.container():
        st.markdown('<span class="mc-library-view-anchor" aria-hidden="true"></span>', unsafe_allow_html=True)
        view = st.radio("阅读辅助", tabs, horizontal=True, key=f"reading_guide_tab_{document_id}",
                        label_visibility="collapsed")
    if view == "思维导图":
        render_mind_map(document, guide, locate)
        return
    if view == "正文索引":
        headings = guide["body_index"] or guide["headings"]
        if not headings:
            st.caption("正文索引待核对。")
            return
        selected = st.selectbox(
            "正文位置", range(len(headings)), key=f"reader_body_section_{document_id}",
            format_func=lambda i: f'{headings[i]["text"]} · PDF 第 {headings[i]["page"]} 页',
        )
        _guide_jump("查看正文", headings[selected], key=f"reader_body_jump_{document_id}", locate=locate)
        return
    if view == "章节导览":
        headings = guide["headings"]
        if not headings:
            st.caption("这份资料暂无可用的章节导览。")
            return
        selected = st.selectbox(
            "章节和标题", range(len(headings)), key=f"reader_heading_{document_id}",
            format_func=lambda index: f'{headings[index]["text"]} · 第 {headings[index]["page"]} 页',
        )
        _guide_jump("定位到章节", headings[selected], key=f"reader_heading_jump_{document_id}",
                    locate=locate, full_width=True)
        return

    if view in {"摘要", "章节概览"}:
        heading, items = guide["abstract_label"], guide["abstract"]
    else:
        heading = "原文摘句"
        saved = list_document_excerpts(db_path, document_id)
        items = [{"page": item["page_number"], "text": item["content"], "boxes": item["boxes"]} for item in saved[:3]]
        existing = {item["text"] for item in items}
        items.extend(item for item in guide["quotes"] if item["text"] not in existing)
    if not items:
        st.caption(f"这份资料暂无可展示的{heading}。")
        return
    if heading == "章节概览":
        for index, item in enumerate(items):
            if item.get("in_contents"):
                st.caption(f'{item["text"]} · 正文起始页待核对')
                continue
            _guide_jump(f'{item["text"]} · 第 {item["page"]} 页', item,
                        key=f"reader_chapter_overview_{document_id}_{index}", locate=locate, full_width=True)
        return
    st.markdown(f"**{heading}**")
    for index, item in enumerate(items):
        markup = _abstract_markup(item["text"]) if view == "摘要" else f'<p class="mc-library-guide-quote">{escape(item["text"])}</p>'
        st.markdown(markup, unsafe_allow_html=True)
        label = "查看正文" if heading == "阅读摘要" else "定位原文"
        _guide_jump(f'{label} · 第 {item["page"]} 页', item, key=f"reader_guide_{view}_{document_id}_{index}", locate=locate)


def _render_question_card(db_path, row, *, locate_book, show_question, add_to_topic, render_stem):
    exercise = row["exercise"]
    if row["column"] and row["column"] not in exercise:
        exercise = " ".join(filter(None, (row["column"], exercise)))
    if row["sub_number"]:
        exercise += f"（{row['sub_number']}）"
    question_id = row["question_id"]
    label = " · ".join(filter(None, (exercise, question_id)))
    printed = f"书本第 {row['printed_page']} 页" if row["printed_page"] is not None else ""
    location = " · ".join(filter(None, (row["section"], printed, _page_label(row["pages"]))))
    with st.container(border=True):
        st.markdown(
            f'<div class="mc-library-detail-question"><strong>{escape(label)}</strong>'
            f'<p class="mc-library-meta">{escape(location)}</p></div>',
            unsafe_allow_html=True,
        )
        bundle = get_question_bundle(db_path, question_id)
        question = bundle.get("question")
        if question and render_stem:
            render_stem(question, bundle["assets"])
        elif question and question.get("stem_tex"):
            st.markdown(latex_to_markdown(question["stem_tex"], show_title=False))
        else:
            st.caption("暂无可显示的题干。")
        read, position, topic = st.columns(3, gap="small")
        if show_question and read.button("看题与解答", key=f"library_question_read_{row['id']}", use_container_width=True):
            show_question(db_path, question_id)
        position.button(
            "定位原文", key=f"library_question_locate_{row['id']}", use_container_width=True,
            on_click=locate_book, args=(row["id"],), disabled=not row["pages"],
        )
        if add_to_topic and topic.button("加入专题", key=f"library_question_topic_{row['id']}", use_container_width=True):
            add_to_topic(db_path, question_id)


def render_document_questions(db_path, document, *, open_location, locate_book, save_for_excerpt,
                              show_question, add_to_topic, render_stem=None):
    document_id = document["document_id"]
    rows = list_pdf_book_questions(db_path, document)
    if rows:
        sections = dict.fromkeys(row["section"] for row in rows)
        columns = dict.fromkeys(row["column"] for row in rows if row["column"])
        page_key = f"library_questions_page_{document_id}"

        def set_page(number):
            st.session_state[page_key] = number

        with st.container():
            st.markdown('<span class="mc-library-questions-split" aria-hidden="true"></span>', unsafe_allow_html=True)
            filters, results = st.columns([1, 3], gap="medium")
        with filters:
            st.caption(f"本资料已挂载 {len(rows)} 条题目来源")
            section = st.selectbox("章节", ("全部章节", *sections), key=f"library_section_{document_id}",
                                   on_change=set_page, args=(1,))
            group = st.selectbox("栏目", ("全部栏目", *columns), key=f"library_column_{document_id}",
                                 on_change=set_page, args=(1,))
            keyword = st.text_input("题目关键词", key=f"library_stem_filter_{document_id}",
                                    on_change=set_page, args=(1,)).strip().casefold()
            visible = [
                row for row in rows
                if (section == "全部章节" or row["section"] == section)
                and (group == "全部栏目" or row["column"] == group)
                and keyword in f"{row['question_id']} {row['exercise']} {row['stem_preview'] or ''}".casefold()
            ]
            pages = (len(visible) + QUESTION_PAGE_SIZE - 1) // QUESTION_PAGE_SIZE
            if len(visible) != len(rows):
                st.caption(f"符合筛选的题目有 {len(visible)} 道")
            page = 1
            if pages > 1:
                if not 1 <= (st.session_state.get(page_key) or 1) <= pages:
                    set_page(1)
                page = st.selectbox("题目列表页码", range(1, pages + 1), key=page_key,
                                    format_func=lambda number: f"{number} / {pages}")
                previous, following = st.columns(2, gap="small")
                previous.button("上一页", key=f"{page_key}_previous", use_container_width=True,
                                disabled=page == 1, on_click=set_page, args=(page - 1,))
                following.button("下一页", key=f"{page_key}_next", use_container_width=True,
                                 disabled=page == pages, on_click=set_page, args=(page + 1,))
        with results:
            if not visible:
                st.info("当前筛选没有符合条件的题目。")
            start = (page - 1) * QUESTION_PAGE_SIZE
            if visible:
                with st.container():
                    st.markdown('<span class="mc-library-questions-grid" aria-hidden="true"></span>', unsafe_allow_html=True)
                    for row in visible[start:start + QUESTION_PAGE_SIZE]:
                        _render_question_card(db_path, row, locate_book=locate_book, show_question=show_question,
                                              add_to_topic=add_to_topic, render_stem=render_stem)
    else:
        st.info("这份资料暂无已核对的题目挂载。")

    archive = _load_recognition(db_path, document)
    if not archive:
        return
    mapped = {number for row in rows for number in row["pages"]}
    candidates = [
        (page["page_number"], index, block)
        for page in archive["pages"] if page["page_number"] not in mapped
        for index, block in enumerate(page["blocks"])
        if block["type"] == "text" and len(block["text"]) >= 16 and QUESTION_START.match(block["text"])
    ]
    if candidates:
        with st.expander(f"待核对题段 · {len(candidates)} 处"):
            choice = st.selectbox(
                "识别片段", range(len(candidates)), key=f"library_candidate_{document_id}",
                format_func=lambda n: f'PDF 第 {candidates[n][0]} 页 · {candidates[n][2]["text"][:60]}',
            )
            number, _, block = candidates[choice]
            st.write(block["text"])
            boxes = [block["bbox"]] if block["bbox"] else []
            jump, collect = st.columns(2)
            jump.button("定位题段", key=f"library_candidate_locate_{document_id}", on_click=open_location,
                        args=(number, boxes, block["text"]))
            collect.button("存为摘录", key=f"library_candidate_collect_{document_id}", on_click=save_for_excerpt,
                           args=(number, block["text"], boxes))


def stage_excerpt(document_id, page, content, boxes):
    st.session_state[f"library_excerpt_draft_{document_id}"] = {
        "key": uuid4().hex, "page": page, "content": content, "boxes": boxes,
    }
    st.session_state[f"library_guide_pending_page_{document_id}"] = page


def _render_excerpt_form(db_path, document):
    document_id = document["document_id"]
    state_key = f"library_excerpt_draft_{document_id}"
    draft = st.session_state.get(state_key)
    if not draft:
        return
    topics = {topic["topic_id"]: topic["name"] for topic in list_topics(db_path, TopicListFilters(limit=200))}
    with st.form(f"library_save_excerpt_{draft['key']}"):
        st.markdown("**新建摘录**")
        page = st.number_input("PDF 页码", min_value=1, max_value=document["page_count"], value=draft["page"], step=1)
        content = st.text_area("原文", value=draft["content"], height=115)
        note = st.text_area("我的笔记", height=85)
        linked = st.text_input("关联题目", placeholder="例如 Q041637，多个题号用逗号或空格分隔")
        topic = st.selectbox("收录到专题", ["", *topics], format_func=lambda key: topics.get(key, "仅保存到本资料"))
        save, cancel = st.columns(2)
        submitted = save.form_submit_button("保存摘录", type="primary", use_container_width=True)
        dismissed = cancel.form_submit_button("取消", use_container_width=True)
    if dismissed:
        st.session_state.pop(state_key, None)
        st.rerun()
    if submitted:
        try:
            save_excerpt(db_path, document_id, page, content, note=note, topic_id=topic or None,
                         boxes=draft["boxes"] if page == draft["page"] else [], question_ids=_question_ids(linked))
        except (ValueError, OSError) as exc:
            st.error(str(exc))
            return
        st.session_state.pop(state_key, None)
        st.session_state["library_notice"] = "笔记已保存。"
        st.rerun()


def _question_ids(text):
    return list(dict.fromkeys(value.upper() for value in re.split(r"[\s,，、]+", text.strip()) if value))


def _render_note_details_form(db_path, document, item):
    editing = f"library_edit_note_{document['document_id']}"
    if st.session_state.get(editing) != item["excerpt_id"]:
        return
    topics = {topic["topic_id"]: topic["name"] for topic in list_topics(db_path, TopicListFilters(limit=200))}
    if item["topic_id"]:
        topics.setdefault(item["topic_id"], item["topic_name"] or item["topic_id"])
    options = ["", *topics]
    with st.form(f"library_note_details_{item['excerpt_id']}"):
        note = st.text_area("我的笔记", value=item["note"], height=85)
        topic = st.selectbox("收录到专题", options, index=options.index(item["topic_id"] or ""),
                             format_func=lambda key: topics.get(key, "仅保存到本资料"))
        linked = st.text_input("关联题目", value="、".join(item["question_ids"]),
                               placeholder="多个题号用逗号或空格分隔")
        save, cancel = st.columns(2)
        submitted = save.form_submit_button("保存修改", type="primary", use_container_width=True)
        dismissed = cancel.form_submit_button("取消", use_container_width=True)
    if submitted:
        try:
            update_excerpt_details(db_path, item["excerpt_id"], document["document_id"],
                                   note=note, topic_id=topic or None, question_ids=_question_ids(linked))
        except ValueError as exc:
            st.error(str(exc))
            return
    if submitted or dismissed:
        st.session_state.pop(editing, None)
        st.rerun()


def _render_note_card(db_path, document, item, *, open_location, show_question):
    ident = item["excerpt_id"]
    with st.container(border=True):
        details = [f"PDF 第 {item['page_number']} 页", item["topic_name"]]
        st.caption(" · ".join(filter(None, details)))
        st.markdown(f'<blockquote class="mc-library-note-excerpt">{escape(item["content"])}</blockquote>',
                    unsafe_allow_html=True)
        if item["note"]:
            st.markdown(f'<div class="mc-library-page-text">{escape(item["note"])}</div>', unsafe_allow_html=True)
        view, edit, relations = st.columns(3, gap="small")
        view.button("回到原文", key=f"library_excerpt_locate_{ident}", use_container_width=True,
                    on_click=open_location, args=(item["page_number"], item["boxes"], item["content"]))
        if edit.button("编辑笔记", key=f"library_note_edit_{ident}", use_container_width=True):
            st.session_state[f"library_edit_note_{document['document_id']}"] = ident
        if item["question_ids"]:
            if show_question:
                with relations.popover(f"关联题目 · {len(item['question_ids'])}", use_container_width=True):
                    for question_id in item["question_ids"]:
                        if st.button(question_id, key=f"library_note_question_{ident}_{question_id}", use_container_width=True):
                            show_question(db_path, question_id)
            else:
                relations.caption("、".join(item["question_ids"]))
        _render_note_details_form(db_path, document, item)


def render_document_notes(db_path, document, path, *, open_location, save_for_excerpt, get_native_text, show_question):
    document_id = document["document_id"]
    notes = list_document_excerpts(db_path, document_id)
    page_key = f"library_note_source_page_{document_id}"
    current = st.session_state.pop(f"library_guide_pending_page_{document_id}", None)
    if current is not None:
        st.session_state[page_key] = current
    st.session_state.setdefault(page_key, 1)

    search, create, export = st.columns([3, 1.35, 1.35], gap="small", vertical_alignment="bottom")
    keyword = search.text_input("搜索笔记", key=f"library_note_search_{document_id}",
                                placeholder="原文、笔记、专题或题号").strip().casefold()
    create.button("新建笔记", key=f"library_manual_excerpt_{document_id}", on_click=save_for_excerpt,
                  args=(st.session_state[page_key], "", []), type="primary", use_container_width=True)
    export.download_button("导出 Markdown", excerpts_markdown(document["title"], notes),
                           file_name=f'{document["title"]} - 读书笔记.md', mime="text/markdown", disabled=not notes,
                           key=f"library_excerpt_export_{document_id}", use_container_width=True)
    _render_excerpt_form(db_path, document)
    _render_recognized_source(db_path, document, path, open_location=open_location, save_for_excerpt=save_for_excerpt,
                              get_native_text=get_native_text, page_key=page_key)

    if not notes:
        st.caption("还没有读书笔记。可在阅读 PDF 时保存定位片段，也可在这里新建。")
        return
    visible = [
        item for item in notes
        if keyword in " ".join(filter(None, (item["content"], item["note"], item["topic_name"], *item["question_ids"]))).casefold()
    ]
    if not visible:
        st.info("没有找到符合关键词的笔记。")
    for item in visible:
        _render_note_card(db_path, document, item, open_location=open_location, show_question=show_question)


def _render_recognized_source(db_path, document, path, *, open_location, save_for_excerpt, get_native_text, page_key):
    document_id = document["document_id"]
    with st.expander("从识别内容摘录"):
        archive = _load_recognition(db_path, document)
        number = st.number_input("PDF 页码", min_value=1, max_value=document["page_count"], step=1, key=page_key)
        page = next((item for item in archive["pages"] if item["page_number"] == number), {}) if archive else {}
        snippets = [block for block in page.get("blocks", []) if block["type"] not in RUNNING_TEXT_TYPES]
        if not snippets:
            snippets = [
                {"type": item["type"], "text": item["text"], "bbox": next(iter(item["boxes"]), None)}
                for item in native_page_snippets(path, number, paper=document["category"] == "论文")
            ]
            if not snippets and (native := get_native_text(number)):
                snippets = [{"type": "text", "text": native, "bbox": None}]
        if snippets:
            pos = st.selectbox("内容片段", range(len(snippets)), key=f"library_snippet_{document_id}_{number}",
                               format_func=lambda idx: f'{CONTENT_LABELS.get(snippets[idx]["type"], "正文")} · {snippets[idx]["text"][:72]}')
            snippet = snippets[pos]
            if snippet["type"] == "formula" and snippet.get("latex"):
                st.latex(snippet["latex"][0])
            else:
                st.markdown(f'<div class="mc-library-page-text">{escape(snippet["text"])}</div>',
                            unsafe_allow_html=True)
            boxes = [snippet["bbox"]] if snippet["bbox"] else []
            locate, collect = st.columns(2)
            locate.button("定位片段", key=f"library_snippet_locate_{document_id}", on_click=open_location,
                          args=(number, boxes, snippet["text"]))
            collect.button("存为摘录", key=f"library_snippet_collect_{document_id}", on_click=save_for_excerpt,
                           args=(number, snippet["text"], boxes))
        else:
            st.caption("这一页暂无可摘录的识别文字。")
