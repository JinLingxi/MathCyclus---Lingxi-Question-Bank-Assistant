"""Local, read-only health check. No migrations, external calls or report files."""
import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.ensure_local_dependencies import dependencies_current
from services.database_service import DEFAULT_DATABASE_PATH, readonly_database_connection
from services.schema_migration_service import migration_status


def check_files(rows, root):
    """Report identifiers only. Do not log private file names or question text."""
    count = failures = 0
    examples = []
    for key, relative, expected in rows:
        count += 1
        path = root / (relative or "")
        try:
            valid = bool(relative) and path.is_file()
            if valid and expected:
                digest = hashlib.sha256()
                with path.open("rb") as f:
                    while chunk := f.read(1024 * 1024):
                        digest.update(chunk)
                valid = digest.hexdigest() == expected.lower()
        except (OSError, ValueError, TypeError):
            valid = False
        if not valid:
            failures += 1
            if len(examples) < 8:
                examples.append(key)
    return count, failures, examples


def inspect_database(path, root, full, add):
    migration = migration_status(path)
    state = migration["status"]
    if state == "missing_database":
        add("error", "数据库", "未找到 SQLite 文件，请核对路径或运行启动程序。")
        return
    if state == "blocked":
        add("error", "迁移", "已应用的迁移与本地 SQL 摘要不符，请核对原始迁移文件。")
        return
    current, target = migration["current_version"], migration["target_version"]
    pending = [m["filename"] for m in migration["pending"]]
    if current > target:
        add("error", "迁移", "数据库版本高于当前程序，请先核对源码版本。")
        return
    add("warning" if pending else "ok", "迁移", f"当前 {current:04d}，目标 {target:04d}", pending=pending)
    with readonly_database_connection(path) as conn:
        conn.execute("PRAGMA busy_timeout=1500")
        conn.execute("BEGIN")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        required = {"question", "question_asset", "question_import_draft", "question_import_draft_asset",
                    "legacy_question_map", "paper", "paper_question", "question_search", "library_document"}
        missing = sorted(required - tables)
        if missing:
            add("error", "核心表", "缺少 " + "、".join(missing))
            return
        def scalar(sql):
            return conn.execute(sql).fetchone()[0]
        total = scalar("SELECT count(*) FROM question")
        drafts = scalar("SELECT count(*) FROM question_import_draft WHERE review_status='needs_review'")
        mode = scalar("PRAGMA journal_mode")
        add("ok", "题库", f"正式题 {total}，待审 {drafts}，日志模式 {mode}", questions=total, pending_drafts=drafts)
        indexed = scalar("SELECT count(*) FROM question_search")
        add("ok" if indexed == total else "error", "全文索引", f"共 {indexed} 条")
        if not full:
            return
        result = conn.execute("PRAGMA integrity_check").fetchall()
        valid = len(result) == 1 and result[0][0] == "ok"
        add("ok" if valid else "error", "完整性", "通过" if valid else "SQLite 报告结构异常")
        if not valid:
            return
        fk = sum(1 for _ in conn.execute("PRAGMA foreign_key_check"))
        add("error" if fk else "ok", "外键", f"异常 {fk} 条")
        if indexed == total:
            absent = scalar("SELECT count(*) FROM (SELECT question_id FROM question EXCEPT "
                            "SELECT question_id FROM question_search)")
            add("error" if absent else "ok", "索引题号", f"遗漏 {absent} 个")
        from services.export_service import question_to_export_tex
        blocked = []
        for row in conn.execute("SELECT * FROM question ORDER BY question_id"):
            try:
                question_to_export_tex(dict(row))
            except (ValueError, TypeError):
                blocked.append(row["question_id"])
        message = f"导出受阻 {len(blocked)} 题"
        if blocked:
            message += "，请核对 " + "、".join(blocked[:8])
        add("warning" if blocked else "ok", "TeX 生成", message,
            blocked=len(blocked), examples=blocked[:8])
        assets = conn.execute("SELECT question_id,file_path,file_hash FROM question_asset").fetchall()
        draft_assets = conn.execute("""
            SELECT d.draft_id,coalesce(nullif(a.planned_file_path,''),a.source_path),a.file_hash
            FROM question_import_draft_asset a JOIN question_import_draft d USING(draft_id)
            WHERE d.review_status NOT IN ('committed','rejected','sample')""").fetchall()
        pdfs = [(doc, f"data/source_pdfs/{h[:2]}/{h}.pdf" if h else "", h)
                for doc, h in conn.execute("SELECT document_id,file_sha256 FROM library_document")]
    # Do not pin the database WAL while reading external resources.
    for label, rows in (("正式附件", assets), ("未结草稿附件", draft_assets), ("图书馆 PDF", pdfs)):
        n, failed, examples = check_files(rows, root)
        detail = f"共 {n} 条，缺失、不可读或摘要不符 {failed} 条"
        if examples:
            detail += "，请核对 " + "、".join(examples)
        add("error" if failed else "ok", label, detail, checked=n, failures=failed, examples=examples)


def run(path=DEFAULT_DATABASE_PATH, *, full=False, root=ROOT):
    start = perf_counter()
    checks = []
    def add(level, name, detail, **extra):
        checks.append(dict(level=level, name=name, detail=detail, **extra))
    files = ["启动程序.py", "question_bank_app.py", "db/schema.sql", "requirements.txt",
             "scripts/init_local_workspace.py", "scripts/migrate_schema.py", "scripts/ensure_local_dependencies.py",
             "templates/exam_review_flags.json", "templates/sqlite_export_layouts.json",
             "templates/sqlite_paragraph_layouts.json", "components/ingestion_review.py",
             "components/archived_import_review.py", "scripts/archived_checkpoint.py"]
    missing = [p for p in files if not (root / p).is_file()]
    add("error" if missing else "ok", "运行文件", "缺少 " + "、".join(missing) if missing else "齐全")
    if (root / "requirements.txt").is_file():
        try:
            valid = dependencies_current(root / "requirements.txt")
            add("ok" if valid else "warning", "Python 依赖", "版本匹配" if valid else "请核对当前解释器和锁定版本。")
        except (OSError, ValueError) as error:
            add("error", "Python 依赖", str(error))
    tex = shutil.which("xelatex")
    add("ok" if tex else "warning", "XeLaTeX", "已找到" if tex else "未找到，自动编译 PDF 和 TikZ 预览受限。")
    try:
        inspect_database(path, root, full, add)
    except (OSError, sqlite3.Error, ValueError, ImportError) as error:
        add("error", "数据库检查", str(error))
    levels = {c["level"] for c in checks}
    status = "error" if "error" in levels else "warning" if "warning" in levels else "ok"
    return dict(status=status, full=full, elapsed_seconds=round(perf_counter()-start, 3), checks=checks)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="只读检查本地题库，默认快速模式。")
    parser.add_argument("--full", action="store_true", help="检查完整性、外键、索引题号和资源摘要")
    parser.add_argument("--db", type=Path, default=Path(DEFAULT_DATABASE_PATH), help="数据库文件，资源仍按项目根目录定位")
    parser.add_argument("--json", action="store_true", help="向终端输出 JSON")
    args = parser.parse_args()
    result = run(args.db.resolve(), full=args.full)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for row in result["checks"]:
            print(f"[{row['level']}] {row['name']}  {row['detail']}")
            for name in row.get("pending", []):
                print("  待应用  " + name)
        print(f"结果 {result['status']}，耗时 {result['elapsed_seconds']} 秒")
    return 1 if result["status"] == "error" else 0


if __name__ == "__main__":
    raise SystemExit(main())
