# -*- coding: utf-8 -*-
"""读取招聘公告详情里的 PDF 附件与图片正文。

背景：不少公告的正文只有一张海报图，或只挂一个「招聘简章.pdf」；
原来的详情解析把 HTML 标签一剥，就只剩文件名/空串，岗位表读不到。

这里做三件事：
1. 从详情 HTML 里收集 PDF 链接和正文图片；
2. PDF 先抽文字层，没有文字层再渲染成图走本地 OCR；PDF 里的岗位表按表头映射成 jobs；
3. 图片走本地 OCR，文本并回 body。

依赖（都已在简历工作台 venv 里）：pypdf、pymupdf、rapidocr_onnxruntime、Pillow、numpy。
按需导入：缺依赖时抛出 RuntimeError，由调用方决定是否降级，不影响纯 HTML 页面。
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import ssl
import threading
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
MAX_PDF_BYTES = 25 * 1024 * 1024
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_PDF_PAGES = 20
MAX_OCR_PAGES = 8
MAX_IMAGES = 4
MAX_BODY = 8000
MAX_PDF_JOBS = 200
CACHE_TTL = 30 * 86400

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_A_RE = re.compile(r"<a\b[^>]*href=[\"']([^\"']+)[\"'][^>]*>([\s\S]{0,300}?)</a>", re.I)
_IMG_RE = re.compile(
    r"<img\b[^>]*?(?:src|data-src|data-original)=[\"']([^\"']+)[\"']", re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_LOGIN_TITLE_RE = re.compile(r"学生登录|统一身份认证|用户登录|登录页")
_LOGIN_TEXT_RE = re.compile(r"统一身份认证|学生登录|请先登录|登录后查看|登录后可见")
_PLACEHOLDER_RE = re.compile(r"版块升级中|系统维护中|网站维护中|请稍后再试|页面升级")
_IMG_SKIP_RE = re.compile(
    r"logo|icon|qr|code|close|wechat|banner|bg|line|arrow|loading|spacer|blank|"
    r"avatar|share|print|favicon", re.I)
_PDF_HINT_RE = re.compile(r"招聘|岗位|职位|简章|公告|计划|需求|附件|说明|条件|专业|人数|下载|岗位表")
_PDF_STRONG_RE = re.compile(r"简章|岗位表|职位表|招聘计划|需求计划|岗位需求|招聘岗位")
_FILE_HINT_RE = re.compile(r"attach|file|download|upload|userfiles|files", re.I)


class _Ocr:
    engine = None
    lock = None


_PDF_LOCK = threading.Lock()


def _get_ocr():
    """延迟加载 RapidOCR；进程内只初始化一次，并串行调用。"""
    if _Ocr.engine is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:  # pragma: no cover - 依赖缺失
            raise RuntimeError(
                "图片/扫描件 OCR 需要 rapidocr_onnxruntime；"
                "请用 一键刷新.bat（简历工作台 venv）运行，或 pip install -r requirements.txt"
            ) from exc
        import threading
        _Ocr.lock = threading.Lock()
        _Ocr.engine = RapidOCR()
    return _Ocr.engine, _Ocr.lock


def _plain(html):
    txt = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", html or "")
    txt = re.sub(r"<br[^>]*>|</p>|</div>|</li>|</tr>", "\n", txt)
    txt = _TAG_RE.sub("", txt)
    txt = _unescape(txt).replace("\xa0", " ").replace("\u3000", " ")
    return "\n".join(x.strip() for x in txt.splitlines() if x.strip())


def _unescape(text):
    from html import unescape
    return unescape(text or "")


def _clean_cell(text):
    text = _unescape(_TAG_RE.sub(" ", text or ""))
    text = text.replace("\r", " ").replace("\n", " ").replace("\u3000", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _clean_text(text):
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\xa0", " ").replace("\u3000", " ")
    lines = []
    for line in text.splitlines():
        line = re.sub(r"[ \t]+", " ", line).strip()
        if not line:
            continue
        # 页眉页脚常见的纯页码/“第 x 页”
        if re.fullmatch(r"\d{1,3}", line) or re.fullmatch(r"第?\s*\d{1,3}\s*页", line):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def _split_majors(raw):
    out = []
    for seg in re.split(r"[、,，;；/|]", raw or ""):
        name = seg.strip()
        if name and name not in out:
            out.append(name)
    return out


def _safe_url(url):
    try:
        return urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%")
    except Exception:  # noqa: BLE001
        return url


def _http_get(url, max_bytes, referer=""):
    headers = {
        "User-Agent": UA,
        "Accept": "application/pdf,image/*,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(_safe_url(url), headers=headers)
    ctx = ssl._create_unverified_context()
    with urllib.request.urlopen(req, timeout=40, context=ctx) as resp:
        chunks, total = [], 0
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"文件超过 {max_bytes // 1024 // 1024}MB 上限")
            chunks.append(chunk)
        return b"".join(chunks)


def collect_media(html, page_url, content_html=None):
    """返回 {'pdf': [url], 'images': [url]}。

    PDF 从整页找（附件常挂在正文容器外），按锚文本相关性排序；
    图片只从正文容器找，避免把站标、二维码、导航图当正文。
    """
    pdfs, docs, seen = [], [], set()
    anchor_html = html or ""
    if content_html and content_html not in anchor_html:
        anchor_html += "\n" + content_html
    for m in _A_RE.finditer(anchor_html):
        href, label = m.group(1).strip(), _clean_cell(m.group(2))
        if not href or href.startswith(("javascript:", "mailto:", "#", "tel:")):
            continue
        absolute = urllib.parse.urljoin(page_url, _unescape(href))
        if not absolute.startswith(("http://", "https://")):
            # 有些正文是从 Word 粘过来的，图片仍指向作者机器的 file:///C:/...
            continue
        if re.search(r"\{\{|\}\}|\$\{", absolute):
            # 武大等站点的附件位是 Vue 模板占位符 {{position.fileURL}}，不是真链接
            continue
        path = urllib.parse.urlparse(absolute).path.lower()
        if path.endswith(".docx"):
            if absolute in seen:
                continue
            if re.search(r"报名表|登记表|承诺书|信息表|回执|模板|申请表|汇总表", label):
                continue
            if not re.search(r"招聘|岗位|简章|需求|公告|计划|职位", label + absolute):
                continue
            seen.add(absolute)
            docs.append(absolute)
            continue
        is_pdf = path.endswith(".pdf")
        if not is_pdf:
            # 明确是别的附件类型（报名表 xlsx/docx、压缩包、图片）就不要当 PDF 下载
            if path.endswith((".xlsx", ".xls", ".doc", ".docx", ".zip", ".rar",
                              ".7z", ".jpg", ".jpeg", ".png", ".gif", ".txt")):
                continue
            # 有些附件地址没有扩展名，靠锚文本 + URL 关键字识别
            if not (_FILE_HINT_RE.search(absolute) and re.search(r"附件|下载", label)):
                continue
        if absolute in seen:
            continue
        if re.search(r"报名表|登记表|承诺书|信息表|回执|模板|申请表|汇总表", label) \
                and not _PDF_STRONG_RE.search(label):
            continue
        score = 0
        if is_pdf:
            score += 1
        if _PDF_STRONG_RE.search(label):
            score += 4
        elif _PDF_HINT_RE.search(label):
            score += 2
        if content_html and absolute in content_html:
            score += 1
        if score < 2:
            continue
        seen.add(absolute)
        pdfs.append((score, absolute))
    pdfs.sort(key=lambda x: -x[0])

    images, seen_img = [], set()
    region = content_html or ""
    for m in _IMG_RE.finditer(region):
        src = _unescape(m.group(1).strip())
        if not src or src.startswith(("data:", "blob:", "javascript:")):
            continue
        absolute = urllib.parse.urljoin(page_url, src)
        if not absolute.startswith(("http://", "https://")):
            continue
        path = urllib.parse.urlparse(absolute).path.lower()
        if path.endswith((".svg", ".gif")):
            continue
        if _IMG_SKIP_RE.search(absolute):
            continue
        if absolute in seen_img:
            continue
        seen_img.add(absolute)
        images.append(absolute)
    # 正文里以附件链接形式挂的图片（href 指向 .jpg/.png），很多招聘简章就是一张长图
    for m in _A_RE.finditer(region):
        href, label = m.group(1).strip(), _clean_cell(m.group(2))
        if not href or href.startswith(("javascript:", "mailto:", "#", "tel:")):
            continue
        absolute = urllib.parse.urljoin(page_url, _unescape(href))
        path = urllib.parse.urlparse(absolute).path.lower()
        if not path.endswith((".jpg", ".jpeg", ".png", ".webp")):
            continue
        if absolute in seen_img or _IMG_SKIP_RE.search(absolute):
            continue
        if re.search(r"二维码|logo|图标|校徽|头像|banner", label, re.I):
            continue
        seen_img.add(absolute)
        images.append(absolute)
    return {"pdf": [u for _, u in pdfs[:3]], "images": images[:8], "docx": docs[:3]}


def is_login_wall(html):
    title = ""
    m = re.search(r"<title>([\s\S]*?)</title>", html or "", re.I)
    if m:
        title = _clean_cell(m.group(1))
    if _LOGIN_TITLE_RE.search(title):
        return True
    text = _plain(html or "")[:2500]
    if _LOGIN_TEXT_RE.search(text) and len(text) < 1600:
        return True
    return False


def is_placeholder(html):
    title = ""
    m = re.search(r"<title>([\s\S]*?)</title>", html or "", re.I)
    if m:
        title = _clean_cell(m.group(1))
    return bool(_PLACEHOLDER_RE.search(title) or _PLACEHOLDER_RE.search(_plain(html or "")[:800]))


# ---------------------------------------------------------------- PDF

def _pdf_text(raw):
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw))
    if reader.is_encrypted:
        try:
            if reader.decrypt("") == 0:
                raise ValueError("PDF 已加密，无法读取")
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"PDF 解密失败: {exc}") from exc
    pages = list(reader.pages)[:MAX_PDF_PAGES]
    out = []
    for page in pages:
        try:
            text = page.extract_text(extraction_mode="layout")
        except (TypeError, ValueError):
            text = page.extract_text()
        if not text or not text.strip():
            text = page.extract_text()
        out.append(text or "")
    return _clean_text("\n".join(out)), len(reader.pages)


def _ocr_pdf(raw, max_pages=MAX_OCR_PAGES):
    try:
        import pymupdf
    except ImportError:  # pragma: no cover
        try:
            import fitz as pymupdf
        except ImportError as exc:
            raise RuntimeError("扫描版 PDF 需要 pymupdf") from exc
    import numpy as np

    engine, lock = _get_ocr()
    doc = pymupdf.open(stream=raw, filetype="pdf")
    lines = []
    with _PDF_LOCK:
        for page in list(doc)[:max_pages]:
            pix = page.get_pixmap(matrix=pymupdf.Matrix(150 / 72, 150 / 72), alpha=False)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            if pix.n == 1:
                arr = np.repeat(arr, 3, axis=2)
            elif pix.n > 3:
                arr = arr[:, :, :3]
            with lock:
                result, _ = engine(arr)
            page_lines = _ocr_lines(result)
            if page_lines:
                lines.append("\n".join(page_lines))
    return _clean_text("\n".join(lines))


def _ocr_lines(result):
    """OCR 结果按 y/x 重排成阅读顺序。"""
    items = []
    for row in result or []:
        try:
            box, text = row[0], str(row[1])
        except (TypeError, ValueError, IndexError):
            continue
        text = _clean_cell(text)
        if not text:
            continue
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        items.append({"x0": min(xs), "x1": max(xs),
                      "y0": min(ys), "y1": max(ys), "text": text})
    items.sort(key=lambda i: ((i["y0"] + i["y1"]) / 2, i["x0"]))
    rows = []
    for it in items:
        cy = (it["y0"] + it["y1"]) / 2
        h = it["y1"] - it["y0"]
        if rows and abs(cy - rows[-1]["cy"]) < max(8, h * 0.55):
            rows[-1]["items"].append(it)
        else:
            rows.append({"cy": cy, "items": [it]})
    out = []
    for r in rows:
        its = sorted(r["items"], key=lambda i: i["x0"])
        out.append(" ".join(i["text"] for i in its))
    return out


def _pdf_tables(raw):
    try:
        import pymupdf
    except ImportError:  # pragma: no cover
        try:
            import fitz as pymupdf
        except ImportError:
            return []
    tables = []
    doc = pymupdf.open(stream=raw, filetype="pdf")
    with _PDF_LOCK:
        for page in list(doc)[:MAX_PDF_PAGES]:
            try:
                found = page.find_tables()
            except Exception:  # noqa: BLE001
                continue
            for tab in found.tables:
                try:
                    rows = tab.extract()
                except Exception:  # noqa: BLE001
                    continue
                if rows and len(rows) >= 2:
                    tables.append(rows)
    return tables


def read_docx(raw, url=""):
    """DOCX → {text, jobs, tables}。不依赖 python-docx，直接解 zip 里的 document.xml。"""
    import zipfile
    from xml.etree import ElementTree as ET

    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        xml = zf.read("word/document.xml")
    root = ET.fromstring(xml)
    body = root.find("w:body", ns)
    lines, tables = [], []
    if body is not None:
        for node in body:
            if node.tag.endswith("}p"):
                text = "".join(t.text or "" for t in node.iter() if t.tag.endswith("}t")).strip()
                if text:
                    lines.append(text)
            elif node.tag.endswith("}tbl"):
                rows = []
                for tr in node.findall("w:tr", ns):
                    cells = []
                    for tc in tr.findall("w:tc", ns):
                        cells.append(" ".join(
                            "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t")).strip()
                            for p in tc.findall("w:p", ns)).strip())
                    if any(cells):
                        rows.append(cells)
                if rows:
                    tables.append(rows)
    return {"text": "\n".join(lines), "jobs": jobs_from_tables(tables, url), "tables": len(tables)}


def _merge_into_jobs(old_jobs, doc_jobs):
    """按岗位名把附件/表格里的字段补进已有岗位，只填空缺，不覆盖原值。"""
    def norm(s):
        return re.sub(r"[\s\u3000·•\-—_/（）()]+", "", str(s or ""))

    used = set()
    for job in old_jobs:
        t = norm(job.get("title"))
        if len(t) < 2:
            continue
        for i, dj in enumerate(doc_jobs):
            if i in used:
                continue
            dt = norm(dj.get("title"))
            if not dt:
                continue
            if not (t == dt or (len(dt) >= 2 and (t in dt or dt in t))):
                continue
            for f in ("majors", "headcount", "degree", "salary", "city", "require"):
                if not job.get(f) and dj.get(f):
                    job[f] = dj[f]
            used.add(i)
            break


def read_pdf(raw, url=""):
    """PDF → {text, jobs, pages, ocr, tables}。"""
    text, total_pages = _pdf_text(raw)
    ocr = False
    if len(_CJK_RE.findall(text)) < 80 and total_pages:
        ocr_text = _ocr_pdf(raw)
        if len(ocr_text) > len(text):
            text, ocr = ocr_text, True
    tables = _pdf_tables(raw) if not ocr else []
    jobs = jobs_from_tables(tables, url)
    return {"text": text, "jobs": jobs, "pages": total_pages,
            "ocr": ocr, "tables": len(tables)}


# ---------------------------------------------------------------- 岗位表

_HEADER_MAP = (
    ("title", re.compile(r"岗位名称|招聘岗位|需求岗位|职位名称|招聘职位")),
    ("title", re.compile(r"^(岗位|职位)$")),
    ("headcount", re.compile(r"招聘人数|需求人数|计划人数|招聘数量|人数|名额")),
    ("degree", re.compile(r"学历|学位")),
    ("majors", re.compile(r"专业")),
    ("descript", re.compile(r"岗位职责|工作内容|职责")),
    ("require", re.compile(r"招聘要求|岗位要求|任职要求|相关要求|工作要求|任职资格|其他要求|其他条件|条件")),
    ("salary", re.compile(r"薪资|薪酬|待遇|年薪|月薪|工资")),
    ("city", re.compile(r"工作地点|地点|城市")),
)


class _TableParser(HTMLParser):
    """把 HTML 里的 <table> 还原成二维单元格文本。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._depth = 0
        self._rows: list[list[str]] | None = None
        self._row: list[str] | None = None
        self._buf: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "table":
            self._depth += 1
            if self._depth == 1:
                self._rows = []
        elif self._depth == 1 and tag == "tr":
            self._row = []
        elif self._depth == 1 and tag in ("td", "th") and self._row is not None:
            self._buf = []

    def handle_data(self, data):
        if self._buf is not None:
            self._buf.append(data)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "table":
            if self._depth == 1 and self._rows:
                self.tables.append(self._rows)
            self._depth = max(0, self._depth - 1)
            if self._depth == 0:
                self._rows = None
        elif self._depth == 1 and tag in ("td", "th") and self._buf is not None:
            text = re.sub(r"\s+", " ", " ".join(self._buf)).strip()
            self._row.append(text)
            self._buf = None
        elif self._depth == 1 and tag == "tr" and self._row is not None:
            if any(self._row):
                self._rows.append(self._row)
            self._row = None


