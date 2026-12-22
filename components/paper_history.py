"""Page through exported papers, without changing their TeX or PDF files."""

from base64 import b64encode
from contextlib import nullcontext
from html import escape
from pathlib import Path
import re

import fitz
import streamlit as st
from streamlit.components.v1 import declare_component

from utils.latex_ops import latex_to_markdown, problem_preview_source

from services.paper_arrangement import BLOCK, parse, change, save_copy

_drag = declare_component("paper_drag", path=str(Path(__file__).with_name("paper_drag")))

GRAPHIC = re.compile(r"\\includegraphics(?:\[[^]]*\])?\{([^{}]+)\}")
BOX = re.compile(
    r"\\adjustbox\{max totalsize=\{\\linewidth\}\{[^}]+\},keepaspectratio\}\{(\\includegraphics(?:\[[^]]*\])?\{[^{}]+\})\}"
)


def sheets(tex):
    """Keep headings with the following question. Large problems get their own space."""
    return _paginate(_questions(tex))


def _questions(tex):
    tex = tex.split(r"\begin{document}", 1)[-1].split(r"\end{document}", 1)[0]
    tex = re.sub(r"(?<!\\)%[^\n]*", "", tex)
    headings = []
    for match in BLOCK.finditer(tex):
        if match["heading"]:
            headings.append(" ".join(match["title"].split()))
            continue
        body = match["body"].strip() if match["env"] == "lanbox" else match[0]
        yield headings, body
        headings = []


def _paginate(questions):
    pages, page, used = [], [], 0
    for number, (headings, body) in enumerate(questions, 1):
        size = (
            1
            + max(0, len(body) - 200) // 230 * 0.55
            + 1.3 * body.count(r"\includegraphics")
            + 0.35 * len(headings)
            + 0.3 * body.count("$$")
        )
        if page and used + size > 6.1:
            pages.append(page)
            page, used = [], 0
        page.append((number, headings, body))
        used += size
    if page:
        pages.append(page)
    if len(pages) > 1 and len(page) == 1 and used <= 2 and len(pages[-2]) >= 4:
        page.insert(0, pages[-2].pop())
    return pages


def markdown(body, directory):
    """Resolve relative figures only inside this export's folder."""

    def image(m):
        path = (directory / m[1]).resolve()
        missing = "（配图请查看整卷 PDF）"
        if not path.is_relative_to(directory.resolve()) or path.suffix.lower() not in (
            ".jpg",
            ".jpeg",
            ".png",
            ".webp",
        ):
            return missing
        try:
            payload = b64encode(path.read_bytes()).decode("ascii")
        except OSError:
            return missing
        kind = path.suffix[1:].lower().replace("jpg", "jpeg")
        return f'<figure class="mc-db-inline-asset"><img src="data:image/{kind};base64,{payload}"></figure>'

    text = BOX.sub(r"\1", body)
    text = re.sub(r"\\(?:begin|end)\{center\}|\\centering\b", "", text)
    return GRAPHIC.sub(image, latex_to_markdown(text, show_title=False))


@st.cache_resource(max_entries=8, show_spinner=False)
def _source(path, stamp):
    tex = path.read_text(encoding="utf-8-sig")
    # Only read immutable source data across sessions. Layout changes use copies.
    return parse(tex), tuple(body for _, body in _questions(tex))


@st.cache_resource(max_entries=4, show_spinner=False)
def _pdf_data(path, stamp):
    with fitz.open(path) as doc:
        if doc.needs_pass:
            return 0, b""
        return len(doc), path.read_bytes()


@st.cache_data(max_entries=10, show_spinner=False)
def _pdf_page(path, stamp, index):
    with fitz.open(path) as pdf:
        page = pdf[index]
        return page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False).tobytes("png")


