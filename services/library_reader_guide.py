"""Extract linkable reading aids from the PDF and its local recognition archive."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter

import fitz

from services.library_parse_archive import archive_path, read_archive


HEADING = re.compile(
    r"^(?:第\s*[一二三四五六七八九十百\d]+\s*章|[（(][一二三四五六七八九十]+[)）]"
    r"|\d+(?:\s*[.．]\s*\d+)+\s*[\u4e00-\u9fff]|\d{1,2}(?:[．、.]\s*|\s+)[\u4e00-\u9fff])"
)
PAPER_HEADING = re.compile(
    r"^(?:(?:第?\s*[一二三四五六七八九十]+[、.．]|\d{1,2}(?:[.．]\d{1,2})*(?:、\s*|[.．]?\s+))\s*\S"
    r"|\d{1,2}(?:[.．]\d{1,2})+\s*[\u4e00-\u9fff]"
    r"|[（(][一二三四五六七八九十]+[)）]\s*\S"
    r"|(?:引\s*言|绪\s*论|小\s*结|结\s*[语论]|总\s*结|参\s*考\s*文\s*献)$)"
)
TOC_LABEL = re.compile(r"^(?:目\s*[录錄](?:\s*contents)?|(?:table of )?contents)\s*[:：]?$", re.I)
TOC_CHAPTER = re.compile(r"^(?:第\s*[一二三四五六七八九十百\d]+\s*章|Chapter\s+\d+)", re.I)
TOC_ROW = re.compile(
    r"((?:第\s*[一二三四五六七八九十百\d]+\s*章|专题\s*\d+|[一二三四五六七八九十]+、)"
    r"\s*[^.…·\d]{2,40}?)\s*[.…·]{2,}\s*\d+"
)
ARTICLE_CONTINUATION = re.compile(r"^[（(]?\s*上\s*接\s*第?\s*\d+\s*页")
PAGE_BOOKMARK = re.compile(r"_p\d+$", re.I)
JOURNAL_LINE = re.compile(r"第\s*\d+\s*[卷期]|中国知网|cnki\.net", re.I)
ABSTRACT = re.compile(r"^(?:[【\[［]?(?:中\s*文\s*)?摘\s*要[】\]］]?\s*[:：]?|Abstract(?:\s*[:：]|$))\s*", re.I)
KEYWORDS = re.compile(r"[【\[［]?(?:关\s*键\s*词|关键词语|Keywords|中图分类号|文献标识码|文章编号)[】\]］]?\s*[:：]", re.I)
ABSTRACT_END = re.compile(r"\bAbstract\b|^\s*(?:目\s*录|关键词|引\s*言|绪\s*论|引用格式|DOI)\s*[:：]?", re.I)
SENTENCES = re.compile(r"(?<=[。．！？!?])|(?<=\.)(?=[\s\u4e00-\u9fff])")
SIGNAL = re.compile(r"因此|由此|表明|关键|本质|可以看出|意味着|有助于|在于|基本定理|定义|结论|联系|启示")
TERMINAL = ("。", ".", "．", "！", "？", "!", "?")


def _compact(text):
    text = " ".join(text.split())
    return re.sub(r"(?<=[\u4e00-\u9fff]) (?=[\u4e00-\u9fff，。；、：])", "", text)


def _entry(page, text, box=None):
    return {"page": page, "text": _compact(text), "boxes": [box] if box else []}


def _box(rect, frame):
    return [round(value / scale, 6) for value, scale in zip(rect, (frame.width, frame.height) * 2)]


def _heading(text, paper):
    if len(text) > 75 or text.endswith(TERMINAL) or JOURNAL_LINE.search(text):
        return False
    return bool((PAPER_HEADING if paper else HEADING).match(text)) and not re.search(r"[，。；;=＝]", text)


def _level(text):
    number = re.match(r"\d+(?:[.．]\d+)*", text)
    if number:
        return 1 + len(re.findall(r"[.．]", number[0]))
    return 2 if text.startswith(("(", "（")) else 1


def _native_blocks(page, number, *, paper):
    """Group adjacent lines within a paragraph, retaining the PDF's text block order."""
    entries = []
    frame = page.rect
    current = None

    def flush():
        if current:
            entries.append({
                **_entry(number, " ".join(current["lines"]), _box(current["bounds"], frame)),
                "type": "text",
            })

    blocks = page.get_text("blocks", flags=fitz.TEXTFLAGS_TEXT)
    transformed = [
        (_compact(block[4]), (fitz.Rect(block[:4]) * page.rotation_matrix) & frame) for block in blocks
    ]
    skip_continuation = False
    for index, (text, rect) in enumerate(transformed):
        if skip_continuation:
            skip_continuation = False
            continue
        if not text or rect.is_empty or rect.y1 < frame.height * .045 or rect.y0 > frame.height * .95:
            continue
        if _heading(text, paper) or TOC_LABEL.fullmatch(text):
            flush()
            current = None
            if paper and text[0].isdigit() and index + 1 < len(transformed):
                tail, following = transformed[index + 1]
                if re.fullmatch(r"[\u4e00-\u9fff]{2,10}", tail) and abs(following.x0 - rect.x0) < 20 and 5 < following.y0 - rect.y0 < 30:
                    text += tail
                    rect |= following
                    skip_continuation = True
            entries.append({**_entry(number, text, _box(rect, frame)), "type": "title", "level": _level(text)})
            continue
        if current:
            previous = current["last"]
            same_column = ((previous.x0 + previous.x1) / 2 < frame.width / 2) == ((rect.x0 + rect.x1) / 2 < frame.width / 2)
            new_paragraph = rect.y0 - previous.y0 > 2 and rect.x0 > current["left"] + 11 and current["lines"][-1].endswith(("。", ".", "！", "？"))
            gap = rect.y0 - previous.y1
            together = same_column and rect.y0 >= previous.y0 - 3 and gap <= 13 and not new_paragraph
            together = together and not (ABSTRACT.match(text) or KEYWORDS.match(text) or JOURNAL_LINE.search(text))
        else:
            together = False
        if not together:
            flush()
            current = {"lines": [], "bounds": fitz.Rect(rect), "left": rect.x0}
        current["lines"].append(text)
        current["bounds"] |= rect
        current["left"] = min(current["left"], rect.x0)
        current["last"] = rect
    flush()
    return entries


