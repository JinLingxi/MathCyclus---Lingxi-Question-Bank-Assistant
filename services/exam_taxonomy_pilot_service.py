"""Read and edit classifications in the isolated exam taxonomy pilot."""

import re
import sqlite3
from uuid import uuid4
from collections import defaultdict
from pathlib import Path

from scripts.pilot_exam_taxonomy import (
    DEFAULT_OUTPUT, SAMPLES, delete_empty_node, merge_knowledge_leaves, move_node, stable_id,
)

PILOT_DB = DEFAULT_OUTPUT / "pilot.sqlite3"
PART = re.compile(r"（[1-9]\d*）(?:（(?:[ivxlcdm]+|[a-z]|[1-9]\d*)）)*")


def connect_pilot():
    path = PILOT_DB.resolve(strict=True)
    if path != PILOT_DB.absolute() or path.stat().st_nlink != 1:
        raise ValueError("试用数据库必须是独立文件")
    conn = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def initialize_samples(conn):
    """Seed the extended examples once, preserving subsequent manual edits."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS pilot_sample (
            question_id TEXT PRIMARY KEY REFERENCES question(question_id))""")
        if not conn.execute("SELECT 1 FROM pilot_sample LIMIT 1").fetchone():
            conn.executemany("INSERT INTO pilot_sample VALUES (?)", [(row[0],) for row in SAMPLES])
            part_two = "（2）"
            conn.executemany("INSERT INTO pilot_classification VALUES (?,?,?,?)", [
                ("Q000277", stable_id("knowledge", "数列", "基本数列", "等比数列", "判定"),
                 part_two, "第（2）问判定坐标差数列为等比数列"),
                ("Q000277", stable_id("knowledge", "平面解析几何", "直线与圆锥曲线综合",
                 "交点与弦长", "直线交双曲线同支或异支"),
                 part_two, "第（2）问用双曲线异支的交点构造递推"),
                ("Q000277", stable_id("method", "数列", "等差等比判定与基本量", "比值判定"),
                 part_two, "已有解析给出相邻项的固定倍数"),
                ("Q000361", stable_id("method", "函数与导数", "切线条数与公共切线", "斜率截距联立"),
                 "", "已有解析联立两条切线的斜率和截距"),
            ])
            # The knowledge preview previously tagged all of (2). Narrow it to (2)(i).
            conn.execute("UPDATE pilot_classification SET part=? WHERE question_id=? AND node_id=?",
                         ("（2）（i）", "Q001208", stable_id("knowledge", "平面解析几何",
                          "直线与圆锥曲线综合", "轨迹", "关联点轨迹")))
        conn.execute("CREATE TABLE IF NOT EXISTS pilot_seed_revision (revision INTEGER PRIMARY KEY)")
        seeded = conn.execute("INSERT OR IGNORE INTO pilot_seed_revision VALUES (2)").rowcount
        if seeded:
            conn.executemany("INSERT INTO pilot_classification VALUES (?,?,?,?)", [
                ("Q000844", stable_id("knowledge", "平面解析几何", "圆锥曲线的定义与性质",
                 "抛物线", "定义与标准式"), "（1）", "由顶点和焦点求抛物线方程"),
                ("Q000844", stable_id("knowledge", "平面解析几何", "圆", "圆的方程与位置",
                 "由圆心半径求方程"), "（1）", "由圆心和半径写出指定圆弧所对应的方程"),
                ("Q000388", stable_id("knowledge", "函数与导数", "导数研究函数", "极值与最值",
                 "由极值条件求参数"), "（2）", "由存在极小值且极小值小于零求参数范围"),
                ("Q000294", stable_id("knowledge", "平面解析几何", "圆锥曲线的定义与性质",
                 "双曲线", "渐近线"), "", "比较双曲线渐近线与离心率的两个条件"),
            ])
    except Exception:
        conn.rollback()
        raise
    else:
        conn.commit()


def catalog(conn):
    rows = conn.execute("""WITH RECURSIVE tree(id, parent_id, kind, path, active, order_path) AS (
        SELECT node_id, parent_id, kind, name, active, printf('%06d',sort_order)
        FROM pilot_node WHERE parent_id IS NULL
        UNION ALL
        SELECT n.node_id, n.parent_id, n.kind, t.path || ' › ' || n.name,
               t.active AND n.active, t.order_path || '.' || printf('%06d',n.sort_order)
        FROM pilot_node n JOIN tree t ON n.parent_id=t.id
        )
        SELECT t.*, m.method_id FROM tree t
        LEFT JOIN pilot_method_placement m ON m.node_id=t.id ORDER BY t.order_path""")
    return {row["id"]: dict(row) for row in rows}


