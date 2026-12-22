"""Presentation for the three manual entry modes. All draft state stays in the caller."""

from html import escape

import streamlit as st


STYLE = """
<style>
body:has(.mc-entry-head) [data-testid="stAppViewBlockContainer"] {
    padding:1.55rem 7.2rem 4rem 1.75rem!important;
}
[data-testid="stVerticalBlock"]:has(> .element-container .mc-entry-head) {gap:0!important;}
.element-container:has(:is(.mc-entry-anchor,.mc-entry-columns,.mc-sqlite-draft-entry-anchor,.mc-sqlite-entry-rail-anchor,.mc-sqlite-batch-tex-anchor)) {display:none!important;}
.mc-entry-head {display:flex;gap:.8rem;align-items:center;flex-wrap:wrap;font-size:1.95rem;font-weight:750;
    line-height:1.4;color:var(--mc-text,#252338);letter-spacing:-.035em;}
.mc-entry-head i {display:grid;place-items:center;width:2.6rem;height:2.6rem;border-radius:.75rem;color:#6943b8;background:#eae3ff}
.mc-entry-head small {font-weight:600;color:#6841a6;font-size:.82rem;background:#eee9fc;padding:.2rem .58rem;border-radius:.42rem;letter-spacing:0}
.mc-entry-bar {font-size:.92rem;line-height:1.55;color:#756886;overflow-wrap:anywhere;}
[data-testid="stVerticalBlockBorderWrapper"]:has(>div>[data-testid="stVerticalBlock"]>.element-container .mc-entry-anchor) {
   border:1px solid var(--mc-border,#ded7ed)!important;background:var(--mc-surface,#fff)!important;
   border-radius:15px!important;box-shadow:0 3px 12px #35225205;
   padding:1.15rem 1.2rem!important;
}
[data-testid="stVerticalBlockBorderWrapper"]:has(>div>[data-testid="stVerticalBlock"]>.element-container .mc-entry-modes) {
    padding:.72rem .95rem!important;margin-block:2.1rem 1.1rem;
}
[data-testid="stVerticalBlock"]:has(> .element-container .mc-entry-anchor) {min-width:0;gap:.8rem!important;}
[data-testid="stVerticalBlock"]:has(> .element-container .mc-entry-columns)>[data-testid="stHorizontalBlock"] {
    display:grid!important;grid-template-columns:minmax(0,1fr) minmax(0,1.13fr) minmax(0,1.4fr);
    gap:1.1rem!important;align-items:start;
}
[data-testid="stVerticalBlock"]:has(> .element-container .mc-entry-columns)>[data-testid="stHorizontalBlock"]>div {
    width:100%!important;min-width:0!important;max-width:100%!important;
}
.mc-entry-section {display:flex;align-items:center;gap:.62rem;font-weight:700;font-size:1.12rem;
    color:var(--mc-text,#252338);line-height:1.5;letter-spacing:-.01em;}
.mc-entry-section small {font-size:.75rem;font-weight:650;color:#6743af;background:#eee9ff;letter-spacing:.02em;
    border-radius:6px;padding:.16rem .48rem;font-variant-numeric:tabular-nums}
.mc-entry-caption {color:var(--mc-muted,#726789);font-size:.86rem;line-height:1.6;margin:.35rem 0 .35rem;}
.mc-entry-secondary {font-weight:700;font-size:.98rem;border-top:1px solid #ece8f4;padding:.85rem 0 .25rem;margin-top:.2rem;}
[data-testid="stVerticalBlockBorderWrapper"]:has(>div>[data-testid="stVerticalBlock"]>.element-container .mc-entry-tex) {padding-bottom:2.45rem!important;}
.mc-entry-note {padding:.66rem .82rem;border-radius:.6rem;color:#675b79;background:#f7f5fc;font-size:.87rem;
    line-height:1.6;overflow-wrap:anywhere;}
.mc-entry-review {display:flex;gap:.7rem;align-items:center;margin:1.35rem 0 .3rem;font-size:1.22rem;font-weight:700}
.mc-entry-review span {color:#6641aa;background:#eae4fd;font-size:.86rem;border-radius:6px;padding:.2rem .58rem}
.mc-entry-empty {margin:1rem 0;padding:1.15rem 1.3rem;border-radius:14px;background:#ffffff85;
    border:1px dashed #cec4e3;color:#756986;font-size:.92rem;text-align:center;}
.mc-entry-empty strong {color:#423752;font-size:.98rem;margin-right:1rem}
body:has(.mc-entry-head) [role="radiogroup"][aria-label="录入方式"] {
    gap:3px!important;padding:4px!important;border-radius:10px;background:#f1eef8;width:fit-content;flex-wrap:wrap;
}
[role="radiogroup"][aria-label="录入方式"] label {position:relative;cursor:pointer;border-radius:7px;
    padding:.42rem .96rem!important;margin:0!important;transition:background .15s;}
[role="radiogroup"][aria-label="录入方式"] label>div:first-child {position:absolute;opacity:0}
[role="radiogroup"][aria-label="录入方式"] label:hover {background:#e9e4f7;}
[role="radiogroup"][aria-label="录入方式"] label:has(input:checked) {background:#fff;box-shadow:0 1px 5px #4321681c;}
[role="radiogroup"][aria-label="录入方式"] label:has(input:checked) p {color:#6036a5!important;font-weight:700}
[role="radiogroup"][aria-label="录入方式"] label:has(input:focus-visible) {outline:2px solid #7352c7}
[data-testid="stVerticalBlock"]:has(>.element-container .mc-entry-upload) [data-testid="stFileUploaderDropzone"] {
    border:1px dashed #bcb1db!important;background:#f9f8fe!important;padding:2.35rem .85rem!important;
    display:flex;flex-direction:column;align-items:center;justify-content:center;gap:.7rem;border-radius:12px;
}
[data-testid="stVerticalBlock"]:has(>.element-container .mc-entry-upload) [data-testid="stFileUploaderDropzone"] button {white-space:nowrap;}
[data-testid="stVerticalBlock"]:has(>.element-container .mc-entry-upload) [data-testid="stFileUploaderDropzoneInstructions"] {margin:0;max-width:100%;}
[data-testid="stVerticalBlock"]:has(>.element-container .mc-entry-tex) textarea {
    background:#fafaff!important;font: .93rem/1.7 Consolas,"Microsoft YaHei",monospace!important;
    padding:1rem!important;tab-size:4;
}
[data-testid="stVerticalBlock"]:has(>.element-container .mc-entry-anchor) :is([data-testid="stTextArea"],[data-testid="stTextInput"],[data-testid="stSelectbox"],[data-testid="stMultiSelect"],[data-testid="stMarkdown"],.element-container,[data-testid="stButton"]) {
    max-width:100%!important;min-width:0!important;
}
[data-testid="stVerticalBlock"]:has(>.element-container .mc-entry-anchor) button[kind="primary"]:enabled {
    background:#6846b1!important;color:white!important;border-color:#6846b1!important;box-shadow:none!important;
}
[data-testid="stVerticalBlock"]:has(>.element-container .mc-entry-anchor) button[kind="primary"]:enabled:hover {background:#54359a!important;}
[data-testid="stVerticalBlock"]:has(>.element-container .mc-entry-anchor) button[kind="primary"] p {color:inherit!important;}
[data-testid="stVerticalBlock"]:has(>.element-container .mc-entry-review-anchor)>[data-testid="stHorizontalBlock"] {gap:.8rem!important;}
[data-testid="stVerticalBlock"]:has(>.element-container .mc-entry-columns) {margin-bottom:1rem;}
@media (max-width:1340px) {
    [data-testid="stVerticalBlock"]:has(> .element-container .mc-entry-columns)>[data-testid="stHorizontalBlock"] {
        grid-template-columns:minmax(0,1fr) minmax(0,1.2fr);
    }
    [data-testid="stVerticalBlock"]:has(> .element-container .mc-entry-columns)>[data-testid="stHorizontalBlock"]>div:last-child {grid-column:1/-1;}
    [data-testid="stVerticalBlock"]:has(>.element-container .mc-entry-tex) textarea {height:260px!important;}
}
@media(max-width:1000px) {
    [data-testid="stVerticalBlock"]:has(> .element-container .mc-entry-columns)>[data-testid="stHorizontalBlock"] {grid-template-columns:minmax(0,1fr);}
    [data-testid="stVerticalBlock"]:has(> .element-container .mc-entry-modes)>[data-testid="stHorizontalBlock"]>div {flex:1 1 100%!important;width:100%!important;}
    body:has(.mc-entry-head) [data-testid="stAppViewBlockContainer"] {padding-inline:1rem!important;padding-bottom:6rem!important;}
    #mc-floating-actions-sqlite-entry {top:auto!important;bottom:.65rem!important;transform:none!important;flex-direction:row!important;}
    #mc-floating-actions-sqlite-entry button {white-space:nowrap;font-size:13px;}
}
</style>
"""


