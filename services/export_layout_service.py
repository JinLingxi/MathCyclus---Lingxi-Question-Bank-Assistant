"""Opt-in TeX layout adjustments for measured overflow in SQLite exports."""

from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _profiles() -> dict:
    path = Path(__file__).resolve().parents[1] / "templates" / "sqlite_export_layouts.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _paragraph_profiles() -> dict:
    path = Path(__file__).resolve().parents[1] / "templates" / "sqlite_paragraph_layouts.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def paragraph_digest(question: dict) -> str:
    fields = ("stem_tex", "choices_json", "answer_tex", "solution_tex")
    values = [(question.get(k) or "").replace("\r\n", "\n").replace("\r", "\n") for k in fields]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def _align_chain(match: re.Match[str]) -> str:
    parts = match[1].strip().split("=")
    if len(parts) < 5:
        return match.group()
    pivot = (len(parts) + 1) // 2
    return (r"$$\begin{aligned}" + parts[0] + "&=" + "=".join(parts[1:pivot])
            + r"\\&=" + "=".join(parts[pivot:]) + r"\end{aligned}$$")


def apply_paragraph_layout(question: dict, tex: str) -> str:
    """Use TeX's extra line-breaking pass only for tested versions of long paragraphs."""
    profile = _paragraph_profiles().get(question.get("question_id"))
    if not profile or profile["sha256"] != paragraph_digest(question):
        return tex
    # Keep the metadata and source arguments outside the formula substitutions.
    header, start, body = tex.partition(r"\begin{problem}")
    source, newline, content = body.partition("\n")
    if not start or not newline:
        return tex
    layout = profile.get("layout")
    if layout == "aligned":
        content = re.sub(r"\$\$([^$]+)\$\$", _align_chain, content)
    elif layout == "array":
        content = content.replace(r"\begin{array}", r"\setlength{\arraycolsep}{2pt}\begin{array}")
    elif layout == "text_list":
        content = content.replace("火星，木星", r"火星，}\allowbreak\text{木星")
    elif layout == "tuples":
        content = re.sub(r"(?<=[)\]]),(?= *[A-Za-z(\[])", lambda _: r",\allowbreak ", content)
    elif layout == "comma_list":
        content = re.sub(r"\$[^$\n]+\$", lambda m: re.sub(
            r"(?<=[A-Za-z0-9]),(?=[A-Za-z0-9])", lambda _: r",\allowbreak ", m[0]
        ), content)
    elif layout == "arrow_chain":
        content = content.replace(r"\begin{aligned}(k,", r"\begin{aligned}&(k,")
    elif layout == "two_columns":
        content = content.replace(r"\begin{choices}", r"\begin{choices}[2]")
    elif layout == "sequence":
        content = re.sub(
            r"\$[^$\n]+\$",
            lambda m: m[0].replace(",", r",\allowbreak ") if m[0].count(",") >= 3 else m[0],
            content,
        )
    elif layout == "small_display":
        content = re.sub(r"\$\$[^$]+\$\$", lambda m: r"{\small " + m[0] + "}", content)
    elif layout == "small_inline":
        content = re.sub(
            r"\$[^$\n]+\$", lambda m: r"{\small " + m[0] + "}" if len(m[0]) >= 38 else m[0], content
        )
    stretch = {"small": "3em", "medium": "6em", "large": r".42\linewidth"}[profile["stretch"]]
    return (header + r"\begingroup\emergencystretch=" + stretch + "\n" + start + source + newline + content
            + "\n" + r"\par\endgroup" + "\n")


_IMAGE = r"\\questionasset\{[^{}\n]+\}"


def limit_export_images(tex: str) -> str:
    """Bound natural-size assets with graphicx only. Never enlarge small figures."""
    if r"\questionasset{" not in tex:
        return tex

    def bound(m: re.Match[str]) -> str:
        # Let a line break before or after an inline figure without stretching
        # the surrounding text. The two glues cancel on an unbroken line.
        return (
            r"\leavevmode\hfil\penalty0\hfilneg\begingroup\setbox0=\hbox{" + m.group() + "}"
            r"\ifdim\wd0>.88\linewidth\setbox0=\hbox{\resizebox{.88\linewidth}{!}{\box0}}\fi"
            r"\ifdim\ht0>.65\textheight\resizebox{!}{.65\textheight}{\box0}\else\box0\relax\fi"
            r"\endgroup\hfil\penalty0\hfilneg{}"
        )

    if re.search(r"\\(?:resizebox|scalebox|adjustbox|verb|begin\{verbatim\})", tex):
        return tex
    return re.sub(_IMAGE, bound, tex)


