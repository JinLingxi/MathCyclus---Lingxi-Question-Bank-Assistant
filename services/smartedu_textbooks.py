"""Library-owned SmartEdu catalog and PDF inbox. No account data is needed here."""

import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from threading import Lock
from urllib.parse import parse_qs, urljoin, urlsplit
from uuid import UUID
from tempfile import NamedTemporaryFile

import fitz
import requests


ROOT = Path(__file__).resolve().parents[1]
INBOX = ROOT / "data" / "教材下载"
PLATFORM = "https://basic.smartedu.cn/tchMaterial"
INDEX = "https://s-file-1.ykt.cbern.com.cn/zxx/ndrs/resources/tch_material/version/data_version.json"
_lock = Lock()
_browser = None


def resource_id(value):
    value = str(value).strip()
    if "://" in value:
        parts = urlsplit(value)
        if parts.scheme != "https" or parts.hostname != "basic.smartedu.cn" or parts.path.rstrip("/") != "/tchMaterial/detail":
            raise ValueError("请粘贴国家中小学智慧教育平台的教材详情链接。")
        value = parse_qs(parts.query).get("contentId", [""])[0]
    try:
        return str(UUID(value))
    except ValueError:
        raise ValueError("链接缺少有效的教材编号，请复制完整的详情页地址。") from None


def book_url(value):
    return f"{PLATFORM}/detail?contentType=assets_document&contentId={resource_id(value)}&catalogType=tchMaterial&subCatalog=tchMaterial"


def _read_catalog(url):
    parts = urlsplit(url)
    if (parts.scheme != "https" or not re.fullmatch(r"s-file-\d+\.ykt\.cbern\.com\.cn", parts.netloc)
            or not parts.path.startswith("/zxx/")):
        raise ValueError("目录地址发生变化，请改用平台选书。")
    with requests.get(url, timeout=(4, 15), stream=True, allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError(f"教材目录暂不可用（HTTP {response.status_code}）。")
        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > 48 * 1024 * 1024:
                raise ValueError("教材目录分片过大，已停止读取。")
    return json.loads(data)


def fetch_catalog():
    version = _read_catalog(INDEX)
    urls = version.get("data_url") if isinstance(version, dict) else None
    if isinstance(urls, str):
        urls = urls.split(",")
    if not isinstance(urls, list) or not 1 <= len(urls) <= 64:
        raise ValueError("未识别教材目录，请改用平台选书。")
    result = {}
    for url in urls:
        if not isinstance(url, str) or not url.strip():
            raise ValueError("教材目录分片地址无效。")
        rows = _read_catalog(urljoin(INDEX, url.strip()))
        if isinstance(rows, dict):
            rows = rows.get("items") or rows.get("data")
        if not isinstance(rows, list):
            raise ValueError("教材目录格式已变化。")
        for row in rows:
            if not isinstance(row, dict) or not row.get("title"):
                continue
            try:
                uid = resource_id(row.get("id") or row.get("content_id"))
            except ValueError:
                continue
            title = str(row["title"]).strip()
            labels = []
            for field in ("provider_list", "tag_list", "tags"):
                for item in row.get(field) or []:
                    if isinstance(item, dict):
                        item = item.get("name") or item.get("tag_name") or item.get("title")
                    if isinstance(item, str) and item not in labels:
                        labels.append(item)
            result[uid] = (title, " · ".join(labels), public_pdf(row))
    if not result:
        raise ValueError("目录里没有可识别的教材。")
    return result


def _public_url(url):
    parts = urlsplit(url)
    return (parts.scheme == "https" and
            re.fullmatch(r"(?:r\d+-ndr|s-file-\d+)\.ykt\.cbern\.com\.cn", parts.netloc)
            and parts.path.lower().endswith(".pdf"))


def public_pdf(row):
    for item in row.get("ti_items") or []:
        if not isinstance(item, dict) or str(item.get("lc_ti_format", "")).lower() != "pdf":
            continue
        for url in item.get("ti_storages") or []:
            if isinstance(url, str) and _public_url(url):
                return url
    return ""


def download_pdf(uid, title, url):
    if not _public_url(url):
        raise ValueError("这本教材需要在平台上下载。")
    INBOX.mkdir(parents=True, exist_ok=True)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip()[:90] or "教材"
    target = INBOX / f"{name}（{resource_id(uid)}）.pdf"
    if target.is_file():
        return target
    temporary = None
    try:
        with requests.get(url, timeout=(5, 45), stream=True, allow_redirects=False) as response:
            if response.status_code != 200:
                raise ValueError("平台未提供直接下载，请在官方页面登录后下载。")
            with NamedTemporaryFile(dir=INBOX, suffix=".part", delete=False) as out:
                temporary = Path(out.name)
                for chunk in response.iter_content(131072):
                    if out.tell() + len(chunk) > 512 * 1024 * 1024:
                        raise ValueError("PDF 超过 512 MB，请改用平台下载。")
                    out.write(chunk)
        with fitz.open(temporary) as pdf:
            if not pdf.is_pdf or pdf.needs_pass or not pdf.page_count:
                raise ValueError("平台没有返回可阅读的 PDF。")
        temporary.replace(target)
        return target
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def local_session(address):
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return (getattr(ip, "ipv4_mapped", None) or ip).is_loopback


def open_platform(uid=None):
    """Open a dedicated visible browser. Only explicit browser downloads enter the inbox."""
    global _browser
    url = book_url(uid) if uid else PLATFORM
    with _lock:
        if _browser is not None and _browser.poll() is None:
            raise ValueError("选书窗口已打开，请在该窗口继续下载。切换到另一本书前可先关闭原窗口。")
        node = shutil.which("node")
        if not node:
            raise ValueError("未安装 Node.js，请改用平台网页和「上传资料」。")
        INBOX.mkdir(parents=True, exist_ok=True)
        allowed = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "TEMP", "TMP", "PATH", "PATHEXT",
                   "USERPROFILE", "USERNAME", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
                   "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PUBLIC",
                   "HOME", "DISPLAY", "LANG", "MATHCYCLUS_PLAYWRIGHT_MODULE", "PLAYWRIGHT_BROWSERS_PATH"}
        _browser = subprocess.Popen(
            [node, str(ROOT / "scripts" / "smartedu_browser.cjs"), url, str(INBOX)],
            cwd=ROOT, env={k: v for k, v in os.environ.items() if k.upper() in allowed},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            _browser.wait(timeout=.55)
        except subprocess.TimeoutExpired:
            return
        raise ValueError("无法启动选书窗口，请检查 Edge 和 Playwright，或改用平台网页。")


def inbox_files():
    if not INBOX.is_dir():
        return []
    files = []
    for path in INBOX.glob("*.pdf"):
        try:
            if path.is_file() and not path.is_symlink() and path.resolve().parent == INBOX.resolve():
                files.append((path.stat().st_mtime_ns, path))
        except OSError:
            continue
    return [path for _, path in sorted(files, reverse=True)]
