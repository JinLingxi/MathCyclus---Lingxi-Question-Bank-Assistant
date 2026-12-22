"""Shared browse rail and source-paper reader."""

from html import escape
from math import ceil
import sqlite3
import streamlit as st
from components import literacy, task_ratings
from services.paper_browser import SERIES, catalogue, paper_rows, paper_workspace
from services.smart_exam_service import question_ref
from services.exam_draft_service import capture_exam_workspace, save_exam_draft

STYLE = """
<style>
body:has(.mc-browser-rail) .block-container {padding-top:1.35rem!important}
body:has(.mc-browser-rail) div[data-testid="stVerticalBlock"]:has(> .element-container .mc-browser-rail) {
    background:var(--mc-surface,#fffeff)!important;border:1px solid var(--mc-border,#ded7ee)!important;
    border-radius:15px!important;padding:.92rem .85rem 1rem 1rem!important;
    gap:.58rem!important;scrollbar-gutter:auto!important;
}
body .element-container:has(.mc-browser-rail,.mc-paper-index,.mc-pair-marker) {display:none!important}
body:has(.mc-browser-rail) .mc-db-sidebar-section-label {font-size:1.02rem!important;color:#423556;margin:.25rem 0 .1rem!important}
body:has(.mc-browser-rail) .mc-db-sidebar-section-break {height:1px!important;margin:.55rem 0!important;background:#ece6f6}
:is([aria-label="浏览方式"],[aria-label="试卷视图"],[aria-label="每行页数"])[role="radiogroup"] {
    display:flex;gap:3px!important;padding:4px;background:#f0ecfa;border-radius:10px;flex-wrap:wrap;}
[role="radiogroup"][aria-label="浏览方式"] {width:100%;}
[role="radiogroup"][aria-label="浏览方式"] label {flex:1;justify-content:center}
[role="radiogroup"]:is([aria-label="浏览方式"],[aria-label="试卷视图"],[aria-label="每行页数"]) label {
    position:relative;cursor:pointer;margin:0!important;padding:.42rem .65rem!important;border-radius:7px;white-space:nowrap}
[role="radiogroup"]:is([aria-label="浏览方式"],[aria-label="试卷视图"],[aria-label="每行页数"]) label>div:first-child {position:absolute;opacity:0}
[role="radiogroup"]:is([aria-label="浏览方式"],[aria-label="试卷视图"],[aria-label="每行页数"]) label:has(input:checked) {background:white;box-shadow:0 1px 5px #44207714}
[role="radiogroup"]:is([aria-label="浏览方式"],[aria-label="试卷视图"],[aria-label="每行页数"]) label:has(input:checked) p {font-weight:700;color:#643abb!important}
[role="radiogroup"]:is([aria-label="浏览方式"],[aria-label="试卷视图"],[aria-label="每行页数"]) label:has(input:focus-visible) {outline:2px solid #7052ba}
.mc-paper-name {font-size:1.04rem;font-weight:700;overflow-wrap:anywhere}
.mc-paper-info {font-size:.87rem;color:#756887;margin:.25rem 0}
.mc-paper-type {color:#6345a4;font-size:.85rem;background:#f1ecff;padding:.25rem .5rem;border-radius:6px;margin-right:.55rem}
[data-testid="stVerticalBlockBorderWrapper"]:has(>div>[data-testid="stVerticalBlock"]> .element-container .mc-paper-index) {
    background:var(--mc-surface,#fff);padding:.6rem 1rem;border-radius:15px!important;border-color:#dfd8ee!important}
[data-testid="stVerticalBlock"]:has(> .element-container .mc-paper-index)>[data-testid="stHorizontalBlock"] {border-bottom:1px solid #eeeaf6;padding-block:.6rem;}
[data-testid="stVerticalBlock"]:has(> .element-container .mc-paper-index)>[data-testid="stHorizontalBlock"]:last-child {border:0}
@media(min-width:1250px){
[data-testid="stVerticalBlock"]:has(>.element-container .mc-pair-marker) {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));align-items:start}
}
@media(max-width:860px){
body:has(.mc-browser-rail) div[data-testid="stHorizontalBlock"]:has(.mc-browser-rail){grid-template-columns:minmax(0,1fr)!important}
body:has(.mc-browser-rail) div[data-testid="stHorizontalBlock"]:has(.mc-browser-rail)>div:first-child{position:relative!important;top:auto!important;}
body:has(.mc-browser-rail) div[data-testid="stVerticalBlock"]:has(> .element-container .mc-browser-rail) {max-height:42vh!important}
}
body:has(.mc-browser-rail) [data-testid="stVerticalBlock"]:has(> .element-container .mc-db-browse-anchor) {gap:0!important;}
[data-testid="stVerticalBlock"]:has(> .element-container .mc-browser-rail) iframe {max-width:100%!important}
[data-testid="stVerticalBlock"]:has(> .element-container .mc-paper-index) {gap:0!important}
[data-testid="stVerticalBlock"]:has(> .element-container .mc-paper-index)>[data-testid="stHorizontalBlock"] {padding-block:.9rem!important}
[data-testid="stVerticalBlock"]:has(> .element-container .mc-paper-index) .element-container:has(.mc-paper-info) {margin:0!important}
[data-testid="stVerticalBlock"]:has(> .element-container .mc-source-paper) {
    .mc-sheet-source {margin:.45rem 0;padding:0}
    .mc-sheet-running {margin-bottom:1.2rem;}
    >[data-testid="stHorizontalBlock"] {margin:1.15rem 0 .45rem!important}
    >[data-testid="stHorizontalBlock"] button {min-height:30px!important;padding:.2rem .35rem!important;border-radius:7px!important}
    >[data-testid="stHorizontalBlock"] button p {font:600 13px/1.4 "Microsoft YaHei",sans-serif!important;margin:0!important}
    .mc-sheet-end {margin-top:2rem!important}
    .katex-display {max-width:100%;overflow-x:auto}
}
</style>
"""