def list_samples(conn):
    result = defaultdict(list)
    for row in conn.execute("""SELECT s.* FROM pilot_exam_source s JOIN pilot_sample USING(question_id)
        UNION
        SELECT e.question_id, b.source_code, NULL,
               b.title || CASE WHEN b.volume <> '' THEN ' · ' || b.volume ELSE '' END ||
               CASE WHEN e.page_number IS NOT NULL THEN ' · 第 ' || e.page_number || ' 页' ELSE '' END
        FROM pilot_sample JOIN book_exercise_question e USING(question_id)
        JOIN book b USING(book_id) WHERE b.source_code IN ('JC','JF')
        ORDER BY question_id, paper_series, year DESC, paper_name"""):
        result[row["question_id"]].append(dict(row))
    return dict(result)


def reviewed_solution_ids(conn):
    if not conn.execute("""SELECT 1 FROM sqlite_master WHERE type='table'
        AND name='pilot_reviewed_solution'""").fetchone():
        return []
    return [row[0] for row in conn.execute("SELECT question_id FROM pilot_reviewed_solution ORDER BY position")]


def question_labels(conn, question_id):
    return conn.execute("""SELECT node_id, part, evidence FROM pilot_classification
        WHERE question_id=? ORDER BY part, node_id""", (question_id,)).fetchall()


def label_counts(conn, nodes, scope):
    """Count distinct questions, including descendants and repeated method placements."""
    hits = defaultdict(set)
    for qid, node_id in conn.execute("SELECT question_id, node_id FROM pilot_classification"):
        node = nodes[node_id]
        if qid not in scope or not node["active"]:
            continue
        if node["method_id"]:
            hits[node["method_id"]].add(qid)
            hits[node["parent_id"]].add(qid)
        else:
            while node:
                hits[node["id"]].add(qid)
                node = nodes.get(node["parent_id"])
    return {key: len(values) for key, values in hits.items()}


def matching_samples(conn, nodes, samples, *, knowledge=(), methods=(), series=None, same_part=False,
                     match_any=False, keyword=""):
    criteria = [(node, "knowledge") for node in knowledge] + [(method, "method") for method in methods]
    tags = defaultdict(list)
    for row in conn.execute("""SELECT c.* FROM pilot_classification c
        JOIN pilot_sample USING(question_id)"""):
        if nodes[row["node_id"]]["active"]:
            tags[row["question_id"]].append(row)

    def matches(row, key, kind):
        node = nodes[row["node_id"]]
        if kind == "method":
            return node["method_id"] == key
        if node["kind"] != "knowledge":
            return False
        current = node
        while current:
            if current["id"] == key:
                return True
            current = nodes.get(current["parent_id"])
        return False

    result = []
    keyword = keyword.strip().casefold()
    if keyword:
        found = {qid for qid, stem in conn.execute(
            "SELECT question_id, stem_tex FROM question JOIN pilot_sample USING(question_id)"
        ) if keyword in qid.casefold() or keyword in (stem or "").casefold()}
    for qid, sources in samples.items():
        if keyword and qid not in found:
            continue
        if series and not any(source["paper_series"] == series for source in sources):
            continue
        parts = [{row["part"] for row in tags[qid] if matches(row, key, kind)}
                 for key, kind in criteria]
        if match_any and parts:
            if any(part or not same_part for choices in parts for part in choices):
                result.append(qid)
            continue
        if not all(parts):
            continue
        if same_part and parts:
            subparts = set().union(*parts) - {""}
            if not any(all(any(p and subpart.startswith(p) for p in choices) for choices in parts)
                       for subpart in subparts):
                continue
        result.append(qid)
    return result


