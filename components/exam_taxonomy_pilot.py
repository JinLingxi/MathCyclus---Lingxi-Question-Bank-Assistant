"""Question filtering, single-question editing and catalog renaming for the pilot."""

import re
import sqlite3
from pathlib import Path
from uuid import uuid4
from collections import Counter, defaultdict
from contextlib import closing
from html import escape

import streamlit as st
from streamlit.components.v1 import declare_component

from services import exam_taxonomy_pilot_service as pilot
from scripts.pilot_exam_taxonomy import ORIGINAL_LEAF


def _write(action, *args, **kwargs):
    try:
        action(*args, **kwargs)
    except sqlite3.IntegrityError:
        st.error("名称或标签已存在，请检查后重试。")
    except (ValueError, sqlite3.OperationalError) as error:
        st.error(str(error))
    else:
        st.session_state["pilot_notice"] = "已保存到试用副本。"
        st.rerun()


_PICKER = declare_component("taxonomy_picker", path=str(Path(__file__).with_name("taxonomy_picker")))


def _picker_data(conn, nodes, counts, kind, editing):
    options = []
    for key, node in nodes.items():
        if not editing:
            if not node["active"]:
                continue
            if kind == "knowledge" and node["kind"] not in ("module", "knowledge"):
                continue
            if kind == "method" and node["kind"] == "knowledge":
                continue
        method = node["method_id"]
        name = node["path"].split(" › ")[-1]
        alias = ORIGINAL_LEAF.get(name, "") if node["kind"] == "knowledge" else {
            "构造辅助函数": "辅助函数法", "容斥法": "容斥计数",
            "韦达法": "韦达定理", "韦达消元法": "韦达定理消元",
        }.get(name, "")
        options.append({
            "id": key, "parent": node["parent_id"], "kind": node["kind"],
            "method": method, "name": name, "alias": alias,
            "path": node["path"], "active": bool(node["active"]),
            "count": counts.get(method or key, 0),
        })
    if kind == "knowledge" and not editing:
        return options, {}
    related = defaultdict(lambda: defaultdict(set))
    for row in conn.execute("""
        SELECT DISTINCT k.node_id, m.method_id, k.question_id, t.node_id AS placement
        FROM pilot_classification k
        JOIN pilot_classification t ON k.question_id=t.question_id AND k.part=t.part
        JOIN pilot_method_placement m ON t.node_id=m.node_id
        JOIN pilot_sample s ON s.question_id=k.question_id
        JOIN pilot_node n ON k.node_id=n.node_id AND n.kind='knowledge'
    """):
        if nodes[row["node_id"]]["active"] and nodes[row["placement"]]["active"]:
            related[row["node_id"]][row["method_id"]].add(row["question_id"])
    return options, {key: {method: len(qids) for method, qids in values.items()}
                     for key, values in related.items()}


@st.dialog("选择标签", width="large")
def _picker_dialog(payload):
    if payload["qid"]:
        if payload["prefix"] != "pilot_filter":
            st.caption("下方可核对正式题库的题干与解析。标签和新增目录只保存到知识方法试用副本。")
        with st.expander("核对题干与解析"):
            row, assets, render_preview, format_stem = payload["preview"]
            render_preview(format_stem(row["stem_tex"] or "", row["choices_json"]), row, assets)
            if row["solution_tex"]:
                st.markdown("**解析**")
                render_preview(row["solution_tex"], row, assets)
    event = _PICKER(**payload["args"], key=payload["key"], default=None)
    if not event or event.get("nonce") == st.session_state.get("pilot_last_pick"):
        return
    st.session_state["pilot_last_pick"] = event["nonce"]
    if event["action"] == "cancel":
        st.rerun()
    rows = event["selected"]
    qid = payload["qid"]
    if qid:
        try:
            with closing(pilot.connect_pilot()) as conn:
                pilot.save_question_labels(conn, qid, payload["original"], rows, event["additions"])
        except (ValueError, sqlite3.Error, OSError) as exc:
            st.error(str(exc))
            return
        notice_key = "pilot_notice" if payload["prefix"] == "pilot_filter" else payload["prefix"] + "_notice"
        st.session_state[notice_key] = f"{qid} 的标签已保存到试用副本。"
        if event["action"] == "next" and payload["next_id"]:
            st.session_state["pilot_follow"] = payload["next_id"]
    else:
        kind = payload["args"]["kind"]
        values = {node["id"]: node["method"] or node["id"] for node in payload["args"]["nodes"]
                  if node["active"] and (node["kind"] == kind or (kind == "knowledge" and node["kind"] == "module"))}
        prefix = payload["prefix"]
        st.session_state[f"{prefix}_{kind}"] = list(dict.fromkeys(
            values[row["id"]] for row in rows if row["id"] in values
        ))
        if prefix == "pilot_filter":
            _reset_page()
        else:
            st.session_state[f"{prefix}_reset_page"] = True
    st.rerun()


