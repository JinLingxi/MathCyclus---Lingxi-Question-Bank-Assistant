"""Local template profiles. Built-in sources are read only."""

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from threading import RLock

from services.paper_arrangement import safe_text

PAPER = "试卷类模板"
HANDOUT = "讲义类模板"
EXERCISE = "练习类模板"
BOOK = "练习册模板"
# base, heading, suggested count, answer, solution, source, spacing mm, workspace mm, prompts
PRESETS = {
    "课堂小测模板": (EXERCISE, "课堂小测", 6, "隐藏", "隐藏", False, 4, 12, "班级、姓名与得分"),
    "限时训练模板": (EXERCISE, "限时训练", 10, "卷末", "隐藏", False, 4, 9, "计时与得分"),
    "每日一练模板": (EXERCISE, "每日一练", 5, "卷末", "隐藏", True, 2, 0, "日期与自评"),
    "专题训练模板": (EXERCISE, "专题训练", 12, "卷末", "卷末", True, 4, 7, "训练目标"),
    "专题讲义模板": (HANDOUT, "专题讲义", 8, "随题", "随题", True, 4, 0, "知识梳理"),
    "试卷讲评模板": (HANDOUT, "试卷讲评", 10, "随题", "随题", True, 4, 0, "错因与订正"),
    "一题多解模板": (HANDOUT, "一题多解", 3, "随题", "随题", True, 5, 0, "解法比较"),
    "周测模板": (EXERCISE, "数学周测", 12, "隐藏", "隐藏", False, 4, 14, "周次与成绩"),
}
FIELDS = ("base", "heading", "count", "answer", "solution", "source", "spacing", "space", "prompt")
LINES = {
    "班级、姓名与得分": "班级______　姓名________　得分______",
    "计时与得分": "限时____分钟　用时____分钟　得分____",
    "日期与自评": "日期________　完成____题　订正____题",
    "训练目标": "训练目标____________________________________",
    "知识梳理": "知识梳理____________________________________",
    "错因与订正": "原卷得分______　订正日期________",
    "解法比较": "比较不同解法的条件、关键步骤和适用范围。",
    "周次与成绩": "第____周　班级______　姓名________　成绩______",
}
AFTER = {"错因与订正": "错因与订正", "解法比较": "另一种解法与比较", "知识梳理": "方法小结"}


def folder(root):
    return Path(root) / "Test Paper Group" / "主题模板"


def local(root):
    return Path(root) / "data" / "exam_templates"


def settings(root):
    path = local(root) / "profiles.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"default": "", "custom": {}}


def names(root, config=None):
    cfg = config or settings(root)
    base = folder(root)
    originals = [n for n in (BOOK, EXERCISE, HANDOUT, PAPER) if (base / n / (n + ".tex")).is_file()]
    return originals + [n for n, v in PRESETS.items() if v[0] in originals] + list(cfg["custom"])


def profile(root, name, config=None):
    cfg = config or settings(root)
    if name in cfg["custom"]:
        return dict(cfg["custom"][name])
    if name in PRESETS:
        p = dict(zip(FIELDS, PRESETS[name]))
    elif name in (BOOK, EXERCISE, HANDOUT, PAPER):
        p = dict(zip(FIELDS, (name, "", 19 if name == PAPER else 10, "随题", "随题", True, 0, 0, "")))
    else:
        raise ValueError("找不到模板，请重新选择。")
    p["tex"] = (folder(root) / p["base"] / (p["base"] + ".tex")).read_text(encoding="utf-8-sig")
    return p


def base_of(root, name):
    if name in (BOOK, EXERCISE, HANDOUT, PAPER):
        return name
    if name in PRESETS:
        return PRESETS[name][0]
    return settings(root)["custom"].get(name, {}).get("base", name)


def validate(p):
    src = p["tex"]
    if p["base"] not in (BOOK, EXERCISE, HANDOUT, PAPER):
        raise ValueError("未知基础版式。")
    if p.get("heading"):
        safe_text(p["heading"])
    if not 1 <= p["count"] <= 200 or not 0 <= p["spacing"] <= 30 or not 0 <= p["space"] <= 120:
        raise ValueError("题量或间距超出允许范围。")
    _, begin, body = src.partition(r"\begin{document}")
    if (
        not begin
        or r"\end{document}" not in body
        or not re.search(
            r"\\(?:chapter\{|section\{|begin\{(?:problem|question)\})", body.split(r"\end{document}")[0]
        )
    ):
        raise ValueError("源码需要 document 环境，并保留正文中的章、节或示例题作为替换起点。")