def save_label(conn, question_id, node_id, part, previous=None):
    part = part.strip()
    if part and not PART.fullmatch(part):
        raise ValueError("小问请写成（2）或（2）（i），整题留空")
    node = catalog(conn).get(node_id)
    if not node or not node["active"] or node["kind"] not in ("knowledge", "method"):
        raise ValueError("请选择启用中的知识点或具体方法")
    if not conn.execute("SELECT 1 FROM pilot_sample WHERE question_id=?", (question_id,)).fetchone():
        raise ValueError("请选择试标题")
    with conn:
        if previous:
            changed = conn.execute("""UPDATE pilot_classification SET node_id=?, part=?, evidence=?
                WHERE question_id=? AND node_id=? AND part=?""",
                (node_id, part, "人工试标", question_id, *previous)).rowcount
            if not changed:
                raise ValueError("标签已被移除，请刷新后重试")
        else:
            conn.execute("INSERT INTO pilot_classification VALUES (?,?,?,?)",
                         (question_id, node_id, part, "人工试标"))


def remove_label(conn, question_id, node_id, part):
    with conn:
        conn.execute("DELETE FROM pilot_classification WHERE question_id=? AND node_id=? AND part=?",
                     (question_id, node_id, part))


def _label_name(name):
    name = name.strip()
    if not name or " › " in name:
        raise ValueError("请输入有效名称")
    return name


def rename_label(conn, label_id, name, *, method=False):
    name = _label_name(name)
    with conn:
        if method:
            changed = conn.execute("UPDATE pilot_method SET name=? WHERE method_id=?",
                                   (name, label_id)).rowcount
            conn.execute("""UPDATE pilot_node SET name=? WHERE node_id IN (
                SELECT node_id FROM pilot_method_placement WHERE method_id=?)""", (name, label_id))
        else:
            changed = conn.execute("UPDATE pilot_node SET name=? WHERE node_id=? AND kind<>'method'",
                                   (name, label_id)).rowcount
        if not changed:
            raise ValueError("目录节点不存在")


PARENT_KINDS = {
    "knowledge": {"module", "knowledge"},
    "pattern": {"module"},
    "method": {"pattern"},
}


def add_node(conn, kind, name, parent_id=None):
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        return _insert_node(conn, kind, name, parent_id)


def _insert_node(conn, kind, name, parent_id):
    name = _label_name(name)
    node_id = uuid4().hex
    if kind != "module":
        parent = catalog(conn).get(parent_id)
        if not parent or not parent["active"] or parent["kind"] not in PARENT_KINDS.get(kind, ()):
            raise ValueError("请选择可用的上级目录")
        if kind == "knowledge" and parent["path"].count(" › ") >= 3:
            raise ValueError("知识点目录最多四级")
    elif parent_id is not None:
        raise ValueError("一级模块没有上级目录")
    order = conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM pilot_node").fetchone()[0]
    conn.execute("""INSERT INTO pilot_node(node_id,parent_id,kind,name,sort_order)
        VALUES (?,?,?,?,?)""", (node_id, parent_id, kind, name, order))
    if kind == "method":
        conn.execute("INSERT OR IGNORE INTO pilot_method VALUES (?,?)", (uuid4().hex, name))
        method_id = conn.execute("SELECT method_id FROM pilot_method WHERE name=?", (name,)).fetchone()[0]
        conn.execute("INSERT INTO pilot_method_placement VALUES (?,?,0)", (node_id, method_id))
    return node_id


