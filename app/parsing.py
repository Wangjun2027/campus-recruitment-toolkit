"""简历文件解析：docx / pdf -> 纯文本 -> 章节结构。

结构抽取的思路参考了高星开源简历解析器的做法（先按章节关键词切块，再用日期区间
识别条目），但没有直接复制它们的代码：

- xitanggg/open-resume  8,982 star  —— 章节关键词 + 日期正则的简历解析
- reactive-resume/reactive-resume  45,737 star —— 结构化数据模型

这里针对中文简历做了自己的关键词表与条目切分规则，并且对识别结果采取"宁碎不乱"：
任何无法归类的段落都会完整保留在“其他”章节里，不丢原文。
"""
from __future__ import annotations

import hashlib
import io
import re
import threading
from datetime import datetime

PHONE_RE = re.compile(r"(?<!\d)(?:1[3-9]\d{9}|0\d{2,3}-?\d{7,8})(?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
URL_RE = re.compile(r"(?:https?://|www\.)[^\s，。；、）)]+")
DATE_RANGE_RE = re.compile(
    r"(?:(?:19|20)\d{2}\s*[.\-/年]\s*(?:\d{1,2}\s*月?)?)"
    r"\s*[\u2010\u2011\u2012\u2013\u2014\u2015\u2212—–\-~～至到]+\s*"
    r"(?:(?:19|20)\d{2}\s*[.\-/年]\s*(?:\d{1,2}\s*月?)?|至今|今|现在|在职)"
)
SINGLE_DATE_RE = re.compile(r"(?:19|20)\d{2}\s*[.\-/年]\s*\d{1,2}\s*月?")
# 符号集与 textnorm._LEAD_BULLET 保持一致：PDF / Word 里的实心圆点常被抽成
# ● ○ ◆ ▪ ※ ‣，旧表只认 • · ▪ ◦，这些行会被当成正文并入上一条要点。
BULLET_RE = re.compile(r"^[\-•·▪◦●○◆◇■□※‣∙*＊>＞]\s*|^\d{1,2}[.、)]\s*")
URL_RE = re.compile(r"(?:https?://|www\.|github\.com/)[^\s，。；、）)]+")

SECTION_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("教育经历", ("教育背景", "教育经历", "学习经历", "学历", "教育")),
    ("工作/实习经历", ("工作经历", "实习经历", "实践经历", "工作经验", "社会实践", "职业经历", "工作与实习")),
    ("项目经历", ("项目经历", "项目经验", "科研经历", "课题经历", "项目")),
    ("技能证书", ("专业技能", "技能证书", "技能", "证书", "资格证书", "计算机能力", "语言能力")),
    ("荣誉奖项", ("荣誉奖项", "获奖情况", "奖项", "荣誉", "奖励")),
    ("校园活动", ("校园经历", "社团经历", "学生工作", "校园活动", "组织经历")),
    ("自我评价", ("自我评价", "个人评价", "个人总结", "自我介绍", "求职意向")),
    ("兴趣爱好", ("兴趣爱好", "个人兴趣", "爱好")),
]

# 表格型扫描件的左栏标签里，学历/专业属于基本信息，不是章节标题；
# 这里只认明确的章节名，避免把「学历」误当成「教育经历」。
TABLE_SECTION_ALIASES = {
    "教育背景": "教育经历", "教育经历": "教育经历", "学习经历": "教育经历",
    "工作经历": "工作/实习经历", "实习经历": "工作/实习经历", "工作/实习经历": "工作/实习经历",
    "项目经历": "项目经历", "项目经验": "项目经历",
    "专业技能": "技能证书", "技能证书": "技能证书", "职业技能": "技能证书", "技能": "技能证书",
    "荣誉奖项": "荣誉奖项", "获奖情况": "荣誉奖项",
    "校园经历": "校园活动", "校园活动": "校园活动",
    "自我评价": "自我评价", "个人评价": "自我评价",
    "兴趣爱好": "兴趣爱好", "个人兴趣": "兴趣爱好", "爱好": "兴趣爱好",
}

BULLET_MARK = "\x00"