def native_page_snippets(path, number, *, paper):
    try:
        with fitz.open(path) as pdf:
            if 1 <= number <= pdf.page_count:
                return _native_blocks(pdf[number - 1], number, paper=paper)
    except (OSError, RuntimeError, ValueError):
        pass
    return []


def column_ordered_page_text(page, current):
    """Use source order when the PDF has clear left/right columns and the same indexed characters."""
    frame = page.rect
    center = frame.width / 2
    blocks = page.get_text("blocks", flags=fitz.TEXTFLAGS_TEXT)
    columns = []
    for block in blocks:
        rect = (fitz.Rect(block[:4]) * page.rotation_matrix) & frame
        if rect.is_empty or not frame.height * .12 < rect.y0 < frame.height * .93 or rect.width < frame.width * .19:
            continue
        if rect.x1 <= center + 3:
            columns.append(0)
        elif rect.x0 >= center - 3:
            columns.append(1)
    if min(columns.count(0), columns.count(1)) < 5 or columns != sorted(columns):
        return None
    source_order = " ".join(page.get_text().split())
    if source_order == current or Counter("".join(source_order.split())) != Counter("".join(current.split())):
        return None
    return source_order


def _deduplicate(items):
    seen = set()
    for item in items:
        key = item["text"]
        if key and key not in seen:
            seen.add(key)
            yield item


def _original_abstract(entries):
    for index, item in enumerate(entries):
        if item["page"] > 8:
            break
        match = ABSTRACT.match(item["text"])
        if not match:
            continue
        first = item["text"][match.end():]
        if re.match(r"[.…·]{2,}", first):
            continue
        pieces = []
        for pos in range(index, len(entries)):
            current = entries[pos]
            if current["page"] > item["page"] + 2:
                break
            text = first if pos == index else current["text"]
            if pos > index and (ABSTRACT_END.match(text) or JOURNAL_LINE.search(text) or current["type"] == "title"):
                break
            if pos > index and re.fullmatch(r"[IVX]+|\d+", text):
                continue
            original, *end = re.split(r"(?:\s+关\s*键\s*词|" + KEYWORDS.pattern + ")", text, maxsplit=1, flags=re.I)
            original = _compact(original.translate({0xE5D2: None, 0xE5CF: None}))
            if original:
                if pieces and pieces[-1]["page"] == current["page"]:
                    previous = pieces[-1]
                    previous["text"] = _compact(f'{previous["text"]} {original}')
                    previous["boxes"] += current["boxes"]
                else:
                    pieces.append({**current, "text": original, "boxes": list(current["boxes"])})
            if end:
                break
        if sum(len(part["text"]) for part in pieces) >= 20:
            return pieces
    return []


def _original_quotes(body, abstract):
    candidates = []
    for item in body:
        if ABSTRACT.match(item["text"]) or KEYWORDS.match(item["text"]) or JOURNAL_LINE.search(item["text"]):
            continue
        for sentence in SENTENCES.split(item["text"]):
            sentence = sentence.strip()
            if (26 <= len(sentence) <= 190 and sentence.endswith(TERMINAL)
                    and len(re.findall(r"[\u4e00-\u9fff]", sentence)) >= 18
                    and not any(sentence in paragraph["text"] for paragraph in abstract)):
                # Prefer complete sentences within a paragraph. The first can begin mid-sentence at a page break.
                score = len(SIGNAL.findall(sentence)) + int(item["text"].find(sentence) > 0)
                candidates.append((score, {**item, "text": sentence}))
    candidates.sort(key=lambda entry: -entry[0])
    return list(_deduplicate(item for _, item in candidates))[:4]


