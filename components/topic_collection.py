"""Directory, question intake and reading controls for the topic library."""

import datetime
from html import escape
from pathlib import Path
from urllib.parse import urlencode

import streamlit as st

from services.book_service import (
    BookListFilters,
    count_book_questions,
    list_book_questions,
    list_book_sections,
    list_books,
)
from services.database_service import database_change_token
from services.exam_basket_service import upgrade_basket_refs
from services.smart_exam_service import ref_question_id
from services.export_service import export_topic_to_tex, source_export_default_filename
from services.library_excerpt_service import list_topic_excerpts
from services.paper_service import PaperListFilters, list_paper_questions, list_paper_years, list_papers
from services.topic_service import (
    TopicListFilters,
    add_questions_to_topic,
    count_topic_questions,
    get_topic,
    list_topic_groups,
    list_topic_modules,
    list_topic_questions,
    list_topics,
    resolve_question_lookups,
    save_topic_details,
)


def _marker(name):
    st.markdown(f'<span class="mc-topic-marker mc-topic-{name}"></span>', unsafe_allow_html=True)


def _focus_topic():
    state = st.session_state
    pending = state.pop("topic_collection_pending_topic_id", None)
    if pending:
        state["topic_collection_selected_topic_id"] = pending
        state["topic_collection_module_filter"] = "全部模块"
        state["topic_collection_keyword"] = ""


@st.dialog("专题信息", width="large")
def _edit(db, topic, record):
    tid = topic.get("topic_id", "")
    st.caption("编辑当前专题" if tid else "创建新专题")
    with st.form("topic_details_" + tid):
        left, right = st.columns([1, 2])
        module = left.text_input("大专题", topic.get("module_name") or "", placeholder="如 函数")
        name = right.text_input("专题名称", topic.get("name") or "", placeholder="如 函数单调性")
        desc = st.text_area("专题说明", topic.get("description") or "", height=90)
        a, b = st.columns(2)
        filename = a.text_input(
            "导出文件名", topic.get("file_name") or "", placeholder="可选，如 函数单调性.tex"
        )
        note = b.text_input("导出备注", topic.get("export_note") or "", placeholder="可选")
        if st.form_submit_button("保存修改" if tid else "创建专题", type="primary"):
            try:
                saved = save_topic_details(
                    db,
                    tid,
                    module_name=module,
                    name=name,
                    file_name=filename,
                    description=desc,
                    export_note=note,
                )
            except (ValueError, OSError, RuntimeError) as exc:
                st.error(str(exc))
                return
            record("topic_collection_upsert", details=f"{saved} {name}")
            st.session_state["topic_collection_pending_topic_id"] = saved
            st.session_state["topic_saved_notice"] = "专题已保存"
            st.rerun()


def _directory(db, modules):
    with st.container(border=True):
        _marker("directory")
        st.markdown('<div class="mc-topic-panel-title">专题目录</div>', unsafe_allow_html=True)
        keyword = st.text_input(
            "搜索专题",
            key="topic_collection_keyword",
            placeholder="搜索专题或文件名",
            label_visibility="collapsed",
        )
        labels = {"全部模块": "全部大专题"}
        labels.update({m["module_id"]: m["name"] for m in modules})
        module = st.selectbox(
            "筛选大专题",
            list(labels),
            format_func=labels.get,
            key="topic_collection_module_filter",
            label_visibility="collapsed",
        )
        topics = []
        while True:
            part = list_topics(
                db,
                TopicListFilters(
                    module_id="" if module == "全部模块" else module,
                    keyword=keyword.strip(),
                    limit=200,
                    offset=len(topics),
                ),
            )
            topics.extend(part)
            if len(part) < 200:
                break
        if not topics:
            st.caption("没有匹配的专题" if modules else "还没有专题")
            return None
        index = {r["topic_id"]: r for r in topics}
        state_key = "topic_collection_selected_topic_id"
        current = st.session_state.get(state_key) or st.session_state.get("topic_last_open")
        if current not in index:
            current = next((t["topic_id"] for t in topics if t["question_link_count"]),topics[0]["topic_id"])
        st.session_state[state_key] = current

        def label(k):
            t = index[k]
            prefix = (
                (t.get("module_name") or "未分类专题") + " / "
                if len(modules) > 1 and module == "全部模块"
                else ""
            )
            return f"{prefix}{t['name']}　·　{t['question_link_count']} 题"

        st.markdown(
            f'<div class="mc-topic-directory-count">共 {len(topics)} 个专题</div>', unsafe_allow_html=True
        )
        selected = st.radio(
            "选择专题", list(index), format_func=label, key=state_key, label_visibility="collapsed"
        )
        st.session_state["topic_last_open"] = selected
        return index[selected]


