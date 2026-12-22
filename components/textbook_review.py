"""Library workspace for comparing two registered textbook PDFs."""

import json
import re
import sqlite3
from collections import Counter

import streamlit as st

from services import textbook_review as svc
from services.database_service import readonly_database_connection
from services.document_library_service import document_path, render_page
from services.question_db_service import get_question_bundle
from services.library_book_service import list_pdf_page_questions


def _save(db, job):
    svc.save(db, job)
    st.rerun()


def _pages(value):
    return sorted(set(int(x) for x in re.split(r"[,，、\s]+", value.strip()) if x))


def _show(db, qid, render_stem):
    if render_stem:
        bundle = get_question_bundle(db, qid)
        r = bundle.get("question")
        if not r:
            raise ValueError(f"题号 {qid} 不存在。")
        render_stem(r, bundle["assets"])
        with st.expander("答案与解答"):
            for field in ("answer_tex", "solution_tex"):
                if r.get(field):
                    render_stem(dict(r, stem_tex=r[field], choices_json="[]"), bundle["assets"])
        return
    with readonly_database_connection(db) as c:
        r = svc.question(c, qid)
    st.markdown(r["stem_tex"])
    for i, text in enumerate(json.loads(r["choices_json"] or "[]")):
        st.markdown(f"{chr(65+i)}. {text}")
    with st.expander("答案与解答"):
        st.markdown(r["answer_tex"])
        st.markdown(r["solution_tex"])


def _edit(db, job, row, key, render_stem, page=None):
    adding = row is None
    if adding:
        row = {
            "source_link": "",
            "mapped": [page],
            "page_number": None,
            "exercise_number": "",
            "sub_number": "",
            "display_order": len(job["plan"]["items"]) + len(job["added"]) + 1,
        }
        sections = job["plan"]["sections"]
        section = st.selectbox("归属章节", sections, format_func=lambda r: r["title"], key=key + "section")
        row.update(
            section_id=section["section_id"], column_name=st.text_input("栏目", "练习", key=key + "col")
        )
        action, saved = "新增", {}
    else:
        saved = job["decisions"].get(row["source_link"], {})
        actions = ["沿用", "移位", "修订", "删除"]
        action = st.radio(
            "处理方式",
            actions,
            index=actions.index(saved.get("action", "沿用")),
            format_func=lambda x: "仅保留在原册" if x == "删除" else x,
            horizontal=True,
            key=key + "action",
        )
    qid = ""
    if action in ("修订", "新增"):
        st.caption("先通过题库录入独立题目，再填入新题号。原题和解答保持不变。")
        qid = (
            st.text_input(
                "独立题号",
                saved.get("question_id", "") if saved.get("action") == "修订" else "",
                key=key + "qid",
            )
            .strip()
            .upper()
        )
        if qid:
            _show(db, qid, render_stem)
    if action in ("移位", "修订"):
        sections = {s["section_id"]: s["title"] for s in job["plan"]["sections"]}
        sections.setdefault(None, "未分章节")
        chapter, column = st.columns(2)
        section_id = chapter.selectbox(
            "目标章节",
            list(sections),
            format_func=sections.get,
            index=list(sections).index(saved.get("section_id", row["section_id"])),
            key=key + "to",
        )
        column_name = column.text_input(
            "目标栏目", saved.get("column_name", row["column_name"]), key=key + "column"
        )
    pages, printed, number = "", "", ""
    if action != "删除":
        a, b, c = st.columns([2, 1, 1])
        pages = a.text_input(
            "目标 PDF 页（多页用逗号分隔）",
            ",".join(map(str, saved.get("source_pages", row["mapped"]))),
            key=key + "p",
        )
        printed = b.text_input(
            "目标印刷页", str(saved.get("page_number", row["page_number"]) or ""), key=key + "print"
        )
        number = c.text_input(
            "题号或名称", saved.get("exercise_number", row["exercise_number"]) or "", key=key + "num"
        )
    reason = st.text_input("复核备注", saved.get("reason", ""), key=key + "note")
    submit, undo = st.columns(2)
    if submit.button("保存新增题" if adding else "确认本题", key=key + "ok", type="primary"):
        with readonly_database_connection(db) as conn:
            result = svc.decision(
                conn, job, row, action, _pages(pages), int(printed) if printed else None, number, qid, reason
            )
        if adding:
            if qid in job["added"]:
                raise ValueError("该题已添加。")
            job["added"][qid] = dict(row, **result)
        else:
            if action in ("移位", "修订"):
                result.update(section_id=section_id, column_name=column_name)
            job["decisions"][row["source_link"]] = result
        _save(db, job)
    if saved and undo.button("撤销本题确认", key=key + "undo"):
        del job["decisions"][row["source_link"]]
        _save(db, job)