def rail():
    st.markdown(
        STYLE + '<span class="mc-browser-rail mc-db-browse-left-anchor"></span>', unsafe_allow_html=True
    )
    state = st.session_state
    state.setdefault("browse_view_picker", state.get("browse_last_view", "试题浏览"))
    state["browse_last_view"] = st.radio(
        "浏览方式",
        ["试题浏览", "试卷浏览"],
        key="browse_view_picker",
        horizontal=True,
        label_visibility="collapsed",
    )


def heading(title):
    st.markdown(f'<div class="mc-db-sidebar-section-label">{title}</div>', unsafe_allow_html=True)


def select_paper(pid=None):
    st.session_state["source_paper_selected"] = pid


def reset_filters():
    st.session_state["source_paper_filters"] = {}
    for key in list(st.session_state):
        if key.startswith("sp_filter_"):
            del st.session_state[key]
    filter_changed()


def filter_changed():
    select_paper()
    st.session_state["source_paper_page"] = 1


def filters(papers):
    saved = st.session_state.setdefault("source_paper_filters", {})

    def field(k, fn, *args, default=None, **kwargs):
        key = "sp_filter_" + k
        if k in saved and key not in st.session_state:
            st.session_state[key] = saved[k]
        value = fn(*args, key=key, on_change=filter_changed, **kwargs)
        saved[k] = value
        return value

    heading("查找试卷")
    word = field(
        "query",
        st.text_input,
        "试卷名称",
        label_visibility="collapsed",
        placeholder="输入试卷名称、学校或地区",
    )
    codes = sorted(
        {p["paper_series"] for p in papers}, key=lambda c: list(SERIES).index(c) if c in SERIES else 99
    )
    code = field(
        "series", st.selectbox, "试卷类型", [""] + codes, format_func=lambda v: SERIES.get(v, v or "全部类型")
    )
    years = sorted({p["year"] for p in papers if p["year"]})
    lo, hi = st.columns(2)
    start = field("start", lo.selectbox, "起始年份", [0] + years, format_func=lambda v: v or "不限")
    end = field("end", hi.selectbox, "截止年份", [0] + years[::-1], format_func=lambda v: v or "不限")
    track = field(
        "track",
        st.selectbox,
        "科类",
        [""] + sorted({p["track"] for p in papers if p["track"]}),
        format_func=lambda v: v or "全部科类",
    )
    status = field("status", st.selectbox, "题号检查", ["全部记录"] + sorted({p["status"] for p in papers}))
    solved = field("solved", st.checkbox, "只看每题都有解答的试卷")
    st.button("重置筛选", key="sp_reset", on_click=reset_filters, use_container_width=True)
    st.caption("题号连续只说明已收录的题号没有缺口，末题是否齐全需对照原卷。")
    if start and end and start > end:
        st.warning("起始年份不能晚于截止年份。")
    return [
        p
        for p in papers
        if (not code or code == p["paper_series"])
        and (not track or track == p["track"])
        and (not start or (p["year"] or 0) >= start)
        and (not end or 0 < (p["year"] or 0) <= end)
        and (status == "全部记录" or status == p["status"])
        and (not solved or p["count"] and p["count"] == p["solved"])
        and all(
            w in f"{p['year']} {p['paper_name']} {p['source_name']}".lower()
            for w in word.strip().lower().split()
        )
    ]