def _export(db, topic, root, record):
    tid = topic["topic_id"]
    key = "topic_export_result_" + tid
    if st.button("导出 TeX", key="topic_export_" + tid, use_container_width=True):
        try:
            folder = (
                Path(root)
                / "exports"
                / "topic_collection_exports"
                / datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            )
            filename = source_export_default_filename("topic", topic)
            path = folder / filename
            if path.parent.resolve() != folder.resolve():
                raise ValueError("请使用不含路径的文件名。")
            folder.mkdir(parents=True, exist_ok=False)
            report = export_topic_to_tex(
                db, tid, str(path), project_root=str(root), resolve_questionassets=True
            )
            st.session_state[key] = (filename, path.read_bytes(), report.get("question_count", 0))
            record("topic_collection_export", details=str(path.relative_to(root)))
        except Exception as exc:
            st.error(f"导出失败。{exc}")
    if key in st.session_state:
        name, data, count = st.session_state[key]
        st.download_button(
            f"下载上次导出 · {count} 题",
            data,
            name,
            "text/x-tex",
            key="topic_dl_" + tid,
            use_container_width=True,
        )


def _summary(db, topic, groups, root, record, intro):
    tid = topic["topic_id"]
    with st.container(border=True):
        _marker("summary")
        name, edit, export = st.columns([4, 1, 1], vertical_alignment="center", gap="small")
        name.markdown(
            f'<div class="mc-topic-path">{escape(topic.get("module_name") or "未分类专题")}</div>'
            f'<div class="mc-topic-name">{escape(topic["name"])}<span>{topic["question_link_count"]} 题</span></div>',
            unsafe_allow_html=True,
        )
        if edit.button("编辑专题", use_container_width=True, key="topic_edit_" + tid):
            _edit(db, topic, record)
        with export:
            _export(db, topic, root, record)
        if topic.get("description"):
            st.write(topic["description"])
        info, problem, answer = st.columns([3.3, 1.25, 1.25], vertical_alignment="center", gap="small")
        file = topic.get("file_name") or source_export_default_filename("topic", topic)
        info.caption(f"{len(groups)} 个分组　·　{file}")
        for col, field, title in [
            (problem, "problem_intro_tex", "试题引言"),
            (answer, "answer_intro_tex", "答案引言"),
        ]:
            ready = bool((topic.get(field) or "").strip())
            if col.button(
                ("✓ " if ready else "＋ ") + title,
                key=f"{tid}_{field}_open",
                use_container_width=True,
                help="已填写，点击编辑" if ready else "尚未填写，点击添加",
            ):
                intro(tid, field)


def _book_ids(db, bid, sid, count):
    return [
        row["question_id"]
        for offset in range(0, count, 200)
        for row in list_book_questions(db, bid, sid, limit=200, offset=offset)
    ]


def merge_basket_ids(db, root, refs, current):
    """Append by formal identity, including old numeric IDs and unambiguous TeX references."""
    known = {r["question_id"] for r in resolve_question_lookups(db, current)["resolved"]}
    refs = upgrade_basket_refs(db, refs, root)
    candidates = [ref_question_id(ref) for ref in refs]
    valid = {r["question_id"] for r in resolve_question_lookups(db, ",".join(candidates))["resolved"]}
    added = []
    missing = 0
    for qid in candidates:
        if not qid or qid not in valid:
            missing += 1
        elif qid not in known:
            added.append(qid)
            known.add(qid)
    merged = current
    if added:
        merged += ("\n" if current.strip() else "") + "，".join(added)
    return merged, len(added), missing


def _request_basket(tid):
    st.session_state["topic_basket_request"] = tid


def _prepare_basket(db, root, tid):
    if st.session_state.pop("topic_basket_request", None) != tid:
        return
    state = st.session_state
    current = state.get(tid + "_ids", state.get("topic_pending_" + tid, ""))
    merged, count, missing = merge_basket_ids(db, root, state.get("exam_selected_qs", []), current)
    state[tid + "_ids"] = state["topic_pending_" + tid] = merged
    state["topic_mode_" + tid] = "按编号"
    state["topic_adding_" + tid] = True
    if count:
        st.toast(f"已带入 {count} 道题，核对后点击「加入专题」。")
    elif not missing:
        st.toast("试题篮中的题目都已在待选编号中。")
    if missing:
        st.warning(f"有 {missing} 道题无法匹配正式题号，已保留在试题篮中。")


def _remember_pending(tid):
    st.session_state["topic_pending_" + tid] = st.session_state[tid + "_ids"]


