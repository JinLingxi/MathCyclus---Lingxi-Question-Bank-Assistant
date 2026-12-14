"""Read-only consistency and image inventory for the local SQLite question bank."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import sys

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.asset_service import asset_aliases, find_questionasset_refs
from services.database_service import readonly_database_connection
from services.question_quality_service import audit_question_bundle


def save(folder, name, header, rows):
    with (folder / name).open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def selected_letters(answer):
    text = re.sub(r"[\s$、,，;；。．.]+", "", answer.upper())
    return text if re.fullmatch("[A-Z]+", text) else ""


def conclusion_letters(solution, option_count):
    end = re.search(r"(?:故选|所以选|应选|正确选项为)\s*[$]?([A-Z、，, ]+)[$]?[。．.！! ]*$", solution)
    if not end:
        return ""
    letters = selected_letters(end[1])
    # Roman-numbered statements such as II、III need not be option labels.
    if any(ord(s) - 65 >= option_count for s in letters):
        return ""
    return letters


def inspect_record(question, assets, links):
    q = question["question_id"]
    result = audit_question_bundle({"question": question, "assets": assets, **links}, project_root=str(ROOT))
    findings = [("结构错误", s) for s in result["errors"]]
    findings += [("需核对", s) for s in result["warnings"] if "资源未被引用" not in s]
    try:
        options = json.loads(question["choices_json"] or "[]")
        if not isinstance(options, list):
            raise ValueError
    except ValueError:
        findings.append(("结构错误", "选项格式异常"))
        options = []
    answer = (question["answer_tex"] or "").strip()
    solution = (question["solution_tex"] or "").strip()
    if question["question_type_id"] in (1, 2) and not options and r"\underline" in (question["stem_tex"] or ""):
        findings = [(k, v) for k, v in findings if "选项少于" not in v]
        findings.append(("题型", "选择题无结构化选项且题干含填空线"))
    elif question["question_type_id"] in (1, 2):
        letters = selected_letters(answer)
        if letters:
            if len(set(letters)) != len(letters) or any(ord(s) - 65 >= len(options) for s in letters):
                findings.append(("选项", "答案字母重复或超出选项范围"))
            if question["question_type_id"] == 1 and len(letters) > 1:
                findings.append(("选项", "单选题登记多个答案"))
            if question["question_type_id"] == 2 and len(letters) == 1:
                findings.append(("选项", "多选题只登记一个答案"))
            end = conclusion_letters(solution, len(options))
            if end and set(end) != set(letters):
                findings.append(("解析", "结尾选项与登记答案不同"))
        elif answer:
            findings.append(("答案格式", "答案含字母以外的说明，未自动比较"))
        if len(set(str(s).strip() for s in options)) < len(options):
            findings.append(("选项", "存在相同选项文本"))
    active = "\n".join([question["stem_tex"] or "", *map(str, options), answer, solution])
    if re.search(r"\\begin\{(?:solutions?|answer)\}", question["stem_tex"] or ""):
        findings.append(("结构错误", "题干混入答案或解析"))
    refs = set(find_questionasset_refs(active))
    inline = r"\begin{tikzpicture}" in active
    unused = []
    for a in assets:
        if not refs.intersection(asset_aliases(a)):
            unused.append([q, a["asset_id"], a["role"], a["file_path"], inline])
    for alias in refs:
        if sum(alias in asset_aliases(a) for a in assets) > 1:
            findings.append(("图片", "图片别名重复 " + alias))
    return findings, unused


def normalized(path):
    return os.path.normcase(os.path.abspath(ROOT / path))


def inventory(roots, registered, draft_paths):
    files = []
    unexpected = []
    errors = []
    physical = {}
    for folder in roots:
        for parent, _, names in os.walk(folder, onerror=lambda e: errors.append([e.filename, str(e)])):
            for name in names:
                p = Path(parent) / name
                if p.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".tif"}:
                    continue
                rel = p.relative_to(ROOT).as_posix()
                try:
                    if p.is_symlink():
                        errors.append([rel, "符号链接，未计容量"])
                        continue
                    stat = p.stat()
                    key = (stat.st_dev, stat.st_ino) if stat.st_ino else str(p)
                    if key not in physical:
                        h = hashlib.sha256()
                        with p.open("rb") as f:
                            for block in iter(lambda: f.read(1048576), b""):
                                h.update(block)
                        with Image.open(p) as im:
                            w, height = im.size
                            im.load()
                        physical[key] = h.hexdigest(), stat.st_size, w, height, stat.st_nlink
                    sha, size, w, height, nlink = physical[key]
                    code = normalized(p)
                    row = [rel, sha, size, w, height, nlink, code in registered, code in draft_paths]
                    files.append((key, row))
                    if code not in registered:
                        unexpected.append(row)
                except (OSError, ValueError, Image.DecompressionBombError) as exc:
                    errors.append([rel, str(exc)])
    return files, physical, unexpected, errors


def duplicate_groups(files, physical):
    groups = defaultdict(set)
    paths = defaultdict(list)
    for key, row in files:
        groups[row[1]].add(key)
        paths[key].append(row[0])
    for sha, keys in groups.items():
        if len(keys) < 2:
            continue
        size = physical[next(iter(keys))][1]
        eligible = sum(len(paths[k]) == physical[k][4] for k in keys)
        potential = min(len(keys) - 1, eligible) * size
        yield [sha, len(keys), size, potential, "\n".join(sorted(p for k in keys for p in paths[k]))]


def trace_unregistered(db, rows):
    """Identify explicit paths in earlier revisions; absence is not permission to delete."""
    wanted = {r[0].casefold(): r[0] for r in rows}
    hits = defaultdict(dict)
    if not wanted:
        return []
    paths = re.compile(r'assets/(?:questions|question_assets)/[^"\r\n]*?\.(?:png|jpe?g|webp|gif|bmp|tiff?)', re.I)
    queries = {
        "历史修订": "SELECT revision_id,before_json,after_json FROM question_revision",
        "正式记录": "SELECT question_id,stem_tex,choices_json,answer_tex,solution_tex,canonical_tex,raw_source_tex,note FROM question",
        "草稿内容": "SELECT draft_id,extra_json,normalized_tex,raw_source_text FROM question_import_draft",
    }
    with readonly_database_connection(db) as conn:
        conn.execute("BEGIN")
        for label, sql in queries.items():
            for record in conn.execute(sql):
                for value in record[1:]:
                    if not value or "assets" not in value.lower():
                        continue
                    value = re.sub(r"\\+", "/", value)
                    for path in paths.findall(value):
                        original = wanted.get(path.casefold())
                        if original:
                            hits[original].setdefault(label, record[0])
    return [[r[0], r[2], *(hits[r[0]].get(label, "") for label in queries)] for r in rows]


def audit(db, out):
    out.mkdir(exist_ok=True, parents=True)
    links = defaultdict(dict)
    assets = defaultdict(list)
    registered, draft_paths = set(), set()
    with readonly_database_connection(db) as c:
        c.execute("BEGIN")
        for table, label in (("paper_question", "paper_links"), ("book_exercise_question", "book_links"),
                             ("topic_question", "topic_links")):
            for q, in c.execute("SELECT question_id FROM " + table):
                links[q][label] = [True]
        for r in c.execute("SELECT * FROM question_asset"):
            assets[r["question_id"]].append(dict(r))
            registered.add(normalized(r["file_path"]))
        for r in c.execute("SELECT source_path, planned_file_path FROM question_import_draft_asset"):
            draft_paths.update(normalized(p) for p in r if p)
        pending = defaultdict(list)
        for q, d in c.execute("SELECT target_question_id,draft_id FROM question_import_draft "
                              "WHERE review_status='needs_review' AND proposed_action='update'"):
            pending[q].append(d)
        conflicts = [list(r) for r in c.execute(
            "SELECT paper_id,question_number,sub_number,count(*),group_concat(question_id) "
            "FROM paper_question WHERE trim(question_number)<>'' "
            "GROUP BY paper_id,question_number,coalesce(sub_number,'') HAVING count(*)>1")]
        foreign = [list(r) for r in c.execute("PRAGMA foreign_key_check")]
        questions = [dict(r) for r in c.execute(
            "SELECT question_id,question_type_id,stem_tex,choices_json,answer_tex,solution_tex,"
            "canonical_tex,legacy_file_path FROM question")]
    findings, unused = [], []
    for question in questions:
        q = question["question_id"]
        issues, unlinked = inspect_record(question, assets[q], links[q])
        findings.extend([q, kind, msg, ",".join(pending[q]), (question["answer_tex"] or "")[:100]]
                        for kind, msg in issues)
        unused.extend(unlinked)
    save(out, "数据核查.csv", ["题号", "类别", "核查项", "待审修订", "答案摘录"], findings)
    save(out, "未见正文别名.csv", ["题号", "资源", "用途", "路径", "含内嵌TikZ"], unused)
    save(out, "题位多条记录.csv", ["试卷", "题号", "小题", "数量", "题目"], conflicts)
    save(out, "外键异常.csv", ["表", "行", "父表", "约束"], foreign)
    print("questions", len(questions), Counter(r[1] for r in findings), flush=True)
    files, physical, unexpected, errors = inventory(
        [ROOT / "assets/questions", ROOT / "assets/question_assets"], registered, draft_paths)
    duplicates = sorted(duplicate_groups(files, physical), key=lambda r: -r[3])
    large = sorted((row for _, row in files if row[2] >= 1048576 or max(row[3:5]) >= 3000),
                   key=lambda r: -r[2])
    header = ["路径", "SHA256", "字节", "宽", "高", "链接数", "正式登记", "草稿路径命中"]
    save(out, "重复图片.csv", ["SHA256", "独立文件数", "单份字节", "理论节省上限字节", "路径"], duplicates)
    save(out, "大图.csv", header, large)
    save(out, "未登记文件.csv", header, unexpected)
    traced = trace_unregistered(db, unexpected)
    save(out, "未登记路径核对.csv", ["路径", "字节", "修订记录示例", "正式题示例", "草稿示例"], traced)
    save(out, "图片读取异常.csv", ["路径", "问题"], errors)
    summary = dict(questions=len(questions), issues=len(findings), affected=len({r[0] for r in findings}),
                   conflicts=len(conflicts), foreign_keys=len(foreign), unreferenced_aliases=len(unused),
                   registered_paths=len(registered), files=len(files), physical=len(physical),
                   bytes=sum(r[1] for r in physical.values()), duplicates=len(duplicates),
                   potential_bytes=sum(r[3] for r in duplicates), large=len(large),
                   unregistered=len(unexpected), image_errors=len(errors),
                   history_matches=sum(bool(row[2]) for row in traced))
    (out / "inventory.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db")
    parser.add_argument("--out", type=Path, default=ROOT / "reports/bank_consistency")
    args = parser.parse_args()
    print(audit(args.db, args.out))