def _open_picker(conn, nodes, kind, counts, *, qid=None, previous=None, next_id=None, preview=None,
                 prefix="pilot_filter"):
    options, related = _picker_data(conn, nodes, counts, kind, bool(qid))
    original = {}
    previous_ids = []
    parts = [""]
    if qid:
        original = {(row["node_id"], row["part"]): row["evidence"] for row in pilot.question_labels(conn, qid)}
        selected = [{"id": key, "part": part, "evidence": evidence}
                    for (key, part), evidence in original.items()]
        stem = preview[0]["stem_tex"] or ""
        detected = re.findall(r"(?:^|\n|\\\\)\s*[（(]([1-9]\d?)[）)]", stem)
        parts = sorted({"", *(f"（{n}）" for n in detected), *(part for _, part in original)}, key=_part_order)
        if previous:
            previous_ids = list(dict.fromkeys(row["node_id"] for row in pilot.question_labels(conn, previous)))
    else:
        by_value = {node["method"] or node["id"]: node["id"] for node in options if node["active"]}
        selected = [{"id": by_value[value], "part": "", "evidence": ""}
                    for value in st.session_state[f"{prefix}_{kind}"] if value in by_value]
    _picker_dialog({
        "prefix": prefix,
        "qid": qid, "next_id": next_id, "preview": preview, "original": original, "key": f"pilot_picker_{uuid4().hex}",
        "args": {"edit": bool(qid), "nodes": options, "selected": selected, "parts": parts,
                 "points": st.session_state.get(f"{prefix}_knowledge", []), "kind": kind,
                 "related": related, "next": bool(next_id), "previous": previous_ids, "qid": qid},
    })


def _catalog_picker(label, nodes, choices, key, *, browse=()):
    """Expose the whole current level, then expand the selected branch."""
    shown = set(choices) | set(browse)
    for node_id in tuple(shown):
        parent = nodes[node_id]["parent_id"]
        while parent is not None and parent not in shown:
            shown.add(parent)
            parent = nodes[parent]["parent_id"]
    groups = defaultdict(list)
    for node_id, node in nodes.items():
        if node_id in shown:
            groups[node["parent_id"]].append(node_id)
    st.markdown(f"**{label}**")
    selected = None
    parent = None
    for level in ("一级模块", "二级目录", "三级目录", "四级知识点"):
        siblings = groups[parent]
        if not siblings:
            break
        names = {node_id: nodes[node_id]["path"].rsplit(" › ", 1)[-1] for node_id in siblings}
        counts = Counter(names.values())
        for node_id in siblings:
            if counts[names[node_id]] > 1:
                # Knowledge themes and question types can share a name.
                kind = {"knowledge": "知识点", "pattern": "题型"}.get(nodes[node_id]["kind"], "")
                names[node_id] += f"（{kind}）"
        current = st.radio(level, siblings, index=None, horizontal=True, format_func=names.get,
                           key=f"{key}_{parent or 'root'}")
        if current is None:
            break
        if current in choices:
            selected = current
        parent = current
    if selected is not None:
        st.caption(f"{label} · {nodes[selected]['path']}")
    elif not shown:
        st.caption("没有可选的目录节点。")
    return choices.get(selected)


