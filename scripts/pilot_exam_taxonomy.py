"""Build and verify the exam taxonomy in a separate SQLite snapshot."""

import argparse
import csv
import re
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/mathcyclus.sqlite3"
DRAFT = ROOT / "docs/planning/高考数学知识点与方法目录草稿.md"
DEFAULT_OUTPUT = ROOT / "reports/exam_taxonomy_pilot"

SCHEMA = """
CREATE TABLE pilot_node (
    node_id TEXT PRIMARY KEY,
    parent_id TEXT REFERENCES pilot_node(node_id),
    kind TEXT NOT NULL CHECK(kind IN ('module','knowledge','pattern','method')),
    name TEXT NOT NULL CHECK(length(trim(name)) > 0),
    sort_order INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    UNIQUE(parent_id, kind, name)
);
CREATE UNIQUE INDEX pilot_module_name ON pilot_node(name) WHERE parent_id IS NULL;
CREATE TABLE pilot_method (
    method_id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE pilot_method_placement (
    node_id TEXT PRIMARY KEY REFERENCES pilot_node(node_id),
    method_id TEXT NOT NULL REFERENCES pilot_method(method_id),
    advanced INTEGER NOT NULL CHECK(advanced IN (0,1))
);
CREATE TABLE pilot_classification (
    question_id TEXT NOT NULL REFERENCES question(question_id),
    node_id TEXT NOT NULL REFERENCES pilot_node(node_id),
    part TEXT NOT NULL DEFAULT '',
    evidence TEXT NOT NULL,
    PRIMARY KEY(question_id,node_id,part)
);
CREATE VIEW pilot_exam_source AS
SELECT DISTINCT q.question_id, p.paper_series, p.year, p.paper_name
FROM question q JOIN paper_question pq USING(question_id)
JOIN paper p USING(paper_id) WHERE p.paper_series IN ('G','M');
"""


# Retain the original path-derived IDs for renamed entries and existing seed scripts.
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


def stable_id(*parts):
    if parts[0] == "knowledge" and len(parts) == 5:
        parts = (*parts[:-1], ORIGINAL_LEAF.get(parts[-1], parts[-1]))
    if parts == ("method", "函数与导数", "单调区间与极值", "构造辅助函数"):
        parts = (*parts[:-1], "辅助函数法")
    if parts == ("method", "计数原理", "分组与分配", "容斥法"):
        parts = (*parts[:-1], "容斥计数")
    identity = "/".join(parts).replace("前 n 项和", "前缀和")
    return uuid.uuid5(uuid.NAMESPACE_URL, "mathcyclus-pilot/" + identity).hex


def import_draft(conn, text):
    knowledge, methods = text.split("## 知识点目录\n", 1)[1].split("## 方法目录\n", 1)
    methods = methods.split("## 归类规则", 1)[0]
    paths = {}

    def place(kind, path):
        key = (kind, *path)
        if key not in paths:
            parent_kind = "module" if len(path) == 2 else ("pattern" if kind == "method" else kind)
            parent = paths[(parent_kind, *path[:-1])] if len(path) > 1 else None
            node_id = stable_id(*key)
            conn.execute(
                "INSERT INTO pilot_node(node_id,parent_id,kind,name,sort_order) VALUES (?,?,?,?,?)",
                (node_id, parent, kind, path[-1], len(paths)),
            )
            paths[key] = node_id
        return paths[key]

    for kind, block, header in (("knowledge", knowledge, "知识主题"), ("pattern", methods, "题型")):
        module = None
        for line in block.splitlines():
            if line.startswith("### "):
                module = line[4:].strip()
                place("module", (module,))
            if not line.startswith("|"):
                continue
            cols = [part.strip() for part in line.split("|")[1:-1]]
            if cols[0] in (header, "---"):
                continue
            if module is None or not all(cols):
                raise ValueError(f"无法识别目录行：{line}")
            if kind == "knowledge":
                topic, point, leaves = cols
                place(kind, (module, topic))
                place(kind, (module, topic, point))
                if leaves != "直接挂题":
                    for leaf in leaves.split("、"):
                        place(kind, (module, topic, point, leaf))
            else:
                pattern, names = cols
                place(kind, (module, pattern))
                for value in names.split("、"):
                    name = value.removesuffix("〔拓展〕")
                    method_id = stable_id("standard-method", name)
                    conn.execute("INSERT OR IGNORE INTO pilot_method VALUES (?,?)", (method_id,name))
                    node_id = place("method", (module,pattern,name))
                    conn.execute("INSERT INTO pilot_method_placement VALUES (?,?,?)",
                                 (node_id,method_id,int(value != name)))
    return paths