def name(p):
    return " · ".join(str(v) for v in (p["year"], p["paper_name"], p["track"]) if v)


def paginate(total, key, controls=None, group=False):
    state = st.session_state
    if total <= 1:
        return 1
    page = min(total, max(1, state.get(key, 1)))
    unit="组" if group else "页"
    prev, choice, nxt = controls or st.columns([1, 1.35, 1], gap="small", vertical_alignment="center")

    def turn(n):
        state[key] = n

    prev.button(
        "上一"+unit,
        disabled=page == 1,
        key=key + "_prev",
        on_click=turn,
        args=(page - 1,),
        use_container_width=True,
    )
    picker = key + "_pick"
    state[picker] = page

    def pick():
        state[key] = state[picker]

    choice.selectbox(
        "跳转页码",
        range(1, total + 1),
        format_func=lambda n: f"第 {n} / {total} {unit}",
        key=picker,
        on_change=pick,
        label_visibility="collapsed",
    )
    nxt.button(
        "下一"+unit,
        disabled=page == total,
        key=key + "_next",
        on_click=turn,
        args=(page + 1,),
        use_container_width=True,
    )
    return page


def index(papers):
    title, *nav = st.columns([2.7, 1, 1.35, 1], vertical_alignment="center")
    title.subheader(f"试卷浏览 · {len(papers):,} 份", anchor=False)
    if not papers:
        st.info("没有符合条件的试卷，请调整左侧筛选条件。")
        return
    page = paginate(ceil(len(papers) / 10), "source_paper_page", nav)
    with st.container(border=True):
        st.markdown('<span class="mc-paper-index"></span>', unsafe_allow_html=True)
        for p in papers[(page - 1) * 10 : page * 10]:
            text, stats, action = st.columns([4, 1.65, 1], vertical_alignment="center")
            kind = escape(SERIES.get(p["paper_series"], p["paper_series"]))
            text.markdown(
                f'<div class="mc-paper-name">{escape(name(p))}</div><div class="mc-paper-info"><span class="mc-paper-type">{kind}</span>{escape(p["status"])}</div>',
                unsafe_allow_html=True,
            )
            stats.markdown(f'**{p["count"]} 题**　解答 {p["solved"]}/{p["count"]}')
            action.button(
                "浏览",
                key="sp_open_" + p["paper_id"],
                on_click=select_paper,
                args=(p["paper_id"],),
                use_container_width=True,
            )