CSS = """
<style>
[data-testid="stHorizontalBlock"]:has([aria-label="页面布局"]) [role="radiogroup"] {
    gap:.3rem!important;
}
[data-testid="stHorizontalBlock"]:has([aria-label="页面布局"]) [role="radiogroup"] label {
    margin-right:.45rem!important;
}
[data-testid="stHorizontalBlock"]:has([aria-label="页面布局"]) [data-testid="stNumberInput"] {
    border:1px solid var(--mc-border,#d8d1e7);border-radius:.55rem;overflow:hidden;
}
[data-testid="stVerticalBlock"]:has(> :is(.element-container,[data-testid="stElementContainer"]) .mc-sheet-start) {
    width: min(100%,var(--paper-width)) !important;
    margin: 0 auto 1.6rem; box-sizing:border-box;
    padding: clamp(22px,4.1vw,62px) clamp(20px,5vw,74px) 34px;
    background:#fff; color:#20233a; border:1px solid #d9d8e3;
    box-shadow:0 2px 4px #30274b0a,0 14px 38px #30274b12;
    gap:0 !important; container-type:inline-size;
    :is(.element-container,.stMarkdown,[data-testid="stElementContainer"],[data-testid="stMarkdownContainer"]) {
        min-width:0; max-width:100% !important;
    }
    .stMarkdown {width:100% !important;}
    [data-mc-choice-grid] {padding-top:6px;}
    :is(.element-container,[data-testid="stElementContainer"]):has(.mc-sheet-end) {margin-top:auto;}
    &:not(:has(.mc-sheet-pdf)) {min-height:min(127vw,calc(var(--paper-width) * 1.414));}
    [data-testid="stMarkdownContainer"] p {
        font-family:"Times New Roman","Songti SC","SimSun",serif !important;
        font-size:var(--paper-size) !important; color:#181d31 !important;
        line-height:1.94 !important; margin:0 0 .35em !important; overflow-wrap:anywhere;
    }
    .katex-display {overflow-x:auto;overflow-y:hidden;padding:4px 0;}
    .mc-preview-figure img {max-width:100%;max-height:330px;object-fit:contain}
    [data-testid="stVerticalBlock"] {gap:.25rem;}
}
[data-testid="stVerticalBlock"]:has(> :is(.element-container,[data-testid="stElementContainer"]) .mc-sheet-start) {
    &:has(.mc-sheet-normal) {--paper-width:890px;--paper-size:18px;}
    &:has(.mc-sheet-large) {--paper-width:1090px;--paper-size:21px;}
    &:has(.mc-sheet-small) {--paper-width:745px;--paper-size:16px;}
    &:has(.mc-sheet-edit) {
        padding-inline:clamp(15px,3.4vw,52px);
        .mc-sheet-source {margin:.35rem 0;padding:0;}
        .mc-sheet-chapter {margin:6px 0;}
        .mc-sheet-section {margin:5px 0;}
        [data-testid="stHorizontalBlock"] {
            gap:.38rem!important;flex-wrap:nowrap!important;justify-content:flex-end;
        }
        [data-testid="stHorizontalBlock"] > div {min-width:0!important;}
        [data-testid="stHorizontalBlock"] > div:first-child {flex:1 1 0!important;}
        /* Fragment reflow can retain old popover columns after changing the page layout. */
        [data-testid="stHorizontalBlock"]:has(.mc-sheet-break) > div:nth-child(2) [data-testid="stVerticalBlock"] > div:not(:first-child),
        [data-testid="stHorizontalBlock"]:has(:is(.mc-sheet-break,.mc-sheet-chapter,.mc-sheet-section)) > div:nth-child(n+3),
        [data-testid="stHorizontalBlock"]:has(.mc-sheet-source) > div:nth-child(n+5) {display:none!important;}
        [data-testid="stHorizontalBlock"] > div:not(:first-child),
        [data-testid="stHorizontalBlock"] > div:not(:first-child) :is(.element-container,.stButton,[data-testid="stPopover"],[data-testid="stPopover"] > div) {
            flex:none!important;width:max-content!important;max-width:100%!important;
        }
        button:not(.mc-preview-image-thumb) {
            min-height:30px!important;min-width:0!important;width:max-content!important;
            padding:.2rem 6px!important;gap:2px!important;border-radius:6px;
            background:#f8f7fd;color:#574484;border:1px solid #ded9ee;
            font-size:13px!important;white-space:nowrap;
        }
        button:not(.mc-preview-image-thumb):hover {background:#ede8ff;border-color:#b8a6ea}
        button:disabled {opacity:.45}
        button [data-testid="stMarkdownContainer"] p {font:600 13px/1.4 "Microsoft YaHei",sans-serif!important;color:inherit!important;margin:0!important;}
        .mc-sheet-break {height:1px;background:#e4e0ee;margin:14px 0;}
        [data-testid="stHorizontalBlock"] .stMarkdown p:empty {display:none;}
        [data-testid="stHorizontalBlock"] [data-testid="stMarkdownContainer"] {margin:0!important;}
        [data-testid="stHorizontalBlock"]:has(.mc-sheet-break) {margin-top:12px!important;margin-bottom:4px!important;}
        @container (max-width:590px) {
            [data-testid="stHorizontalBlock"] {flex-wrap:wrap!important;}
            [data-testid="stHorizontalBlock"] > div:has(.mc-sheet-source) {flex-basis:100%!important;}
        }
    }
    &:has(.mc-sheet-pdf) {padding:0;}
    &:has(.mc-sheet-pdf) img {width:100% !important;max-width:100% !important;height:auto;display:block;}
    &:has(.mc-sheet-pair):not(:has(.mc-sheet-pdf)) {
        padding:clamp(20px,2.2vw,42px) clamp(18px,2.3vw,48px) 26px;
        min-height:min(61vw,calc(var(--paper-width) * 1.414));
        .mc-sheet-title {font-size:1.29rem;margin:17px 0 8px;}
        .mc-sheet-source {gap:.6em;}
        .mc-sheet-source span {overflow-wrap:anywhere;}
        .mc-sheet-running {gap:8px;flex-wrap:wrap;}
        .mc-sheet-end {margin-top:26px;}
        [data-testid="stMarkdownContainer"]:has(.katex) {overflow-x:auto;}
    }
    &:has(.mc-sheet-pair.mc-sheet-normal) {--paper-size:16px;}
    &:has(.mc-sheet-pair.mc-sheet-small) {--paper-size:14px;--paper-width:700px;}
    &:has(.mc-sheet-pair.mc-sheet-large) {--paper-size:18px;}
}
[data-testid="stHorizontalBlock"]:has(.mc-sheet-pair) {
    gap:clamp(14px,1.4vw,28px)!important;
    align-items:flex-start;
    justify-content:center;
    flex-wrap:wrap;
}
@media (min-width:1100px) and (max-width:2200px) {
    body:has(#mc-floating-actions-exam) [data-testid="stHorizontalBlock"]:has(.mc-sheet-pair) {
        width:calc(100% - 5rem)!important;
    }
}
[data-testid="stHorizontalBlock"]:has(.mc-sheet-pair) > :is([data-testid="column"],[data-testid="stColumn"]) {
    min-width:min(100%,510px)!important;flex:1 1 510px!important;
    max-width:1090px!important;
}
.mc-sheet-running,.mc-sheet-end {display:flex;justify-content:space-between;align-items:baseline;gap:12px;
    color:#67677e;font:500 13px/1.6 "Microsoft YaHei",sans-serif; font-variant-numeric:tabular-nums}
.mc-sheet-running {padding-bottom:12px;border-bottom:1px solid #cac9d9}
.mc-sheet-running strong {font-weight:700;color:#55478e;letter-spacing:.055em}
.mc-sheet-end {border-top:1px solid #d9d8e3;margin-top:42px;padding-top:14px}
.mc-sheet-end span:last-child,.mc-sheet-running span:last-child {white-space:nowrap}
.mc-sheet-title {font:bold 1.55em/1.55 "Songti SC","SimSun",serif;text-align:center;
    text-wrap:balance; margin:24px 0 10px;color:#17192a}
.mc-sheet-section {font-size:1.04rem;color:#353253;font-weight:650;margin:14px 0 6px}
.mc-sheet-chapter {border-left:3px solid #6a53ae;padding-left:12px;font-size:1.2rem;color:#292744;font-weight:650;margin:22px 0 4px}
.mc-sheet-source {display:flex;align-items:baseline;gap:.8em;margin:1.58em 0 .26em;padding-bottom:8px;line-height:1.6;}
.mc-sheet-source b {font-size:var(--paper-size);color:#393071;white-space:nowrap}
.mc-sheet-source span {color:#686881;font:500 .88em/1.6 "Microsoft YaHei",sans-serif;}
.mc-sheet-source .mc-paper-grip {
    display:inline-flex; flex-shrink:0; align-items:center; justify-content:center;
    color:#73659e; background:#f1eefa; border:1px solid #e2dcf4; border-radius:6px;
    width:26px;height:28px; font:700 18px/1 sans-serif; letter-spacing:-3px; padding-right:3px;
    cursor:grab; user-select:none; touch-action:none; align-self:center;
}
.mc-sheet-source .mc-paper-grip:hover,.mc-sheet-source .mc-drag-active {background:#6742bd;color:white;cursor:grabbing}
/* Streamlit markdown can extend past its wrapper. Reserve the gap before
   dragging so the page never reflows when the destination changes. */
[data-testid="stVerticalBlock"]:has(> [data-testid="stHorizontalBlock"] .mc-paper-grip) {
    position:relative;
    padding-bottom:1.35rem;
}
.mc-sheet-break {position:relative;}
.mc-sheet-break[data-move]::after {
    content:attr(data-move);position:absolute;left:0;top:50%;transform:translateY(-50%);
    color:#573399;background:#f1ecff;border-radius:5px;padding:2px 8px;
    font:600 13px/1.55 "Microsoft YaHei",sans-serif;white-space:nowrap;pointer-events:none;
}
.mc-drop-target .mc-paper-grip,.mc-drop-pending .mc-paper-grip {
    color:#5f37b0;background:#ebe3ff;border-color:#bba7ea;
}
.mc-drop-after::after,.mc-drop-before::before {
    content:"";position:absolute;left:0;right:0;height:2px;border-radius:2px;
    background:#7652cf;pointer-events:none;
}
.mc-drop-after::after {bottom:0;}
.mc-drop-before {position:relative;}
.mc-drop-before::before {top:-3px;}
body.mc-moving-paper,body.mc-moving-paper * {cursor:grabbing!important;user-select:none!important;}
.element-container:has(iframe[title$="paper_drag"]) {height:0!important; margin:0!important;overflow:hidden}
@container (max-width:480px) {
    .mc-sheet-running,.mc-sheet-end {font-size:11px}
    .mc-sheet-title {font-size:1.27em}
    .mc-sheet-source {flex-wrap:wrap;gap:.4em}
}
</style>
"""