def filter_questions(conn, *, node_id=None, method_id=None, series=None):
    rows = conn.execute(
        """WITH RECURSIVE
        visible(id) AS (
            SELECT node_id FROM pilot_node WHERE parent_id IS NULL AND active=1
            UNION ALL
            SELECT n.node_id FROM pilot_node n JOIN visible v ON n.parent_id=v.id WHERE n.active=1
        ),
        branch(id) AS (
            SELECT id FROM visible WHERE id=:node_id
            UNION ALL
            SELECT n.node_id FROM pilot_node n JOIN branch b ON n.parent_id=b.id
            JOIN visible v ON v.id=n.node_id
        )
        SELECT DISTINCT s.question_id FROM pilot_exam_source s
        WHERE (:series IS NULL OR s.paper_series=:series)
          AND (:node_id IS NULL OR EXISTS (
            SELECT 1 FROM pilot_classification c JOIN branch b ON c.node_id=b.id
            WHERE c.question_id=s.question_id))
          AND (:method_id IS NULL OR EXISTS (
            SELECT 1 FROM pilot_classification c
            JOIN pilot_method_placement m ON m.node_id=c.node_id
            JOIN visible v ON v.id=c.node_id
            WHERE c.question_id=s.question_id AND m.method_id=:method_id))
        ORDER BY s.question_id""",
        {"node_id":node_id, "method_id":method_id, "series":series},
    )
    return [r[0] for r in rows]


def delete_empty_node(conn, node_id):
    """Deleting a classification node never deletes a formal question."""
    if conn.execute(
        """SELECT 1 FROM pilot_node WHERE parent_id=?
        UNION ALL SELECT 1 FROM pilot_classification WHERE node_id=?""",
        (node_id,node_id),
    ).fetchone():
        raise ValueError("节点仍有子节点或题目关联")
    conn.execute("DELETE FROM pilot_method_placement WHERE node_id=?", (node_id,))
    conn.execute("DELETE FROM pilot_node WHERE node_id=?", (node_id,))


def merge_knowledge_leaves(conn, source_id, target_id):
    if source_id == target_id:
        raise ValueError("请选择不同的合并目标")
    leaves = conn.execute(
        """SELECT count(*) FROM pilot_node n
        WHERE n.node_id IN (?,?) AND n.kind='knowledge' AND n.active=1
          AND NOT EXISTS (SELECT 1 FROM pilot_node child WHERE child.parent_id=n.node_id)""",
        (source_id, target_id),
    ).fetchone()[0]
    if leaves != 2:
        raise ValueError("只支持合并两个启用中的末级知识点")
    conn.execute(
        """INSERT INTO pilot_classification(question_id,node_id,part,evidence)
        SELECT question_id,?,part,evidence FROM pilot_classification WHERE node_id=?
        ON CONFLICT(question_id,node_id,part) DO NOTHING""",
        (target_id, source_id),
    )
    conn.execute("DELETE FROM pilot_classification WHERE node_id=?", (source_id,))
    delete_empty_node(conn, source_id)