def _catalog_button_style():
    st.markdown("""
    <span class="mc-taxonomy-catalog-anchor" hidden></span>
    <style>
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],
    [data-testid="stElementContainer"]) .mc-taxonomy-catalog-anchor) [role="radiogroup"] {
        flex-wrap: wrap;
        gap: .4rem;
    }
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],
    [data-testid="stElementContainer"]) .mc-taxonomy-catalog-anchor) [role="radiogroup"] label {
        position: relative;
        margin: 0;
        padding: .35rem .7rem;
        min-height: 2.25rem;
        border: 1px solid rgba(109, 40, 217, .23);
        border-radius: .45rem;
        cursor: pointer;
    }
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],
    [data-testid="stElementContainer"]) .mc-taxonomy-catalog-anchor) [role="radiogroup"] label > div:first-child {
        position: absolute;
        opacity: 0;
    }
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],
    [data-testid="stElementContainer"]) .mc-taxonomy-catalog-anchor) [role="radiogroup"] label:has(input:checked) {
        border-color: #6d28d9;
        background: rgba(109, 40, 217, .12);
    }
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],
    [data-testid="stElementContainer"]) .mc-taxonomy-catalog-anchor) [role="radiogroup"] label:has(input:focus-visible) {
        outline: 2px solid #6d28d9;
        outline-offset: 2px;
    }
    </style>
    """, unsafe_allow_html=True)


def _maintain_catalog(conn, nodes, methods):
    _catalog_button_style()
    st.subheader("目录维护")
    operation = st.radio("操作", ["新增", "改名", "移动", "合并", "停用或恢复", "删除空节点"],
                         key="pilot_catalog_operation", horizontal=True)
    kinds = {"module": "一级模块", "knowledge": "知识点", "pattern": "题型", "method": "具体方法"}
    children = {node["parent_id"] for node in nodes.values()}
    paths = {key: node["path"] for key, node in nodes.items()}
    if operation == "新增":
        kind = st.radio("节点类型", list(kinds), format_func=kinds.get, horizontal=True, index=1)
        parents = {key: key for key, node in nodes.items()
                   if node["active"] and node["kind"] in pilot.PARENT_KINDS.get(kind, ())
                   and (kind != "knowledge" or node["path"].count(" › ") < 3)}
        branch = ("module", "knowledge") if kind == "knowledge" else ("module", "pattern", "method")
        browse = [key for key, node in nodes.items() if node["active"] and node["kind"] in branch]
        parent = None
        if kind != "module":
            parent = _catalog_picker("上级目录", nodes, parents, f"pilot_add_parent_{kind}", browse=browse)
        with st.form(f"pilot_add_{kind}"):
            name = st.text_input("名称")
            if st.form_submit_button("新增节点", type="primary", disabled=kind != "module" and parent is None):
                _write(pilot.add_node, conn, kind, name, parent)
        return

    if operation in ("改名", "合并"):
        is_method = st.radio("作用范围", ["目录节点", "标准方法"] if operation == "改名"
                             else ["末级知识点", "标准方法"], horizontal=True) == "标准方法"
        if is_method:
            options = methods
        elif operation == "改名":
            options = {key: paths[key] for key, node in nodes.items() if node["kind"] != "method"}
        else:
            options = {key: paths[key] for key, node in nodes.items()
                       if node["kind"] == "knowledge" and node["active"] and key not in children}
    else:
        is_method = False
        options = {key: paths[key] for key, node in nodes.items()
                   if (operation != "移动" or node["kind"] != "module")
                   and (operation != "删除空节点" or key not in children)}

    selector = {"改名": "要改名的标签", "合并": "待合并标签"}.get(operation, "目录节点")
    placements = ({key: node["method_id"] for key, node in nodes.items() if node["method_id"] in options}
                  if is_method else {key: key for key in options})
    label_id = _catalog_picker(selector, nodes, placements, f"pilot_select_{operation}_{is_method}")
    if label_id is None:
        return
    affected = [key for key, node in nodes.items() if node["method_id"] == label_id] if is_method else [label_id]
    if is_method:
        for node_id in affected:
            st.text(nodes[node_id]["path"])
    count = pilot.affected_questions(conn, affected)
    st.caption(f"此节点及下级关联 {count} 道试标题。")
    if operation == "改名":
        with st.form(f"pilot_rename_form_{label_id}"):
            name = st.text_input("新名称", value=options[label_id].split(" › ")[-1])
            if st.form_submit_button("统一改名", type="primary"):
                _write(pilot.rename_label, conn, label_id, name, method=is_method)
    elif operation == "移动":
        selected = nodes[label_id]
        parents = {key: paths[key] for key, node in nodes.items()
                   if node["kind"] in pilot.PARENT_KINDS[selected["kind"]] and node["active"]
                   and key not in (label_id, selected["parent_id"])
                   and not paths[key].startswith(selected["path"] + " › ")}
        target = _catalog_picker("目标上级目录", nodes, {key: key for key in parents},
                                 f"pilot_move_target_{label_id}")
        if st.button("确认移动", disabled=target is None):
            _write(pilot.move_catalog_node, conn, label_id, target)
    elif operation == "合并":
        target = _catalog_picker("合并到", nodes, {key: value for key, value in placements.items()
                                                   if value != label_id}, f"pilot_merge_target_{label_id}")
        if target:
            st.caption("原标签会并入目标。相同目录位置中同一道题、同一小问的重复标签只保留一条。")
        if st.button("确认合并", disabled=target is None):
            _write(pilot.merge_catalog_labels, conn, label_id, target, method=is_method)
    elif operation == "停用或恢复":
        active = bool(conn.execute("SELECT active FROM pilot_node WHERE node_id=?", (label_id,)).fetchone()[0])
        st.caption("停用后，关联标签继续保留，筛选会排除此节点及下级。")
        if st.button("停用节点" if active else "恢复节点"):
            _write(pilot.set_node_active, conn, label_id, not active)
    elif st.button("删除空节点", disabled=count > 0):
        _write(pilot.remove_empty_catalog_node, conn, label_id)