def save_question_labels(conn, qid, original, changes, additions):
    """Save the complete edited question, including any newly selected catalog entries."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute("SELECT 1 FROM pilot_sample WHERE question_id=?", (qid,)).fetchone():
            raise ValueError("请选择试标题")
        current = {(r["node_id"], r["part"]): r["evidence"] for r in question_labels(conn, qid)}
        if original != current:
            raise ValueError("标签已在其他窗口修改，请关闭面板后重新打开。")
        used = {row["id"] for row in changes}
        for item in reversed(additions):
            if item["id"] in used:
                used.add(item["parent"])
        created = {}
        for item in additions:
            if item["id"] in used and item["kind"] in ("knowledge", "method"):
                parent = created.get(item["parent"], item["parent"])
                created[item["id"]] = _insert_node(conn, item["kind"], item["name"], parent)
        nodes = catalog(conn)
        updated = {}
        for row in changes:
            key = created.get(row["id"], row["id"])
            part = row["part"].strip()
            if part and not PART.fullmatch(part):
                raise ValueError("小问请写成（2）或（2）（i），整题留空")
            node = nodes.get(key)
            if not node or node["kind"] not in ("knowledge", "method") or (
                not node["active"] and (key, part) not in original
            ):
                raise ValueError("所选标签已停用或不存在，请检查目录。")
            updated[key, part] = row["evidence"].strip() or "人工试标"
        conn.executemany("DELETE FROM pilot_classification WHERE question_id=? AND node_id=? AND part=?",
                         [(qid, *key) for key in current.keys() - updated.keys()])
        conn.executemany("""INSERT INTO pilot_classification(question_id,node_id,part,evidence)
            VALUES (?,?,?,?) ON CONFLICT(question_id,node_id,part) DO UPDATE SET evidence=excluded.evidence""",
            [(qid, *key, value) for key, value in updated.items() if current.get(key) != value])


def move_catalog_node(conn, node_id, parent_id):
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        parent = catalog(conn).get(parent_id)
        if not parent or not parent["active"]:
            raise ValueError("请选择启用中的目标上级目录")
        move_node(conn, node_id, parent_id)


def set_node_active(conn, node_id, active):
    with conn:
        conn.execute("UPDATE pilot_node SET active=? WHERE node_id=?", (int(active), node_id))


def affected_questions(conn, node_ids):
    placeholders = ",".join("?" for _ in node_ids)
    return conn.execute(
        f"""WITH RECURSIVE branches(id) AS (
        SELECT node_id FROM pilot_node WHERE node_id IN ({placeholders})
        UNION SELECT n.node_id FROM pilot_node n JOIN branches b ON n.parent_id=b.id
        )
        SELECT count(DISTINCT c.question_id) FROM pilot_classification c
        JOIN branches b ON b.id=c.node_id""", tuple(node_ids)
    ).fetchone()[0]


def merge_catalog_labels(conn, source_id, target_id, *, method=False):
    if source_id == target_id:
        raise ValueError("请选择不同的合并目标")
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if not method:
            nodes = catalog(conn)
            if not all(nodes.get(key, {}).get("active") for key in (source_id, target_id)):
                raise ValueError("请使用启用中的末级知识点")
            merge_knowledge_leaves(conn, source_id, target_id)
            return
        target = conn.execute("SELECT name FROM pilot_method WHERE method_id=?", (target_id,)).fetchone()
        if not target:
            raise ValueError("目标方法不存在")
        placements = conn.execute("""SELECT n.node_id,n.parent_id,n.active,m.advanced
            FROM pilot_method_placement m JOIN pilot_node n USING(node_id)
            WHERE m.method_id=?""", (source_id,)).fetchall()
        if not placements:
            raise ValueError("待合并方法没有目录位置")
        for node_id, parent_id, active, advanced in placements:
            same_place = conn.execute("""SELECT n.node_id FROM pilot_node n
                JOIN pilot_method_placement m USING(node_id) WHERE n.parent_id=? AND m.method_id=?""",
                (parent_id, target_id)).fetchone()
            if same_place:
                keep = same_place[0]
                conn.execute("""INSERT INTO pilot_classification(question_id,node_id,part,evidence)
                    SELECT question_id,?,part,evidence FROM pilot_classification WHERE node_id=?
                    ON CONFLICT(question_id,node_id,part) DO NOTHING""", (keep, node_id))
                conn.execute("UPDATE pilot_node SET active=max(active,?) WHERE node_id=?", (active, keep))
                conn.execute("UPDATE pilot_method_placement SET advanced=min(advanced,?) WHERE node_id=?",
                             (advanced, keep))
                conn.execute("DELETE FROM pilot_classification WHERE node_id=?", (node_id,))
                delete_empty_node(conn, node_id)
            else:
                conn.execute("UPDATE pilot_node SET name=? WHERE node_id=?", (target[0], node_id))
                conn.execute("UPDATE pilot_method_placement SET method_id=? WHERE node_id=?", (target_id, node_id))
        conn.execute("DELETE FROM pilot_method WHERE method_id=?", (source_id,))


def remove_empty_catalog_node(conn, node_id):
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        method = conn.execute("SELECT method_id FROM pilot_method_placement WHERE node_id=?", (node_id,)).fetchone()
        delete_empty_node(conn, node_id)
        if method:
            conn.execute("""DELETE FROM pilot_method WHERE method_id=? AND NOT EXISTS (
                SELECT 1 FROM pilot_method_placement WHERE method_id=?)""", (method[0], method[0]))