def move_node(conn, node_id, parent_id):
    kind = conn.execute("SELECT kind FROM pilot_node WHERE node_id=?", (node_id,)).fetchone()
    parent = conn.execute("SELECT kind FROM pilot_node WHERE node_id=?", (parent_id,)).fetchone()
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
        current = conn.execute("SELECT parent_id FROM pilot_node WHERE node_id=?", (current,)).fetchone()[0]
    height = conn.execute(
        """WITH RECURSIVE subtree(id,depth) AS (
        SELECT ?,1 UNION ALL
        SELECT n.node_id,s.depth+1 FROM pilot_node n JOIN subtree s ON n.parent_id=s.id
        ) SELECT max(depth) FROM subtree""", (node_id,),
    ).fetchone()[0]
    if height + len(ancestors) > (4 if kind[0] == "knowledge" else 3):
        raise ValueError("移动后超过目录允许的层级")
    conn.execute("UPDATE pilot_node SET parent_id=? WHERE node_id=?", (parent_id,node_id))


GEO = "平面解析几何"
FUNC = "函数与导数"

# Each entry is a reviewed task from the stem. Method annotations below
# require separate evidence from the stored solution.
SAMPLES = [
    ("Q000288",GEO,"圆锥曲线的定义与性质","抛物线",""),
    ("Q000291",GEO,"直线与圆锥曲线综合","范围与最值","（2）"),
    ("Q001208",GEO,"直线与圆锥曲线综合","轨迹","（2）"),
    ("Q001228",GEO,"直线与圆锥曲线综合","定值与斜率关系","（2）"),
    ("Q001248",GEO,"直线与圆锥曲线综合","定值与斜率关系","（2）"),
    ("Q001289",GEO,"圆锥曲线的定义与性质","离心率","（1）"),
    ("Q000286",GEO,"直线与圆锥曲线综合","范围与最值","（2）"),
    ("Q008499",GEO,"直线与圆锥曲线综合","范围与最值","（3）"),
    ("Q008554",GEO,"直线与圆锥曲线综合","焦点弦与切线","（2）"),
    ("Q000277",GEO,"直线与圆锥曲线综合","定值与斜率关系","（3）"),
    ("Q000292",GEO,"圆锥曲线的定义与性质","双曲线",""),
    ("Q000293",GEO,"圆锥曲线的定义与性质","离心率",""),
    ("Q000294",GEO,"圆锥曲线的定义与性质","离心率",""),
    ("Q000295",GEO,"圆锥曲线的定义与性质","椭圆",""),
    ("Q000841",GEO,"圆锥曲线的定义与性质","双曲线",""),
    ("Q000842",GEO,"圆锥曲线的定义与性质","离心率",""),
    ("Q000843",GEO,"直线与距离","直线方程",""),
    ("Q000844",GEO,"直线与圆锥曲线综合","中点与分点","（2）"),
    ("Q000063",GEO,"圆","直线与圆",""),
    ("Q001229",FUNC,"导数研究函数","极值与最值","（2）"),
    ("Q000388",FUNC,"导数的几何意义","曲线的切线","（1）"),
    ("Q000361",FUNC,"导数的几何意义","曲线的切线",""),
    ("Q000393",FUNC,"导数研究函数","极值与最值",""),
    ("Q000394",FUNC,"导数综合","函数不等式与极值比较",""),
    ("Q008441",FUNC,"导数综合","恒成立与存在性","（2）"),
    ("Q008479",FUNC,"导数综合","恒成立与存在性","（2）"),
    ("Q008263",FUNC,"导数研究函数","极值与最值","（3）"),
    ("Q008301",FUNC,"导数综合","恒成立与存在性","（2）"),
    ("Q008320",FUNC,"导数研究函数","极值与最值","（3）"),
    ("Q000153",FUNC,"函数的图象与性质","周期与对称",""),
    ("Q000174",FUNC,"函数的图象与性质","周期与对称",""),
    ("Q000175",FUNC,"函数的概念与表示","定义域与函数值",""),
    ("Q000176",FUNC,"函数的概念与表示","解析式与值域",""),
    ("Q000177",FUNC,"导数研究函数","极值与最值",""),
    ("Q000178",FUNC,"导数综合","函数不等式与极值比较","（1）"),
    ("Q000397",FUNC,"导数的几何意义","曲线的切线",""),
    ("Q000401",FUNC,"导数研究函数","单调性","（1）"),
    ("Q000402",FUNC,"导数综合","恒成立与存在性",""),
    ("Q000403",FUNC,"零点与函数模型","零点存在与分布","（2）"),
    ("Q000404",FUNC,"零点与函数模型","零点存在与分布","（2）"),
]

