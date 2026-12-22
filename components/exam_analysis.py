"""Read-only analysis shared by paper browsing, the basket and the workbench."""

from html import escape
import sqlite3

import streamlit as st

from services.exam_analysis import analyse, distribution
from services.literacy_service import SKILLS

STYLE = """
<style>
.mc-analysis-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(105px,1fr));gap:10px;margin-bottom:.75rem}
.mc-analysis-cards div{background:#f6f4fc;border:1px solid #e8e2f4;padding:.7rem .95rem;border-radius:11px;color:#675e80;font-size:.86rem}
.mc-analysis-cards b{display:block;font-size:1.4rem;color:#332551;font-variant-numeric:tabular-nums}
.mc-analysis-cards .warn b{color:#ad541e}
.mc-analysis-plot{padding:.65rem 0 .8rem;overflow:auto;scrollbar-width:thin}
.mc-analysis-plot strong{display:block;color:#352951;font-size:1.02rem;margin-bottom:.65rem}
.mc-analysis-plot small{color:#7e7892;font-size:.8rem;font-weight:400;margin-left:.5rem}
.mc-analysis-line{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px;font-size:.9rem;margin:.45rem 0 .9rem;overflow-wrap:anywhere}
.mc-analysis-line span{color:#635288;font-variant-numeric:tabular-nums}
.mc-analysis-line i{grid-column:1/-1;background:#f1edf8;border-radius:5px;height:5px;overflow:hidden}
.mc-analysis-line i b{height:100%;display:block;background:#8666c6}
.mc-analysis-strip{display:flex;align-items:end;gap:6px;padding:.6rem 0;overflow-x:auto}
.mc-analysis-strip div{flex:1;min-width:32px;text-align:center;font-size:.8rem;color:#635879}
.mc-analysis-strip b{margin:0 auto .4rem;width:100%;max-width:46px;border-radius:6px 6px 1px 1px;display:flex;justify-content:center;align-items:center;color:#fff;font-size:13px}
.mc-analysis-note{font-size:.9rem;line-height:1.7;padding:.6rem .8rem;margin-bottom:.4rem;background:#fff5e9;border-left:3px solid #dc9652;overflow-wrap:anywhere}
.mc-analysis-note.bad{background:#fff0f2;border-color:#c4546b}
[aria-label="分析栏目"][role="radiogroup"]{background:#f1edf9;border-radius:10px;padding:4px;gap:4px!important;width:fit-content;flex-wrap:wrap}
[aria-label="分析栏目"][role="radiogroup"] label{position:relative;margin:0!important;padding:.38rem .85rem!important;border-radius:7px}
[aria-label="分析栏目"][role="radiogroup"] label>div:first-child{position:absolute;opacity:0}
[aria-label="分析栏目"][role="radiogroup"] label:has(input:checked){background:#fff;box-shadow:0 1px 4px #39207318}
[aria-label="分析栏目"][role="radiogroup"] label:has(input:checked) p{color:#6340af!important;font-weight:700}
[aria-label="分析栏目"][role="radiogroup"] label:has(input:focus-visible){outline:2px solid #6944be}
</style>"""


def cards(values):
    parts = ['<div class="mc-analysis-cards">']
    for title, value in values:
        style = "warn" if title in ("异常", "提示") and value else ""
        parts.append(f'<div class="{style}">{title}<b>{escape(str(value))}</b></div>')
    st.markdown("".join(parts) + "</div>", unsafe_allow_html=True)


def chart(items, field, title, *, include=()):
    n, counts = distribution(items, field)
    if not n:
        st.caption(f"{title} · 本次无可统计记录（0 / {len(items)}）")
        return
    names = include or [k for k, _ in counts.most_common()]
    parts = [
        f'<div class="mc-analysis-plot"><strong>{title}<small>覆盖 {n} / {len(items)} 题</small></strong>'
    ]
    for i, label in enumerate(names):
        if i == 5 and not include:
            parts.append(
                f'<details><summary style="cursor:pointer;color:#6845ac">展开其余 {len(names)-5} 项</summary>'
            )
        count = counts[label]
        fraction = count / n
        parts.append(
            f'<div class="mc-analysis-line"><div>{escape(str(label))}</div><span>{count} 题　{fraction:.1%}</span>'
            f'<i><b style="width:{fraction*100:.3f}%"></b></i></div>'
        )
    if len(names) > 5 and not include:
        parts.append("</details>")
    st.markdown("".join(parts) + "</div>", unsafe_allow_html=True)


def overview(items):
    a, b = st.columns(2, gap="medium")
    with a:
        chart(items, "kind", "题型分布")
    with b:
        chart(items, "chapter", "主板块分布")
    known = [r["difficulty"] for r in items if r["difficulty"] is not None]
    if not known:
        st.caption("难度覆盖 0 题，暂不计算平均星级。")
        return
    st.markdown(
        f"**难度变化**　覆盖 {len(known)} / {len(items)} 题　已标题目平均 {sum(known)/len(known):.2f} 星"
    )
    bars = []
    for r in items:
        d = r["difficulty"]
        number = escape(r["number"].replace("第 ", "").removesuffix(" 题"))
        shade = "#d8d6e2" if d is None else "#8766c7" if d >= 4 else "#478d85"
        bars.append(
            f'<div title="{escape(r["qid"],quote=True)}"><b style="height:{max(1,d or 0)*18}px;background:{shade}">{d if d is not None else "—"}</b>{number}</div>'
        )
    st.markdown('<div class="mc-analysis-strip">' + "".join(bars) + "</div>", unsafe_allow_html=True)
    st.caption("横向按题号排列。灰色表示未标注，不参加平均。星级读取正式库，不能换算为考生得分率。")