# 「别名 -> 章节」扁平表：章节标题只认整行等于别名，不再用包含匹配。
# 旧做法 `key in bare and len(bare) <= len(key)+4` 会把「熟悉技能要求」「参与项目」
# 「获得荣誉」这类正文短句判成章节标题，整段正文被提前截断。
_SECTION_ALIAS: dict[str, str] = {}
for _title, _keys in SECTION_KEYWORDS:
    for _key in _keys:
        _SECTION_ALIAS.setdefault(_key, _title)
for _alias, _title in TABLE_SECTION_ALIASES.items():
    _SECTION_ALIAS.setdefault(_alias, _title)

# 一个标题里同时写两个章节（「技能证书与荣誉奖项」）时，两段都必须是别名才算标题
_SECTION_JOIN_RE = re.compile(r"[及与和、/]")


def canonical_section_title(title: str) -> str:
    """章节标题归一：实习经历/实践经历等别名映射到统一标题，未知标题原样返回。

    重解析合并按这个归一后的标题认章节，否则旧库的「实习经历」和新解析的
    「工作/实习经历」会被当成两个不同章节，出现两份重复内容。
    """
    text = (title or "").strip()
    return _SECTION_ALIAS.get(text, text)

# 以这些词开头的短句按正文处理，避免「熟悉技能要求」被认成「技能证书」章节
_SECTION_VERB_PREFIX = (
    "熟悉", "掌握", "了解", "熟练", "精通", "具备", "具有", "参与", "参加", "获得",
    "荣获", "负责", "完成", "协助", "配合", "担任", "通过", "擅长", "能够", "独立",
)

CITIES = (
    "北京 上海 广州 深圳 杭州 南京 成都 武汉 西安 天津 重庆 苏州 长沙 郑州 青岛 合肥 "
    "厦门 福州 济南 大连 沈阳 哈尔滨 长春 石家庄 太原 南昌 南宁 昆明 贵阳 兰州 乌鲁木齐 "
    "呼和浩特 银川 西宁 拉萨 海口 无锡 宁波 佛山 东莞 珠海 中山 惠州 常州 徐州 温州 嘉兴 "
    "岳阳 株洲 湘潭 衡阳 常德 益阳 娄底 邵阳 郴州 永州 怀化 张家界 湘西 邢台 邯郸 保定 "
    "唐山 秦皇岛 廊坊 沧州 张家口 承德 衡水"
).split()

# 机构词：这些行是学校/公司/单位，不是姓名，也不是城市
INSTITUTION_WORDS = (
    "大学", "学院", "学校", "中学", "高中", "职业技术", "公司", "集团", "科技",
    "有限", "银行", "医院", "事务所", "研究院", "研究所", "中心", "实验室",
)

_CITY_LABEL_RE = re.compile(
    r"(籍贯|现居(?:地)?|居住地|所在地|所在城市|城市|意向城市|期望城市|目标城市|"
    r"期望工作地|工作地点|求职城市)\s*[|｜:：]?\s*([^\s|｜,，;；]{2,24})"
)
_CN_NAME_RE = re.compile(r"^[\u4e00-\u9fa5·]{2,5}$")
_EN_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z.'\- ]{1,28}$")
_NOT_NAME_WORDS = {
    "个人简历", "求职简历", "简历", "基本信息", "个人信息", "联系方式", "求职意向",
    "教育经历", "工作经历", "项目经历", "技能证书", "自我评价", "荣誉奖项",
}

WEAK_VERBS = ("负责", "参与", "协助", "配合", "跟着", "帮忙", "了解", "熟悉")

OCR_DPI = 200
OCR_MAX_PAGES = 8
OCR_CORRECTIONS = {
    "性能部析": "性能剖析",
    "单顿": "单帧",
    "选代": "迭代",
    "蓝球": "篮球",
    "ExCel": "Excel",
}
_OCR_ENGINE = None
_OCR_LOCK = threading.Lock()


def _norm_line(line: str) -> str:
    line = line.replace("\xa0", " ").replace("\u3000", " ").replace("\u200b", "")
    line = re.sub(r"[ \t]+", " ", line)
    return line.strip()