PAGE_SIZE = 12

STYLES = """
<style>
body:has(.pilot-split) .block-container {
    max-width: none !important;
    width: 100% !important;
    padding-inline: 1.5vw 7.2rem !important;
}
.pilot-title { font-size: 1.75rem; font-weight: 700; }
.pilot-title span, .pilot-source span { color: #675b77; font-size: .86rem; font-weight: 450; margin-left: .6rem; }
.pilot-source { font-weight: 650; overflow-wrap: anywhere; }
:is([data-testid="element-container"],[data-testid="stElementContainer"]):has(:is(.pilot-split,.pilot-grid,.pilot-tools)) { display:none; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-split) > [data-testid="stHorizontalBlock"] {
    display:grid !important; grid-template-columns: clamp(250px, 20vw, 300px) minmax(0,1fr);
    align-items:start; gap:1.2rem;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-split) > [data-testid="stHorizontalBlock"] > :is([data-testid="column"],[data-testid="stColumn"]) {
    width:100% !important; min-width:0;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-split) > [data-testid="stHorizontalBlock"] > :first-child {
    position: sticky; top: 1rem; max-height: calc(100vh - 2rem); overflow:auto; padding: 0 .45rem .7rem 0;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-split) > [data-testid="stHorizontalBlock"] > :last-child { container: pilot-results / inline-size; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-grid) { display:grid !important; grid-template-columns:repeat(2,minmax(0,1fr)); gap:1rem; align-items:start; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-grid) > * { min-width:0; overflow-wrap:anywhere; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-grid) .katex-display { overflow-x:auto; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-grid) img { max-width:100%; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-title), [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-source) {
    display:grid !important; grid-template-columns: minmax(0,1fr) 6.5rem; align-items:center; gap:.5rem;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-title) {
    grid-template-columns: minmax(0,1fr) 16rem;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-title) [data-testid="stRadio"] {
    width: 100% !important;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-title) [role="radiogroup"] { gap:.15rem; border:1px solid #d9ceeb; border-radius:1.6rem; padding:.18rem; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-title) [role="radiogroup"] label { margin:0; padding:.32rem .8rem; border-radius:1.4rem; cursor:pointer; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-title) [role="radiogroup"] label > div:first-child { position:absolute; opacity:0; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-title) [role="radiogroup"] label:has(input:checked) { background:#e6dcfa; color:#512d88; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-title) [role="radiogroup"] label:has(input:focus-visible) { outline:2px solid #7042b4; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-tools) { display:grid !important; grid-template-columns:repeat(auto-fit,minmax(105px,1fr)); gap:.45rem; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-tools) :is(button, [data-testid="stButton"], [data-testid="stPopover"]) {
    width:100% !important; max-width:100% !important; min-width:0 !important;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-part) {
    display:grid !important; grid-template-columns: 4rem minmax(0,1fr) minmax(0,1.15fr);
    border-top:1px solid #ded7e9; padding-top:.65rem; gap:.45rem; align-items:start;
}
.pilot-part { display:block; font-size:.88rem; padding-top:.22rem; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-tags) { flex-direction:row !important; flex-wrap:wrap; gap:.28rem !important; align-items:center; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-tags) > * { width:auto !important; max-width:100%; flex:0 1 auto; }
.pilot-tags { font-size:.78rem; color:#675b77; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-tags) button, [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-source) button {
    min-height:1.9rem !important; height:auto !important; padding:.2rem .42rem !important;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-tags) button p { font-size:.83rem !important; line-height:1.4 !important; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-tags.knowledge) button { background:#eee6ff !important; color:#572e93 !important; border-color:transparent !important; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-tags.method) button { background:#e3effe !important; color:#1d5187 !important; border-color:transparent !important; }
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-tags) button:is(:hover,[kind="primary"],[data-testid="baseButton-primary"]) { box-shadow:inset 0 0 0 1.5px currentColor; }
@container pilot-results (max-width: 900px) {
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-grid) { grid-template-columns:minmax(0,1fr); }
}
@media (max-width: 980px) {
    body:has(.pilot-split) .block-container { padding-inline:1rem !important; }
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-split) > [data-testid="stHorizontalBlock"], [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-title) { grid-template-columns:minmax(0,1fr); }
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-split) > [data-testid="stHorizontalBlock"] > :first-child { position:static; max-height:none; overflow:visible; }
}
@media (max-width: 540px) {
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-part) { grid-template-columns:minmax(0,1fr); }
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) :is(.pilot-source,.pilot-title,.pilot-tools,.pilot-part,.pilot-grid)) > * {
    width:auto !important;
    min-width:0 !important;
    max-width:100% !important;
}
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-grid)
    :is([data-testid="element-container"],[data-testid="stElementContainer"],[data-testid="stButton"],[data-testid="stPopover"],[data-testid="stMarkdown"],[data-testid="stMarkdownContainer"]) {
    min-width:0 !important;
    max-width:100% !important;
}
</style>
"""