def _code_block(match: re.Match[str]) -> str:
    escapes = {" ": "~", "_": r"\_", "{": r"\{", "}": r"\}"}
    lines = ("".join(escapes.get(c, c) for c in line) for line in match[1].splitlines() if line)
    return r"\par{\footnotesize\ttfamily " + "\n".join(line + r"\par" for line in lines) + "}"


def _fit(image: str, width: str) -> str:
    return r"\resizebox{" + width + r"\linewidth}{!}{" + image + "}"


def _center(content: str) -> str:
    return r"\par\noindent\makebox[\linewidth]{" + content + r"}\par" + "\n"


def _figure_row(match: re.Match[str]) -> str:
    images = re.findall(_IMAGE, match.group())
    labels = re.findall(r"\\circled\{\d+\}", match.group())
    row = r"\hfill".join(label + _fit(img, ".18") for label, img in zip(labels, images[1:]))
    return _center(_fit(images[0], ".26")) + _center(row)


def _layout(text: str, style: str) -> str:
    if style == "display_identity":
        return re.sub(r"\$([^$]+)\$。$", lambda m: "\n$$\n" + m[1] + ".\n$$", text)
    if style == "enumeration_breaks":
        def split_list(match: re.Match[str]) -> str:
            expr = match.group()
            if len(expr) < 45 or expr.count(",") < 4 or r"\begin" in expr or r"\text" in expr:
                return expr
            return re.sub(r",(?=[^$])", lambda _: r",\allowbreak ", expr)

        return re.sub(r"(?<!\$)\$[^$\n]+\$(?!\$)", split_list, text)
    if style == "literal_power":
        return re.sub(r"`(y=x|=A2)\^3`", lambda m: r"\texttt{" + m[1] + r"\textasciicircum 3}", text)
    if style == "math_labels":
        text = re.sub(r"\\mathrm\{([一-龥]+)\}|\{\\rm ([一-龥]+)\}",
                      lambda m: r"{\text{" + (m[1] or m[2]) + "}}", text)
        return (text.replace("_{表}", r"_{\text{表}}")
                .replace("本年值", r"\text{本年值}").replace("上年值", r"\text{上年值}"))
    if style == "math_marks":
        return re.sub(r"\$\$[^$]*\$\$|\$[^$]*\$",
                      lambda m: m[0].replace("，", ",").replace("：", ":").replace("、", r"\text{、}"), text)
    if style == "triangle_symbol":
        return text.replace("△", r"$\triangle$")
    if style == "ratio_choices":
        return text.replace("∶", ":")
    if style == "inline_arrays":
        return text.replace("$$", "$")
    if style == "direction_indices":
        return text.replace(r"_\parallel", r"_{\parallel}").replace(r"_\perp", r"_{\perp}")
    if style == "python_example":
        return re.sub(r"\\begin\{verbatim\}(.*?)\\end\{verbatim\}", _code_block, text, flags=re.S)
    if style == "compact_fractions":
        def compact(match: re.Match[str]) -> str:
            expr = match.group()
            if len(expr) >= 125 and expr.count(r"\dfrac") >= 2:
                return expr.replace(r"\dfrac", r"\frac")
            return expr

        return re.sub(r"(?<!\$)\$[^$\n]+\$(?!\$)", compact, text)
    if style == "tuple_breaks":
        return re.sub(r"(?<=\d)\),\((?=\d)", lambda _: r"),\allowbreak (", text)
    if style == "display_cases":
        return text.replace("，所以它的坐标是方程组", "，\n\n所以它的坐标是方程组")
    if style == "figure_row":
        return re.sub(_IMAGE + r"(?:\\circled\{\d+\}" + _IMAGE + r"){4}", _figure_row, text)
    if style in ("numbered_rows", "numbered_image"):
        text = re.sub(r"；(?=[②③④⑤])", "；\n\n", text)
    if style == "spreadsheet":
        text = text.replace("，输入“", "，\n\n输入“")
    if style in ("wide_image", "numbered_image", "spreadsheet"):
        return re.sub(_IMAGE, lambda m: _center(_fit(m.group(), ".90")), text)
    return text


def apply_export_layout(question: dict) -> dict:
    """Never apply a measured correction to an edited field or another bank's reused ID."""
    profiles = _profiles().get(question.get("question_id"), {})
    updates = {}
    for field, rule in profiles.items():
        text = (question.get(field) or "").replace("\r\n", "\n").replace("\r", "\n")
        if hashlib.sha256(text.encode("utf-8")).hexdigest() == rule["sha256"]:
            updates[field] = _layout(text, rule["layout"])
    return {**question, **updates} if updates else question
