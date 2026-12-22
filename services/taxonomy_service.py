"""Knowledge and method catalog, placement and question editing in the main database."""

import re
from uuid import uuid4
from collections import defaultdict

from services.database_service import connect_existing_database

ORIGINAL_LEAF = {
    "函数图象的平移与伸缩": "平移与伸缩",
    "三角函数图象的平移与伸缩": "平移与伸缩",
    "用导数求单调区间": "求单调区间",
    "求三角函数的单调区间": "求单调区间",
    "三角形面积最值": "面积最值",
    "圆锥曲线中的面积最值": "面积最值",
    "判定等差数列": "判定",
    "判定等比数列": "判定",
    "求等差数列的前 n 项和": "求前 n 项和",
    "求等比数列的前 n 项和": "求前 n 项和",
    "数列的单调性": "单调性",
    "平面内点到直线的距离": "点到直线距离",
    "空间中点到直线的距离": "点到直线距离",
    "椭圆的定义与标准方程": "定义与标准式",
    "双曲线的定义与标准方程": "定义与标准式",
    "抛物线的定义与标准方程": "定义与标准式",
}


PART = re.compile(r"（[1-9]\d*）(?:（(?:[ivxlcdm]+|[a-z]|[1-9]\d*)）)*")


def connect_taxonomy():
    return connect_existing_database()


def delete_empty_node(conn, node_id):
    """Deleting a classification node never deletes a formal question."""
    if conn.execute(
        """SELECT 1 FROM taxonomy_node WHERE parent_id=?
        UNION ALL SELECT 1 FROM taxonomy_classification WHERE node_id=?""",
        (node_id,node_id),
    ).fetchone():
        raise ValueError("节点仍有子节点或题目关联")
    conn.execute("DELETE FROM taxonomy_method_placement WHERE node_id=?", (node_id,))
    conn.execute("DELETE FROM taxonomy_node WHERE node_id=?", (node_id,))


def merge_knowledge_leaves(conn, source_id, target_id):
    if source_id == target_id:
        raise ValueError("请选择不同的合并目标")
    leaves = conn.execute(
        """SELECT count(*) FROM taxonomy_node n
        WHERE n.node_id IN (?,?) AND n.kind='knowledge' AND n.active=1
          AND NOT EXISTS (SELECT 1 FROM taxonomy_node child WHERE child.parent_id=n.node_id)""",
        (source_id, target_id),
    ).fetchone()[0]
    if leaves != 2:
        raise ValueError("只支持合并两个启用中的末级知识点")
    conn.execute(
        """INSERT INTO taxonomy_classification(question_id,node_id,part,evidence)
        SELECT question_id,?,part,evidence FROM taxonomy_classification WHERE node_id=?
        ON CONFLICT(question_id,node_id,part) DO NOTHING""",
        (target_id, source_id),
    )
    conn.execute("DELETE FROM taxonomy_classification WHERE node_id=?", (source_id,))
    delete_empty_node(conn, source_id)


def move_node(conn, node_id, parent_id):
    kind = conn.execute("SELECT kind FROM taxonomy_node WHERE node_id=?", (node_id,)).fetchone()
    parent = conn.execute("SELECT kind FROM taxonomy_node WHERE node_id=?", (parent_id,)).fetchone()
    if not kind or not parent or (kind[0],parent[0]) not in {
        ("knowledge","module"), ("knowledge","knowledge"),
        ("pattern","module"), ("method","pattern"),
    }:
        raise ValueError("目录节点与目标父级不兼容")
    ancestors = []
    current = parent_id
    while current is not None:
        if current == node_id:
            raise ValueError("不能将节点移动到自身或其后代")
        ancestors.append(current)
        current = conn.execute("SELECT parent_id FROM taxonomy_node WHERE node_id=?", (current,)).fetchone()[0]
    height = conn.execute(
        """WITH RECURSIVE subtree(id,depth) AS (
        SELECT ?,1 UNION ALL
        SELECT n.node_id,s.depth+1 FROM taxonomy_node n JOIN subtree s ON n.parent_id=s.id
        ) SELECT max(depth) FROM subtree""", (node_id,),
    ).fetchone()[0]
    if height + len(ancestors) > (4 if kind[0] == "knowledge" else 3):
        raise ValueError("移动后超过目录允许的层级")
    conn.execute("UPDATE taxonomy_node SET parent_id=? WHERE node_id=?", (parent_id,node_id))


