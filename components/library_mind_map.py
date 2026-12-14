"""Interactive, page-linked concept map for the library's paper reader."""

import re
from pathlib import Path

import streamlit as st
from streamlit.components.v1 import declare_component


MIND_MAP = declare_component("library_mind_map", path=str(Path(__file__).with_suffix("")))
SECTION_NUMBER = re.compile(r"^(?:\d+(?:\s*[.．]\s*\d+)*\s*[.．、]?|[（(][一二三四五六七八九十]+[)）])\s*")
BACK_MATTER = re.compile(r"^(?:参考文献|致谢|附录|目录|摘要|abstract|references)", re.I)


def _outline_nodes(items):
    nodes, ancestors = [], []
    for item in items:
        label = SECTION_NUMBER.sub("", item["text"]).strip()
        label = re.sub(r"[\ue000-\uf8ff]", "", label).strip()
        if BACK_MATTER.match(label) or len(label) < 3 or not re.search(r"[a-zA-Z\u4e00-\u9fff]", label):
            continue
        while ancestors and ancestors[-1][0] >= item["level"]:
            ancestors.pop()
        parent = ancestors[-1][1] if ancestors else 0
        nodes.append({**item, "parent": parent, "relation": "展开" if parent else "讨论", "label": label})
        ancestors.append((item["level"], len(nodes)))
    return nodes


def render_mind_map(document, guide, locate):
    if guide["mind_map"]:
        nodes = [
            {"parent": parent, "relation": relation, "label": label, "page": page, "text": label, "boxes": []}
            for parent, relation, label, page in guide["mind_map"]
        ]
    else:
        nodes = _outline_nodes(guide["structure"])
        if not nodes:
            nodes = [{**item, "parent": 0, "relation": "原文摘句", "label": item["text"]} for item in guide["quotes"][:3]]
    if not nodes:
        st.caption("这份资料暂无可定位的内容。")
        return

    document_id = document["document_id"]
    event = MIND_MAP(
        root=guide["mind_map_title"], nodes=nodes, key=f"library_mind_map_{document_id}", default=None,
    )
    event_key = f"mind_map_event_{document_id}"
    if not isinstance(event, dict) or event.get("nonce") == st.session_state.get(event_key):
        return
    st.session_state[event_key] = event.get("nonce")
    index = event.get("index")
    if type(index) is int and 1 <= index <= len(nodes) and nodes[index - 1]["page"]:
        locate(nodes[index - 1])
        st.rerun()