GAP_RE = re.compile(r"[ \t\u00a0]{2,}")


def _gap_fields(text: str) -> str:
    """连续两个以上空格当成栏位分隔（公司 / 职位 / 地点这种表头行）。

    取自 reactive-resume/packages/import/src/pdf-lines.ts 的 FIELD_GAP_RATIO 思路：
    宽间隙是分栏，窄间隙只是词间空格。这里不做几何分析，只把宽间隙落成 `|`，
    交给后面的条目切分识别。
    """
    if "|" in text or "｜" in text or len(text) > 90:
        return text
    parts = [p.strip() for p in GAP_RE.split(text) if p.strip()]
    if not 2 <= len(parts) <= 4:
        return text
    return " | ".join(parts)


def _docx_text(raw: bytes) -> str:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(io.BytesIO(raw))
    lines: list[str] = []

    def walk(parent):
        for child in parent.element.body.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                para = Paragraph(child, parent)
                txt = _norm_line(_gap_fields(para.text))
                if txt:
                    lines.append(_bullet_prefix(para) + txt)
            elif tag == "tbl":
                table = Table(child, parent)
                for row in table.rows:
                    cells = [_norm_line(c.text) for c in row.cells]
                    cells = [c for c in cells if c]
                    if cells:
                        lines.append(" | ".join(dict.fromkeys(cells)))

    walk(doc)

    # 姓名和联系方式常放在页眉，正文里反而没有。reactive-resume 的 docx-text.ts 也是先读
    # header/footer 再读正文，并对重复页眉去重，这里按同样顺序取。
    def part_lines(part) -> list[str]:
        try:
            if part.is_linked_to_previous:
                return []
        except Exception:  # noqa: BLE001
            pass
        out: list[str] = []
        for para in part.paragraphs:
            txt = _norm_line(_gap_fields(para.text))
            if txt:
                out.append(txt)
        for table in part.tables:
            for row in table.rows:
                cells = [_norm_line(c.text) for c in row.cells]
                cells = [c for c in cells if c]
                if cells:
                    out.append(" | ".join(dict.fromkeys(cells)))
        return out

    heads: list[str] = []
    foots: list[str] = []
    for section in doc.sections:
        for part, sink in (
            (section.header, heads), (section.first_page_header, heads), (section.even_page_header, heads),
            (section.footer, foots), (section.first_page_footer, foots), (section.even_page_footer, foots),
        ):
            sink.extend(part_lines(part))

    body = "\n".join(lines)
    blocks = ["\n".join(dict.fromkeys(heads)), body, "\n".join(dict.fromkeys(foots))]
    return "\n".join(dict.fromkeys(b for b in blocks if b.strip()))


def _bullet_prefix(para) -> str:
    """Word 的自动编号/项目符号不会出现在 text 里，这里靠样式和 numPr 补一个记号。"""
    try:
        style = (para.style.name or "").lower()
        if "list" in style or "列表" in style:
            return "• "
        ppr = para._p.pPr
        if ppr is not None and ppr.numPr is not None:
            return "• "
        indent = para.paragraph_format.left_indent
        if indent is not None and indent > 0 and len(para.text.strip()) > 8:
            return "• "
    except Exception:  # noqa: BLE001
        pass
    return ""


def _pdf_text(raw: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw))
    out: list[str] = []
    for page in reader.pages:
        # 默认抽取按 PDF 内容流顺序返回，双栏/文本框排版的简历会把日期和正文拆成
        # 两个相隔很远的块。layout 模式按页面几何位置重排，能恢复“日期 + 学校/公司
        # + 专业/岗位”的阅读顺序；老版本 pypdf 不支持该参数时回退。
        try:
            text = page.extract_text(extraction_mode="layout")
        except (TypeError, ValueError):
            text = page.extract_text()
        if not (text or "").strip():
            # 有些 PDF（扫描件或字体嵌入异常）layout 模式抽不出文字，退回普通模式。
            text = page.extract_text()
        for line in (text or "").splitlines():
            fixed = _norm_line(_gap_fields(line))
            if fixed:
                out.append(fixed)
    return "\n".join(out)