def _toc_items(entries, page):
    if page is None:
        return []
    items = []
    for index, item in enumerate(entries):
        if not page <= item["page"] <= page + 3:
            continue
        rows = TOC_ROW.findall(item["text"])
        if rows:
            items.extend({**item, "text": title.strip()} for title in rows)
            continue
        # Printed page numbers here are part of the source text, separate from PDF page numbers.
        if TOC_CHAPTER.match(item["text"]) and len(item["text"]) <= 100:
            title = re.split(r"\s*[.…·]{2,}\s*|\s+\d+\s*$|\s+\d+[.．]\s*\d", item["text"], maxsplit=1)[0].strip()
            match = TOC_CHAPTER.fullmatch(title)
            next_item = entries[index + 1] if index + 1 < len(entries) else None
            if match and next_item and next_item["page"] == item["page"] and re.fullmatch(r"[\u4e00-\u9fff、与和]{2,26}", next_item["text"]):
                title += f' {next_item["text"]}'
                item = {**item, "boxes": item["boxes"] + next_item["boxes"]}
            if not TOC_CHAPTER.fullmatch(title):
                items.append({**item, "text": title})
    return list(_deduplicate(items))


def _chapter_key(text):
    match = TOC_CHAPTER.match(text)
    return "".join(unicodedata.normalize("NFKC", match[0]).split()).casefold() if match else None


def _chapter_overview(preferred, headings, path, contents_page, verified):
    chapters = {}
    for item in (*preferred, *headings):
        text = item["text"]
        key = _chapter_key(text) if not TOC_CHAPTER.fullmatch(text) else None
        if key is None and item not in preferred:
            continue
        chapters.setdefault(key or _compact(text), item)
    if not chapters or contents_page is None:
        return list(chapters.values())

    starts = {
        _chapter_key(text) or _compact(text): {"page": page, "boxes": []}
        for text, page in verified if page > contents_page
    }
    from_headings = {}
    for item in headings:
        key = _chapter_key(item["text"])
        if key in chapters and item["page"] > contents_page and item not in preferred:
            from_headings.setdefault(key, item)
    targets = {
        key: re.sub(r"\s+", "", unicodedata.normalize("NFKC", re.split(r"\s+\d+[.．]\s*\d", item["text"], maxsplit=1)[0]))
        for key, item in chapters.items() if key not in starts
    }
    if targets:
        try:
            with fitz.open(path) as pdf:
                for page in pdf.pages(start=contents_page):
                    text = page.get_text()
                    if len(re.findall(r"[….·]{4,}", text)) >= 3:
                        continue
                    lines = [_compact(line) for line in text.splitlines() if line.strip()][:10]
                    if not lines:
                        continue
                    prefix = re.sub(r"\s+", "", unicodedata.normalize("NFKC", " ".join(lines)))
                    for key, title in list(targets.items()):
                        if title and 0 <= prefix.find(title) <= 30:
                            starts[key] = {"page": page.number + 1, "boxes": []}
                            del targets[key]
                    if not targets:
                        break
        except (OSError, RuntimeError, ValueError):
            pass
    overview = [
        {**item, "page": start["page"], "boxes": start["boxes"], "in_contents": False}
        if start else {**item, "in_contents": True}
        for key, item in chapters.items() for start in [starts.get(key) or from_headings.get(key)]
    ]
    return sorted(overview, key=lambda item: (item["in_contents"], item["page"]))


def _article_entries(entries):
    """A journal page may begin with the end of a different article."""
    continuation_indexes = {
        item["page"]: index for index, item in enumerate(entries) if ARTICLE_CONTINUATION.match(item["text"])
    }
    return [
        item for index, item in enumerate(entries) if index >= continuation_indexes.get(item["page"], -1)
    ]


def reader_index_path(db_path, document):
    return archive_path(db_path, document).parents[2] / "reader_index.json"