def _turn(key, value):
    st.session_state[key] = value


def visible_pages(total, page, step):
    """Keep the focused page in view even after reflow or a layout switch."""
    if step < 1:
        raise ValueError("每次显示页数至少为 1。")
    start = (max(1, min(page, total)) - 1) // step * step + 1
    return tuple(range(start, min(start + step, total + 1)))


def _panels(visible, paired):
    if not paired or len(visible) == 1:
        for page in visible:
            yield page, nullcontext()
        return
    for i in range(0, len(visible), 2):
        yield from zip(visible[i : i + 2], st.columns(2, gap="small"))


def _pick_page(key, widget):
    st.session_state[key] = st.session_state[widget]


def _controls(total, key, step):
    visible = visible_pages(total, st.session_state.get(key, 1), step)
    page = visible[0]
    spread = step > 1
    widget = f"{key}_select_{step}_{total}"
    st.session_state[widget] = page

    def label(n):
        span = f"{n}–{min(n+step-1,total)}" if spread and n < total else str(n)
        return f"{span} / {total} 页"

    prev, pick, nxt = st.columns([1, 1.45, 1], gap="small", vertical_alignment="center")
    prev.button(
        "上一组" if spread else "上一页",
        key=key + "_prev",
        on_click=_turn,
        args=(key, page - step),
        disabled=page == 1,
        use_container_width=True,
    )
    pick.selectbox(
        "跳转到预览页",
        range(1, total + 1, step),
        format_func=label,
        key=widget,
        on_change=_pick_page,
        args=(key, widget),
        label_visibility="collapsed",
    )
    nxt.button(
        "下一组" if spread else "下一页",
        key=key + "_next",
        on_click=_turn,
        args=(key, page + step),
        disabled=visible[-1] == total,
        use_container_width=True,
    )
    return visible