def _reset_page():
    st.session_state["pilot_page"] = 1


def _reset_filters():
    for key in list(st.session_state):
        if key.startswith("pilot_filter_"):
            del st.session_state[key]
    _reset_page()


def _toggle_filter(kind, value):
    key = f"pilot_filter_{kind}"
    selected = list(st.session_state.get(key, []))
    if value in selected:
        selected.remove(value)
    else:
        selected.append(value)
    st.session_state[key] = selected
    _reset_page()


def _find_similar(knowledge, methods):
    _reset_filters()
    st.session_state["pilot_filter_knowledge"] = knowledge
    st.session_state["pilot_filter_method"] = methods
    st.session_state["pilot_filter_match"] = "满足任一"


def _show_labels(qid, nodes, current, knowledge, methods):
    groups = defaultdict(list)
    for node_id, part in current:
        groups[part].append(nodes[node_id])
    if not groups:
        st.caption("未标注")
    for part in sorted(groups, key=_part_order):
        labels = groups[part]
        with st.container():
            st.markdown(f'<span class="pilot-part">{escape(part or "整题")}</span>', unsafe_allow_html=True)
            for kind, selected, title in (("knowledge", knowledge, "知识点"), ("method", methods, "方法")):
                with st.container():
                    st.markdown(f'<span class="pilot-tags {kind}">{title}</span>', unsafe_allow_html=True)
                    subset = [node for node in labels if node["kind"] == kind]
                    if not subset:
                        st.caption("—")
                    for node in subset:
                        value = node["method_id"] or node["id"]
                        name = node["path"].split(" › ")[-1]
                        matched = value in selected or (kind == "knowledge" and any(
                            node["path"].startswith(nodes[key]["path"] + " › ") for key in selected
                        ))
                        st.button(name if node["active"] else name + "（停用）",
                                  key=f"pilot_tag_{qid}_{part}_{node['id']}", disabled=not node["active"],
                                  type="primary" if matched else "secondary", help=node["path"],
                                  on_click=_toggle_filter, args=(kind, value))


def _part_order(part):
    roman = ("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x")
    order = []
    for value in re.findall(r"（([^）]+)）", part):
        if value.isdigit():
            order.append(int(value))
        elif value in roman:
            order.append(roman.index(value) + 1)
        else:
            order.append(ord(value[0]))
    return tuple(order)