def read_reader_index(db_path, document):
    try:
        return json.loads(reader_index_path(db_path, document).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _verified_book_guide(index, document):
    try:
        digest = document["file_sha256"]
        page = index.get("book_contents", {}).get(digest)
        chapters = [
            _entry(number, title) for number, title in index.get("book_chapters", {}).get(digest, [])
            if type(number) is int and 1 <= number <= document["page_count"] and isinstance(title, str) and title.strip()
        ]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None, []
    toc = _entry(page, "目录") if type(page) is int and 1 <= page <= document["page_count"] else None
    return toc, chapters


def document_reader_guide(db_path, document, path):
    try:
        archive = read_archive(db_path, document)
    except (OSError, ValueError):
        archive = None
    book = document["category"] in {"教材", "教辅"}
    paper = document["category"] == "论文"
    reader_index = read_reader_index(db_path, document)
    entries, bookmarks, toc_candidates, native_toc_lines = [], [], [], []
    covered = set()
    for page in archive["pages"] if archive else []:
        number = page["page_number"]
        for block in page["blocks"]:
            if block["type"] not in {"title", "text"} or not block["text"]:
                continue
            entry = {
                **_entry(number, block["text"], block["bbox"]),
                "type": block["type"], "level": block.get("heading_level") or _level(block["text"]),
            }
            if book and number <= 22 and TOC_LABEL.fullmatch(entry["text"]):
                toc_candidates.append(entry)
            entries.append(entry)
            covered.add(number)
    try:
        with fitz.open(path) as pdf:
            bookmarks = [
                {**_entry(page, title), "level": level}
                for level, title, page in pdf.get_toc() if 1 <= page <= pdf.page_count
            ]
            count = min(22 if book else 40, pdf.page_count)
            sample = sorted(set(range(count)) | set(range(max(0, pdf.page_count - 3), pdf.page_count)))
            for index in sample:
                page = pdf[index]
                if book and index < 22:
                    lines = [_compact(line) for line in page.get_text().splitlines() if line.strip()]
                    native_toc_lines.extend(_entry(index + 1, line) for line in lines)
                    if label := next((line for line in lines[:5] if TOC_LABEL.fullmatch(line)), None):
                        toc_candidates.append(_entry(index + 1, label))
                if index + 1 in covered:
                    continue
                snippets = _native_blocks(page, index + 1, paper=paper)
                entries.extend(snippets)
                if book and index < 22:
                    toc_candidates.extend(item for item in snippets if TOC_LABEL.fullmatch(item["text"]))
    except (OSError, RuntimeError, ValueError):
        pass
    entries.sort(key=lambda item: item["page"])
    if paper:
        entries = _article_entries(entries)
    toc_candidates.extend(item for item in bookmarks if item["page"] <= 22 and TOC_LABEL.fullmatch(item["text"]))
    toc = None
    chapter_items = []
    if book:
        verified, chapters = _verified_book_guide(reader_index, document)
        automatic = min(toc_candidates, key=lambda item: (item["page"], not item["boxes"]), default=None)
        toc = automatic if verified and automatic and verified["page"] == automatic["page"] else verified or automatic
        if toc:
            chapter_items = chapters or _toc_items(entries, toc["page"]) + _toc_items(native_toc_lines, toc["page"])
    headings = [item for item in entries if item["type"] == "title" and _heading(item["text"], paper)]
    if book:
        headings = [item for item in headings if not toc or item["page"] > toc["page"] + 1]
    links = [
        {**item, "text": PAGE_BOOKMARK.sub("", item["text"])} for item in bookmarks
        if not TOC_LABEL.fullmatch(item["text"])
        and (not book or _heading(PAGE_BOOKMARK.sub("", item["text"]), False))
        and (not book or not toc or item["page"] > toc["page"])
        and (not book or not re.match(r"\d{4}[.．]\d", item["text"]))
    ]
    headings = list(_deduplicate(links or headings))
    body = [item for item in entries if item["type"] == "text"]
    notes = reader_index.get("papers", {}).get(document["file_sha256"], {}) if paper else {}
    abstract = [
        _entry(page, text, box) for page, text, box in notes.get("original_abstract", [])
    ] or _original_abstract(entries)
    abstract_label = "原文摘要"
    if book and not abstract:
        abstract_label = "章节概览"
        verified = reader_index.get("book_starts", {}).get(document["file_sha256"], [])
        abstract = _chapter_overview(chapter_items, headings, path, toc["page"] if toc else None, verified)
    quotes = _original_quotes(body, abstract)
    if paper and not quotes and abstract:
        quotes = abstract[:1]
    structure = headings
    if paper and not structure:
        structure = [{**item, "text": "原文摘要", "level": 1} for item in abstract[:1]]
        if quotes:
            structure.extend({**item, "text": item["text"], "level": 1}
                             for item in sorted(quotes[:3], key=lambda item: item["page"]))
    if paper and not abstract and notes.get("summary"):
        abstract_label = "阅读摘要"
        abstract = [_entry(notes.get("summary_page", 1), notes["summary"])]
    body_index = reader_index.get("body_indexes", {}).get(document["file_sha256"], [])
    return {
        "toc": toc, "headings": headings, "structure": structure,
        "abstract_label": abstract_label, "abstract": abstract, "quotes": quotes, "mind_map": notes.get("nodes", []),
        "mind_map_title": notes.get("root", document["title"]),
        "body_index": [_entry(page, title) for title, page in body_index],
    }