def _apply(state, action, pos=0, value=None):
    old = state["layout"]
    if action == "undo":
        if not state["undo"]:
            return
        latest, focus = state["undo"].pop()
        state["redo"].append((old, state.get("active", focus)))
    elif action == "redo":
        if not state["redo"]:
            return
        latest, focus = state["redo"].pop()
        state["undo"].append((old, state.get("active", focus)))
    else:
        try:
            latest = state["initial"] if action == "reset" else change(old, action, pos, value)
        except ValueError as exc:
            state["error"] = str(exc)
            return
        if latest == old:
            return
        state["undo"] = (state["undo"] + [(old, pos)])[-40:]
        state["redo"] = []
        focus = value if action == "move" else pos
    state.update(layout=latest, focus=focus, active=focus, revision=state["revision"] + 1)


def _submit_title(state, pos, index, key):
    _apply(
        state,
        "heading",
        pos,
        (index, 0 if st.session_state[key + "level"] == "章" else 1, st.session_state[key + "text"]),
    )


def _title_editor(state, pos, index, key, current=None):
    with st.popover("编辑" if current else "＋ 插入章 / 节", use_container_width=False):
        st.markdown(f"**{'修改标题' if current else f'在第 {pos+1} 题前插入标题'}**")
        st.radio(
            "层级", ["章", "节"], index=current["level"] if current else 0, horizontal=True, key=key + "level"
        )
        st.text_input(
            "标题", value=current["title"] if current else "", placeholder="例如 平面向量", key=key + "text"
        )
        st.button(
            "应用修改" if current else "插入标题",
            key=key + "put",
            type="primary",
            on_click=_submit_title,
            args=(state, pos, index, key),
        )
        if current:
            st.button("移除标题", key=key + "remove", on_click=_apply, args=(state, "remove", pos, index))


