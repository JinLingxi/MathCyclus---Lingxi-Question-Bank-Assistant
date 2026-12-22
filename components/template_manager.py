"""Edit and preview local paper templates without writing exports or usage statistics."""

import hashlib
import json
import tempfile
from pathlib import Path

import fitz
import streamlit as st

from services import exam_templates as templates
from services.smart_exam_service import question_ref

STYLE = """
<style>
body:has(.mc-template-pane) [data-testid="stAppViewBlockContainer"] {padding-right:7.25rem!important;}
[data-testid="stVerticalBlock"]:has(>.element-container .mc-template-pane) [data-testid="stCheckbox"] {min-height:1.5rem;}
.mc-tpl-heading {padding-bottom:.45rem;}
@media (max-width:900px){body:has(.mc-template-pane) [data-testid="stAppViewBlockContainer"] {padding-right:1rem!important;}}
[data-testid="stVerticalBlockBorderWrapper"]:has(>div>[data-testid="stVerticalBlock"]>.element-container .mc-template-pane) {
  background:var(--mc-surface,#fff);border:1px solid var(--mc-border,#ded7ee)!important;
  border-radius:15px!important;padding:1.1rem 1.25rem!important;
}
[data-testid="stVerticalBlock"]:has(>.element-container .mc-template-pane) {gap:.85rem!important}
.mc-tpl-heading {display:flex;gap:.55rem;align-items:center;font-size:1.1rem;font-weight:700}
.mc-tpl-heading span {color:#6646ad;background:#f0ebff;border-radius:6px;padding:.12rem .5rem;font-size:.82rem}
[data-testid="stVerticalBlock"]:has(>.element-container .mc-template-pane) textarea {
 font:14px/1.6 Consolas,monospace!important;background:#faf9fe!important;
}
[data-testid="stVerticalBlock"]:has(>.element-container .mc-template-pane) [data-testid="stImage"] img {
 border:1px solid #ded9ed;box-shadow:0 5px 16px #38285a0c
}
</style>
"""


def heading(title, tag):
    st.markdown(
        f'<span class="mc-template-pane"></span><div class="mc-tpl-heading"><span>{tag}</span>{title}</div>',
        unsafe_allow_html=True,
    )


def preview(p, generate, compile_pdf):
    with tempfile.TemporaryDirectory(prefix="mc_preview_") as folder:
        refs = [question_ref(q) for q in ("Q000001", "Q000037", "Q000634")]
        blocks = [dict(type="question", id=str(i), path=ref, selection_ref=ref) for i, ref in enumerate(refs)]
        path = generate("数学练习样卷", folder, blocks, p["base"], template_profile=p)
        result = compile_pdf(path)
        if not result["ok"]:
            raise ValueError(result["error"] + "\n" + result.get("log", "")[-1400:])
        return Path(result["pdf_path"]).read_bytes()