def _intake(db, tid, options, record, search):
    def add(ids, source):
        if not ids:
            st.warning("请先选定题目或检查编号。")
            return
        result = add_questions_to_topic(db, tid, ids, group_name=group, topic_note=note)
        record("topic_collection_add_questions", details=f"{tid}: {source} qids={len(ids)}")
        st.session_state["topic_add_notice"] = (tid, result)
        st.rerun()

    with st.container(border=True):
        _marker("intake")
        a, basket, b = st.columns([2.45, 1.28, 1.05], gap="small", vertical_alignment="center")
        mode = a.radio(
            "收录方式",
            ["按编号", "按试卷", "按教材 / 教辅"],
            horizontal=True,
            label_visibility="collapsed",
            key="topic_mode_" + tid,
        )
        target, memo = st.columns([1, 2.3], gap="small")
        pick = target.selectbox("目标分组", options, key=tid + "_target")
        group = "" if pick in ("默认分组", "无分组") else pick
        note = memo.text_input("收录备注", key=tid + "_note", placeholder="可选，应用到本次收录的题目")
        basket_size = len(st.session_state.get("exam_selected_qs", []))
        basket.button(
            f"从试题篮带入 · {basket_size} 题",
            key=tid + "_from_basket",
            disabled=not basket_size,
            use_container_width=True,
            help="按篮中顺序追加到题目编号，自动跳过重复项。不会清空试题篮。",
            on_click=_request_basket,
            args=(tid,),
        )
        if b.button(
            "搜索题库选题",
            key=tid + "_search",
            type="primary",
            use_container_width=True,
            help="按知识板块、年份和题目搜索",
        ):
            search(tid, group, note)
        if mode == "按编号":
            st.session_state.setdefault(tid + "_ids", st.session_state.get("topic_pending_" + tid, ""))
            entry, check, submit = st.columns([3.4, 1, 1], gap="small", vertical_alignment="bottom")
            ids = entry.text_area(
                "题目编号",
                placeholder="输入 Q000001 或旧编号，多个编号用逗号、顿号或换行分隔",
                height=72,
                key=tid + "_ids",
                on_change=_remember_pending,
                args=(tid,),
            )
            validate = check.button("检查编号", key=tid + "_check", use_container_width=True)
            submit_now = submit.button(
                "加入专题", key=tid + "_add", use_container_width=True, disabled=not ids.strip()
            )
            if validate or submit_now:
                result = resolve_question_lookups(db, ids)
                resolved = [r["question_id"] for r in result["resolved"]]
                st.caption(f"已识别 {len(resolved)} / {result['input_count']} 个编号")
                if result.get("unresolved"):
                    st.warning("未找到 " + "、".join(result["unresolved"][:12]))
                if submit_now and resolved:
                    if result.get("unresolved"):
                        st.session_state["topic_saved_notice"] = f"已跳过 {len(result['unresolved'])} 个未识别的编号"
                    add(resolved, "ids")
        elif mode == "按试卷":
            y, k = st.columns([1, 2.3])
            year = y.selectbox(
                "年份", ["全部年份"] + [str(n) for n in list_paper_years(db)], key=tid + "_year"
            )
            keyword = k.text_input("试卷关键词", placeholder="卷名或来源", key=tid + "_paper_keyword")
            papers = list_papers(
                db,
                PaperListFilters(
                    year=None if year == "全部年份" else int(year), keyword=keyword.strip(), limit=120
                ),
            )
            if not papers:
                st.info("没有匹配的试卷。")
                return
            choose, send = st.columns([3, 1], vertical_alignment="bottom")
            paper = choose.selectbox(
                "选择试卷",
                papers,
                format_func=lambda r: f"{r['year'] or ''} {r['track'] or ''} {r['paper_name'] or r['source_name']} · {r['question_count']} 题",
                key=tid + "_paper",
            )
            if send.button("加入整卷", use_container_width=True, key=tid + "_add_paper"):
                add([r["question_id"] for r in list_paper_questions(db, paper["paper_id"])], "paper")
        else:
            k, choose = st.columns([1, 2.3])
            keyword = k.text_input("教材关键词", placeholder="书名、出版社或册别", key=tid + "_book_kw")
            books = list_books(db, BookListFilters(keyword=keyword.strip(), limit=120))
            if not books:
                st.info("没有匹配的教材或教辅。")
                return
            book = choose.selectbox(
                "选择教材或教辅",
                books,
                format_func=lambda r: f"{r['title']} {r['grade'] or ''} {r['volume'] or ''} · {r['question_link_count']} 题",
                key=tid + "_book",
            )
            bid = book["book_id"]
            sections = {"": "整本书", **{s["section_id"]: s["title"] for s in list_book_sections(db, bid)}}
            sec, send = st.columns([3, 1], vertical_alignment="bottom")
            sid = sec.selectbox("选择章节", list(sections), format_func=sections.get, key=tid + "_sec_" + bid)
            n = count_book_questions(db, bid, sid)
            if send.button(f"加入 {n} 题", disabled=not n, key=tid + "_add_book", use_container_width=True):
                add(_book_ids(db,bid,sid,n), "book")