def _jump(state, pos, key):
    _apply(state, "move", pos, int(st.session_state[key]) - 1)


def _drop(state, event, token, first, last):
    if not isinstance(event, dict) or event.get("token") != token:
        return False
    start, end = event.get("from"), event.get("to")
    if type(start) is not int or type(end) is not int or start == end:
        return False
    if not (first <= start <= last and first <= end <= last < len(state["layout"]["order"])):
        return False
    _apply(state, "move", start, end)
    return True


def _question_bar(state, pos, key, source, editing):
    headings = state["layout"]["headings"].get(pos, [])
    if editing:
        line, plus = st.columns([3.5, 1.3], vertical_alignment="center")
        line.markdown('<div class="mc-sheet-break"></div>', unsafe_allow_html=True)
        with plus:
            _title_editor(state, pos, None, key + "new")
    # Keep the action row at a stable Streamlit path when titles are inserted.
    title_area = st.empty()
    if headings:
        with title_area.container():
            for idx, h in enumerate(headings):
                label = escape(h["title"])
                level = "section" if h["level"] else "chapter"
                block = f'<div class="mc-sheet-{level}">{label}</div>'
                if editing:
                    left, right = st.columns([5, 1], vertical_alignment="center")
                    left.markdown(block, unsafe_allow_html=True)
                    with right:
                        _title_editor(state, pos, idx, key + "heading" + str(idx), h)
                else:
                    st.markdown(block, unsafe_allow_html=True)
    grip = (
        f'<span class="mc-paper-grip" data-pos="{pos}" title="按住拖动第 {pos+1} 题">⋮⋮</span>'
        if editing
        else ""
    )
    caption = f'<div class="mc-sheet-source">{grip}<b>第 {pos+1} 题</b><span>{escape(source)}</span></div>'
    if not editing:
        st.markdown(caption, unsafe_allow_html=True)
        return
    count = len(state["layout"]["order"])
    label, up, down, move = st.columns([5.4, 1.1, 1.1, 1.35], gap="small", vertical_alignment="center")
    label.markdown(caption, unsafe_allow_html=True)
    for col, step, name in [(up, -1, "↑ 上移"), (down, 1, "↓ 下移")]:
        col.button(
            name,
            key=key + str(step),
            disabled=not 0 <= pos + step < count,
            use_container_width=False,
            on_click=_apply,
            args=(state, "move", pos, pos + step),
        )
    with move.popover("移至", use_container_width=False):
        st.number_input("移动到第几题", min_value=1, max_value=count, value=pos + 1, step=1, key=key + "dest")
        st.button(
            "确认移动", type="primary", key=key + "jump", on_click=_jump, args=(state, pos, key + "dest")
        )