def tables_from_html(html: str) -> list[list[list[str]]]:
    if not html or "<table" not in html.lower():
        return []
    parser = _TableParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # noqa: BLE001
        return parser.tables
    return parser.tables


def _norm_header(cell):
    return re.sub(r"[\s\u3000:：()（）\[\]【】]", "", _clean_cell(cell))


def _header_map(cells):
    norm = [_norm_header(c) for c in cells]
    out = {}
    for i, cell in enumerate(norm):
        for field, pat in _HEADER_MAP:
            if field in out:
                continue
            if pat.search(cell):
                out[field] = i
                break
    return out if "title" in out else None


def _degrees(text):
    for d in ("博士", "硕士", "本科", "大专", "不限"):
        if d in (text or ""):
            return d
    return ""


def _majors_from_require(text):
    m = re.search(r"专业要求[:：]?\s*([^；;。\n]+)", text or "")
    raw = m.group(1) if m else (text or "")
    raw = re.split(r"学历|学位|本科|硕士|博士|大专|及以上", raw)[0]
    return _majors_from_cell(raw)


_MAJOR_STOP = re.compile(r"相关专业|相关|专业$|等$|本科|硕士|博士|大专|学历|学位|要求|不限")

# 表头错位时“工作地点”列会被当成专业，先把城市名挡掉，避免把“上海/北京”写进 majors
_CITY_WORDS = {
    "北京", "上海", "天津", "重庆", "广州", "深圳", "杭州", "南京", "武汉", "成都",
    "西安", "长沙", "郑州", "合肥", "济南", "青岛", "苏州", "无锡", "宁波", "厦门",
    "福州", "南昌", "昆明", "贵阳", "南宁", "海口", "太原", "石家庄", "沈阳", "大连",
    "长春", "哈尔滨", "兰州", "银川", "西宁", "乌鲁木齐", "拉萨", "呼和浩特",
    "佛山", "东莞", "珠海", "中山", "惠州", "汕头", "全国",
}


