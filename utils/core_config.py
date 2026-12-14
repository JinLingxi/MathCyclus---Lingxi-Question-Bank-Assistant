import os
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

# ================= 配置与常量 =================
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DATA_VERSION = "sqlite-v1"
CHAPTERS_DIR = os.path.join(BASE_DIR, "chapters")
CSV_INDEX_PATH = os.path.join(BASE_DIR, "utils", "题库索引表.csv")

# AI 配置
AI_API_KEY = os.getenv("AI_API_KEY")
AI_BASE_URL = os.getenv("AI_BASE_URL", "https://api.openai.com/v1")
AI_MODEL_NAME = os.getenv("AI_MODEL_NAME", "gpt-4o")

# 读取 OCR 提示词 (优先从文件读取，否则从环境变量)
ocr_prompt_file = os.path.join(BASE_DIR, "ocr_prompt.txt")
if os.path.exists(ocr_prompt_file):
    with open(ocr_prompt_file, "r", encoding="utf-8") as f:
        AI_OCR_PROMPT = f.read()
else:
    # 处理 .env 中的换行符转义
    AI_OCR_PROMPT = os.getenv("AI_OCR_PROMPT", "请识别这张图片中的数学题，并严格按照 LaTeX 格式输出。").replace('\\n', '\n')


SUBJECTS = [
    "基础运算", "代数", "平面几何",
    "集合", "复数", "不等式", "函数", "概率", "统计", "排列组合", 
    "解析几何", "圆锥曲线", "解三角形", "三角函数", "立体几何", "向量", 
    "数列", "导数", "线性规划", "数论", "命题与逻辑", "流程框图", "未分类"
]

PAPER_TYPES = {"G": "高考题", "M": "模拟题", "W": "外国题", "XK": "学考题", "XS": "线上联考", "QJ": "强基计划题", "JS": "竞赛题", "JY": "讲义", "WK": "挖空题"}
BOOK_SOURCE_CODES = {"JC": "教材", "JF": "教辅"}
SOURCE_KIND_OPTIONS = ("试卷", *BOOK_SOURCE_CODES.values(), "专题", "未标记来源", "其他")


def book_source_code(value: str) -> str:
    text = str(value or "").strip()
    if text.upper() in BOOK_SOURCE_CODES:
        return text.upper()
    return next(
        (code for code, label in BOOK_SOURCE_CODES.items() if label == text), "",
    )


def format_source_kind(value: str) -> str:
    code = book_source_code(value)
    return f"{BOOK_SOURCE_CODES[code]}（{code}）" if code else value