def _tools(path, stamp, paper, state, key, compile_pdf):
    dirty = state["layout"] != state["initial"]
    left, undo, redo, restore, save = st.columns([3, 1, 1, 1.3, 1.7], vertical_alignment="center")
    left.caption("按住 ⋮⋮ 拖动，答案随题移动。"+("改动尚未另存。" if dirty else "章节位置不变。"))
    undo.button(
        "撤销",
        key=key + "undo",
        disabled=not state["undo"],
        on_click=_apply,
        args=(state, "undo"),
        use_container_width=True,
    )
    redo.button(
        "重做",
        key=key + "redo",
        disabled=not state["redo"],
        on_click=_apply,
        args=(state, "redo"),
        use_container_width=True,
    )
    restore.button(
        "恢复原卷",
        key=key + "reset",
        disabled=not dirty,
        on_click=_apply,
        args=(state, "reset"),
        use_container_width=True,
    )
    with save.popover("另存为新卷", use_container_width=True):
        name = st.text_input("新试卷名称", path.stem + "（重排）", key=key + "newname")
        pdf = st.checkbox(
            "同时生成 PDF", value=bool(compile_pdf), disabled=not compile_pdf, key=key + "makepdf"
        )
        st.caption("副本保存在原卷所在月份，原卷不变。")
        if st.button("保存新卷", key=key + "save", type="primary"):
            try:
                if path.stat().st_mtime_ns != stamp:
                    raise ValueError("原文件已变动，请重新打开后再编排。")
                with st.spinner("正在保存试卷…"):
                    dest = save_copy(
                        path, name, paper.render(state["layout"], name.strip()), compile_pdf if pdf else None
                    )
                st.session_state["mc_saved_paper"] = str(dest)
                st.rerun()
            except (ValueError, OSError) as exc:
                st.error(str(exc))
    if state.get("error"):
        st.warning(state.pop("error"))


