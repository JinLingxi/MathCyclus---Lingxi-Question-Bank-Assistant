"""Read-only, incremental XeLaTeX checks of both SQLite exam variants."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.database_service import readonly_database_connection
from services.question_db_service import get_question
from services import export_service as export

MODES = ("student", "teacher")
HEADER = ["题号", "版本", "状态", "错误数", "缺字数", "溢出数", "最大溢出pt", "日志摘录"]
STRICT = r"\hfuzz=0pt\vfuzz=0pt"
VERSION = "strict-1"


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def atomic_text(path, text):
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
        f.write(text)
    os.replace(f.name, path)


def preambles(directory):
    result = {}
    for mode in MODES:
        if directory is None:
            s = (ROOT / "templates/exam_layout_check.tex").read_text(encoding="utf-8-sig")
            if mode == "student":
                if s.count(r"\def\solutionmode{0}") != 1:
                    raise ValueError("未找到唯一的答案显示设置")
                s = s.replace(r"\def\solutionmode{0}", r"\def\solutionmode{3}")
        else:
            s = (directory / (mode + ".tex")).read_text(encoding="utf-8-sig")
        head, sep, _ = s.partition(r"\begin{document}")
        if not sep:
            raise ValueError(f"{mode}.tex 缺少文档起始标记")
        result[mode] = head + sep + "\n" + STRICT + "\n"
    return result


def snapshot(db):
    assets = defaultdict(list)
    with readonly_database_connection(db) as conn:
        conn.execute("BEGIN")
        for row in conn.execute("SELECT * FROM question_asset"):
            assets[row["question_id"]].append(dict(row))
        questions = [get_question(db, r[0], _connection=conn)
                     for r in conn.execute("SELECT question_id FROM question ORDER BY question_id")]
    return questions, assets


def render(question, assets):
    versions = []

    def image(match):
        alias = match["alias"].strip()
        a = export.find_asset_by_alias(assets, alias)
        path = export.resolve_asset_path(a, ROOT) if a else None
        if not path or not path.is_file():
            raise ValueError(f"缺少图片 {alias}")
        path = path.resolve()
        stat = path.stat()
        versions.append((path.as_posix(), stat.st_size, stat.st_mtime_ns, a.get("file_hash")))
        return r"\includegraphics{" + path.as_posix() + "}"

    tex = export.QUESTION_ASSET_PATTERN.sub(image, export.question_to_export_tex(question))
    return tex, digest(tex + json.dumps(versions))


def parse_chunk(qid, mode, chunk):
    errors = re.findall(r"^! (.*)", chunk, re.M)
    missing = re.findall(r"Missing character: (.*)", chunk)
    over = re.findall(r"Overfull \\[hv]box .*", chunk)
    widths = re.findall(r"Overfull \\[hv]box \(([0-9.]+)pt", chunk)
    state = "错误" if errors else "完成"
    return [qid, mode, state, len(errors), len(missing), len(over),
            max(map(float, widths), default=0), " / ".join((errors + missing + over)[:3])[:500]]


def compile_batch(mode, ids, pre, tex, out):
    body = pre + "".join(
        f"\\clearpage\\typeout{{MCSTART-{i}}}\n{tex[q]}\n\\clearpage\\typeout{{MCEND-{i}}}\n"
        for i, q in enumerate(ids)
    ) + r"\end{document}"
    with tempfile.TemporaryDirectory(dir=out, prefix="tex_") as tmp:
        folder = Path(tmp)
        (folder / "test.tex").write_text(body, encoding="utf8", newline="\n")
        try:
            p = subprocess.run(
                ["xelatex", "-no-shell-escape", "-no-pdf", "-interaction=nonstopmode", "test.tex"],
                cwd=tmp, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env=dict(os.environ, openout_any="p", max_print_line="500"),
            )
            ok = p.returncode == 0
        except subprocess.TimeoutExpired:
            ok = False
        path = folder / "test.log"
        log = path.read_text(encoding="utf8", errors="replace") if path.exists() else ""
    chunks = re.split(r"^MCSTART-(\d+)\s*$", log, flags=re.M)
    if len(chunks) == 1:
        raise RuntimeError("模板或引擎未能开始排版\n" + log[-600:])
    rows = []
    for index, part in zip(chunks[1::2], chunks[2::2]):
        chunk, end, _ = part.partition("MCEND-" + index)
        if end:
            rows.append(parse_chunk(ids[int(index)], mode, chunk))
    if ok and len(rows) == len(ids) and not any(r[3] for r in rows):
        return rows
    # Isolate a broken environment so following questions are checked independently.
    if len(ids) == 1:
        if rows and rows[0][3]:
            return rows
        return [[ids[0], mode, "中断", 1, 0, 0, 0, log[-300:]]]
    mid = len(ids) // 2
    return (compile_batch(mode, ids[:mid], pre, tex, out)
            + compile_batch(mode, ids[mid:], pre, tex, out))


def run_check(args):
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    pre = preambles(args.templates)
    engine = subprocess.check_output(["xelatex", "--version"]).decode(errors="replace")
    # TeX discards trailing spaces when it reads each input line.
    salt = {m: digest(VERSION + engine + "\n".join(
        line.rstrip(" \t") for line in pre[m].split("\n")
    )) for m in MODES}
    cache = out / "results.json"
    old = json.loads(cache.read_text(encoding="utf8")) if cache.exists() and not args.full else {}
    questions, assets = snapshot(args.db)
    print("snapshot", len(questions), flush=True)
    tex, result, keys = {}, {}, {}
    todo = defaultdict(list)
    for question in questions:
        q = question["question_id"]
        try:
            tex[q], fingerprint = render(question, assets[q])
        except (ValueError, OSError) as e:
            result[q] = {m: ["", [q, m, "拦截", 1, 0, 0, 0, str(e)]] for m in MODES}
            continue
        result[q] = {}
        for m in MODES:
            key = digest(salt[m] + fingerprint)
            keys[q, m] = key
            entry = old.get(q, {}).get(m)
            if entry and entry[0] == key and entry[1][2] == "完成":
                result[q][m] = entry
            else:
                todo[m].append(q)
    jobs = [(m, group[i:i+700]) for i in range(0, len(questions), 700)
            for m, group in todo.items() if i < len(group)]
    count = sum(map(len, todo.values()))
    print("compile", count, "batches", len(jobs), flush=True)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        tasks = [pool.submit(compile_batch, m, ids, pre[m], tex, out) for m, ids in jobs]
        for i, task in enumerate(as_completed(tasks), 1):
            for row in task.result():
                q, m = row[:2]
                result[q][m] = [keys[q, m], row]
            if i % 10 == 0 or i == len(jobs):
                print(i, "/", len(jobs), flush=True)
    rows = [result[q][m][1] for q in sorted(result) for m in MODES]
    atomic_text(cache, json.dumps(result, ensure_ascii=False))
    for name, subset in [("全部记录", rows), ("待复核", [r for r in rows if any(r[3:6])])]:
        with (out / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows([HEADER, *subset])
    summary = {
        "questions": len(questions), "compiled_versions": count,
        "modes": {
            m: {label: sum(bool(r[i]) for r in rows if r[1] == m)
                for i, label in [(3, "errors_or_blocked"), (4, "missing_glyphs"), (5, "overflow")]}
            for m in MODES
        }
    }
    atomic_text(out / "summary.json", json.dumps(summary, indent=2))
    print(summary, flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db")
    parser.add_argument("--templates", type=Path, help="Directory with student.tex and teacher.tex")
    parser.add_argument("--out", type=Path, default=ROOT / "reports/strict_quality")
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=2)
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--watch", type=int, metavar="SECONDS", help="Recheck after SQLite changes")
    args = parser.parse_args()
    if args.watch is None:
        run_check(args)
        return
    if args.watch < 10:
        parser.error("--watch must be at least 10 seconds")
    with readonly_database_connection(args.db) as conn:
        last = None
        try:
            while True:
                version = conn.execute("PRAGMA data_version").fetchone()[0]
                if version != last:
                    run_check(args)
                    args.full = False
                    last = version
                time.sleep(args.watch)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