def render(root, generate, compile_pdf):
    state = st.session_state
    config = templates.settings(root)
    names = templates.names(root, config)
    if not names:
        st.warning("找不到模板源文件。")
        return
    st.markdown(STYLE, unsafe_allow_html=True)
    left, right = st.columns([1.08, 1], gap="medium")
    with left.container(border=True):
        heading("模板设置", f"{len(names)} 套")
        if notice := state.pop("tpl_notice", None):
            st.success(notice)
        if state.pop("tpl_reset", False):
            state.pop("tpl_picker", None)
        chosen = state.pop("tpl_next", None) or state.get("tpl_last", config["default"])
        state.setdefault("tpl_picker", chosen if chosen in names else names[0])
        name = st.selectbox("选择模板", names, key="tpl_picker", label_visibility="collapsed")
        state["tpl_last"] = name
        p = templates.profile(root, name, config)
        custom = name in config["custom"]
        default = config["default"] or names[0]
        st.caption(f"{'自定义' if custom else '内置'} · 基于{p['base']}　　当前默认模板　{default}")
        key = "tpl_" + name + "_"
        use, prefer = st.columns(2)
        if use.button("在工作台使用", use_container_width=True):
            state["tpl_use"] = name
            st.rerun()
        if prefer.button("设为默认", disabled=default == name, use_container_width=True):
            try:
                templates.update(root, config, default=name)
                state["tpl_notice"] = "新会话将优先使用此模板。"
                st.rerun()
            except (ValueError, OSError) as exc:
                st.error(str(exc))
        with st.container(border=True):
            target = st.text_input(
                "模板名称", value=name if custom else name + "（副本）", key=key + "name", max_chars=42
            )
            if p["base"] != templates.PAPER:
                col1, col2 = st.columns([2, 1])
                p["heading"] = col1.text_input("页首标识", p["heading"], key=key + "heading", max_chars=35)
                p["count"] = col2.number_input("建议题量", 1, 200, p["count"], key=key + "count")
                prompts = ["", *templates.LINES]
                p["prompt"] = st.selectbox(
                    "填写栏与讲评区",
                    prompts,
                    index=prompts.index(p["prompt"]),
                    format_func=lambda v: v or "不添加",
                    key=key + "prompt",
                )
                ans, sol = st.columns(2)
                for c, k, label in ((ans, "answer", "答案位置"), (sol, "solution", "解答位置")):
                    choices = ["随题", "卷末", "隐藏"]
                    p[k] = c.selectbox(label, choices, index=choices.index(p[k]), key=key + k)
                gap, blank = st.columns(2)
                p["spacing"] = gap.number_input("题间距（毫米）", 0, 30, p["spacing"], key=key + "gap")
                p["space"] = blank.number_input("每题留白（毫米）", 0, 120, p["space"], key=key + "space")
                a1, a2 = st.columns(2)
                p["source"] = a1.checkbox("显示试题来源", p["source"], key=key + "source")
                p["restart"] = a2.checkbox("每节重新编号", p.get("restart", False), key=key + "restart")
                p["noheader"] = a1.checkbox(
                    "隐藏常规页眉页脚", p.get("noheader", False), key=key + "noheader"
                )
                if p["base"] == templates.EXERCISE:
                    p["columns"] = (
                        2 if a2.checkbox("双栏排版", p.get("columns") == 2, key=key + "pair") else 1
                    )
            else:
                st.caption("标准试卷沿用 19 题结构和分值规则。可在下方编辑 exam-zh 源码。")
            with st.expander("编辑 LaTeX 源码"):
                st.caption("保留示例题或章节作为正文替换起点。请仅编译可信的本地源码。")
                p["tex"] = st.text_area(
                    "基础模板源码", p["tex"], height=360, key=key + "tex", label_visibility="collapsed"
                )
            check, save, copy = st.columns(3)
            preview_now = check.button("编译预览", type="primary", use_container_width=True)
            save_now = save.button("保存修改", disabled=not custom, use_container_width=True)
            copy_now = copy.button("另存为新模板", use_container_width=True)
        st.caption("内置模板保留原件。更改名称后保存可重命名自定义模板。工作台使用已保存的设置。")
        original = templates.profile(root, name, config)
        if p["base"] != templates.PAPER and (
            p.get("styled")
            or p["heading"]
            or any(
                p[k] != original.get(k, False)
                for k in ("prompt", "answer", "solution", "space", "spacing", "source", "restart", "noheader")
            )
            or p.get("columns") == 2
        ):
            p["styled"] = True
        try:
            if save_now or copy_now:
                templates.update(root, config, name=target, p=p, rename=name if save_now else "")
                state["tpl_next"] = target.strip()
                state["tpl_notice"] = "已保存模板「" + target.strip() + "」。"
                state["tpl_reset"] = True
                st.rerun()
        except (ValueError, OSError) as exc:
            st.error(str(exc))
    with right.container(border=True):
        heading("排版预览", "PDF")
        fingerprint = hashlib.sha256(json.dumps(p, sort_keys=True).encode()).hexdigest()
        if preview_now:
            try:
                templates.validate(p)
                with st.spinner("正在编译样卷…"):
                    state["tpl_preview"] = (fingerprint, preview(p, generate, compile_pdf))
            except (ValueError, RuntimeError, OSError, KeyError) as exc:
                st.error(str(exc))
        saved, pdf = state.get("tpl_preview", (None, None))
        if saved != fingerprint:
            st.caption("点击「编译预览」查看当前设置的效果。样卷包含选择题、带图题和解答题，不计入组卷历史。")
            return
        with fitz.open(stream=pdf, filetype="pdf") as doc:
            nav, down = st.columns(2)
            page = nav.selectbox(
                "预览页码",
                range(len(doc)),
                format_func=lambda i: f"第 {i+1} / {len(doc)} 页",
                key="tpl_pages_" + fingerprint,
                label_visibility="collapsed",
            )
            down.download_button(
                "下载样卷", pdf, file_name=name + "样卷.pdf", mime="application/pdf", use_container_width=True
            )
            pix = doc[page].get_pixmap(matrix=fitz.Matrix(1.6, 1.6), alpha=False)
            st.image(pix.tobytes("png"), use_column_width=True)