@st.fragment
def render_history(base_dir, render_body, compile_pdf=None):
    st.markdown(CSS, unsafe_allow_html=True)
    papers = sorted((p for p in Path(base_dir).glob("*/*/*/*.tex") if p.parent.name == p.stem), reverse=True)
    if not papers:
        st.info("暂无历史组卷，导出试卷后可在这里预览。")
        return
    with st.container(border=True):
        years, months, selector = st.columns([1, 1, 4])
        prefs = st.session_state.setdefault("history_preferences", {})
        year_options = ["全部年份"] + sorted({p.parents[2].name for p in papers}, reverse=True)
        if "history_year" not in st.session_state and prefs.get("year") in year_options:
            st.session_state["history_year"] = prefs["year"]
        y = years.selectbox("年份", year_options, key="history_year")
        if y != "全部年份":
            papers = [p for p in papers if p.parents[2].name == y]
        month_options = ["全部月份"] + sorted({p.parents[1].name for p in papers}, reverse=True)
        if "history_month" not in st.session_state and prefs.get("month") in month_options:
            st.session_state["history_month"] = prefs["month"]
        m = months.selectbox("月份", month_options, key="history_month")
        if m != "全部月份":
            papers = [p for p in papers if p.parents[1].name == m]
        if saved := st.session_state.pop("mc_saved_paper", None):
            st.session_state["history_selected"] = Path(saved)
            st.success("已另存为 " + Path(saved).stem)
        elif "history_selected" not in st.session_state and prefs.get("path") in papers:
            st.session_state["history_selected"] = prefs["path"]
        for name in ("history_view", "history_layout", "history_zoom"):
            if name not in st.session_state and name in prefs:
                st.session_state[name] = prefs[name]
        path = selector.selectbox(
            "选择试卷",
            papers,
            key="history_selected",
            format_func=lambda p: f"{p.stem}　·　{p.parents[2].name}/{p.parents[1].name}",
        )
        try:
            stamp = path.stat().st_mtime_ns
            paper, bodies = _source(path, stamp)
        except (OSError, UnicodeError) as exc:
            st.error(f"无法读取试卷文件。{exc}")
            return
        prefs.update(year=y, month=m, path=path)
        draftkey = f"order_{path.relative_to(base_dir)}_{stamp}"
        if draftkey not in st.session_state:
            st.session_state[draftkey] = {
                "initial": paper.layout(),
                "layout": paper.layout(),
                "undo": [],
                "redo": [],
                "revision": 0,
            }
        state = st.session_state[draftkey]
        if "drag_view" in state:
            _drop(state, st.session_state.get("history_drag"), *state.pop("drag_view"))
        order = state["layout"]["order"]
        if len(bodies) != len(order):
            st.warning("这份试卷的题目结构无法安全重排，请查看原卷 PDF。")
            pages = []
        else:
            pages = _paginate(
                (state["layout"]["headings"].get(i, []), bodies[ref]) for i, ref in enumerate(order)
            )
        pdf = path.with_suffix(".pdf")
        count = 0
        if pdf.is_file():
            try:
                count, pdf_bytes = _pdf_data(pdf, pdf.stat().st_mtime_ns)
            except (OSError, RuntimeError, ValueError):
                pass
        mode_col, layout_col, limit_label, limit_col, nav, size_col = st.columns(
            [3.1, 2, 1.38, 1.22, 3.15, 1], vertical_alignment="center", gap="small"
        )
        modes = ["纸面编排", "试题预览", "原卷 PDF"]
        mode = mode_col.radio(
            "呈现形式", modes, horizontal=True, label_visibility="collapsed", key="history_view"
        )
        original = mode == modes[2]
        editing = mode == modes[0]
        layout = layout_col.radio(
            "页面布局",
            ["每行双页", "每行单页"],
            horizontal=True,
            label_visibility="collapsed",
            key="history_layout",
        )
        limit_label.markdown("一次共呈现多少页")
        st.session_state.setdefault("history_pages_per_group", prefs.get("history_pages_per_group", 2))
        limit = limit_col.number_input(
            "一次共呈现多少页",
            min_value=1,
            step=1,
            format="%d",
            label_visibility="collapsed",
            key="history_pages_per_group",
        )
        total = count if original else len(pages)
        prefs.update(history_view=mode, history_layout=layout, history_pages_per_group=limit)
        if total:
            key = f"history_page_{path.relative_to(base_dir)}_{stamp}_{int(original)}"
            if not original and "focus" in state:
                focus = state.pop("focus") + 1
                st.session_state[key] = next(
                    i for i, p in enumerate(pages, 1) if p[0][0] <= focus <= p[-1][0]
                )
            with nav:
                visible = _controls(total, key, limit)
            size = size_col.selectbox(
                "预览大小", ["标准", "放大", "紧凑"], label_visibility="collapsed", key="history_zoom"
            )
            prefs["history_zoom"] = size
        else:
            st.info(
                "未找到可读取的 PDF，请切换到试题预览。"
                if original
                else "未识别到题目，请查看整卷 PDF 或下方源码。"
            )
        if editing and total:
            _tools(path, stamp, paper, state, draftkey, compile_pdf)
    if total:
        scale = {"标准": "normal", "放大": "large", "紧凑": "small"}[size]
        if editing:
            first_pos = pages[visible[0] - 1][0][0] - 1
            last_pos = pages[visible[-1] - 1][-1][0] - 1
            token = f"{draftkey}:{state['revision']}:{first_pos}:{last_pos}"
            state["drag_view"] = (token, first_pos, last_pos)
            _drag(first=first_pos, last=last_pos, token=token, key="history_drag", default=None)
        paired = layout == "每行双页"
        for page, panel in _panels(visible, paired):
            with panel, st.container():
                marker = f'<div class="mc-sheet-start mc-sheet-{scale}'
                if paired and len(visible) > 1:
                    marker += " mc-sheet-pair"
                if original:
                    try:
                        data = b64encode(_pdf_page(pdf, pdf.stat().st_mtime_ns, page - 1)).decode("ascii")
                        st.markdown(
                            marker
                            + f' mc-sheet-pdf"><img src="data:image/png;base64,{data}" alt="原卷第 {page} 页"></div>',
                            unsafe_allow_html=True,
                        )
                    except (OSError, ValueError, RuntimeError, IndexError):
                        st.warning("这页暂时无法显示，请重新选择试卷。")
                else:
                    if editing:
                        marker += " mc-sheet-edit"
                    group = pages[page - 1]
                    first, last = group[0][0], group[-1][0]
                    span = f"第 {first}–{last} 题" if last != first else f"第 {first} 题"
                    st.markdown(
                        marker
                        + '"></div>'
                        + f'<div class="mc-sheet-running"><strong>MathCyclus　·　第 {page} 页</strong><span>{span}　/　共 {pages[-1][-1][0]} 题</span></div>'
                        + f'<div class="mc-sheet-title">{escape(path.stem)}</div>',
                        unsafe_allow_html=True,
                    )
                    for num, _, body in group:
                        source = problem_preview_source(body).strip("【】")
                        with st.container():
                            _question_bar(
                                state, num - 1, f"{draftkey}_{state['revision']}_{num}_", source, editing
                            )
                            render_body(markdown(body, path.parent))
                    st.markdown(
                        f'<div class="mc-sheet-end"><span>高中数学</span><span>第 {page} 页　/　共 {total} 页</span></div>',
                        unsafe_allow_html=True,
                    )
    if count:
        st.download_button(
            "下载原卷 PDF", pdf_bytes, file_name=pdf.name, mime="application/pdf", key="history_pdf"
        )
    if st.checkbox("查看 LaTeX 源码", key="history_show_tex"):
        st.code(paper.render(state["layout"]), language="latex", line_numbers=True)
