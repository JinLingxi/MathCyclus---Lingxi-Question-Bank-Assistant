"""Compare library textbooks. Draft decisions stay outside the question database."""

import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from pathlib import Path

import fitz
import numpy as np
from PIL import Image

from services.database_service import (
    existing_database_connection,
    readonly_database_connection,
    resolve_database_path,
)
from services.document_library_service import document_path, find_documents
from services.file_service import sha256_file
from services.library_book_service import reference_delta
from services.textbook_diff import compare
from services.textbook_editions import _hash, _materialize_conn, plan_edition

SAME = "文字与缩略图一致"


def inventory(db):
    docs, _ = find_documents(db, category="教材", limit=-1)
    with readonly_database_connection(db) as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='textbook_edition_pdf'").fetchone():
            return [], docs
        bound = {
            r["file_sha256"]: dict(r)
            for r in c.execute(
                """
            SELECT b.book_id,b.title AS book_title,b.volume,e.file_sha256,
            (SELECT count(*) FROM book_exercise_question l WHERE l.book_id=b.book_id) AS total
            FROM textbook_edition_pdf e JOIN book b USING(book_id) WHERE b.source_code='JC'"""
            )
        }
    for doc in docs:
        doc.update(bound.get(doc["file_sha256"], {}))
    return sorted((d for d in docs if d.get("total")), key=lambda d: (d["book_title"], d["volume"])), docs


def _file(doc, root):
    path = document_path(doc, root)
    if sha256_file(path) != doc["file_sha256"]:
        raise ValueError("馆藏 PDF 与登记指纹不符，请重新核实文件。")
    return path


def _imprint(texts):
    """Require an explicit edition or print statement, not a filename date."""
    evidence = []
    indexes = sorted(set(range(min(len(texts), 5))) | set(range(max(0, len(texts) - 3), len(texts))))
    for i in indexes:
        text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", texts[i]))
        for match in re.finditer(
            r"(?:19|20)\d{2}年(?:\d{1,2}月)?第[一二三四五六七八九十\d]+(?:版|次印刷|次印|次(?=开本))", text
        ):
            evidence.append(f"PDF 第 {i+1} 页 · {match[0]}")
    return evidence


def _scan(doc, root):
    pages, text = [], []
    with fitz.open(_file(doc, root)) as pdf:
        if len(pdf) != doc["page_count"] or not 0 < len(pdf) <= 1000:
            raise ValueError("请使用页数与馆藏记录相符的单册教材，最多支持 1000 页。")
        for page in pdf:
            scale = 216 / max(page.rect.height, page.rect.width)
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY)
            img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
            pages.append(np.asarray(img.resize((150, 212), Image.Resampling.LANCZOS)))
            text.append(page.get_text())
    return {"pages": np.stack(pages), "text": text, "imprint": _imprint(text)}


def question(c, qid):
    row = c.execute(
        """SELECT question_id,stem_tex,choices_json,answer_tex,solution_tex
                       FROM question WHERE question_id=?""",
        (qid,),
    ).fetchone()
    if not row:
        raise ValueError(f"题号 {qid} 不存在。")
    return dict(row)


def analyze(db, root, old, new):
    if old["file_sha256"] == new["file_sha256"]:
        raise ValueError("请选两份不同的 PDF。")
    plan = plan_edition(db, old["book_id"], old["book_title"] + "（对照）", "待核验")
    before, after = _scan(old, root), _scan(new, root)
    pairs = [list(pair) for pair in compare(before, after)]
    by_page = {i: (j, flag) for i, j, flag, *_ in pairs if i}
    delta = reference_delta(db, old)
    with readonly_database_connection(db) as c:
        for row in plan["items"]:
            pages = [p + (delta or 0) for p in row["source_pages"]]
            row["source_pages"] = pages
            if not pages or any(p not in by_page for p in pages):
                raise ValueError(f"{row['question_id']} 缺少有效的原书页码，请先核实题源。")
            row["mapped"] = [by_page[p][0] for p in pages if by_page[p][0]]
            row["same"] = delta is None and all(by_page[p][1] == SAME for p in pages)
            row["original_hash"] = _hash(question(c, row["question_id"]))
    return dict(
        plan=plan,
        pairs=pairs,
        source_sha=old["file_sha256"],
        target_sha=new["file_sha256"],
        imprint=[before["imprint"], after["imprint"]],
        target_pages=new["page_count"],
        decisions={},
        added={},
        checked=[],
        revision=0,
    )


def _store(db):
    path = Path(resolve_database_path(db))
    return path.with_name(path.name + ".edition_reviews.sqlite3")


def load(db, old, new):
    path = _store(db)
    if not path.exists():
        return None
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as c:
        row = c.execute(
            "SELECT payload FROM reviews WHERE source=? AND target=?", (old["book_id"], new["file_sha256"])
        ).fetchone()
    if row:
        result = json.loads(row[0])
        if result["source_sha"] != old["file_sha256"]:
            raise ValueError("底本绑定已变化，不能继续使用旧复核记录。")
        return result