def update(root, previous, *, name="", p=None, rename="", default=""):
    with _LOCK:
        cfg = settings(root)
        if cfg != previous:
            raise ValueError("配置已在其他窗口更新，请重新打开模板管理。")
        if p is not None:
            validate(p)
            name = name.strip()
            if (
                not name
                or len(name) > 42
                or re.search(r'[\\/:*?"<>|{}\x00-\x1f]', name)
                or name.endswith(".")
            ):
                raise ValueError("请输入 1 至 42 个字符的有效模板名称。")
            if rename and rename not in cfg["custom"]:
                raise ValueError("内置模板只能另存为副本。")
            if name != rename and name.casefold() in {n.casefold() for n in names(root, cfg)}:
                raise ValueError("模板名称已存在，请换一个名称。")
            if rename and rename != name:
                del cfg["custom"][rename]
                if cfg["default"] == rename:
                    cfg["default"] = name
                cfg.setdefault("aliases", {})[rename] = name
                for key, value in cfg["aliases"].items():
                    if value == rename:
                        cfg["aliases"][key] = name
            cfg["custom"][name] = p
            cfg.get("aliases", {}).pop(name, None)
        if default:
            if default not in names(root, cfg):
                raise ValueError("该模板不可用。")
            cfg["default"] = default
        path = local(root)
        path.mkdir(exist_ok=True, parents=True)
        with tempfile.NamedTemporaryFile(dir=path, mode="w", encoding="utf-8", delete=False) as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        try:
            os.replace(f.name, path / "profiles.json")
        finally:
            Path(f.name).unlink(missing_ok=True)
        return cfg


_LOCK = RLock()


def prepare_assets(root, p, output):
    if p["base"] == BOOK and "cover/cover.pdf" in p["tex"]:
        dest = output / "cover"
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(folder(root) / BOOK / "cover" / "cover.pdf", dest / "cover.pdf")


def variant(p, version):
    if version == "按模板设置":
        return p
    if version == "学生版":
        return dict(p, student=True, answer="隐藏", solution="隐藏")
    return dict(
        p,
        answer="随题" if p["answer"] == "隐藏" else p["answer"],
        solution="随题" if p["solution"] == "隐藏" else p["solution"],
    )


def student_body(tex):
    # Exclude answer material from the assembled document, not just from its PDF.
    clean = re.sub(r"\\begin\{(answer|solutions?)\}.*?\\end\{\1\}", "", tex, flags=re.S)
    if re.search(r"\\(?:begin|end)\{(?:answer|solutions?)\}", clean):
        raise ValueError("答案或解答环境未闭合，请检查学生版题目。")
    return clean


def transform(src, p, body):
    """Keep answer environments beside each question for history reordering.
    TeX collects end matter in the final reading order, after any reordering."""
    if p.get("student"):
        body = student_body(body)
    if p["base"] == PAPER:
        if "exam-zh" in src:
            extra = r"""
\ProvideDocumentEnvironment{answer}{O{} O{} O{} +b}{\par\noindent\textbf{【答案】}#4\par}{}
\ProvideDocumentEnvironment{solutions}{O{} O{} O{} +b}{\par\noindent\textbf{【解答】}#4\par}{}
"""
            src = src.replace(r"\begin{document}", extra + r"\begin{document}", 1)
        return src, body
    if p["base"] == HANDOUT:
        src = src.replace(r"\newtcolorbox{lanbox}{", r"\newtcolorbox{lanbox}{breakable,")
    if not p.get("styled") and not p.get("heading"):
        return src, body
    reset = "[section]" if p.get("restart") else ""
    source = r"\textcolor{structure}{【#1~#3，#4】}" if p["source"] else ""
    tex = (
        r"""
\usepackage{etoolbox}
\newcounter{mcitem}RESET
\newcommand\mcendnotes{}
\RenewDocumentEnvironment{problem}{m m m m m +b}{%
\par\addvspace{SPACINGmm}\stepcounter{mcitem}\noindent
\textbf{\arabic{mcitem}.}\quad SOURCE #6\par\vspace{SPACEmm}}{}
""".replace(
            "RESET", reset
        )
        .replace("SPACING", str(p["spacing"]))
        .replace("SPACE", str(p["space"]))
        .replace("SOURCE", source)
    )
    for env, key, label in (("answer", "answer", "答案"), ("solutions", "solution", "解答")):
        mode = p[key]
        if mode == "随题":
            continue
        code = ""
        if mode == "卷末":
            number = r"\thesection--\arabic{mcitem}" if reset else r"\arabic{mcitem}"
            code = (
                r"\xappto\mcendnotes{\noexpand\par\noexpand\noindent\noexpand\textbf{"
                + number
                + r". "
                + label
                + r"}\noexpand\quad}\gappto\mcendnotes{#4\par\medskip}"
            )
        tex += "\\RenewDocumentEnvironment{" + env + "}{O{} O{} O{} +b}{" + code + "}{}\n"
    if p.get("columns") == 2:
        tex += "\\usepackage{multicol}\n"
    src = src.replace(r"\begin{document}", tex + r"\begin{document}", 1)
    intro = []
    if p.get("noheader"):
        intro.append(r"\pagestyle{empty}\thispagestyle{empty}")
    if p["heading"]:
        intro.append(r"\par\noindent\textcolor{structure}{\bfseries " + safe_text(p["heading"]) + r"}\quad ")
    if p["prompt"]:
        intro.append(safe_text(LINES[p["prompt"]]) + r"\par\medskip")
    if p.get("columns") == 2:
        body = r"\begin{multicols}{2}" + "\n" + body + "\n" + r"\end{multicols}"
    if "卷末" in (p["answer"], p["solution"]):
        label = (
            "参考答案与解析"
            if p["answer"] == p["solution"]
            else ("参考答案" if p["answer"] == "卷末" else "参考解析")
        )
        body += (
            "\n"
            + r"\ifx\mcendnotes\empty\else\clearpage\begin{center}\Large\bfseries "
            + label
            + r"\end{center}\mcendnotes\fi"
        )
    return src, "\n".join(intro) + "\n" + body