def header():
    st.markdown(STYLE, unsafe_allow_html=True)
    st.markdown(
        """
    <div class="mc-entry-head"><i aria-hidden="true"><svg width="24" height="24" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
    <path d="M13 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-8"/>
    <path d="M17 3a2.6 2.6 0 0 1 4 4L11 17l-5 1 1-5Z M15.5 4.5l4 4"/></svg></i>
    录入新题 <small>草稿录入</small></div>
    """,
        unsafe_allow_html=True,
    )


def mark(kind):
    st.markdown(f'<span class="mc-entry-anchor mc-entry-{kind}"></span>', unsafe_allow_html=True)


def section(number, title, caption=""):
    st.markdown(
        f'<div class="mc-entry-section"><small>{number}</small>{escape(title)}</div>'
        + (f'<div class="mc-entry-caption">{escape(caption)}</div>' if caption else ""),
        unsafe_allow_html=True,
    )


def modes(options):
    hint = {
        "批量试题录入": "可粘贴多道题，逐题核对来源和题号。",
        "同卷试题录入": "整卷共用试卷信息，优先读取题干中的原卷题号。",
        "同书试题录入": "共用书名与册次，逐题填写页码、栏目和题号。",
    }
    with st.container(border=True):
        mark("modes")
        select, info = st.columns([1.18, 1], gap="small", vertical_alignment="center")
        mode = select.radio(
            "录入方式", options, horizontal=True, key="sqlite_entry_mode_picker", label_visibility="collapsed"
        )
        info.markdown(f'<div class="mc-entry-bar">{hint.get(mode,"")}</div>', unsafe_allow_html=True)
    return mode