def _excerpts(db, tid):
    references = list_topic_excerpts(db, tid)
    if references:
        with st.expander(f"资料摘录 · {len(references)} 条"):
            for item in references:
                st.caption(f"{item['document_title']} · PDF 第 {item['page_number']} 页")
                st.write(item["content"])
                if item["note"]:
                    st.caption(item["note"])
                url = "?" + urlencode({"library_excerpt": item["excerpt_id"]})
                st.markdown(
                    f'<a href="{escape(url,quote=True)}" target="_blank" rel="noopener">在图书馆打开</a>',
                    unsafe_allow_html=True,
                )


def _questions(db, topic, groups, card):
    tid = topic["topic_id"]
    if not topic["question_link_count"]:
        st.markdown(
            '<div class="mc-topic-zero"><strong>还没有收录题目</strong><br>可在上方搜索题库，或在全局浏览时点题目上的「专题收录」。</div>',
            unsafe_allow_html=True,
        )
        return
    group, limit, page, answer = st.columns([2, 1, 1.4, 1], gap="small", vertical_alignment="center")
    values = {None: f"全部分组 · {topic['question_link_count']} 题"}
    values.update({r["group_name"]: r["label"] for r in groups})
    selected = group.selectbox(
        "显示分组",
        list(values),
        format_func=values.get,
        key=tid + "_group_filter",
        label_visibility="collapsed",
    )
    size = limit.selectbox(
        "每页题数",
        [10, 20, 50, 100],
        index=1,
        format_func=lambda n: f"每页 {n} 题",
        key=tid + "_size",
        label_visibility="collapsed",
    )
    n = count_topic_questions(db, tid, selected)
    count = max(1, (n + size - 1) // size)
    num = page.selectbox(
        "页码",
        range(1, count + 1),
        format_func=lambda k: f"第 {k} / {count} 页",
        key=f"{tid}_page_{selected}_{size}",
        label_visibility="collapsed",
    )
    show = answer.toggle("显示解答", value=True, key=tid + "_answers")
    offset = (num - 1) * size
    token = database_change_token(db)
    for i, row in enumerate(list_topic_questions(db, tid, selected, limit=size, offset=offset), offset + 1):
        card(db, row, token, i, show)


def render(db, root, *, record, intro, search, card, group_options, notice, basket=None):
    _focus_topic()
    modules = list_topic_modules(db)
    title, create = st.columns([6, 1], vertical_alignment="center")
    title.markdown(
        '<div class="mc-topic-title"><span aria-hidden="true"><svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M3 4h6l3 2 3-2h6v15h-6l-3 2-3-2H3zM12 6v15"/></svg></span>专题收录</div>',
        unsafe_allow_html=True,
    )
    if create.button(
        "＋ 新建专题", key="topic_collection_new_topic", type="primary", use_container_width=True
    ):
        _edit(db, {}, record)
    if msg := st.session_state.pop("topic_saved_notice", ""):
        st.toast(msg)
    left, right = st.columns([1, 3.6], gap="medium")
    with left:
        selected = _directory(db, modules)
    if basket:
        basket(topic_id=selected["topic_id"] if selected else "")
    with right:
        if not selected:
            st.markdown(
                '<div class="mc-topic-zero"><strong>暂无可展示的专题</strong><br>更换筛选条件，或点击右上角新建专题。</div>',
                unsafe_allow_html=True,
            )
            return
        topic = get_topic(db, selected["topic_id"])
        tid = topic["topic_id"]
        _prepare_basket(db, root, tid)
        groups = list_topic_groups(db, tid)
        _summary(db, topic, groups, root, record, intro)
        _excerpts(db, tid)
        heading, add = st.columns([4, 1], vertical_alignment="center")
        heading.markdown('<div class="mc-topic-panel-title">收录题目</div>', unsafe_allow_html=True)
        toggle = "topic_adding_" + tid
        active = st.session_state.setdefault(toggle, not topic["question_link_count"])
        add.button(
            "收起选题" if active else "＋ 添加题目",
            key=tid + "_toggle",
            use_container_width=True,
            type="secondary" if active else "primary",
            on_click=st.session_state.__setitem__, args=(toggle,not active),
        )
        if active:
            _intake(db, tid, group_options(groups), record, search)
        outcome = st.session_state.pop("topic_add_notice", None)
        if outcome and outcome[0] == tid:
            notice(outcome[1])
        _questions(db, topic, groups, card)