def _majors_from_cell(text):
    """PDF 单元格里专业常被排成“生物医学 材料 机械电子 …”或带顿号，统一拆。"""
    raw = re.sub(r"专业要求[:：]?", "", text or "")
    parts = re.split(r"[\s、,，;；/|]+", raw)
    out = []
    for part in parts:
        name = re.sub(r"等.*$|相关.*$", "", part).strip("。.：:（）()")
        if len(name) < 2 or _MAJOR_STOP.search(name) or name in out:
            continue
        if name in _CITY_WORDS or re.fullmatch(r"[\u4e00-\u9fa5]{2,4}市", name):
            continue
        out.append(name)
    return out


def jobs_from_tables(tables, url=""):
    """把 PDF 里抽出的表格行映射成岗位；表头不认识就跳过。"""
    jobs = []
    last_header, last_cols = None, 0
    for rows in tables or []:
        header, header_at = None, 0
        for i, row in enumerate(rows[:3]):
            cells = [_clean_cell(c) for c in row]
            header = _header_map(cells)
            if header:
                header_at = i
                break
        if not header:
            # 岗位表跨页时，续页往往没有再印表头，沿用上一页的列映射
            first_cols = len(rows[0]) if rows and rows[0] else 0
            if last_header and first_cols == last_cols:
                header, header_at = last_header, -1
            else:
                continue
        last_header, last_cols = header, len(rows[0]) if rows and rows[0] else 0
        for row in rows[header_at + 1:]:
            cells = [_clean_cell(c) for c in row]
            ti = header.get("title", -1)
            if ti < 0 or ti >= len(cells):
                continue
            title = re.sub(r"^\d{1,3}[.、)）]\s*", "", cells[ti]).strip()
            if not title or title in ("合计", "小计", "备注", "说明", "序号"):
                continue
            def cell(field):
                i = header.get(field, -1)
                return cells[i] if 0 <= i < len(cells) else ""
            require = cell("require")
            majors_text = cell("majors")
            majors = (_majors_from_cell(majors_text) if " " in majors_text
                      else _split_majors(majors_text)) if majors_text else _majors_from_require(require)
            degree = _degrees(cell("degree") + " " + require)
            headcount = cell("headcount")
            m = re.search(r"\d+\s*[-~—–－至]\s*\d+", headcount) or re.search(r"\d+", headcount)
            headcount = re.sub(r"\s+", "", m.group(0)) if m else headcount
            jobs.append({
                "title": title[:80],
                "salary": cell("salary")[:60],
                "city": cell("city")[:40],
                "degree": degree,
                "majors": majors,
                "headcount": headcount[:20],
                "descript": cell("descript")[:2000],
                "require": require[:2000],
                "keywords": "",
                "welfare": "",
                "publish_id": "",
                "job_url": url,
            })
    # 同名岗位合并，保留字段更全的一条
    merged = {}
    for job in jobs:
        key = re.sub(r"\s+", "", job["title"])
        old = merged.get(key)
        if old is None:
            merged[key] = job
            continue
        score = sum(bool(job.get(f)) for f in ("degree", "majors", "headcount", "require", "descript", "salary", "city"))
        old_score = sum(bool(old.get(f)) for f in ("degree", "majors", "headcount", "require", "descript", "salary", "city"))
        if score > old_score:
            merged[key] = job
        else:
            for f in ("require", "descript", "majors"):
                if not old.get(f) and job.get(f):
                    old[f] = job[f]
    return list(merged.values())[:MAX_PDF_JOBS]


