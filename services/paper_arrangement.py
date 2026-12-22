"""Lossless question ordering for local MathCyclus exports."""

from pathlib import Path
import re
import shutil
import tempfile
from dataclasses import dataclass

BLOCK = re.compile(
    r"\\(?P<heading>chapter|section|subsection)\*?\{(?P<title>(?:[^{}]|\{[^{}]*\})*)\}"
    r"|\\begin\{(?P<env>problem|question|lanbox)\}(?P<body>.*?)\\end\{(?P=env)\}",
    re.S,
)
_LABEL = re.compile(
    r"(?m)^% === (?:Begin Label Data|Meta Data) ===[^\n]*\n(?:%[^\n]*\n)*?\s*% === End\s+(?:Label Data|Meta) ===\s*\Z"
)
_ANSWER = re.compile(r"\s*\\begin\{(answer|solutions?)\}.*?\\end\{\1\}", re.S)
_COMMENT = re.compile(r"(?<!\\)%[^\n]*")
_TITLE = re.compile(r"\\renewcommand\{\\mytitle\}\{[^{}]*\}")


@dataclass
class Paper:
    prefix: str
    pieces: list
    gaps: list
    headings: dict
    suffix: str
    levels: tuple

    def layout(self):
        return dict(order=list(range(len(self.pieces))), headings=self.headings)

    def render(self, layout, name=None):
        if sorted(layout["order"]) != list(range(len(self.pieces))):
            raise ValueError("题目顺序不完整，请恢复原稿。")
        prefix = self.prefix
        if name:
            prefix = _TITLE.sub(
                lambda _: r"\renewcommand{\mytitle}{" + safe_text(name) + "}", prefix, count=1
            )
        parts = [prefix]
        for i, ref in enumerate(layout["order"]):
            for h in layout["headings"].get(i, []):
                if h.get("raw"):
                    parts.append(h["raw"])
                else:
                    parts.append("\n\\" + self.levels[h["level"]] + "{" + safe_text(h["title"]) + "}\n\n")
            parts.extend([self.pieces[ref], self.gaps[i]])
        parts.append(self.suffix)
        return "".join(parts)


def safe_text(text):
    if not text.strip() or any(x in text for x in "\\{}\n\r\x00"):
        raise ValueError("请输入单行标题，不含反斜杠或花括号。")
    return (
        re.sub(r"([#$%&_])", r"\\\1", text.strip())
        .replace("^", r"\textasciicircum{}")
        .replace("~", r"\textasciitilde{}")
    )


def parse(tex):
    """Use masked text for offsets only. Copy original TeX including comments and answer blocks."""
    masked = _COMMENT.sub(lambda m: " " * len(m[0]), tex)
    begin = masked.find(r"\begin{document}")
    start = 0 if begin < 0 else begin + len(r"\begin{document}")
    end = masked.find(r"\end{document}", start)
    if end < 0:
        end = len(tex)
    levels = (
        ("chapter", "section")
        if re.search(r"\\documentclass(?:\[[^]]*\])?\{(?:ctex)?(?:book|rep|report)\}", masked[:start])
        or r"\chapter{" in masked[start:end]
        else ("section", "subsection")
    )
    entries = []
    last = start
    for match in BLOCK.finditer(masked, start, end):
        a, b = match.span()
        if not match["heading"]:
            label = _LABEL.search(tex[last:a])
            if label:
                a = last + label.start()
            while True:
                solution = _ANSWER.match(masked, b, end)
                if not solution:
                    break
                b = solution.end()
        entries.append((a, b, match))
        last = b
    if not entries:
        return Paper(tex, [], [], {}, "", levels)
    pieces, gaps, heads = [], [], {}
    prefix = tex[: entries[0][0]]
    for i, (a, b, m) in enumerate(entries):
        stop = entries[i + 1][0] if i + 1 < len(entries) else end
        if m["heading"]:
            heads.setdefault(len(pieces), []).append(
                dict(level=int(m["heading"] != levels[0]), title=m["title"].strip(), raw=tex[a:stop])
            )
        else:
            pieces.append(tex[a:b])
            gaps.append(tex[b:stop])
    tail = "".join(h["raw"] for h in heads.pop(len(pieces), []))
    return Paper(prefix, pieces, gaps, heads, tail + tex[end:], levels)


def change(layout, action, pos, value=None):
    order = layout["order"].copy()
    heads = {k: list(v) for k, v in layout["headings"].items()}
    if not 0 <= pos < len(order):
        raise ValueError("题号超出范围。")
    if action == "move":
        if not 0 <= value < len(order):
            raise ValueError("目标题号超出范围。")
        order.insert(value, order.pop(pos))
    elif action == "remove":
        heads[pos].pop(value)
        if not heads[pos]:
            del heads[pos]
    elif action == "heading":
        index, level, title = value
        safe_text(title)
        h = dict(level=level, title=title.strip())
        current = heads.setdefault(pos, [])
        if index is None:
            current.insert(0 if level == 0 else len(current), h)
        else:
            current[index] = h
    else:
        raise ValueError("未知编排方式。")
    return dict(order=order, headings=heads)


def save_copy(path, name, tex, compile_pdf=None):
    """Stage in a private subdirectory, keep relative image paths and never overwrite an export."""
    name = name.strip()
    safe_text(name)
    if name.endswith(".") or re.search(r'[<>:"/|?*\x00-\x1f]', name) or Path(name).is_reserved():
        raise ValueError("请更换试卷名，避免文件名中的特殊字符。")
    dest = path.parent.parent / name
    if dest.exists():
        raise ValueError("已有同名试卷，请另取一个名称。")
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".paper-edit-") as tmp:
        stage = Path(tmp) / "result"
        stage.mkdir()
        for ref in set(re.findall(r"\\(?:includegraphics|includepdf)(?:\[[^]]*\])?\{([^{}]+)\}", _COMMENT.sub("", tex))):
            relative = Path(ref)
            src = (path.parent / relative).resolve()
            if (
                relative.anchor
                or ".." in relative.parts
                or not src.is_relative_to(path.parent.resolve())
                or src.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".pdf"}
                or not src.is_file()
            ):
                raise ValueError(f"配图无法随卷保存，请检查文件 {ref}")
            target = stage / relative
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(src, target)
        source = stage / (name + ".tex")
        source.write_text(tex, encoding="utf-8")
        if compile_pdf:
            compiled = compile_pdf(str(source))
            if not compiled["ok"] or not source.with_suffix(".pdf").exists():
                raise ValueError(compiled.get("error") or "未生成 PDF，请改为仅保存 TeX。")
            for file in stage.iterdir():
                if (
                    file.is_file()
                    and file.stem == name
                    and file.suffix in {".log", ".aux", ".out", ".toc", ".synctex"}
                ):
                    file.unlink()
        if dest.exists():
            raise ValueError("同名试卷已保存。")
        stage.rename(dest)
    return dest / (name + ".tex")
