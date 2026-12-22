from html import escape
import streamlit as st
from services.task_ratings import FIELDS, matching, read
from services.literacy_service import combine


def filters(db, existing, reset):
    state = st.session_state
    active = sum(bool(state.get("db_browse_task_" + k)) for k in [*FIELDS, "scope"])
    with st.expander("试标难度与特征" + (f" · {active} 项" if active else "")):
        st.caption(
            "覆盖 2010—2026 年高考题、模拟题、现行教材、甲种本和部分高中竞赛教辅。模型可能低估高难题，未按教材学段校准。启用特征后默认排除存疑题。"
        )
        vals = []
        for key, name in FIELDS.items():
            suffix = " 星" if key == "stars" else " 级"
            vals.append(
                st.selectbox(
                    name,
                    range(6 if key == "stars" else 4),
                    format_func=lambda v: "不限" if not v else str(v) + suffix,
                    key="db_browse_task_" + key,
                    on_change=reset,
                )
            )
        scope = st.selectbox(
            "试标范围",
            ["", "排除存疑", "含存疑", "只看存疑", "样题试标", "模型初标", "模拟题初标", "教材初标", "甲种本初标", "教辅初标"],
            format_func=lambda x: {"样题试标": "高考样题试标", "模型初标": "高考模型初标"}.get(
                x, x or "默认"
            ),
            key="db_browse_task_scope",
            on_change=reset,
        )
    return combine(existing, matching(db, tuple(vals), scope))


def badge(row):
    if not row:
        return
    note = escape(row["caution"])
    hint = f'<div style="color:#924d10">{note}</div>' if note else ""
    summary = "　".join(
        f"{name if k=='integration' else name[:2]} {row[k]}" for k, name in FIELDS.items() if k != "stars"
    )
    st.html(
        f"""<details class="mc-task-rating" style="font-size:.88rem;line-height:1.8;overflow-wrap:anywhere">
    <summary style="cursor:pointer;color:#246f68">{escape(row['origin'])} · {row['stars']} 星　{summary} {" · 存疑" if note else ""}</summary>
    {hint}<div>{escape(row['evidence'])}</div><small>任务星级 1–5，特征 1–3 级。独立试标，未采用学生实测得分率。</small></details>"""
    )


def panel(db, items, chart, key):
    data = read(db, tuple(r["qid"] for r in items if r["qid"]))
    if not data:
        st.caption("本卷暂无难度与特征试标。")
        return
    include = False
    if any(r["caution"] for r in data.values()):
        include = st.checkbox("计入存疑试标", key=key + "_trial_include")
    selected = [data.get(r["qid"], {}) for r in items]
    shown = [r if include or not r.get("caution") else {} for r in selected]
    counts = sum(bool(r) for r in shown)
    sample = sum(r.get("origin") == "样题试标" for r in shown)
    aid = sum(r.get("origin") == "教辅初标" for r in shown)
    textbook = sum(r.get("origin") in ("教材初标", "甲种本初标") for r in shown)
    mock = sum(r.get("origin") == "模拟题初标" for r in shown)
    st.caption(
        f"全卷 {len(items)} 题，计入 {counts} 题，其中高考样题 {sample} 题，高考模型初标 {counts-sample-mock-textbook-aid} 题，模拟题初标 {mock} 题，教材初标 {textbook} 题，教辅初标 {aid} 题。试标可能低估高难题，与原库星级分开统计。"
    )
    a, b, c = st.columns(3)
    for col, (field, name) in zip((a, b, c, b, c), FIELDS.items()):
        with col:
            chart(
                [{field: r.get(field)} for r in shown],
                field,
                name,
                include=list(range(1, 6 if field == "stars" else 4)),
            )
    st.dataframe(
        [
            {
                "题号": r["number"],
                "题库 ID": r["qid"],
                "来源": v.get("origin", "未计入"),
                **{name: v.get(f) for f, name in FIELDS.items()},
            }
            for r, v in zip(items, shown)
        ],
        hide_index=True,
        use_container_width=True,
    )