FOURTH_LEVEL = {
    "Q001208": "关联点轨迹",
    "Q000277": "证明距离或面积恒定",
    "Q000292": "实轴虚轴与焦点",
    "Q000293": "求离心率的值",
    "Q000842": "求离心率的值",
    "Q000388": "已知切点求切线",
    "Q000361": "求公共切线",
}

METHOD_SAMPLES = [
    ("Q000844",GEO,"弦中点与分点问题","点差法","（2）","点差法"),
    ("Q000277",GEO,"交点与两支问题","韦达法","（2）","韦达定理"),
    ("Q000294",GEO,"离心率问题","渐近线法","","渐近线"),
    ("Q000361",FUNC,"切线条数与公共切线","切点参数法","","相切于点"),
]


def record_samples(conn, paths):
    for qid,module,topic,point,part in SAMPLES:
        if not conn.execute("SELECT 1 FROM pilot_exam_source WHERE question_id=?",(qid,)).fetchone():
            raise ValueError(f"题目缺少真题或模拟卷来源：{qid}")
        key = ("knowledge",module,topic,point)
        if qid in FOURTH_LEVEL:
            key += (FOURTH_LEVEL[qid],)
        node_id = paths[key]
        conn.execute("INSERT INTO pilot_classification VALUES (?,?,?,?)",
                     (qid,node_id,part,"题干考查任务"))
    for qid,module,pattern,method,part,marker in METHOD_SAMPLES:
        solution = conn.execute("SELECT solution_tex FROM question WHERE question_id=?",(qid,)).fetchone()[0]
        passage = solution or ""
        if part:
            pieces = re.split(r"(?m)^[ \t]*[(（](\d+)[)）]", passage)
            passages = dict(zip(pieces[1::2], pieces[2::2]))
            passage = passages.get(part[1:-1], "")
        if marker not in passage:
            raise ValueError(f"题库解析中的方法证据已变更：{qid}")
        conn.execute("INSERT INTO pilot_classification VALUES (?,?,?,?)",
                     (qid,paths[("method",module,pattern,method)],part,f"已有解析：{marker}"))


def verify(conn, paths):
    leaf = paths[("knowledge",GEO,"直线与圆锥曲线综合","中点与分点")]
    branch = paths[("knowledge",GEO,"直线与圆锥曲线综合")]
    method = stable_id("standard-method","点差法")
    assert filter_questions(conn,node_id=leaf,method_id=method,series="M") == ["Q000844"]
    assert not filter_questions(conn,node_id=leaf,method_id=method,series="G")
    assert "Q000844" in filter_questions(conn,node_id=branch)
    tangent_key = ("knowledge",FUNC,"导数的几何意义","曲线的切线")
    tangent_group = paths[tangent_key]
    common_tangent = paths[(*tangent_key,"求公共切线")]
    known_point = paths[(*tangent_key,"已知切点求切线")]
    assert {"Q000361", "Q000388"}.issubset(filter_questions(conn,node_id=tangent_group))
    assert filter_questions(conn,node_id=common_tangent) == ["Q000361"]
    assert filter_questions(conn,node_id=known_point) == ["Q000388"]
    conn.execute("SAVEPOINT pilot_verify")
    try:
        conn.execute("UPDATE pilot_node SET name='中点与分点（试改）' WHERE node_id=?",(leaf,))
        assert "Q000844" in filter_questions(conn,node_id=leaf)
        target = paths[("knowledge",GEO,"圆锥曲线的定义与性质")]
        move_node(conn,leaf,target)
        assert "Q000844" in filter_questions(conn,node_id=target)
        assert "Q000844" not in filter_questions(conn,node_id=branch)
        try:
            delete_empty_node(conn,leaf)
        except ValueError:
            pass
        else:
            raise AssertionError("已挂题节点应拦截直接删除")
        conn.execute("UPDATE pilot_node SET active=0 WHERE node_id=?",(leaf,))
        assert not filter_questions(conn,node_id=leaf)
        conn.execute("UPDATE pilot_node SET active=1 WHERE node_id=?",(leaf,))
        assert "Q000844" in filter_questions(conn,node_id=leaf)
        conn.execute("INSERT INTO pilot_node VALUES ('test-leaf',?,'knowledge','试增节点',0,1)",(leaf,))
        delete_empty_node(conn,"test-leaf")
        conn.execute(
            "INSERT INTO pilot_node VALUES ('merge-target',?,'knowledge','公共切线（试合并）',0,1)",
            (tangent_group,),
        )
        merge_knowledge_leaves(conn, common_tangent, "merge-target")
        assert not filter_questions(conn,node_id=common_tangent)
        assert filter_questions(conn,node_id="merge-target",series="G",
                                method_id=stable_id("standard-method","切点参数法")) == ["Q000361"]
    finally:
        conn.execute("ROLLBACK TO pilot_verify")
        conn.execute("RELEASE pilot_verify")
    assert filter_questions(conn,node_id=leaf,method_id=method,series="M") == ["Q000844"]
    assert not conn.execute("PRAGMA foreign_key_check").fetchall()


