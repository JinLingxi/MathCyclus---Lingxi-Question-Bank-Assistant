from collections import Counter
from html import escape

import streamlit as st
from services.literacy_service import SKILLS, labels, matching, combine


def filters(db, existing, reset):
    skill = st.selectbox(
        "数学核心素养",
        ["", *SKILLS],
        key="db_browse_literacy",
        format_func=lambda s: s or "全部素养",
        on_change=reset,
    )
    aux = False
    if skill:
        aux = st.checkbox("包含辅助素养", key="db_browse_literacy_aux", on_change=reset)
    status = st.selectbox(
        "素养标注状态",
        ["", "已标注", "存疑"],
        key="db_browse_literacy_status",
        format_func=lambda s: s or "不限状态",
        on_change=reset,
    )
    return combine(existing, matching(db, skill, aux, status))


def badge(row):
    if not row:
        return

    def text(field):
        return escape(str(row[field])).replace("\n", "<br>")

    note = (
        '<span style="color:#9f510a;background:#fff0dc;padding:2px 6px;border-radius:5px">存疑</span>'
        if row["status"] == "存疑"
        else ""
    )
    secondary = f'<div>辅助素养　{text("auxiliary")}</div>' if row["auxiliary"] else ""
    evidence = f'<div>{text("evidence")}</div>' if row["evidence"] else ""
    review = f'<div style="color:#95531c">{text("review_note")}</div>' if row["review_note"] else ""
    st.html(
        f"""<details class="mc-literacy" style="font-size:.88rem;line-height:1.7;overflow-wrap:anywhere">
    <summary style="cursor:pointer;color:#6343a7">主素养　<b>{text("primary_skill")}</b>　·　{text("performance")}　{note}</summary>
    <div style="border-left:2px solid #cfc0f1;padding:4px 12px;margin:5px 0">
    {secondary}{evidence}{review}
    <small>试标来源　{text("source_year")} 年 · {text("source_paper")} · 第 {text("source_number")} 题 · {text("source_question_id")} · 总表第 {text("source_row")} 行 · {text("source_status")}</small>
    </div></details>"""
    )


def distribution(db, rows):
    data = labels(db, tuple(r["question_id"] for r in rows))
    st.markdown("#### 数学核心素养")
    if not data:
        st.caption("本卷暂无素养标注。")
        return
    flagged = sum(r["status"] == "存疑" for r in data.values())
    exclude = st.checkbox(f"排除存疑标注（{flagged} 题）", key="sp_skip_doubt") if flagged else False
    counts = Counter(d["primary_skill"] for d in data.values() if not exclude or d["status"] != "存疑")
    total = sum(counts.values())
    st.caption(f"全卷 {len(rows)} 题，已覆盖 {len(data)} 题，本次统计 {total} 题。每题只计主素养。")
    if total:
        columns = st.columns(2)
        for i, k in enumerate(SKILLS):
            n = counts[k]
            c = columns[i % 2]
            c.markdown(f"**{k}**　{n} 题　{n/total:.1%}")
            c.progress(n / total)