def detail(items):
    data = []
    for r in items:
        data.append(
            {
                "题序": r["number"],
                "题库 ID": r["qid"],
                "题型": r["kind"],
                "主板块": r["chapter"],
                "星级": r["difficulty"],
                "知识点": "、".join(r["knowledge"]),
                "方法": "、".join(r["method"]),
                "主素养": r["skill"],
                "标注状态": r["status"],
                "年份": r["year"],
                "来源": r["source"],
                "答案": "有" if r["answered"] else "—",
                "解答": "有" if r["solved"] else "—",
            }
        )
        if r["points"] is not None:
            data[-1]["估分"] = r["points"]
    st.dataframe(data, hide_index=True, use_container_width=True)


def checks(issues, key, preview):
    if not issues:
        st.success("本次自动检查未发现异常。")
    else:
        issues = sorted(issues, key=lambda v: (v["level"] != "异常", v["index"]))
        for item in issues:
            cls = "bad" if item["level"] == "异常" else ""
            text = escape(f'{item["level"]}　{item["number"]} · {item["qid"]}')
            st.markdown(
                f'<div class="mc-analysis-note {cls}"><b>{text}</b>　{escape(item["message"])}</div>',
                unsafe_allow_html=True,
            )
        choices = {it["qid"]: it["number"] for it in issues if it["qid"]}
        if choices and preview:
            qid = st.selectbox(
                "核对题目", list(choices), format_func=lambda q: choices[q] + " · " + q, key=key + "_inspect"
            )
            try:
                preview(qid)
            except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
                st.warning(f"无法读取本题。{exc}")
    st.caption(
        "检查题干、独立答案、解答、选项、图片引用、重复内容与题库关联。仅核对能明确识别的选项结论，不能验证数学推导。"
    )


def display(db, refs, key, *, numbers=None, paper=False, preview=None):
    if not refs:
        st.info("试题篮还是空的。加入试题后，这里会按当前顺序分析。")
        return
    try:
        report = analyse(db, refs, numbers=numbers, paper=paper)
    except (sqlite3.Error, OSError, ValueError, KeyError) as exc:
        st.warning(f"本次分析未完成。{exc}")
        return
    items = report["items"]
    issues = report["issues"]
    st.markdown(STYLE, unsafe_allow_html=True)
    values = [
        ("题目", len(items)),
        ("独立答案", sum(r["answered"] for r in items)),
        ("解答", sum(r["solved"] for r in items)),
    ]
    if report["total_points"] is not None:
        values.append(("模板估分", report["total_points"]))
    values.extend((level, sum(it["level"] == level for it in issues)) for level in ("异常", "提示"))
    cards(values)
    if not all(r["available"] for r in items):
        st.warning("部分题目未能读取，详情见质量检查。")
    if not report["notes_available"]:
        st.caption("当前无法读取争议题清单。")
    mode = st.radio(
        "分析栏目",
        ["卷面概览", "知识与方法", "核心素养", "试标特征", "来源分布", "质量检查", "逐题明细"],
        horizontal=True,
        label_visibility="collapsed",
        key=key + "_tab",
    )
    if mode == "卷面概览":
        if report["total_points"] is not None:
            st.caption(
                "估分沿用标准试卷模板的题序分值。"
                if report["standard"]
                else "按试卷规则估分，单选与填空各 5 分、多选 6 分、解答及其他题型各 12 分。"
            )
        overview(items)
    elif mode == "知识与方法":
        if not report["topics_available"]:
            st.warning("未能读取正式库知识方法标签，暂时无法统计。")
            return
        st.caption(
            "读取正式题库中的知识点和方法。同题不同小问命中同一标签只计一次，每项占比以该栏已标题数为分母，可合计超过 100%。"
        )
        a, b = st.columns(2)
        with a:
            chart(items, "knowledge", "知识点")
        with b:
            chart(items, "method", "解题方法")
    elif mode == "核心素养":
        flagged = sum(r["status"] == "存疑" for r in items)
        excluded = flagged and st.checkbox(f"排除存疑标注（{flagged} 题）", key=key + "_exclude")
        shown = [dict(r, skill="") if excluded and r["status"] == "存疑" else r for r in items]
        st.caption(
            f"全卷 {len(items)} 题，已覆盖 {sum(bool(r['skill']) for r in items)} 题，本次统计 {sum(bool(r['skill']) for r in shown)} 题。每题只计主素养。"
        )
        chart(shown, "skill", "主素养", include=SKILLS)
    elif mode == "试标特征":
        from components.task_ratings import panel as rating_panel
        rating_panel(db, items, chart, key)
    elif mode == "来源分布":
        a, b = st.columns(2)
        with a:
            chart(items, "year", "年份")
        with b:
            chart(items, "source", "登记来源")
    elif mode == "质量检查":
        checks(issues, key, preview)
    else:
        detail(items)


def panel(db, refs, key, *, numbers=None, paper=False, preview=None):
    # Streamlit 1.37 can reuse the first call's arguments on a fragment rerun.
    # Keep the current order and original paper numbers in the active session.
    st.session_state["_analysis_inputs"] = (refs, key, numbers, paper)
    _panel(db, preview)


@st.fragment
def _panel(db, preview):
    refs, key, numbers, paper = st.session_state["_analysis_inputs"]
    with st.container(border=True):
        display(db, refs, key, numbers=numbers, paper=paper, preview=preview)


@st.dialog("试题篮分析", width="large")
def basket_dialog(db, preview):
    refs = tuple(st.session_state.get("exam_selected_qs", []))
    display(db, refs, "basket_analysis", paper=True, preview=preview)