def _summary(db, job, key):
    rows = []
    for item in job["plan"]["items"]:
        saved = job["decisions"].get(item["source_link"])
        action = saved["action"] if saved else "待确认"
        pages = saved.get("source_pages", []) if saved else item["mapped"]
        rows.append(
            {
                "原题": item["question_id"],
                "栏目": item["column_name"],
                "原 PDF 页": str(item["source_pages"]),
                "目标 PDF 页": str(pages),
                "处理": "仅原册" if action == "删除" else action,
                "目标题号": saved.get("question_id", "") if saved else "",
            }
        )
    counts = Counter(r["处理"] for r in rows)
    counts["新增"] = len(job["added"])
    st.caption("　·　".join(f"{label} {n} 道" for label, n in counts.items()))
    with st.expander("逐题清单与批量沿用"):
        pool = svc.reuse_candidates(job)
        ids = {r["question_id"] for r in pool}
        only = st.checkbox(f"只看可批量沿用的 {len(pool)} 道题", key=key + "only")
        st.dataframe(
            [r for r in rows if not only or r["原题"] in ids], hide_index=True, use_container_width=True
        )
        st.caption("仅限原题所涉的所有 PDF 页页码、文字和缩略图都相同。缩略图可能漏掉细小改动，请先抽查。")
        if st.checkbox("已抽查并确认题目、题号和印刷页均可沿用", key=key + "agree", disabled=not pool):
            if st.button(f"确认沿用 {len(pool)} 道", key=key + "reuse"):
                svc.reuse(db, job)
                st.rerun()
        if any(r.get("batch") for r in job["decisions"].values()):
            if st.button("撤销批量沿用，保留单题确认", key=key + "unbatch"):
                job["decisions"] = {k: v for k, v in job["decisions"].items() if not v.get("batch")}
                _save(db, job)


def _review(db, root, old, new, job, key, render_stem):
    pairs, items = job["pairs"], job["plan"]["items"]
    bound = bool(new.get("book_id"))
    editkey = key + str(job["revision"]) + "_"
    left, remaining = svc.pending(job)
    for col, doc, evidence in zip(st.columns(2), (old, new), job.get("imprint", ([], []))):
        col.caption(
            "馆藏登记 · "
            + " · ".join(
                str(x)
                for x in (
                    doc.get("publisher"),
                    doc.get("edition"),
                    doc.get("publication_year"),
                    f"{doc['page_count']} 页",
                )
                if x
            )
        )
        col.write("　".join(evidence) or "未提取到版次或印次，请查看原书版权页。")
    a, b, c, d = st.columns(4)
    a.metric("原册题目", len(items))
    b.metric("文字与缩略图一致", sum(p[2] == svc.SAME for p in pairs))
    c.metric("差异页组" if bound else "需核对的页组", remaining)
    if bound:
        d.metric("目标册题目", new["total"])
    else:
        d.metric("已确认题目", len(items) - left)
    if bound:
        st.info(
            f"目标 PDF 已关联「{new['book_title']}」{new['volume']}，共 {new['total']} 道。本次仅供对照。"
        )
    else:
        st.caption("先核对页组内的所有变化，再逐题确认。页码为自动估计，印刷页和 PDF 页请分别核实。")
        _summary(db, job, editkey)
    with st.expander("按页查看差异清单"):
        st.dataframe(
            [dict(原页=i, 目标页=j, 判断=f, 首处差异=s) for i, j, f, _, _, s in pairs],
            hide_index=True,
            use_container_width=True,
        )
    by_page = {}
    for r in items:
        for p in r["source_pages"]:
            by_page.setdefault(p, []).append(r)
    a, b = st.columns([1, 2])
    filters = ["全部页组", "待核差异", "新增或缺页", "扫描页"]
    if not bound:
        filters += ["含未确认题目", "已检查差异"]
    filt = a.selectbox("查看范围", filters, key=key + "filter")
    indexes = []
    for idx, (i, j, flag, *_) in enumerate(pairs):
        if {
            "全部页组": True,
            "待核差异": flag != svc.SAME and idx not in job["checked"],
            "含未确认题目": any(r["source_link"] not in job["decisions"] for r in by_page.get(i, [])),
            "新增或缺页": i is None or j is None,
            "扫描页": flag == "扫描或文字不足",
            "已检查差异": idx in job["checked"],
        }[filt]:
            indexes.append(idx)

    def label(idx):
        i, j, flag, *_ = pairs[idx]
        return f"原页 {i or '—'}  →  目标页 {j or '—'}　·　{flag}　·　原册 {len(by_page.get(i,[]))} 题"

    if indexes:
        idx = b.selectbox("对照页组", indexes, format_func=label, key=key + "pair")
        i, j, flag, ratio, delta, sample = pairs[idx]
        if sample:
            st.caption("首处文字差异　" + sample)
        cols = st.columns(2)
        for col, doc, p, name in zip(cols, (old, new), (i, j), ("原册", "目标册")):
            if p:
                col.markdown(f"**{name} · PDF 第 {p} 页**")
                col.image(render_page(document_path(doc, root), p, max_dimension=1450), use_column_width=True)
            else:
                col.info(name + "未匹配到页面。")
        if not bound and flag != svc.SAME:
            checked = idx in job["checked"]
            if st.button("撤销本页检查" if checked else "本页差异已检查", key=key + "page" + str(idx)):
                if checked:
                    job["checked"].remove(idx)
                else:
                    job["checked"].append(idx)
                _save(db, job)
        scope = by_page.get(i, [])
        panels = st.columns(2) if bound else [st.container()]
        if scope:
            with panels[0].container(border=True):
                r = st.selectbox(
                    "本页原题",
                    scope,
                    format_func=lambda x: ("✓ " if x["source_link"] in job["decisions"] else "")
                    + f"{x['question_id']} · {x['column_name']} {x['exercise_number']}",
                    key=key + "item" + str(idx),
                )
                _show(db, r["question_id"], render_stem)
                if not bound:
                    _edit(db, job, r, editkey + r["source_link"], render_stem)
        if bound and j:
            target_rows = list_pdf_page_questions(db, new, j)
            if target_rows:
                with panels[1].container(border=True):
                    target_row = st.selectbox(
                        "目标册本页题目",
                        target_rows,
                        key=key + "target" + str(j),
                        format_func=lambda x: f"{x['question_id']} · {x['column']} {x['exercise']}",
                    )
                    _show(db, target_row["question_id"], render_stem)
        if j and not bound:
            if st.checkbox("在目标页关联新增题", key=key + "add" + str(j)):
                _edit(db, job, None, editkey + "addform" + str(j), render_stem, j)
    else:
        st.success("当前范围没有页组。")
    if bound:
        return
    if job["added"]:
        with st.expander(f"新增题目 · {len(job['added'])} 道"):
            for qid, r in job["added"].items():
                col, btn = st.columns([5, 1])
                col.write(f"{qid} · PDF {r['source_pages']} · {r['column_name']} {r['exercise_number']}")
                if btn.button("移除", key=key + qid):
                    del job["added"][qid]
                    _save(db, job)
    st.divider()
    st.download_button(
        "导出复核记录",
        json.dumps(job, ensure_ascii=False, indent=2).encode(),
        file_name="教材版本复核.json",
        mime="application/json",
    )
    with st.expander("重新分析"):
        if st.checkbox("已导出所需记录，同意清空这两份文件的复核进度", key=editkey + "reset"):
            if st.button("清空并重新比对", key=editkey + "rescan"):
                fresh = svc.analyze(db, root, old, new)
                fresh["revision"] = job["revision"]
                _save(db, fresh)
    if left or remaining:
        st.caption(f"还需确认 {left} 道原题、检查 {remaining} 个差异页组。进度已保存在本机。")
        return
    with st.form(key + "publish"):
        st.markdown("#### 建立新版关联")
        name = st.text_input("新版教材名称", placeholder="填写含版本信息的完整名称")
        edition = st.text_input("版次或印次", new.get("edition") or "")
        agree = st.checkbox("我已核对册别、印次、新增题及全部差异，确认写入正式库并保留原册。")
        if st.form_submit_button("正式建立新版", type="primary"):
            if not agree:
                st.warning("请先确认复核结果。")
            else:
                svc.publish(db, root, job, name, edition)
                st.session_state["edition_done"] = name
                st.rerun()