# ---------------------------------------------------------------- 图片

def read_image(raw):
    from PIL import Image
    import numpy as np

    im = Image.open(io.BytesIO(raw)).convert("RGB")
    if im.width < 450 or im.height < 250 or im.width * im.height < 150000:
        return {"text": "", "width": im.width, "height": im.height}
    if im.width > 1600:
        im.thumbnail((1600, 1600))
    engine, lock = _get_ocr()
    with lock:
        result, _ = engine(np.array(im))
    text = _clean_text("\n".join(_ocr_lines(result)))
    return {"text": text, "width": im.width, "height": im.height}


# ---------------------------------------------------------------- 缓存

def _cache_path(cache_dir, kind, url):
    key = hashlib.sha1(url.encode("utf-8")).hexdigest()
    return Path(cache_dir) / f"{kind}-{key}.json"


def _cache_get(cache_dir, kind, url):
    if not cache_dir:
        return None
    path = _cache_path(cache_dir, kind, url)
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - float(obj.get("ts", 0)) <= CACHE_TTL:
            return obj.get("data")
    except Exception:  # noqa: BLE001
        return None
    return None


def _cache_put(cache_dir, kind, url, data):
    if not cache_dir:
        return
    path = _cache_path(cache_dir, kind, url)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"ts": time.time(), "url": url, "data": data},
                                   ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- 主入口