def _render_questions(conn, nodes, samples, matches, series, render_preview, format_stem,
                      knowledge, methods, basket_button, ordered_ids):
    if not matches:
        st.info("没有符合当前筛选条件的题目。")
        return
    placeholders = ",".join("?" for _ in matches)
    questions = {row["question_id"]: row for row in conn.execute(
        f"""SELECT q.question_id, q.stem_tex, q.choices_json, q.solution_tex, l.legacy_file_path
        FROM question q LEFT JOIN legacy_question_map l USING(question_id)
        WHERE q.question_id IN ({placeholders})""", matches)}
    assets = defaultdict(list)
    for row in conn.execute(
        f"""SELECT * FROM question_asset WHERE question_id IN ({placeholders})
        ORDER BY role, sort_order, asset_id""", matches
    ):
        assets[row["question_id"]].append(dict(row))
    labels = defaultdict(dict)
    for row in conn.execute(
        f"""SELECT * FROM pilot_classification WHERE question_id IN ({placeholders})
        ORDER BY part, node_id""", matches
    ):
        labels[row["question_id"]][row["node_id"], row["part"]] = row["evidence"]
    st.markdown('<span class="pilot-grid"></span>', unsafe_allow_html=True)
    for qid in matches:
        row = questions[qid]
        source = next(source for source in samples[qid] if not series or source["paper_series"] == series)
        with st.container(border=True):
            with st.container():
                year = f"{source['year']} 年 · " if source["year"] else ""
                st.markdown(f'<div class="pilot-source">{escape(year + source["paper_name"])}'
                            f'<span>{escape(qid)}</span></div>', unsafe_allow_html=True)
                if st.button("编辑标签", key=f"pilot_edit_open_{qid}") or st.session_state.get("pilot_follow") == qid:
                    st.session_state.pop("pilot_follow", None)
                    index = ordered_ids.index(qid)
                    _open_picker(conn, nodes, "knowledge", pilot.label_counts(conn, nodes, samples), qid=qid,
                                 preview=(dict(row), assets[qid], render_preview, format_stem),
                                 previous=ordered_ids[index - 1] if index else None,
                                 next_id=ordered_ids[index + 1] if index + 1 < len(ordered_ids) else None)
            render_preview(format_stem(row["stem_tex"] or "", row["choices_json"]), dict(row), assets[qid])
            _show_labels(qid, nodes, labels[qid], knowledge, methods)
            with st.container():
                st.markdown('<span class="pilot-tools"></span>', unsafe_allow_html=True)
                with st.popover("查看解析", use_container_width=True):
                    if row["solution_tex"]:
                        render_preview(row["solution_tex"], dict(row), assets[qid])
                    else:
                        st.caption("暂无解析。")
                with st.popover("标注依据", use_container_width=True):
                    for (node_id, part), evidence in labels[qid].items():
                        st.markdown(f"**{part or '整题'} · {nodes[node_id]['path'].split(' › ')[-1]}**")
                        st.write(evidence or "暂无依据。")
                    if not labels[qid]:
                        st.caption("未标注")
                active = [nodes[key] for key, _ in labels[qid] if nodes[key]["active"]]
                points = list(dict.fromkeys(node["id"] for node in active if node["kind"] == "knowledge"))
                techniques = list(dict.fromkeys(node["method_id"] for node in active if node["method_id"]))
                st.button("查看相似题", key=f"pilot_similar_{qid}", disabled=not (points or techniques),
                          help="筛选与本题有共同知识点或方法的试标题，包含本题。",
                          use_container_width=True, on_click=_find_similar, args=(points, techniques))
                if basket_button:
                    basket_button(qid, f"pilot_basket_{qid}")