def catalog(conn):
    rows = conn.execute("""WITH RECURSIVE tree(id, parent_id, kind, path, active, order_path) AS (
        SELECT node_id, parent_id, kind, name, active, printf('%06d',sort_order)
        FROM taxonomy_node WHERE parent_id IS NULL
        UNION ALL
        SELECT n.node_id, n.parent_id, n.kind, t.path || ' › ' || n.name,
               t.active AND n.active, t.order_path || '.' || printf('%06d',n.sort_order)
        FROM taxonomy_node n JOIN tree t ON n.parent_id=t.id
        )
        SELECT t.*, m.method_id FROM tree t
        LEFT JOIN taxonomy_method_placement m ON m.node_id=t.id ORDER BY t.order_path""")
    return {row["id"]: dict(row) for row in rows}


def list_sources(conn):
    result = defaultdict(list)
    for row in conn.execute("""SELECT DISTINCT pq.question_id, p.paper_series, p.year, p.paper_name
        FROM paper_question pq JOIN paper p USING(paper_id)
        UNION
        SELECT e.question_id, b.source_code, NULL,
               b.title || CASE WHEN b.volume <> '' THEN ' · ' || b.volume ELSE '' END ||
               CASE WHEN e.page_number IS NOT NULL THEN ' · 第 ' || e.page_number || ' 页' ELSE '' END
        FROM book_exercise_question e JOIN book b USING(book_id)
        ORDER BY question_id, paper_series, year DESC, paper_name"""):
        result[row["question_id"]].append(dict(row))
    for qid, in conn.execute("SELECT question_id FROM question ORDER BY question_id"):
        if qid not in result:
            result[qid].append(dict(question_id=qid, paper_series="other",year=None,paper_name="无卷册来源"))
    return dict(result)


def reviewed_solution_ids(conn):
    if not conn.execute("""SELECT 1 FROM sqlite_master WHERE type='table'
        AND name='taxonomy_reviewed_solution'""").fetchone():
        return []
    return [row[0] for row in conn.execute("SELECT question_id FROM taxonomy_reviewed_solution ORDER BY position")]


def question_labels(conn, question_id):
    return conn.execute("""SELECT node_id, part, evidence FROM taxonomy_classification
        WHERE question_id=? ORDER BY part, node_id""", (question_id,)).fetchall()


def label_counts(conn, nodes, scope):
    """Count distinct questions, including descendants and repeated method placements."""
    hits = defaultdict(set)
    for qid, node_id in conn.execute("SELECT question_id, node_id FROM taxonomy_classification"):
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


COVERAGE_OPTIONS = ("全部", "未标注", "仅标一类", "知识点和方法都有", "有小问标签")


def coverage_scope(conn, nodes, scope, status):
    """Filter on visible labels only. Preserve the source order and metadata."""
    if status == COVERAGE_OPTIONS[0]:
        return scope
    if status not in COVERAGE_OPTIONS:
        raise ValueError("未知标注状态")
    knowledge, methods, parts = set(), set(), set()
    for qid, node_id, part in conn.execute("SELECT question_id,node_id,part FROM taxonomy_classification"):
        node = nodes.get(node_id)
        if not node or not node["active"] or qid not in scope:
            continue
        if node["kind"] == "knowledge":
            knowledge.add(qid)
        elif node["kind"] == "method":
            methods.add(qid)
        if part:
            parts.add(qid)
    if status == "未标注":
        ids = scope.keys() - knowledge - methods
    elif status == "仅标一类":
        ids = knowledge ^ methods
    elif status == "知识点和方法都有":
        ids = knowledge & methods
    else:
        ids = parts
    return {qid: sources for qid, sources in scope.items() if qid in ids}


def matching_questions(conn, nodes, samples, *, knowledge=(), methods=(), series=None, same_part=False,
                     match_any=False, keyword=""):
    criteria = [(node, "knowledge") for node in knowledge] + [(method, "method") for method in methods]
    if not criteria and not series and not keyword.strip():
        return list(samples)
    tags = defaultdict(list)
    for row in conn.execute("SELECT question_id,node_id,part FROM taxonomy_classification"):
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
            "SELECT question_id, stem_tex FROM question"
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
    if not conn.execute("SELECT 1 FROM question WHERE question_id=?", (question_id,)).fetchone():
        raise ValueError("请选择已入库的题目")
    with conn:
        if previous:
            changed = conn.execute("""UPDATE taxonomy_classification SET node_id=?, part=?, evidence=?
                WHERE question_id=? AND node_id=? AND part=?""",
                (node_id, part, "手动标注", question_id, *previous)).rowcount
            if not changed:
                raise ValueError("标签已被移除，请刷新后重试")
        else:
            conn.execute("INSERT INTO taxonomy_classification VALUES (?,?,?,?)",
                         (question_id, node_id, part, "手动标注"))


