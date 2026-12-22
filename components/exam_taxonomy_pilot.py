"""Question filtering, single-question editing and catalog renaming for the taxonomy."""

import re
import json
import sqlite3
from pathlib import Path
from uuid import uuid4
from collections import Counter, defaultdict
from contextlib import closing
from html import escape

import streamlit as st
from streamlit.components.v1 import declare_component

from services import taxonomy_service as taxonomy
from services.database_service import readonly_database_connection
from services.taxonomy_service import ORIGINAL_LEAF


def _write(action, *args, **kwargs):
    try:
        action(*args, **kwargs)
    except sqlite3.IntegrityError:
        st.error("名称或标签已存在，请检查后重试。")
    except (ValueError, sqlite3.OperationalError) as error:
        st.error(str(error))
    else:
        st.session_state["pilot_notice"] = "已保存到正式题库。"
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
        FROM taxonomy_classification k
        JOIN taxonomy_classification t ON k.question_id=t.question_id AND k.part=t.part
        JOIN taxonomy_method_placement m ON t.node_id=m.node_id
        JOIN taxonomy_node n ON k.node_id=n.node_id AND n.kind='knowledge'
    """):
        if nodes[row["node_id"]]["active"] and nodes[row["placement"]]["active"]:
            related[row["node_id"]][row["method_id"]].add(row["question_id"])
    return options, {key: {method: len(qids) for method, qids in values.items()}
                     for key, values in related.items()}


@st.dialog("选择标签", width="large")
def _picker_dialog(payload):
    if payload["qid"]:
        if payload["prefix"] != "pilot_filter":
            st.caption("保存后，正式题库中的标签和目录会同步更新。")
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
            with closing(taxonomy.connect_taxonomy()) as conn:
                taxonomy.save_question_labels(conn, qid, payload["original"], rows, event["additions"])
        except (ValueError, sqlite3.Error, OSError) as exc:
            st.error(str(exc))
            return
        notice_key = "pilot_notice" if payload["prefix"] == "pilot_filter" else payload["prefix"] + "_notice"
        st.session_state[notice_key] = f"{qid} 的标签已保存到正式题库。"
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
        original = {(row["node_id"], row["part"]): row["evidence"] for row in taxonomy.question_labels(conn, qid)}
        selected = [{"id": key, "part": part, "evidence": evidence}
                    for (key, part), evidence in original.items()]
        stem = preview[0]["stem_tex"] or ""
        detected = re.findall(r"(?:^|\n|\\\\)\s*[（(]([1-9]\d?)[）)]", stem)
        parts = sorted({"", *(f"（{n}）" for n in detected), *(part for _, part in original)}, key=_part_order)
        if previous:
            previous_ids = list(dict.fromkeys(row["node_id"] for row in taxonomy.question_labels(conn, previous)))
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
        border: 1px solid #e1dbee;
        border-radius: .5rem;
        cursor: pointer;
    }
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],
    [data-testid="stElementContainer"]) .mc-taxonomy-catalog-anchor) [role="radiogroup"] label > div:first-child {
        position: absolute;
        opacity: 0;
    }
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],
    [data-testid="stElementContainer"]) .mc-taxonomy-catalog-anchor) [role="radiogroup"] label:has(input:checked) {
        border-color: #9e83db;
        background: #eee9ff;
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
    counts = Counter(node["kind"] for node in nodes.values() if node["active"])
    method_count = len({n["method_id"] for n in nodes.values() if n["method_id"] and n["active"]})
    st.markdown(
        '<div class="pilot-catalog-summary"><strong>目录维护</strong>'
        f'<span>已启用　{counts["module"]} 个模块　·　{counts["knowledge"]} 个知识点　·　'
        f'{counts["pattern"]} 个题型　·　{method_count} 种方法</span></div>',
        unsafe_allow_html=True,
    )
    operation = st.radio("操作", ["新增", "改名", "移动", "合并", "停用或恢复", "删除空节点"],
                         key="pilot_catalog_operation", horizontal=True)
    kinds = {"module": "一级模块", "knowledge": "知识点", "pattern": "题型", "method": "具体方法"}
    children = {node["parent_id"] for node in nodes.values()}
    paths = {key: node["path"] for key, node in nodes.items()}
    if operation == "新增":
        kind = st.radio("节点类型", list(kinds), format_func=kinds.get, horizontal=True, index=1)
        parents = {key: key for key, node in nodes.items()
                   if node["active"] and node["kind"] in taxonomy.PARENT_KINDS.get(kind, ())
                   and (kind != "knowledge" or node["path"].count(" › ") < 3)}
        branch = ("module", "knowledge") if kind == "knowledge" else ("module", "pattern", "method")
        browse = [key for key, node in nodes.items() if node["active"] and node["kind"] in branch]
        parent = None
        if kind != "module":
            parent = _catalog_picker("上级目录", nodes, parents, f"pilot_add_parent_{kind}", browse=browse)
        with st.form(f"pilot_add_{kind}"):
            entry, submit = st.columns([5, 1], vertical_alignment="bottom")
            name = entry.text_input("名称", placeholder=f"输入{kinds[kind]}名称")
            if submit.form_submit_button("新增节点", type="primary", use_container_width=True,
                                         disabled=kind != "module" and parent is None):
                _write(taxonomy.add_node, conn, kind, name, parent)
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
    count = taxonomy.affected_questions(conn, affected)
    st.caption(f"此节点及下级关联 {count} 道题。")
    if operation == "改名":
        with st.form(f"pilot_rename_form_{label_id}"):
            entry, submit = st.columns([5, 1], vertical_alignment="bottom")
            name = entry.text_input("新名称", value=options[label_id].split(" › ")[-1])
            if submit.form_submit_button("统一改名", type="primary", use_container_width=True):
                _write(taxonomy.rename_label, conn, label_id, name, method=is_method)
    elif operation == "移动":
        selected = nodes[label_id]
        parents = {key: paths[key] for key, node in nodes.items()
                   if node["kind"] in taxonomy.PARENT_KINDS[selected["kind"]] and node["active"]
                   and key not in (label_id, selected["parent_id"])
                   and not paths[key].startswith(selected["path"] + " › ")}
        target = _catalog_picker("目标上级目录", nodes, {key: key for key in parents},
                                 f"pilot_move_target_{label_id}")
        if st.button("确认移动", disabled=target is None):
            _write(taxonomy.move_catalog_node, conn, label_id, target)
    elif operation == "合并":
        target = _catalog_picker("合并到", nodes, {key: value for key, value in placements.items()
                                                   if value != label_id}, f"pilot_merge_target_{label_id}")
        if target:
            st.caption("原标签会并入目标。相同目录位置中同一道题、同一小问的重复标签只保留一条。")
        if st.button("确认合并", disabled=target is None):
            _write(taxonomy.merge_catalog_labels, conn, label_id, target, method=is_method)
    elif operation == "停用或恢复":
        active = bool(conn.execute("SELECT active FROM taxonomy_node WHERE node_id=?", (label_id,)).fetchone()[0])
        st.caption("停用后，关联标签继续保留，筛选会排除此节点及下级。")
        if st.button("停用节点" if active else "恢复节点"):
            _write(taxonomy.set_node_active, conn, label_id, not active)
    elif st.button("删除空节点", disabled=count > 0):
        _write(taxonomy.remove_empty_catalog_node, conn, label_id)



PAGE_SIZE = 12

STYLES = """
<style>
body:has(.pilot-split) .block-container {
    max-width: none !important;
    width: 100% !important;
    padding-inline: 1.5vw 7.2rem !important;
}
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
[data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-title) [role="radiogroup"] label > div:first-child { position:absolute; opacity:0; }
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
    [data-testid="stVerticalBlock"]:has(> :is([data-testid="element-container"],[data-testid="stElementContainer"]) .pilot-split) > [data-testid="stHorizontalBlock"] { grid-template-columns:minmax(0,1fr); }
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
body:has(.pilot-title) [data-testid="stAppViewBlockContainer"] {
    padding-top:1.5rem!important; padding-inline:1.75rem!important;
}
body:has(.pilot-split) [data-testid="stAppViewBlockContainer"] {padding-right:7.2rem!important;}
[data-testid="stAppViewBlockContainer"]:has(.pilot-title) > [data-testid="stVerticalBlockBorderWrapper"] > div > [data-testid="stVerticalBlock"] {gap:0!important;}
body:has(.pilot-title) .element-container:has(:is(.pilot-choose,.pilot-pager,.mc-taxonomy-catalog-anchor,.mc-question-preview-anchor)):not(:has(.pilot-title)) {display:none!important;}
.pilot-title {display:flex;align-items:center;gap:.75rem;font-size:1.95rem;line-height:1.4;color:var(--mc-text,#252338);font-weight:750;letter-spacing:-.03em;}
.pilot-title i {display:grid;place-items:center;width:2.6rem;height:2.6rem;border-radius:.75rem;color:#6943b8;background:#eae3ff;}
.pilot-title span,.pilot-source span {display:inline-block;vertical-align:middle;white-space:nowrap;margin-left:.55rem;
    color:#64449b;font-size:.79rem;line-height:1.6;background:#f0ebfc;border-radius:6px;padding:.13rem .52rem;letter-spacing:0;font-weight:600;}
.pilot-title span {margin:0;font-size:.83rem;}
.pilot-source {font-size:1.04rem;line-height:1.65;font-weight:700;color:var(--mc-text,#252338);}
.pilot-source span {font-size:.77rem;font-variant-numeric:tabular-nums; color:#716887;background:#f5f3fa;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-title) {margin-bottom:1.2rem;grid-template-columns:minmax(0,1fr) max-content;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-title) [role="radiogroup"],
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-filter-title) [role="radiogroup"] {
    display:inline-flex!important;gap:3px!important;padding:4px!important;background:#eae6f5;border-radius:10px!important;border:0!important;width:fit-content;
}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-title) [role="radiogroup"] label,
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-filter-title) [role="radiogroup"] label {
    position:relative;padding:.4rem .9rem!important;border-radius:7px!important;margin:0!important;cursor:pointer;
}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-filter-title) [role="radiogroup"] label>div:first-child {position:absolute;opacity:0;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-title) [role="radiogroup"] label:has(input:checked),
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-filter-title) [role="radiogroup"] label:has(input:checked) {
    background:#fff!important;box-shadow:0 1px 4px #45286f1c;
}
body:has(.pilot-title) [role="radiogroup"]:is([aria-label="操作"],[aria-label="标签匹配"]) label:has(input:checked) p {
    color:#5c38a1!important;font-weight:700;
}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-filter-title) [role="radiogroup"] {background:#f3f1fa;width:100%;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-filter-title) [role="radiogroup"] label {flex:1;justify-content:center;padding:.38rem .18rem!important;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-filter-title) [role="radiogroup"] label:has(input:focus-visible) {outline:2px solid #7556c6;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-split)>[data-testid="stHorizontalBlock"] {gap:1.3rem!important;}
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"] > .element-container :is(.pilot-filter-title,.mc-taxonomy-catalog-anchor)),
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-grid)>[data-testid="stVerticalBlockBorderWrapper"] {
    border:1px solid var(--mc-border,#ded7ed)!important;border-radius:15px!important;
    padding:1.15rem!important;background:var(--mc-surface,#fff)!important;
    box-shadow:0 3px 12px #35225205;
}
.pilot-filter-title,.pilot-catalog-summary strong {font-size:1.12rem;font-weight:700;line-height:1.45;}
.pilot-filter-title,.pilot-filter-label {padding-bottom:.48rem;}
.pilot-result-count {padding-bottom:.45rem;}
.pilot-filter-label,.pilot-catalog-summary {border-top:1px solid #ece8f4;padding-top:1rem;font-size:.94rem;font-weight:650;}
.pilot-catalog-summary {border-top:0;padding:0 0 1rem;margin-bottom:.9rem;border-bottom:1px solid #ece8f4;display:flex;align-items:center;gap:.6rem 1.4rem;flex-wrap:wrap;}
.pilot-catalog-summary span,.pilot-result-count span {font-size:.88rem;color:#746a89;font-weight:450;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-filter-title) {gap:.85rem!important;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-choose) {gap:.35rem!important;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-choose.knowledge) button,
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-source) button {
    color:#603ca7!important;background:#f3efff!important;border-color:#dfd5f8!important;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-choose.method) button {
    color:#215b89!important;background:#edf5ff!important;border-color:#d4e4f9!important;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-choose) button p,
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-source) button p {font-weight:650!important;color:inherit!important;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-pager) {padding:.75rem 1rem;background:var(--mc-surface,#fff);border:1px solid var(--mc-border,#ded7ed);border-radius:14px;}
.pilot-result-count {display:flex;align-items:baseline;flex-wrap:wrap;gap:.28rem;font-weight:650;line-height:1.5;}
.pilot-result-count b {color:#6641b3;font-size:1.2rem;font-variant-numeric:tabular-nums;}
.pilot-result-count span {margin-left:.5rem;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-grid) {align-items:stretch!important;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-grid)>[data-testid="stVerticalBlockBorderWrapper"]>div,
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-grid)>[data-testid="stVerticalBlockBorderWrapper"]>div>[data-testid="stVerticalBlock"] {height:100%;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-source) {
    grid-template-columns:minmax(0,1fr) 5.25rem!important;padding-bottom:.7rem;border-bottom:1px solid #ece8f4;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-part) {
    grid-template-columns:3rem minmax(0,1fr) minmax(0,1fr);
    border:0;padding:.65rem .7rem;background:#f8f7fc;border-radius:.65rem;
}
.pilot-part {color:#514569;font-weight:650;}
.pilot-tags {font-weight:600;white-space:nowrap;}
.pilot-tags.knowledge {color:#6943ac;}
.pilot-tags.method {color:#2e6499;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-tags) button p {color:inherit!important;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-grid)>[data-testid="stVerticalBlockBorderWrapper"]>div>[data-testid="stVerticalBlock"]>:has(.pilot-tools) {margin-top:auto;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-tools) {
    grid-template-columns:repeat(4,minmax(0,1fr));padding-top:.75rem;border-top:1px solid #ece8f4;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-tools) button {padding:.28rem .35rem!important;min-height:2.2rem!important;border-radius:8px!important;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-tools) button p {font-size:.87rem!important;white-space:nowrap;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-tools) > div {width:100%!important;}
[data-testid="stVerticalBlock"]:has(> .element-container .pilot-tools)>div:last-child button:not([kind="primary"]) {background:#f2edff!important;border-color:#dbcef6!important;color:#623ca5!important;}
[data-testid="stVerticalBlock"]:has(> .element-container .mc-taxonomy-catalog-anchor) [role="radiogroup"] label {background:#fbfaff;border-color:#e3ddef;border-radius:8px;}
[data-testid="stVerticalBlock"]:has(> .element-container .mc-taxonomy-catalog-anchor) [role="radiogroup"] label:hover {background:#f2eefc;}
@container pilot-results (max-width: 570px) {
    [data-testid="stVerticalBlock"]:has(> .element-container .pilot-tools) {grid-template-columns:repeat(2,minmax(0,1fr));}
    [data-testid="stVerticalBlock"]:has(> .element-container .pilot-part) {grid-template-columns:minmax(0,1fr);}
}
@media(max-width:980px) {
    body:has(.pilot-title) [data-testid="stAppViewBlockContainer"] {padding-inline:1rem!important;}
    body:has(.pilot-split) .block-container {padding-inline:1rem 7rem!important;}
}
@media(min-width:750px) and (max-width:980px) {
    [data-testid="stVerticalBlock"]:has(> .element-container .pilot-filter-title) {
        display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr));align-items:center;gap:.65rem!important;
    }
    [data-testid="stVerticalBlock"]:has(> .element-container .pilot-filter-title)>div {
        min-width:0!important;max-width:100%!important;
    }
    [data-testid="stVerticalBlock"]:has(> .element-container .pilot-filter-title)>div:is(:has(.pilot-filter-label),:has(.pilot-filter-title),:has([aria-label="标签匹配"])) {
        grid-column:1/-1;
    }
    [data-testid="stVerticalBlock"]:has(> .element-container .pilot-filter-title) :is(.stButton,button,[data-testid="stSelectbox"],[data-testid="stTextInput"],.stMarkdown) {
        max-width:100%!important;
    }
}
@media(max-width:749px) {
    [data-testid="stVerticalBlock"]:has(> .element-container .pilot-title) {grid-template-columns:1fr;row-gap:.9rem!important;}
    body:has(.pilot-split) .block-container {padding-inline:1rem!important;padding-bottom:6rem!important;}
    #mc-floating-actions-taxonomy {top:auto!important;bottom:.6rem!important;transform:none!important;flex-direction:row!important;}
    #mc-floating-actions-taxonomy button {min-height:40px!important;white-space:nowrap;font-size:13px;}
    body:has(.pilot-split) .element-container:has(.mc-exam-basket-collapsed-anchor)+.element-container {
        top:auto!important;bottom:.6rem!important;right:13rem!important;
    }
    [data-testid="stVerticalBlock"]:has(> .element-container .pilot-pager)>[data-testid="stHorizontalBlock"] {display:grid!important;grid-template-columns:1fr 1.5fr 1fr;gap:.35rem!important;}
    [data-testid="stVerticalBlock"]:has(> .element-container .pilot-pager)>[data-testid="stHorizontalBlock"]>div:first-child {grid-column:1/-1;}
    [data-testid="stVerticalBlock"]:has(> .element-container .pilot-pager)>[data-testid="stHorizontalBlock"]>div {width:100%!important;min-width:0!important;}
}
</style>
"""



def _reset_page():
    st.session_state["pilot_page"] = 1


def _reset_filters():
    # Reset widget values explicitly so the browser clears the displayed selection too.
    st.session_state.update({
        "pilot_filter_series": "", "pilot_filter_search": "", "pilot_filter_year": 0,
        "pilot_filter_coverage": "全部", "pilot_filter_reviewed": False,
        "pilot_filter_knowledge": [], "pilot_filter_method": [],
        "pilot_filter_match": "全部满足", "pilot_filter_part": False,
    })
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


def _formal_search(matches, keyword):
    term = keyword.strip().casefold()
    if not term or not matches:
        return matches
    with readonly_database_connection() as conn:
        found = {qid for qid, stem in conn.execute(
            "SELECT question_id, stem_tex FROM question WHERE question_id IN (SELECT value FROM json_each(?))",
            (json.dumps(matches),),
        ) if term in qid.casefold() or term in (stem or "").casefold()}
    return [qid for qid in matches if qid in found]


def _formal_previews(matches):
    """Read content and assets from one formal database snapshot."""
    if not matches:
        return {}, defaultdict(list)
    placeholders = ",".join("?" for _ in matches)
    with readonly_database_connection() as conn:
        conn.execute("BEGIN")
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
    return questions, assets


def _render_questions(conn, nodes, samples, matches, series, render_preview, format_stem,
                      knowledge, methods, basket_button, ordered_ids):
    if not matches:
        st.info("没有符合当前筛选条件的题目。")
        return
    placeholders = ",".join("?" for _ in matches)
    try:
        questions, assets = _formal_previews(matches)
    except (sqlite3.Error, OSError) as exc:
        st.error(f"正式题库暂不可读，已暂停预览。{exc}")
        return
    labels = defaultdict(dict)
    for row in conn.execute(
        f"""SELECT * FROM taxonomy_classification WHERE question_id IN ({placeholders})
        ORDER BY part, node_id""", matches
    ):
        labels[row["question_id"]][row["node_id"], row["part"]] = row["evidence"]
    st.markdown('<span class="pilot-grid"></span>', unsafe_allow_html=True)
    for qid in matches:
        if qid not in questions:
            st.warning(f"正式题库中找不到 {qid}，已跳过预览。")
            continue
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
                    _open_picker(conn, nodes, "knowledge", taxonomy.label_counts(conn, nodes, samples), qid=qid,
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
                          help="筛选与本题有共同知识点或方法的题目，包含本题。",
                          use_container_width=True, on_click=_find_similar, args=(points, techniques))
                if basket_button:
                    basket_button(qid, f"pilot_basket_{qid}")


def _filters(conn, nodes, methods, samples):
    st.markdown('<div class="pilot-filter-title">筛选题目</div>', unsafe_allow_html=True)
    st.text_input("搜索题目", placeholder="搜索题号或题干关键词", key="pilot_filter_search",
                  label_visibility="collapsed", on_change=_reset_page)
    reviewed = taxonomy.reviewed_solution_ids(conn)
    source_map = {"": "全部来源", "G": "高考真题", "M": "模拟题", "JC": "教材", "JF": "教辅",
                  "JS": "竞赛", "QJ": "强基等", "JY": "讲义", "XK": "学考",
                  "XS": "线上联考", "W": "其他试卷", "other": "无卷册来源"}
    present = {src["paper_series"] for sources in samples.values() for src in sources}
    source_map = {k:v for k,v in source_map.items() if not k or k in present}
    for code in sorted(present - source_map.keys()):
        source_map[code] = code
    series = st.selectbox("来源", list(source_map), format_func=source_map.get, key="pilot_filter_series",
                          label_visibility="collapsed", on_change=_reset_page)
    years = sorted({int(src["year"]) for group in samples.values() for src in group
                    if src["year"] and (not series or src["paper_series"] == series)}, reverse=True)
    year = None
    if years:
        if st.session_state.get("pilot_filter_year") not in (None, 0, *years):
            st.session_state["pilot_filter_year"] = 0
        year = st.selectbox("年份", [0, *years], key="pilot_filter_year", on_change=_reset_page,
                            format_func=lambda value: f"{value} 年" if value else "全部年份")
    status = st.selectbox("知识方法标注状态", taxonomy.COVERAGE_OPTIONS, key="pilot_filter_coverage",
                          on_change=_reset_page, help="按启用中的标签筛选。部分标签由规则初标。")
    only_reviewed = reviewed and st.checkbox(f"仅看早期复核的 {len(reviewed)} 道题", key="pilot_filter_reviewed",
                                            on_change=_reset_page)
    ordered = dict.fromkeys(reviewed if only_reviewed else [*reviewed, *samples])
    scope = {}
    for qid in ordered:
        available = [src for src in samples.get(qid, ()) if (not series or src["paper_series"] == series)
                     and (not year or str(src["year"]) == str(year))]
        if available:
            scope[qid] = available
    scope = taxonomy.coverage_scope(conn, nodes, scope, status)
    visible_methods = {node["method_id"] for node in nodes.values() if node["active"]}
    options = {
        "knowledge": {key: node["path"] for key, node in nodes.items()
                      if node["active"] and node["kind"] in ("module", "knowledge")},
        "method": {key: name for key, name in methods.items() if key in visible_methods},
    }
    st.markdown('<div class="pilot-filter-label">知识点与方法</div>', unsafe_allow_html=True)
    for kind, title in (("knowledge", "知识点"), ("method", "方法")):
        names = options[kind]
        key = f"pilot_filter_{kind}"
        picked = [value for value in st.session_state.get(key, []) if value in names]
        st.session_state[key] = picked
        label = f"选择{title}" + (f"（{len(picked)}）" if picked else "")
        with st.container():
            st.markdown(f'<span class="pilot-choose {kind}"></span>', unsafe_allow_html=True)
            if st.button(label, key=f"pilot_choose_{kind}", use_container_width=True):
                _open_picker(conn, nodes, kind, taxonomy.label_counts(conn, nodes, scope))
            for value in picked:
                st.button(names[value].split(" › ")[-1] + " ×", key=f"pilot_remove_filter_{kind}_{value}",
                          help=names[value], on_click=_toggle_filter, args=(kind, value))
    knowledge, selected_methods = st.session_state["pilot_filter_knowledge"], st.session_state["pilot_filter_method"]
    if status == "未标注" and (knowledge or selected_methods):
        st.caption("未标注题目没有可匹配的标签。请移除已选标签或切换标注状态。")
    mode = st.radio("标签匹配", ["全部满足", "满足任一"], horizontal=True, key="pilot_filter_match", on_change=_reset_page)
    same_part = st.checkbox("仅匹配同一小问", key="pilot_filter_part", on_change=_reset_page,
                            disabled=not (knowledge or selected_methods), help="整题标签不参与同小问匹配。父小问覆盖自己的子问。")
    st.button("重置筛选", on_click=_reset_filters, use_container_width=True)
    matches = taxonomy.matching_questions(conn, nodes, scope, knowledge=knowledge, methods=selected_methods,
                                     same_part=same_part, match_any=mode == "满足任一")
    matches = _formal_search(matches, st.session_state["pilot_filter_search"])
    return series, knowledge, selected_methods, matches, scope


def _change_page(number):
    st.session_state["pilot_page"] = number


def render_exam_taxonomy_pilot(render_preview, format_stem, basket_button=None, quick_tools=None):
    st.markdown(STYLES, unsafe_allow_html=True)
    with st.container():
        st.markdown(
            '<div class="pilot-title"><i aria-hidden="true"><svg width="24" height="24" viewBox="0 0 24 24" '
            'fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round">'
            '<rect x="8" y="2" width="8" height="6" rx="1.4"/><path d="M12 8v4M5 16v-4h14v4"/>'
            '<rect x="2" y="16" width="6" height="6" rx="1.2"/><rect x="16" y="16" width="6" height="6" rx="1.2"/>'
            '</svg></i>知识方法<span>正式题库</span></div>', unsafe_allow_html=True)
        mode = st.radio("操作", ["筛题与编辑", "目录维护"], horizontal=True, label_visibility="collapsed", key="pilot_mode")
    notice = st.session_state.pop("pilot_notice", None)
    if notice:
        st.success(notice)
    try:
        with closing(taxonomy.connect_taxonomy()) as conn:
            nodes = taxonomy.catalog(conn)
            methods = dict(conn.execute("SELECT method_id,name FROM taxonomy_method ORDER BY name"))
            if mode == "目录维护":
                with st.container(border=True):
                    _maintain_catalog(conn, nodes, methods)
                return
            samples = taxonomy.list_sources(conn)
            with st.container():
                st.markdown('<span class="pilot-split"></span>', unsafe_allow_html=True)
                filters, results = st.columns([1, 3], gap="medium")
            with filters.container(border=True):
                series, knowledge, selected_methods, matches, filtered = _filters(conn, nodes, methods, samples)
            with results:
                pages = max(1, (len(matches) + PAGE_SIZE - 1) // PAGE_SIZE)
                follow = st.session_state.get("pilot_follow")
                if follow in matches:
                    st.session_state["pilot_page"] = matches.index(follow) // PAGE_SIZE + 1
                elif follow:
                    st.session_state.pop("pilot_follow")
                    st.caption("下一题已不符合当前筛选条件。")
                if not 1 <= (st.session_state.get("pilot_page") or 1) <= pages:
                    _change_page(1)
                with st.container():
                    st.markdown('<span class="pilot-pager"></span>', unsafe_allow_html=True)
                    info, prev, pick, nxt = st.columns([3.5,1,1.45,1],gap="small",vertical_alignment="center")
                    info.markdown(
                        f'<div class="pilot-result-count">匹配 <b>{len(matches):,}</b> 道题'
                        f'<span>全库共 {len(samples):,} 题</span></div>', unsafe_allow_html=True)
                    page = pick.selectbox("页码", range(1, pages + 1), key="pilot_page",
                                        format_func=lambda n: f"第 {n} / {pages} 页",label_visibility="collapsed")
                    prev.button("上一页", disabled=page == 1, on_click=_change_page, args=(page - 1,), use_container_width=True)
                    nxt.button("下一页", disabled=page == pages, on_click=_change_page, args=(page + 1,), use_container_width=True)
                start = (page - 1) * PAGE_SIZE
                with st.container():
                    _render_questions(conn, nodes, filtered, matches[start:start + PAGE_SIZE], series,
                                      render_preview, format_stem, knowledge, selected_methods, basket_button, matches)
        if quick_tools:
            quick_tools()
    except (OSError, ValueError, sqlite3.Error) as error:
        st.error(f"知识方法暂不可读。{error}")
