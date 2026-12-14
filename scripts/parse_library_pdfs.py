"""Plan, run or import offline MinerU parsing for library PDFs."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from services.database_service import DEFAULT_DATABASE_PATH, readonly_database_connection
from services.document_library_service import CATEGORIES, document_path
from services.file_service import sha256_file
from services.library_mineru_service import desktop_pages, middle_pages, restore_parsed_index, save_parsed_pages
from services.library_parse_archive import archive_path, read_archive, to_markdown, write_text_atomic
from services.schema_migration_service import apply_pending_migrations


MINERU_HOME = ROOT / "data" / "library_mineru"


def _documents(db_path, args):
    with readonly_database_connection(db_path) as connection:
        rows = connection.execute("SELECT * FROM library_document ORDER BY document_id")
        return [
            dict(row) for row in rows
            if (not args.category or row["category"] == args.category)
            and (not args.document_id or row["document_id"] in args.document_id)
        ]


def _pending_pages(db_path, document, include_text):
    with readonly_database_connection(db_path) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        excluded = set()
        names = ["library_pdf_parsed_page"] if "library_pdf_parsed_page" in tables else []
        if not include_text:
            names.append("library_document_page")
        for table in names:
            excluded.update(row[0] for row in connection.execute(
                f"SELECT page_number FROM {table} WHERE document_id = ?", (document["document_id"],),
            ))
    return [number for number in range(1, document["page_count"] + 1) if number not in excluded]


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _import_desktop(db_path, documents, directory, apply):
    by_hash = {document["file_sha256"]: document for document in documents}
    matched = set()
    failures = 0
    for source in sorted(directory.rglob("*_origin.pdf")):
        document = by_hash.get(sha256_file(source))
        stem = source.stem.removesuffix("_origin")
        if document is None:
            print(f"未匹配馆藏  {source.parent.name}")
            continue
        if document["document_id"] in matched:
            continue
        try:
            pages = desktop_pages(_read_json(source.with_name(f"{stem}_content_list.json")), document["page_count"])
            if apply:
                save_parsed_pages(db_path, document, pages, "mineru-desktop")
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            print(f"导入失败  {document['title']}  {exc}", file=sys.stderr)
            failures += 1
            continue
        matched.add(document["document_id"])
        print(f"{'已导入' if apply else '可导入'}  {len(pages)} 页  {document['title']}")
    print(f"按原 PDF 文件哈希匹配到 {len(matched)} 份。")
    return int(bool(failures))


def _run_batch(executable, source, numbers, tier):
    MINERU_HOME.mkdir(parents=True, exist_ok=True)
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("MINERU_")}
    env.update(MINERU_HOME=str(MINERU_HOME), MINERU_MODEL_SOURCE="local")
    with tempfile.TemporaryDirectory(prefix="pages-", dir=MINERU_HOME) as temporary:
        batch_pdf = Path(temporary) / "pages.pdf"
        result = Path(temporary) / "middle.json"
        config = Path(temporary) / "config.yaml"
        config.write_text(json.dumps({"model": {"source": "local", "base_dir": str(MINERU_HOME / "models")}}),
                          encoding="utf-8")
        env["MINERU_CONFIG"] = str(config)
        with fitz.open(source) as original, fitz.open() as batch:
            for page in numbers:
                batch.insert_pdf(original, from_page=page - 1, to_page=page - 1)
            batch.save(batch_pdf, garbage=3, deflate=True)
        subprocess.run(
            [executable, "parse", str(batch_pdf), "-o", str(result), "--format", "middle_json", "--tier", tier],
            cwd=MINERU_HOME, env=env, stdin=subprocess.DEVNULL, check=True, timeout=1800,
        )
        return middle_pages(_read_json(result), numbers)


def _apply_migrations(db_path):
    migration = apply_pending_migrations(db_path, apply=True)
    if migration["status"] != "ok":
        raise RuntimeError(f"题库数据库升级未完成：{migration['status']}")


def main():
    parser = argparse.ArgumentParser(description="整理图书馆的本地 MinerU 解析任务。默认只统计，不解析原文件。")
    parser.add_argument("--db", default=DEFAULT_DATABASE_PATH)
    parser.add_argument("--category", choices=CATEGORIES)
    parser.add_argument("--document-id", action="append", type=int)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--desktop-results", type=Path, help="导入现有 MinerU 桌面结果的目录")
    mode.add_argument("--mineru-kit", help="本地 MinerU 4.x 的 mineru-kit.exe 路径")
    mode.add_argument("--rebuild-index", action="store_true", help="从已保存的 JSON 恢复检索索引")
    mode.add_argument("--export-markdown", type=Path, help="从已保存的 JSON 导出到指定文件夹")
    parser.add_argument("--include-text-pages", action="store_true", help="也安排已有文字层的页，用于补公式")
    parser.add_argument("--batch-pages", type=int, default=20)
    parser.add_argument("--page-limit", type=int, help="限制本次总页数，可用于试跑")
    parser.add_argument("--tier", choices=("basic", "standard", "advanced"), default="standard")
    parser.add_argument("--apply", action="store_true", help="运行任务并保存解析结果")
    args = parser.parse_args()
    if args.batch_pages < 1 or (args.page_limit is not None and args.page_limit < 1):
        parser.error("页数必须是正整数。")
    docs = _documents(args.db, args)
    if args.desktop_results:
        if not args.desktop_results.is_dir():
            parser.error("桌面结果目录不存在。")
        if args.apply:
            _apply_migrations(args.db)
        return _import_desktop(args.db, docs, args.desktop_results, args.apply)

    if args.rebuild_index or args.export_markdown:
        if args.apply and args.rebuild_index:
            _apply_migrations(args.db)
        for doc in docs:
            archive = read_archive(args.db, doc)
            if not archive:
                continue
            if args.apply and args.rebuild_index:
                restore_parsed_index(args.db, doc, force=True)
            if args.apply and args.export_markdown:
                target = args.export_markdown / f"{doc['document_id']:06d}-{doc['file_sha256'][:12]}.md"
                write_text_atomic(target, to_markdown(archive))
            print(f"{len(archive['pages'])} 页  {doc['title']}")
        return 0

    if args.apply and any(archive_path(args.db, doc).is_file() for doc in docs):
        _apply_migrations(args.db)
    queue = []
    budget = args.page_limit
    for doc in docs:
        if args.apply:
            restored = restore_parsed_index(args.db, doc)
            if restored:
                print(f"已从 JSON 恢复索引  {restored} 页  {doc['title']}")
        pages = _pending_pages(args.db, doc, args.include_text_pages)
        if budget is not None:
            pages = pages[:budget]
            budget -= len(pages)
        if pages:
            queue.append((doc, pages))
        if budget == 0:
            break
    print(f"待解析 {len(queue)} 份资料，共 {sum(len(pages) for _, pages in queue)} 页。", flush=True)
    if not args.apply or not queue:
        for doc, numbers in queue:
            print(f"{doc['document_id']}  {len(numbers)} 页  {doc['title']}")
        return 0
    executable = args.mineru_kit or shutil.which("mineru-kit")
    if not executable or not Path(executable).is_file():
        parser.error("找不到本地 mineru-kit.exe。请安装 MinerU 4.x 后指定 --mineru-kit。")
    executable = str(Path(executable).resolve())
    _apply_migrations(args.db)
    failures = 0
    for doc, numbers in queue:
        for offset in range(0, len(numbers), args.batch_pages):
            pages = numbers[offset:offset + args.batch_pages]
            try:
                result = _run_batch(executable, document_path(doc), pages, args.tier)
                save_parsed_pages(args.db, doc, result, f"mineru-local-{args.tier}")
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                print(f"解析失败  {doc['title']}  PDF 页 {pages}  {exc}", file=sys.stderr)
                failures += 1
                break
            print(f"已保存  {doc['title']}  PDF 页 {pages}", flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