def remove_label(conn, question_id, node_id, part):
    with conn:
        conn.execute("DELETE FROM taxonomy_classification WHERE question_id=? AND node_id=? AND part=?",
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
            changed = conn.execute("UPDATE taxonomy_method SET name=? WHERE method_id=?",
                                   (name, label_id)).rowcount
            conn.execute("""UPDATE taxonomy_node SET name=? WHERE node_id IN (
                SELECT node_id FROM taxonomy_method_placement WHERE method_id=?)""", (name, label_id))
        else:
            changed = conn.execute("UPDATE taxonomy_node SET name=? WHERE node_id=? AND kind<>'method'",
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
    order = conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM taxonomy_node").fetchone()[0]
    conn.execute("""INSERT INTO taxonomy_node(node_id,parent_id,kind,name,sort_order)
        VALUES (?,?,?,?,?)""", (node_id, parent_id, kind, name, order))
    if kind == "method":
        conn.execute("INSERT OR IGNORE INTO taxonomy_method VALUES (?,?)", (uuid4().hex, name))
        method_id = conn.execute("SELECT method_id FROM taxonomy_method WHERE name=?", (name,)).fetchone()[0]
        conn.execute("INSERT INTO taxonomy_method_placement VALUES (?,?,0)", (node_id, method_id))
    return node_id


def save_question_labels(conn, qid, original, changes, additions):
    """Save the complete edited question, including any newly selected catalog entries."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute("SELECT 1 FROM question WHERE question_id=?", (qid,)).fetchone():
            raise ValueError("请选择已入库的题目")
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
            if (key, part) in updated:
                raise ValueError("同一小问不能重复添加相同标签")
            updated[key, part] = row["evidence"].strip() or "手动标注"
        conn.executemany("DELETE FROM taxonomy_classification WHERE question_id=? AND node_id=? AND part=?",
                         [(qid, *key) for key in current.keys() - updated.keys()])
        conn.executemany("""INSERT INTO taxonomy_classification(question_id,node_id,part,evidence)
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
        conn.execute("UPDATE taxonomy_node SET active=? WHERE node_id=?", (int(active), node_id))


def affected_questions(conn, node_ids):
    placeholders = ",".join("?" for _ in node_ids)
    return conn.execute(
        f"""WITH RECURSIVE branches(id) AS (
        SELECT node_id FROM taxonomy_node WHERE node_id IN ({placeholders})
        UNION SELECT n.node_id FROM taxonomy_node n JOIN branches b ON n.parent_id=b.id
        )
        SELECT count(DISTINCT c.question_id) FROM taxonomy_classification c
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
        target = conn.execute("SELECT name FROM taxonomy_method WHERE method_id=?", (target_id,)).fetchone()
        if not target:
            raise ValueError("目标方法不存在")
        placements = conn.execute("""SELECT n.node_id,n.parent_id,n.active,m.advanced
            FROM taxonomy_method_placement m JOIN taxonomy_node n USING(node_id)
            WHERE m.method_id=?""", (source_id,)).fetchall()
        if not placements:
            raise ValueError("待合并方法没有目录位置")
        for node_id, parent_id, active, advanced in placements:
            same_place = conn.execute("""SELECT n.node_id FROM taxonomy_node n
                JOIN taxonomy_method_placement m USING(node_id) WHERE n.parent_id=? AND m.method_id=?""",
                (parent_id, target_id)).fetchone()
            if same_place:
                keep = same_place[0]
                conn.execute("""INSERT INTO taxonomy_classification(question_id,node_id,part,evidence)
                    SELECT question_id,?,part,evidence FROM taxonomy_classification WHERE node_id=?
                    ON CONFLICT(question_id,node_id,part) DO NOTHING""", (keep, node_id))
                conn.execute("UPDATE taxonomy_node SET active=max(active,?) WHERE node_id=?", (active, keep))
                conn.execute("UPDATE taxonomy_method_placement SET advanced=min(advanced,?) WHERE node_id=?",
                             (advanced, keep))
                conn.execute("DELETE FROM taxonomy_classification WHERE node_id=?", (node_id,))
                delete_empty_node(conn, node_id)
            else:
                conn.execute("UPDATE taxonomy_node SET name=? WHERE node_id=?", (target[0], node_id))
                conn.execute("UPDATE taxonomy_method_placement SET method_id=? WHERE node_id=?", (target_id, node_id))
        conn.execute("DELETE FROM taxonomy_method WHERE method_id=?", (source_id,))


def remove_empty_catalog_node(conn, node_id):
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        method = conn.execute("SELECT method_id FROM taxonomy_method_placement WHERE node_id=?", (node_id,)).fetchone()
        delete_empty_node(conn, node_id)
        if method:
            conn.execute("""DELETE FROM taxonomy_method WHERE method_id=? AND NOT EXISTS (
                SELECT 1 FROM taxonomy_method_placement WHERE method_id=?)""", (method[0], method[0]))