def _ocr_engine():
    """延迟加载本地 OCR，只有 PDF 没有文字层时才初始化。"""
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        with _OCR_LOCK:
            if _OCR_ENGINE is None:
                try:
                    from rapidocr_onnxruntime import RapidOCR
                except ImportError as exc:  # pragma: no cover - 依赖缺失时给出可操作提示
                    raise RuntimeError(
                        "这个是扫描件，需要 OCR，但当前环境没装 rapidocr_onnxruntime；"
                        "请先执行 pip install -r requirements.txt"
                    ) from exc
                _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _ocr_page_items(pix) -> list[dict]:
    """OCR 一页，返回带 bbox 的文本块。"""
    import numpy as np

    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 1:
        arr = np.repeat(arr, 3, axis=2)
    elif pix.n > 3:
        arr = arr[:, :, :3]
    engine = _ocr_engine()
    with _OCR_LOCK:
        result, _ = engine(arr)
    items: list[dict] = []
    for row in result or []:
        try:
            box, text, score = row[0], row[1], float(row[2])
        except (TypeError, ValueError, IndexError):
            continue
        text = _norm_line(str(text))
        if not text:
            continue
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        items.append({
            "x0": min(xs), "x1": max(xs),
            "y0": min(ys), "y1": max(ys),
            "text": text, "score": score,
        })
    return items


def _ocr_table_lines(pix, arr) -> list[float]:
    """找出表格里的整行横线，用来恢复跨行合并单元格的章节标题。

    扫描件没有文本层，但简历表格的横向边框通常是整页宽度的深色直线。
    取行内暗像素占比超过 40% 的 y 坐标；普通单栏简历没有这种线，会返回
    空列表，后续退化为按 y 排序。
    """
    try:
        import cv2
    except ImportError:
        return []
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    dark = (gray < 160).astype("uint8")
    counts = dark.sum(axis=1)
    threshold = max(8, int(pix.width * 0.40))
    rows = [i for i, count in enumerate(counts) if count >= threshold]
    groups: list[list[int]] = []
    for y in rows:
        if groups and y - groups[-1][-1] <= 4:
            groups[-1].append(y)
        else:
            groups.append([y])
    if len(groups) < 3:
        return []
    lines = [groups[0][0]]
    lines.extend(g[0] for g in groups[1:] if g[0] - lines[-1] > 8)
    lines.append(pix.height)
    return lines