def _merge_jobs(jobs: list[dict], limit: int = MAX_PDF_JOBS) -> list[dict]:
    """按岗位名合并 PDF 表和 HTML 表抽出的岗位，保留字段更全的一条。"""
    merged: dict[str, dict] = {}
    score_fields = ("degree", "majors", "headcount", "require", "descript", "salary", "city")
    for job in jobs:
        key = re.sub(r"\s+", "", job.get("title") or "")
        if not key:
            continue
        old = merged.get(key)
        if old is None:
            merged[key] = job
            continue
        new_score = sum(bool(job.get(f)) for f in score_fields)
        old_score = sum(bool(old.get(f)) for f in score_fields)
        if new_score > old_score:
            merged[key] = job
        else:
            for f in score_fields:
                if not old.get(f) and job.get(f):
                    old[f] = job[f]
    return list(merged.values())[:limit]


def enrich_detail(detail, html, url, content_html=None, fetch_bytes=None, cache_dir=None):
    """把 PDF/图片里的正文和岗位并进 detail。

    返回 (detail, stats, errors)。
    stats 字段：pdf / pdf_jobs / pdf_chars / image / image_chars / login / placeholder
    """
    stats = {"pdf": 0, "pdf_jobs": 0, "pdf_chars": 0,
             "image": 0, "image_chars": 0, "login": 0, "placeholder": 0}
    errors = []
    if not detail:
        return detail, stats, errors
    if is_login_wall(html):
        stats["login"] = 1
        return detail, stats, errors
    if is_placeholder(html):
        stats["placeholder"] = 1
        return detail, stats, errors

    media = collect_media(html, url, content_html)
    body = str(detail.get("body") or "").strip()
    pdf_jobs = []
    # 公告正文里的 HTML 岗位表（武大/华科常见），先按表头还原成结构化岗位
    html_jobs = jobs_from_tables(tables_from_html(content_html or html), url)

    def get(url_, cap):
        if fetch_bytes:
            return fetch_bytes(url_, cap)
        return _http_get(url_, cap, referer=url)

    for pdf_url in media["pdf"]:
        try:
            cached = _cache_get(cache_dir, "pdf", pdf_url)
            if cached is None:
                raw = get(pdf_url, MAX_PDF_BYTES)
                if not raw.lstrip()[:4] == b"%PDF":
                    raise ValueError("下载内容不是 PDF")
                data = read_pdf(raw, pdf_url)
                _cache_put(cache_dir, "pdf", pdf_url, data)
            else:
                data = cached
            text = str(data.get("text") or "").strip()
            jobs = data.get("jobs") or []
            if text:
                name = urllib.parse.unquote(urllib.parse.urlparse(pdf_url).path.rsplit("/", 1)[-1])
                body = _append_chunk(body, f"【附件 PDF：{name}】\n{text}")
                stats["pdf"] += 1
                stats["pdf_chars"] += len(text)
            if jobs:
                pdf_jobs.extend(jobs)
                stats["pdf_jobs"] += len(jobs)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"PDF {pdf_url} {type(exc).__name__}: {exc}")

    docx_jobs = []
    for doc_url in media["docx"]:
        try:
            cached = _cache_get(cache_dir, "docx", doc_url)
            if cached is None:
                raw = get(doc_url, MAX_PDF_BYTES)
                if not raw.lstrip()[:2] == b"PK":
                    raise ValueError("下载内容不是 DOCX")
                data = read_docx(raw, doc_url)
                _cache_put(cache_dir, "docx", doc_url, data)
            else:
                data = cached
            text = str(data.get("text") or "").strip()
            jobs = data.get("jobs") or []
            if text:
                name = urllib.parse.unquote(urllib.parse.urlparse(doc_url).path.rsplit("/", 1)[-1])
                body = _append_chunk(body, f"【附件 DOCX：{name}】\n{text}")
                stats["docx"] = stats.get("docx", 0) + 1
                stats["docx_chars"] = stats.get("docx_chars", 0) + len(text)
            if jobs:
                docx_jobs.extend(jobs)
                stats["docx_jobs"] = stats.get("docx_jobs", 0) + len(jobs)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"DOCX {doc_url} {type(exc).__name__}: {exc}")

    for img_url in media["images"][:MAX_IMAGES]:
        try:
            cached = _cache_get(cache_dir, "image", img_url)
            if cached is None:
                raw = get(img_url, MAX_IMAGE_BYTES)
                data = read_image(raw)
                _cache_put(cache_dir, "image", img_url, data)
            else:
                data = cached
            text = str(data.get("text") or "").strip()
            if len(_CJK_RE.findall(text)) >= 25:
                body = _append_chunk(body, f"【正文图片 OCR】\n{text}")
                stats["image"] += 1
                stats["image_chars"] += len(text)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"图片 {img_url} {type(exc).__name__}: {exc}")

    detail["body"] = body[:MAX_BODY]
    doc_jobs = _merge_jobs(pdf_jobs + docx_jobs + html_jobs)
    stats["html_jobs"] = len(html_jobs)
    old_jobs = detail.get("jobs") or []
    generic = (len(old_jobs) == 1
               and (str(old_jobs[0].get("keywords") or "") == "公告"
                    or _same_title(old_jobs[0].get("title") or "", detail.get("title") or "")))
    if doc_jobs and old_jobs and not generic:
        # 老流程拿到的是职位列表（岗位名在），但人数/学历/专业常缺；
        # 附件表里正好有这些列，按岗位名补空，不新增重复岗位。
        _merge_into_jobs(old_jobs, doc_jobs)
    if doc_jobs:
        # 岗位表通常只有岗位名/人数/学历/专业，没有“岗位职责”列；
        # 不补的话工作台点开岗位后正文是空的，只剩一行学历要求。
        for job in doc_jobs:
            if not str(job.get("descript") or "").strip():
                job["descript"] = detail["body"][:4000]
    if doc_jobs and (not old_jobs or generic):
        detail["jobs"] = doc_jobs
    elif generic and detail["body"] and len(detail["body"]) > len(str(old_jobs[0].get("descript") or "")):
        old_jobs[0]["descript"] = detail["body"][:4000]
    elif not old_jobs and detail["body"]:
        detail["jobs"] = [{
            "title": detail.get("title") or "招聘公告",
            "salary": "", "city": "", "degree": "", "majors": [], "headcount": "",
            "descript": detail["body"][:4000], "require": "",
            "keywords": "公告", "welfare": "",
            "publish_id": "", "job_url": "",
        }]
    return detail, stats, errors


def _same_title(a, b):
    a, b = re.sub(r"\s+", "", a or ""), re.sub(r"\s+", "", b or "")
    return bool(a) and bool(b) and (a == b or a in b or b in a)


def _append_chunk(body, chunk):
    chunk = (chunk or "").strip()
    if not chunk:
        return body
    # 已经抄进正文的（比如图片 OCR 和 HTML 正文重复），不重复追加
    probe = re.sub(r"\s+", "", chunk)[:60]
    if probe and probe in re.sub(r"\s+", "", body):
        return body
    return (body + "\n\n" + chunk).strip()