def save(db, review):
    """Optimistic revision check protects a second browser tab's edits."""
    key = (review["plan"]["source"], review["target_sha"])
    revision = review["revision"]
    with closing(sqlite3.connect(_store(db))) as c, c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS reviews(source TEXT,target TEXT,revision INTEGER,
                     payload TEXT,PRIMARY KEY(source,target))"""
        )
        c.execute("BEGIN IMMEDIATE")
        seen = c.execute("SELECT revision FROM reviews WHERE source=? AND target=?", key).fetchone()
        if (seen[0] if seen else 0) != revision:
            raise ValueError("另一窗口已更新复核记录，请刷新后重试。")
        payload = json.dumps(dict(review, revision=revision + 1), ensure_ascii=False)
        c.execute("INSERT OR REPLACE INTO reviews VALUES(?,?,?,?)", (*key, revision + 1, payload))
    review["revision"] += 1


def decision(c, review, row, action, pages, printed, number, qid, reason):
    if action not in ("沿用", "移位", "修订", "新增", "删除"):
        raise ValueError("未知处理方式。")
    if action == "删除":
        if not reason.strip():
            raise ValueError("请注明为何仅在原册保留。")
        return dict(action=action, reason=reason, verified=True)
    if not pages or any(type(p) is not int or not 1 <= p <= review["target_pages"] for p in pages):
        raise ValueError("请核对目标 PDF 页码。")
    if printed is not None and (type(printed) is not int or printed < 1):
        raise ValueError("印刷页须为正整数，也可留空。")
    if action in ("修订", "新增"):
        if qid in {r["question_id"] for r in review["plan"]["items"]}:
            raise ValueError("修订或新增请使用独立题号，原册题目保持不变。")
        fingerprint = _hash(question(c, qid))
    else:
        qid, fingerprint = row["question_id"], row["original_hash"]
        if _hash(question(c, qid)) != fingerprint:
            raise ValueError("原题已变化，请重新分析两册。")
        if printed != row["page_number"] or number != row["exercise_number"] or pages != row["source_pages"]:
            action = "移位"
    return dict(
        action=action,
        question_id=qid,
        content_hash=fingerprint,
        source_pages=pages,
        page_number=printed,
        exercise_number=number,
        verified=True,
        reason=reason,
    )


def reuse_candidates(review):
    return [
        row
        for row in review["plan"]["items"]
        if row["same"]
        and row["mapped"] == row["source_pages"]
        and row["source_link"] not in review["decisions"]
    ]


def reuse(db, review):
    changes = {}
    with readonly_database_connection(db) as c:
        for row in reuse_candidates(review):
            result = decision(
                c,
                review,
                row,
                "沿用",
                row["mapped"],
                row["page_number"],
                row["exercise_number"],
                "",
                "同页同文同缩略图，批量确认",
            )
            result["batch"] = True
            changes[row["source_link"]] = result
    review["decisions"].update(changes)
    save(db, review)


def pending(review):
    return (
        len(review["plan"]["items"]) - len(review["decisions"]),
        sum(
            flag != SAME and idx not in review["checked"]
            for idx, (_, _, flag, *_) in enumerate(review["pairs"])
        ),
    )


def publish(db, root, review, title, edition):
    """Publish only saved and reviewed links. Never update source questions."""
    plan = dict(review["plan"], title=title.strip(), edition=edition.strip(), pdf_sha256=review["target_sha"])
    old, docs = inventory(db)
    source = next((d for d in old if d["book_id"] == plan["source"]), None)
    target = next((d for d in docs if d["file_sha256"] == review["target_sha"]), None)
    if not source or not target or target.get("book_id"):
        raise ValueError("馆藏或复核记录有变化，或目标教材已绑定。")
    if pending(review) != (0, 0):
        raise ValueError("仍有题目或差异页未确认。")
    if not title.strip() or not edition.strip() or title.strip() == source["book_title"]:
        raise ValueError("请填写独立的新版名称和版次。")
    _file(source, root)
    _file(target, root)
    originals = [dict(row, **review["decisions"][row["source_link"]]) for row in plan["items"]]
    items = originals + list(review["added"].values())
    items.sort(key=lambda r: (min(r["source_pages"]) if r["action"] != "删除" else 10**9, r["display_order"]))
    kept = set()
    with closing(sqlite3.connect(_store(db))) as lock, existing_database_connection(db) as c:
        lock.execute("BEGIN IMMEDIATE")
        if load(db, source, target) != review:
            raise ValueError("复核记录已更新，请刷新后重试。")
        c.execute("BEGIN IMMEDIATE")
        if not c.execute(
            "SELECT 1 FROM textbook_edition_pdf WHERE book_id=? AND file_sha256=?",
            (plan["source"], review["source_sha"]),
        ).fetchone():
            raise ValueError("底本关联已变化。")
        if not c.execute(
            "SELECT 1 FROM library_document WHERE document_id=? AND category='教材' AND file_sha256=? AND page_count=?",
            (target["document_id"], review["target_sha"], review["target_pages"]),
        ).fetchone():
            raise ValueError("目标教材已变化。")
        for order, row in enumerate(items, 1):
            row["display_order"] = order
            if row["action"] == "删除":
                continue
            qid = row["question_id"]
            if qid in kept or max(row["source_pages"]) > target["page_count"]:
                raise ValueError(f"{qid} 题号重复或页码越界。")
            if row["content_hash"] != _hash(question(c, qid)):
                raise ValueError(f"{qid} 内容已变化，请重新核对。")
            kept.add(qid)
        if not kept:
            raise ValueError("不能发布空册。")
        plan["items"] = items
        book_id = _materialize_conn(c, plan)
        c.execute(
            "INSERT INTO textbook_edition_pdf(book_id,file_sha256) VALUES(?,?)",
            (book_id, review["target_sha"]),
        )
    return book_id