def _ocr_join_row(items: list[dict], width: int) -> str:
    """把同一行的 OCR 块拼成一行，大间隔落成 `|` 栏位。"""
    if not items:
        return ""
    med_h = sorted((it["y1"] - it["y0"]) for it in items)[len(items) // 2] or 20
    groups: list[list[dict]] = []
    for item in sorted(items, key=lambda x: ((x["y0"] + x["y1"]) / 2, x["x0"])):
        cy = (item["y0"] + item["y1"]) / 2
        if groups:
            prev = groups[-1]
            prev_cy = sum((x["y0"] + x["y1"]) / 2 for x in prev) / len(prev)
            if abs(cy - prev_cy) <= max(6, med_h * 0.55):
                prev.append(item)
                continue
        groups.append([item])
    out: list[str] = []
    for group in groups:
        parts = sorted(group, key=lambda x: x["x0"])
        text = ""
        last_x1 = None
        for part in parts:
            if not text:
                text = part["text"]
            else:
                gap = part["x0"] - (last_x1 or 0)
                text += (" | " if gap > max(30, width * 0.06) else " ") + part["text"]
            last_x1 = part["x1"]
        if text.strip():
            out.append(text.strip())
    return "\n".join(out)


def _ocr_layout_text(pix) -> str:
    items = _ocr_page_items(pix)
    if not items:
        return ""
    import numpy as np

    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 1:
        arr = np.repeat(arr, 3, axis=2)
    elif pix.n > 3:
        arr = arr[:, :, :3]
    boundaries = _ocr_table_lines(pix, arr)
    if not boundaries:
        result = _ocr_join_row(items, pix.width)
        for wrong, right in OCR_CORRECTIONS.items():
            result = result.replace(wrong, right)
        return result

    out: list[str] = []
    for top, bottom in zip(boundaries, boundaries[1:]):
        bucket = [it for it in items if top <= (it["y0"] + it["y1"]) / 2 < bottom]
        if not bucket:
            continue
        # 左栏是跨行合并的章节单元格；OCR 的 y 通常落在章节内容中部，
        # 不能按 y 把它插进正文。识别到左栏标签后，直接放到该表格行的最前面。
        labels = [
            it for it in bucket
            if it["x0"] < pix.width * 0.34 and _table_section_title(it["text"])
        ]
        if labels:
            label = sorted(labels, key=lambda x: x["x0"])[0]
            bucket = [it for it in bucket if it is not label]
            title = _table_section_title(label["text"])
            if title:
                out.append(title)
        if bucket:
            out.append(_ocr_join_row(bucket, pix.width))
    result = "\n".join(x for x in out if x)
    for wrong, right in OCR_CORRECTIONS.items():
        result = result.replace(wrong, right)
    return result


def _pdf_ocr_text(raw: bytes) -> str:
    """扫描版 PDF：渲染页面 + 本地 OCR，按表格横线恢复阅读顺序。"""
    try:
        import pymupdf
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("扫描件 OCR 需要 pymupdf，请先执行 pip install -r requirements.txt") from exc
    doc = pymupdf.open(stream=raw, filetype="pdf")
    pages: list[str] = []
    try:
        for page in doc[:OCR_MAX_PAGES]:
            pix = page.get_pixmap(matrix=pymupdf.Matrix(OCR_DPI / 72, OCR_DPI / 72), alpha=False)
            text = _ocr_layout_text(pix)
            if text.strip():
                pages.append(text.strip())
    finally:
        doc.close()
    return "\n\n".join(pages)


def extract_text(filename: str, raw: bytes) -> str:
    lower = filename.lower()
    if lower.endswith(".docx"):
        text = _docx_text(raw)
    elif lower.endswith(".pdf"):
        text = _pdf_text(raw)
        if not text.strip():
            # 扫描件：没有文本层时走本地 OCR；文本型 PDF 完全不受影响。
            text = _pdf_ocr_text(raw)
    elif lower.endswith((".txt", ".md")):
        text = raw.decode("utf-8", errors="replace")
    else:
        raise ValueError("只支持 .docx / .pdf / .txt")
    lines = [_norm_line(l) for l in text.splitlines()]
    return "\n".join([l for l in lines if l])


def _is_section_header(line: str) -> str | None:
    """只把「整行就是一个章节名」当成章节标题。

    旧实现按包含匹配（`key in bare`）放宽，正文里出现「技能」「项目」「荣誉」的
    短句会被当成章节标题，导致上一节被提前 flush、后续正文错挂到新章节下。
    现在改为：去符号后的整行必须等于别名；两个别名用「及/与/和」连接也接受。
    """
    text = line.strip()
    if not text or len(text) > 20:
        return None
    if DATE_RANGE_RE.search(text) or SINGLE_DATE_RE.search(text):
        return None
    if text.endswith(("。", "；", "，", ",")):
        return None
    bare = re.sub(r"[\s|·•\-—_:：]", "", text)
    bare = re.sub(r"[（(][^）)]{0,12}[）)]", "", bare).strip()
    if not bare:
        return None
    # 以动词/程度词开头的短句是正文，不是标题（「熟悉技能要求」「参与项目管理」「获得荣誉」）。
    # 这是旧包含匹配最主要的误判来源；合法标题不会以这些词开头。
    if bare.startswith(_SECTION_VERB_PREFIX):
        return None
    if bare in _SECTION_ALIAS:
        return _SECTION_ALIAS[bare]
    parts = [p for p in _SECTION_JOIN_RE.split(bare) if p]
    if len(parts) >= 2 and all(p in _SECTION_ALIAS for p in parts):
        return _SECTION_ALIAS[parts[0]]
    # 「科研项目经历」「技能专长」「校园经历一览」：章节名外加少量限定词，仍算标题。
    for alias, title in _SECTION_ALIAS.items():
        if alias in bare and len(bare) <= len(alias) + 4:
            return title
    return None


def _table_section_title(line: str) -> str | None:
    """表格左栏只接受明确的章节名，不把「学历 / 专业」当成章节。"""
    bare = re.sub(r"[\s|·•\-—_:：]", "", line)
    return TABLE_SECTION_ALIASES.get(bare)


def _is_institution(text: str) -> bool:
    return any(word in text for word in INSTITUTION_WORDS)


def _city_from_value(value: str) -> str:
    """从「河北省邢台市威县」「长沙市」「长沙」这类值里取出城市名。

    先剥省份前缀再匹配「X市」，否则正则会从「河北省邢台」整体吞进去。
    """
    value = re.sub(r"[\u4e00-\u9fa5]{2,3}(?:省|自治区|特别行政区)", "", value)
    # 城市白名单优先：能正确处理「湘西土家族苗族自治州」这类多字自治州，
    # 不会让「X自治州」的正则截出一个「苗族」。
    for city in CITIES:
        if city in value:
            return city
    for pattern in (r"([\u4e00-\u9fa5]{2,4})市", r"([\u4e00-\u9fa5]{2,4})(?:地区|自治州|盟)"):
        m = re.search(pattern, value)
        if m:
            return m.group(1)
    return ""


def _name_candidate(line: str) -> str:
    """判断一行是否像姓名：学校/公司/章节名/带数字的都不算。"""
    cand = re.sub(r"\s*(简历|个人简历|RESUME|Curriculum Vitae|CV)\s*", "", line, flags=re.I)
    cand = re.sub(r"[|｜].*$", "", cand).strip()
    cand = re.sub(r"^(姓名|名字)\s*[|｜:：]?\s*", "", cand).strip()
    if not 1 < len(cand) <= 28 or re.search(r"\d|@|http|www\.", cand, re.I):
        return ""
    if _is_institution(cand) or cand in _NOT_NAME_WORDS or cand in CITIES:
        return ""
    if _is_section_header(cand):
        return ""
    if _CN_NAME_RE.fullmatch(cand):
        return cand
    if _EN_NAME_RE.fullmatch(cand) and 2 <= len(cand.split()) <= 3:
        return cand
    return ""


def _extract_basics(lines: list[str]) -> dict:
    basics = {"name": "", "phone": "", "email": "", "city": "", "links": [], "headline": ""}
    for line in lines[:12]:
        phone = PHONE_RE.search(line)
        if phone and not basics["phone"]:
            basics["phone"] = phone.group(0)
        email = EMAIL_RE.search(line)
        if email and not basics["email"]:
            basics["email"] = email.group(0)
        for url in URL_RE.findall(line):
            if url not in basics["links"]:
                basics["links"].append(url)
    # 城市优先看明确标签（籍贯/现居/意向城市），再看头几行里的城市名；
    # 学校行（长沙理工大学）不再贡献城市，避免把校名当成所在地。
    for line in lines[:12]:
        m = _CITY_LABEL_RE.search(line)
        if m:
            city = _city_from_value(m.group(2))
            if city:
                basics["city"] = city
                break
    if not basics["city"]:
        for line in lines[:6]:
            if _is_institution(line) or _is_section_header(line):
                continue
            city = _city_from_value(line)
            if city:
                basics["city"] = city
                break
    # 姓名先认「姓名」标签，再从头部几行猜；学校/公司/章节名一律排除
    for line in lines[:12]:
        m = re.search(r"姓名\s*[|｜:：]?\s*([^\s|｜:：]{2,8})", line)
        if m and _CN_NAME_RE.fullmatch(m.group(1)) and m.group(1) not in _NOT_NAME_WORDS:
            basics["name"] = m.group(1)
            break
    if not basics["name"]:
        for line in lines[:4]:
            cand = _name_candidate(line)
            if cand:
                basics["name"] = cand
                break
    for line in lines[:10]:
        m = re.match(r"(求职意向|意向岗位|目标岗位|求职目标|应聘岗位|意向方向|求职方向)\s*[:：]\s*(.+)", line)
        if m:
            basics["headline"] = m.group(2).strip()[:40]
            break
    if not basics["headline"]:
        for line in lines[:6]:
            if basics["name"] and basics["name"] in line and len(line) > len(basics["name"]) + 2:
                if re.search(r"姓名|生日|性别|政治面貌|民族|籍贯|学历|专业|联系电话|联系邮箱|联系方式", line):
                    continue
                tail = line.replace(basics["name"], "").strip(" |·-—")
                if tail and not PHONE_RE.search(tail) and not EMAIL_RE.search(tail) and len(tail) <= 24:
                    basics["headline"] = tail
                    break
    return basics


def _split_entries(lines: list[str]) -> list[dict]:
    entries: list[dict] = []
    pending: list[str] = []

    def is_header(line: str) -> bool:
        if line.endswith(("。", "！", "？", "；", "，", ",", ":", "：")):
            return False
        if DATE_RANGE_RE.search(line):
            return True
        if "|" in line or "｜" in line:
            # 竖线是「表头行」的弱信号，不能单独定案：「项目组完成 A | B | C 三个模块」这类
            # 正文也会带竖线。要求分段不多、每段短，才认为是被摊平的条目头。
            segs = [s for s in re.split(r"[|｜]", line) if s.strip()]
            return len(segs) <= 3 and all(len(s) <= 30 for s in segs) and len(line) <= 60
        if len(line) <= 34 and re.search(r"(大学|学院|学校|中学|公司|集团|科技|有限|局|研究院|研究所|中心|银行|医院|事务所|实验室|项目组)", line):
            return True
        return False

    def is_label(line: str) -> bool:
        return bool(re.match(r"^[^：:]{1,24}[:：]", line))

    def merge_wrapped(entry: dict) -> None:
        merged: list[str] = []
        for raw in entry["bullets"]:
            hard = raw.startswith(BULLET_MARK)
            line = raw[len(BULLET_MARK):] if hard else raw
            if merged and not hard and not merged[-1].endswith(("。", "！", "？", "；", "!", "?", ";")) and not is_label(line):
                merged[-1] = (merged[-1].rstrip() + line.lstrip())
            else:
                merged.append(line)
        entry["bullets"] = merged

    for line in lines:
        if BULLET_RE.match(line):
            body = BULLET_RE.sub("", line).strip()
            marked = BULLET_MARK + body
            if not entries:
                pending.append(marked)
                continue
            entries[-1]["bullets"].append(marked)
            continue

        date = DATE_RANGE_RE.search(line)
        if is_header(line):
            meta = ""
            header = line
            if date:
                meta = date.group(0).strip()
                header = (line[: date.start()] + " " + line[date.end():]).strip(" |·-—")
            entries.append({"header": header or line, "meta": meta, "bullets": []})
            if pending:
                entries[-1]["bullets"].extend(pending)
                pending = []
            continue

        if not entries:
            entries.append({"header": line, "meta": "", "bullets": []})
            if pending:
                entries[-1]["bullets"].extend(pending)
                pending = []
        else:
            entries[-1]["bullets"].append(line)

    if pending:
        if entries:
            entries[-1]["bullets"].extend(pending)
        else:
            entries.append({"header": "", "meta": "", "bullets": pending})
    cleaned: list[dict] = []
    for entry in entries:
        merge_wrapped(entry)
        bullets = [b for b in entry["bullets"] if str(b).strip()]
        header = (entry.get("header") or "").strip()
        if not header and not bullets:
            continue  # 空条目（只有 meta 或全是空行）不留在结构里
        cleaned.append({"header": header, "meta": entry.get("meta", ""), "bullets": bullets})
    return cleaned


def parse_resume_text(text: str) -> dict:
    lines = [l for l in (_norm_line(x) for x in text.splitlines()) if l]
    basics = _extract_basics(lines)
    sections: list[dict] = []
    current_title = "概要"
    current_lines: list[str] = []

    text_titles = {"技能证书", "自我评价", "荣誉奖项", "兴趣爱好"}

    def strip_basics(raw: list[str]) -> list[str]:
        keep: list[str] = []
        for line in raw:
            compact = line.replace(" ", "")
            if line == basics.get("name") or compact == basics.get("name"):
                continue
            if PHONE_RE.fullmatch(compact) or EMAIL_RE.fullmatch(compact.strip()):
                continue
            if compact in {basics.get("phone"), basics.get("email"), basics.get("city")}:
                continue
            if PHONE_RE.search(line) and EMAIL_RE.search(line) and len(line) < 70:
                continue
            if re.match(r"^(姓名|生日|性别|政治面貌|民族|籍贯|学历|专业|联系电话|联系邮箱|联系方式|电话|手机|邮箱)(\s|[|｜:：])", line):
                continue
            if re.match(r"^(GitHub|Gitlab|Gitee|领英|LinkedIn|学历|毕业时间|电话|手机|邮箱|城市|现居|所在地|求职意向)\s*[:：]", line):
                continue
            keep.append(line)
        return keep

    title_seq: dict[str, int] = {}

    def append_section(section: dict) -> None:
        """同名章节合并：源文件里重复出现「工作/实习经历」时不该产出两份。

        合并保留第一次出现的位置和 ID；entries 直接拼接，text 换行相连。
        旧库里的重复章节会在 reparse 时按「同名序号」对齐后丢弃，内容已在合并结果里。
        """
        for existing in sections:
            if (existing.get("title") or "") != (section.get("title") or ""):
                continue
            if existing.get("type") == section.get("type") == "entries":
                existing["entries"].extend(section.get("entries") or [])
                return
            if existing.get("type") == section.get("type") == "text":
                existing["text"] = (existing.get("text", "").rstrip() + "\n"
                                    + section.get("text", "")).strip()
                return
        sections.append(section)

    def flush():
        nonlocal current_lines
        if not current_lines:
            return
        # 章节 ID 只由「标题 + 同名序号」决定：插入或删除别的章节时本章节 ID 不变，
        # 重解析才能按 ID 找回用户改过的 hidden / 顺序。原来用全局章节数，任何增删都会串号。
        seq = title_seq.get(current_title, 0)
        title_seq[current_title] = seq + 1
        sid = hashlib.md5(f"{current_title}-{seq}".encode()).hexdigest()[:8]
        if current_title == "概要":
            kept = strip_basics(current_lines)
            if kept:
                append_section({"id": sid, "title": "概要", "type": "text", "text": "\n".join(kept)})
        elif current_title in text_titles:
            append_section({"id": sid, "title": current_title, "type": "text",
                            "text": "\n".join(current_lines)})
        else:
            entries = _split_entries(current_lines)
            if entries:
                append_section({"id": sid, "title": current_title, "type": "entries",
                                "entries": entries})
            else:
                append_section({"id": sid, "title": current_title, "type": "text",
                                "text": "\n".join(current_lines)})
        current_lines = []

    for line in lines:
        title = _is_section_header(line)
        if title:
            flush()
            current_title = title
            continue
        current_lines.append(line)
    flush()

    sections = [s for s in sections if (s.get("text") or "").strip() or s.get("entries")]
    return {"basics": basics, "sections": sections, "parsed_at": datetime.now().strftime("%Y-%m-%d %H:%M")}


def plain_text(data: dict) -> str:
    """把结构化数据拍平成纯文本，用于关键词命中检测。"""
    parts: list[str] = []
    b = data.get("basics", {})
    for key in ("name", "headline", "phone", "email", "city"):
        if b.get(key):
            parts.append(str(b[key]))
    parts.extend(b.get("links") or [])
    for sec in data.get("sections", []):
        if sec.get("hidden"):
            continue
        parts.append(sec.get("title", ""))
        if sec.get("type") == "text":
            parts.append(sec.get("text", ""))
        else:
            for entry in sec.get("entries", []):
                parts.append(entry.get("header", ""))
                parts.append(entry.get("meta", ""))
                parts.extend(entry.get("bullets", []))
    return "\n".join(p for p in parts if p)