@st.dialog("以此卷重新组卷")
def new_draft(paper, rows):
    state = st.session_state
    title = st.text_input("新草稿名称", value=name(paper)[:92] + "（重组）", max_chars=100)
    st.caption(f"按当前卷源的顺序复制 {len(rows)} 道题到新草稿，原卷保持不变。")
    occupied = bool(state.get("exam_selected_qs") or state.get("exam_blocks") or state.get("ai_exam_active"))
    if occupied:
        st.info("当前试题篮和排版内容会先另存为一份草稿，再打开新卷。")
    if st.button("创建并进入排版", type="primary"):
        try:
            workspace = paper_workspace(rows)
            if not title.strip():
                raise ValueError("请填写草稿名称。")
            if occupied:
                previous = (state.get("exam_active_draft") or {}).get("name", "当前组卷")
                save_exam_draft(previous[:88] + "（切换前）", capture_exam_workspace(state))
            result = save_exam_draft(title, workspace)
        except (ValueError, OSError, sqlite3.Error) as exc:
            st.error(f"新建失败，已保留当前工作台。{exc}")
            return
        state["exam_draft_pending_workspace"] = {**result, "workspace": workspace}
        state["pending_main_navigation"] = "🖨️\n组卷服务"
        st.rerun()


def pdf_view(pid):
    import fitz

    file = st.file_uploader("选择本机原卷 PDF 临时对照，不写入图书馆", type=["pdf"], key="sp_pdf_" + pid)
    if not file:
        st.info("此卷没有已核实的 PDF 关联。可选择本机文件阅读，或切换至整卷阅读。")
        return
    try:
        with fitz.open(stream=file.getvalue(), filetype="pdf") as doc:
            if doc.needs_pass or not len(doc):
                st.warning("文件已加密或没有可读页面。")
                return
            n = paginate(len(doc), f"sp_pdfpage_{pid}_{file.file_id}")
            page = doc[n - 1]
            zoom = min(2, 2000 / max(page.rect.width, page.rect.height, 1))
            st.image(page.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).tobytes("png"), use_column_width=True)
    except (RuntimeError, ValueError, OSError) as exc:
        st.error(f"无法打开 PDF。{exc}")


def pref(fn, label, choices, key, **kw):
    state = st.session_state
    saved = state.setdefault("sp_preferences", {})
    if key not in state and saved.get(key) in choices:
        state[key] = saved[key]
    saved[key] = fn(label, choices, key=key, label_visibility="collapsed", **kw)
    return saved[key]