def write_samples(conn, destination, paths):
    inverted = {v:k[1:] for k,v in paths.items()}
    with destination.open("x",encoding="utf-8-sig",newline="") as handle:
        w = csv.writer(handle)
        w.writerow(["题号","来源","年份","试卷","知识点路径","考点小问","方法","方法小问","方法证据"])
        for qid,*_ in SAMPLES:
            links = conn.execute(
                "SELECT node_id,part,evidence FROM pilot_classification WHERE question_id=?", (qid,),
            ).fetchall()
            point = next(inverted[n] for n,_,e in links if e=="题干考查任务")
            part = next(p for _,p,e in links if e=="题干考查任务")
            methods = [(" › ".join(inverted[n]),p,e) for n,p,e in links if e!="题干考查任务"]
            for source,year,paper in conn.execute(
                "SELECT paper_series,year,paper_name FROM pilot_exam_source WHERE question_id=?",
                (qid,),
            ):
                w.writerow([qid,{"G":"高考真题","M":"模拟题"}[source],year,paper,
                            " › ".join(point),part,"；".join(m for m,_,_ in methods),
                            "；".join(p for _,p,_ in methods),
                            "；".join(e for _,_,e in methods) or "待核"])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output",type=Path,default=DEFAULT_OUTPUT,help="必须是尚不存在的新目录")
    args = cli.parse_args()
    out = args.output.resolve()
    if not out.is_relative_to(ROOT / "reports"):
        cli.error("试跑目录须位于项目 reports 下")
    out.mkdir()
    with closing(sqlite3.connect(SOURCE.as_uri()+"?mode=ro",uri=True)) as source:
        with closing(sqlite3.connect(out/"pilot.sqlite3")) as conn:
            source.backup(conn)
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(SCHEMA)
            with conn:
                paths = import_draft(conn,DRAFT.read_text(encoding="utf-8"))
                record_samples(conn,paths)
                verify(conn,paths)
            write_samples(conn,out/"试标题表.csv",paths)
            print("目录节点及试标统计")
            for row in conn.execute("SELECT kind,count(*) FROM pilot_node GROUP BY kind"):
                print(*row)
            for row in conn.execute("""SELECT s.paper_series,count(DISTINCT s.question_id)
                FROM pilot_exam_source s JOIN pilot_classification c USING(question_id)
                GROUP BY s.paper_series"""):
                print(*row)
            print("标准方法",conn.execute("SELECT count(*) FROM pilot_method").fetchone()[0])
            print("题目数",len(SAMPLES),"有方法证据",len(METHOD_SAMPLES))
            print("四级筛选、父级汇总、交叉筛选、改名、移动、新增、空节点删除、停用和末级合并均通过")


if __name__ == "__main__":
    main()
