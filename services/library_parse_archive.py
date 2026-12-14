"""Portable, versioned recognition archives and their Markdown export."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

from services.database_service import resolve_database_path

SCHEMA = "mathcyclus.library_pdf"
SCHEMA_VERSION = 1
COORDINATES = "displayed-page-top-left-xyxy-0-1"
RUNNING_TEXT_TYPES = {"header", "footer", "page_number"}


def archive_path(db_path, document) -> Path:
    digest = document["file_sha256"]
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("原 PDF 的 SHA-256 格式无效。")
    directory = Path(resolve_database_path(db_path)).parent / "library_mineru" / "documents"
    return directory / digest[:2] / f"{digest}.json"


def read_archive(db_path, document):
    path = archive_path(db_path, document)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if (
        not isinstance(data, dict)
        or data.get("schema") != SCHEMA or data.get("schema_version") != SCHEMA_VERSION
        or data.get("pdf_sha256") != document["file_sha256"]
        or data.get("page_count") != document["page_count"]
        or data.get("coordinates") != COORDINATES
        or not isinstance(data.get("revision"), str)
        or not isinstance(data.get("pages"), list)
    ):
        raise ValueError(f"解析归档格式或来源不符：{path.name}")
    numbers = [page["page_number"] for page in data["pages"]]
    if numbers != sorted(set(numbers)) or any(not 1 <= number <= data["page_count"] for number in numbers):
        raise ValueError(f"解析归档页码不符：{path.name}")
    return data


def write_text_atomic(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n",
        dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp", delete=False,
    ) as output:
        temporary = Path(output.name)
        try:
            output.write(value)
            output.close()
            os.replace(temporary, path)
        finally:
            output.close()
            temporary.unlink(missing_ok=True)


def write_archive(db_path, document, data) -> Path:
    path = archive_path(db_path, document)
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    return path


def unpack_latex(text: str) -> str:
    text = text.strip()
    for opening, closing in (("$$", "$$"), ("\\[", "\\]"), ("\\(", "\\)"), ("$", "$")):
        if text.startswith(opening) and text.endswith(closing) and len(text) >= len(opening) + len(closing):
            return text[len(opening):-len(closing)].strip()
    return text


def to_markdown(data) -> str:
    sections = [f"# {data['title']}"]
    for page in data["pages"]:
        sections.append(f"## PDF 第 {page['page_number']} 页")
        for block in page["blocks"]:
            if block["type"] in RUNNING_TEXT_TYPES:
                continue
            if block["type"] == "formula" and block["latex"]:
                sections.append(f"$$\n{block['latex'][0]}\n$$")
                continue
            text = block["text"]
            text = re.sub(r"\\\[(.+?)\\\]", lambda match: f"\n\n$$\n{match[1].strip()}\n$$\n\n", text, flags=re.DOTALL)
            text = re.sub(r"\\\((.+?)\\\)", lambda match: f"${match[1].strip()}$", text, flags=re.DOTALL)
            if block["type"] == "title":
                text = f"{'#' * (2 + block.get('heading_level', 1))} {text}"
            sections.append(text)
    return "\n\n".join(sections) + "\n"