def render(db, left, right, payload, render_body, add, toggle, edit):
    from components.paper_history import CSS

    state = st.session_state
    with left:
        papers = filters(catalogue(db))
    selected = next((p for p in papers if p["paper_id"] == state.get("source_paper_selected")), None)
    with right:
        if not selected:
            index(papers)
            return
        pid = selected["paper_id"]
        rows = paper_rows(db, pid)
        back, all_btn, copy = st.columns([1, 1.2, 1.2])
        back.button("‹ 返回卷目", on_click=select_paper, use_container_width=True)
        refs = [question_ref(row["question_id"]) for row in rows]
        basket = set(state.get("exam_selected_qs", []))
        all_btn.button(
            "整卷加入试题篮",
            on_click=add,
            args=(refs,),
            disabled=not set(refs) - basket,
            use_container_width=True,
        )
        if copy.button("以此卷重新组卷", disabled=not rows, use_container_width=True):
            new_draft(selected, rows)
        st.subheader(name(selected), anchor=False)
        st.caption(f"{selected['status']}　·　收录 {len(rows)} 题　·　有解答 {selected['solved']} 题")
        mode = pref(
            st.radio, "试卷视图", ["整卷阅读", "逐题浏览", "试卷分析", "原卷 PDF"], "sp_view", horizontal=True
        )
        if mode == "原卷 PDF":
            pdf_view(pid)
            return
        if not rows:
            st.info("本卷尚未关联题目。")
            return
        if mode == "试卷分析":
            from components.exam_analysis import panel
            numbers=tuple(str(r["question_number"] or "—")+str(r["sub_number"] or "") for r in rows)
            panel(db,tuple(refs),"paper_analysis_"+pid,numbers=numbers,
                  preview=lambda qid:render_body(payload(qid)["preview_markdown"]))
            return
        sheets = mode == "整卷阅读"
        if sheets:
            st.markdown(CSS, unsafe_allow_html=True)
            layout, limit, size, answer = st.columns([2.5, 1.3, 1.2, 1.4], vertical_alignment="center")
            paired = (
                pref(layout.radio, "每行页数", ["每行双页", "每行单页"], "sp_layout", horizontal=True)
                == "每行双页"
            )
            state.setdefault("sp_limit", state.get("sp_page_limit", 2))
            per = limit.number_input("每次显示页数", 1, 20, key="sp_limit")
            state["sp_page_limit"] = per
            scale = {"标准": "normal", "放大": "large", "紧凑": "small"}[
                pref(size.selectbox, "预览大小", ["标准", "放大", "紧凑"], "sp_scale")
            ]
            groups = []
            used = 0
            for r in rows:
                cost = 1 + max(0, (r["size"] or 0) - 160) // 190 * 0.6
                if not groups or used + cost > 5:
                    groups.append([])
                    used = 0
                groups[-1].append(r)
                used += cost
        else:
            answer = st
            per = 1
            groups = [[r] for r in rows]
        show = state.get("sp_show", False)
        answer.button(
            "隐藏解答" if show else "显示解答",
            on_click=state.update,
            kwargs={"sp_show": not show},
            use_container_width=True,
        )
        if sheets:
            page = paginate(ceil(len(groups) / per), f"sp_read_{pid}_{per}",group=per>1)
            first = (page - 1) * per
            st.caption(f"第 {first+1}–{min(first+per,len(groups))} 页，共 {len(groups)} 页 · 按库内题序排版")
        else:
            first = pref(
                st.selectbox,
                "选择题目",
                list(range(len(rows))),
                "sp_item_" + pid,
                format_func=lambda n: f"第 {rows[n]['question_number']} 题 · {rows[n]['kind']} · {rows[n]['question_id']}",
            )
        with st.container():
            if sheets and paired:
                st.markdown('<span class="mc-pair-marker"></span>', unsafe_allow_html=True)
            for pos in range(first, min(first + per, len(groups))):
                with st.container():
                    if sheets:
                        pair = " mc-sheet-pair" if paired else ""
                        st.markdown(
                            f'<div class="mc-sheet-start mc-source-paper mc-sheet-{scale}{pair}"></div><div class="mc-sheet-running"><strong>{escape(name(selected))}</strong><span>{pos+1} / {len(groups)}</span></div>',
                            unsafe_allow_html=True,
                        )
                    for r in groups[pos]:
                        qid = r["question_id"]
                        ref = question_ref(qid)
                        number = str(r["question_number"] or "—") + str(r["sub_number"] or "")
                        cols = st.columns(
                            [3, 1.6] if sheets else [3, 1.5, 1.5], gap="small", vertical_alignment="center"
                        )
                        cols[0].markdown(
                            f'<div class="mc-sheet-source"><b>第 {escape(number)} 题</b><span>{escape(r["kind"])} · {escape(qid)}</span></div>',
                            unsafe_allow_html=True,
                        )
                        cols[1].button(
                            "移出试题篮" if ref in basket else "加入试题篮",
                            key=f"sp_add_{pid}_{qid}",
                            on_click=toggle,
                            args=(ref,),
                            use_container_width=True,
                        )
                        if not sheets:
                            cols[2].button(
                                "修改本题信息",
                                key="sp_edit_" + qid,
                                on_click=edit,
                                args=(qid,),
                                use_container_width=True,
                            )
                        if not sheets:
                            task_ratings.badge(task_ratings.read(db, (qid,)).get(qid))
                            literacy.badge(literacy.labels(db, (qid,)).get(qid))
                        try:
                            item = payload(qid)
                            md = item["preview_markdown"]
                            render_body(
                                md if show else md.partition("**【答案】**")[0].partition("**【解答】**")[0]
                            )
                            if not sheets:
                                with st.expander("查看 TeX 源码"):
                                    st.code(
                                        (
                                            item["legacy_tex"]
                                            if show
                                            else item["legacy_tex"]
                                            .partition(r"\begin{answer}")[0]
                                            .partition(r"\begin{solution}")[0]
                                        ),
                                        language="latex",
                                    )
                        except Exception as exc:
                            st.warning(f"{qid} 无法显示。{exc}")
                    if sheets:
                        st.markdown(
                            f'<div class="mc-sheet-end"><span>高中数学</span><span>第 {pos+1} 页</span></div>',
                            unsafe_allow_html=True,
                        )