def _filters(conn, nodes, methods, samples):
    st.text_input("搜索题目", placeholder="题号或题干关键词", key="pilot_filter_search", on_change=_reset_page)
    reviewed = pilot.reviewed_solution_ids(conn)
    only_reviewed = reviewed and st.checkbox(f"仅看本次解析试标（{len(reviewed)}）", key="pilot_filter_reviewed",
                                            on_change=_reset_page)
    source_map = {"": "全部来源", "G": "高考真题", "M": "模拟题", "JC": "教材"}
    series = st.selectbox("来源", list(source_map), format_func=source_map.get, key="pilot_filter_series", on_change=_reset_page)
    ordered = dict.fromkeys(reviewed if only_reviewed else [*reviewed, *samples])
    scope = {qid: samples[qid] for qid in ordered if qid in samples and
             (not series or any(source["paper_series"] == series for source in samples[qid]))}
    counts = pilot.label_counts(conn, nodes, scope)
    visible_methods = {node["method_id"] for node in nodes.values() if node["active"]}
    options = {
        "knowledge": {key: node["path"] for key, node in nodes.items()
                      if node["active"] and node["kind"] in ("module", "knowledge")},
        "method": {key: name for key, name in methods.items() if key in visible_methods},
    }
    for kind, title in (("knowledge", "知识点"), ("method", "方法")):
        names = options[kind]
        key = f"pilot_filter_{kind}"
        picked = [value for value in st.session_state.get(key, []) if value in names]
        st.session_state[key] = picked
        label = f"选择{title}" + (f"（{len(picked)}）" if picked else "")
        if st.button(label, key=f"pilot_choose_{kind}", use_container_width=True):
            _open_picker(conn, nodes, kind, counts)
        for value in picked:
            st.button(names[value].split(" › ")[-1] + " ×", key=f"pilot_remove_filter_{kind}_{value}",
                      help=names[value], on_click=_toggle_filter, args=(kind, value))
    knowledge, selected_methods = st.session_state["pilot_filter_knowledge"], st.session_state["pilot_filter_method"]
    mode = st.radio("标签匹配", ["全部满足", "满足任一"], horizontal=True, key="pilot_filter_match", on_change=_reset_page)
    same_part = st.checkbox("仅匹配同一小问", key="pilot_filter_part", on_change=_reset_page,
                            disabled=not (knowledge or selected_methods), help="整题标签不参与同小问匹配。父小问覆盖自己的子问。")
    st.button("重置筛选", on_click=_reset_filters, use_container_width=True)
    matches = pilot.matching_samples(conn, nodes, scope, knowledge=knowledge, methods=selected_methods,
                                     same_part=same_part, match_any=mode == "满足任一",
                                     keyword=st.session_state["pilot_filter_search"])
    return series, knowledge, selected_methods, matches


def _change_page(number):
    st.session_state["pilot_page"] = number


def render_exam_taxonomy_pilot(render_preview, format_stem, basket_button=None):
    st.markdown(STYLES, unsafe_allow_html=True)
    with st.container():
        st.markdown('<div class="pilot-title">知识方法 <span>试用副本</span></div>', unsafe_allow_html=True)
        mode = st.radio("操作", ["筛题与编辑", "目录维护"], horizontal=True, label_visibility="collapsed", key="pilot_mode")
    notice = st.session_state.pop("pilot_notice", None)
    if notice:
        st.success(notice)
    try:
        with closing(pilot.connect_pilot()) as conn:
            nodes = pilot.catalog(conn)
            methods = dict(conn.execute("SELECT method_id,name FROM pilot_method ORDER BY name"))
            if mode == "目录维护":
                _maintain_catalog(conn, nodes, methods)
                return
            samples = pilot.list_samples(conn)
            with st.container():
                st.markdown('<span class="pilot-split"></span>', unsafe_allow_html=True)
                filters, results = st.columns([1, 3], gap="medium")
            with filters:
                series, knowledge, selected_methods, matches = _filters(conn, nodes, methods, samples)
                pages = max(1, (len(matches) + PAGE_SIZE - 1) // PAGE_SIZE)
                follow = st.session_state.get("pilot_follow")
                if follow in matches:
                    st.session_state["pilot_page"] = matches.index(follow) // PAGE_SIZE + 1
                elif follow:
                    st.session_state.pop("pilot_follow")
                    st.caption("下一题已不符合当前筛选条件。")
                if not 1 <= (st.session_state.get("pilot_page") or 1) <= pages:
                    _change_page(1)
                page = st.selectbox("页码", range(1, pages + 1), key="pilot_page",
                                    format_func=lambda n: f"{n} / {pages}")
                prev, nxt = st.columns(2)
                prev.button("上一页", disabled=page == 1, on_click=_change_page, args=(page - 1,), use_container_width=True)
                nxt.button("下一页", disabled=page == pages, on_click=_change_page, args=(page + 1,), use_container_width=True)
            with results:
                start = (page - 1) * PAGE_SIZE
                st.caption(f"找到 {len(matches)} 道题 · 共 {len(samples)} 道试标题")
                with st.container():
                    _render_questions(conn, nodes, samples, matches[start:start + PAGE_SIZE], series,
                                      render_preview, format_stem, knowledge, selected_methods, basket_button, matches)
    except (OSError, ValueError, sqlite3.Error) as error:
        st.error(f"试用副本暂不可读。{error}")