def render(db, root, *, render_stem=None):
    st.markdown("### 教材版本更新")
    if name := st.session_state.pop("edition_done", None):
        st.success(f"已建立 {name}，可在图书馆查看。")
    sources, docs = svc.inventory(db)
    if not sources or len(docs) < 2:
        st.info("请先关联原册，并在图书馆上传另一份教材 PDF。")
        return
    a, b = st.columns(2)
    old = a.selectbox(
        "原册 · 已关联题库",
        sources,
        format_func=lambda r: f"{r['book_title']} · {r['volume']} · {r['total']} 题",
    )

    def score(d):
        return (
            old["book_title"].split("高中数学")[0] not in d["title"],
            old["volume"] not in d["title"],
            bool(d.get("book_id")),
        )

    options = sorted([d for d in docs if d["file_sha256"] != old["file_sha256"]], key=score)
    new = b.selectbox(
        "目标册 · 图书馆教材",
        options,
        index=None,
        placeholder="请选择同版本同册的另一份 PDF",
        format_func=lambda d: f"{d['title']} · {d['edition'] or '版次待查'} · {d['page_count']} 页 · #{d['document_id']}",
    )
    if not new:
        st.caption("先通过「上传资料」把 PDF 存入教材分类。比对只读取本地文件，目录年份不作为版次证明。")
        return
    if new.get("volume") and new["volume"] != old["volume"]:
        st.warning("两份教材的册别不同，请重新选择。")
        return
    if not new.get("book_id") and score(new)[:2] != (False, False):
        if not st.checkbox(
            "目标资料名称未完全匹配，已核实教材版本及册别",
            key=f"match_{old['document_id']}_{new['document_id']}",
        ):
            return
    key = f"ed_{old['document_id']}_{new['document_id']}_"
    try:
        job = svc.load(db, old, new)
        if not job and st.button("开始逐页对照", type="primary", key=key + "start"):
            with st.spinner("正在对齐页码、比较文字和页面缩略图…"):
                job = svc.analyze(db, root, old, new)
                svc.save(db, job)
        if job:
            _review(db, root, old, new, job, key, render_stem)
    except (ValueError, OSError, RuntimeError, sqlite3.Error) as e:
        st.error(f"未完成操作。{e}")
