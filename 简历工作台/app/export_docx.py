"""导出 ATS 友好的单列 DOCX。

几何与颜色全部来自 app/templates.json（和网页预览、PDF 同一份令牌）：
字号 pt、间距 mm、颜色 hex。Word 做不到浏览器那样的排版精度，但字号、层级、
留白节奏、章节样式必须对得上，否则会出现「预览好看、Word 变形」。

结构约定（ATS 相关）：
- 正文单列，没有文本框；只有带照片时头部用一个无边框两列表格；
- 章节标题用段落底纹/下划线模拟，不用图片、不用形状；
- 要点用悬挂缩进 + 制表符，不用嵌套列表，避免招聘系统把层级读错。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.image.image import Image as DocxImage
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .textnorm import strip_bullet

TOKENS_PATH = Path(__file__).with_name("templates.json")
_FALLBACK = "wangsh"
_cache: dict = {"mtime": 0.0, "data": {}}


def tokens() -> dict:
    """模板令牌。文件改了就重读，改模板不用重启服务。"""
    try:
        mtime = TOKENS_PATH.stat().st_mtime
    except OSError:
        return _cache["data"]
    if mtime != _cache["mtime"]:
        _cache["data"] = json.loads(TOKENS_PATH.read_text("utf-8"))
        _cache["mtime"] = mtime
    return _cache["data"]


def _mm(value: float):
    return Cm(float(value) / 10.0)


def _color(value: str) -> RGBColor:
    return RGBColor.from_string(str(value).lstrip("#").upper())


def _font_name(family: str) -> str:
    return (tokens().get("word_fonts") or {}).get(family or "sans", "微软雅黑")


def _resolve(data: dict) -> tuple[str, dict]:
    tk = tokens()
    table = tk.get("templates") or {}
    key = data.get("design") if isinstance(data.get("design"), str) else _FALLBACK
    if key not in table:
        key = _FALLBACK if _FALLBACK in table else next(iter(table), "")
    return key, table.get(key) or {}


# ---------------------------------------------------------------- 基础排版工具

def _set_font(run, name: str, size: float, bold: bool = False,
              color: RGBColor | None = None, spacing_em: float = 0.0) -> None:
    run.font.name = name
    run.font.size = Pt(size)
    run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)
    if spacing_em:
        el = OxmlElement("w:spacing")
        el.set(qn("w:val"), str(int(round(spacing_em * size * 20))))
        rpr.append(el)


def _bottom_border(paragraph, color: str, width_pt: float) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(max(2, int(round(width_pt * 8)))))
    bottom.set(qn("w:space"), "3")
    bottom.set(qn("w:color"), color.lstrip("#").upper())
    borders.append(bottom)
    ppr.append(borders)


def _shade(paragraph, color: str) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color.lstrip("#").upper())
    ppr.append(shd)


def _exact_line(paragraph, height_mm: float) -> None:
    """把行高锁死成固定值，段落底纹才会成为一条等高色带。"""
    paragraph.paragraph_format.line_spacing = Pt(float(height_mm) * 2.83465)


def _safe_filename(name: str) -> str:
    name = re.sub(r"[\\/:*?\"<>|]", "_", name or "简历").strip() or "简历"
    return f"{name}_{datetime.now().strftime('%Y%m%d')}.docx"


def _photo_size(path: Path, spec: dict) -> dict:
    """证件照按令牌给的高宽比出图，横图按宽度限制，避免撑破右侧单元格。"""
    width = float((spec.get("photo") or {}).get("w", 26))
    height = float((spec.get("photo") or {}).get("h", 36))
    try:
        img = DocxImage.from_file(str(path))
        ratio = img.px_width / img.px_height if img.px_height else width / height
    except Exception:  # noqa: BLE001
        ratio = width / height
    if ratio >= 0.95:
        return {"width": _mm(width)}
    return {"height": _mm(height)}


# ---------------------------------------------------------------- 头部内容

def _contact_rows(basics: dict) -> list[list[tuple[str, str]]]:
    rows: list[list[tuple[str, str]]] = []

    def add(pairs) -> None:
        items = [(k, str(v).strip()) for k, v in pairs if v and str(v).strip()]
        if items:
            rows.append(items)

    add([("电话", basics.get("phone")), ("邮箱", basics.get("email")), ("城市", basics.get("city"))])
    links = basics.get("links") or []
    if links:
        add([("GitHub", " / ".join(str(x) for x in links))])
    add([("学历", basics.get("degree")), ("毕业时间", basics.get("graduation"))])
    intent = " · ".join([str(x) for x in (basics.get("intent_role"), basics.get("intent_city"),
                                           basics.get("intent_available"), basics.get("intent_salary")) if x])
    if intent:
        rows.append([("求职意向", intent)])
    elif basics.get("headline"):
        rows.append([("求职意向", str(basics["headline"]).strip())])
    if basics.get("show_extra"):
        add([
            ("性别", basics.get("gender")), ("出生", basics.get("birth")), ("民族", basics.get("ethnicity")),
            ("政治面貌", basics.get("political")), ("籍贯", basics.get("native_place")),
            ("户籍", basics.get("household")), ("婚姻", basics.get("marital")),
            ("健康", basics.get("health")), ("特长", basics.get("specialty")),
        ])
    return rows


def _contact_items(basics: dict) -> list[str]:
    items: list[str] = []

    def push(value) -> None:
        if value and str(value).strip():
            items.append(str(value).strip())

    push(basics.get("phone"))
    push(basics.get("email"))
    push(basics.get("city"))
    for link in basics.get("links") or []:
        push(link)
    push(basics.get("degree"))
    push(basics.get("graduation"))
    intent = " · ".join([str(x) for x in (basics.get("intent_role"), basics.get("intent_city"),
                                          basics.get("intent_available"), basics.get("intent_salary")) if x])
    for part in intent.split(" · ") if intent else []:
        push(part)
    if basics.get("show_extra"):
        for key in ("gender", "birth", "ethnicity", "political", "native_place",
                    "household", "marital", "health"):
            push(basics.get(key))
        push(basics.get("specialty"))
    return items


def _header(doc, spec: dict, basics: dict, photo: Path | None) -> None:
    name = (basics.get("name") or "姓名").strip()
    colors = spec.get("color") or {}
    ink = _color(colors.get("ink", "#1A1917"))
    soft = _color(colors.get("soft", colors.get("ink", "#1A1917")))
    muted = _color(colors.get("muted", "#867F72"))
    accent = _color(colors.get("accent", colors.get("ink", "#1A1917")))
    name_font = _font_name(spec.get("family"))
    name_spec = spec.get("name") or {}
    ct = spec.get("contact") or {}
    layout = ct.get("layout", "rows")
    centered = (name_spec.get("align") or "left") == "center"

    lines: list[list[tuple[str | None, str, str]]] = []
    if layout == "rows":
        for row in _contact_rows(basics):
            lines.append([(k, v, "row") for k, v in row])
    else:
        items = _contact_items(basics)
        if items:
            lines.append([(None, v, "item") for v in items])

    def fill(pool: list) -> None:
        idx = 0
        p = pool[idx]
        idx += 1
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER if centered else WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.space_after = Pt(0)
        _set_font(p.add_run(name), name_font, name_spec.get("size", 26),
                  bold=float(name_spec.get("weight", 700)) >= 600, color=ink,
                  spacing_em=float(name_spec.get("tracking", 0) or 0))

        if layout != "rows" and basics.get("headline"):
            q = pool[idx]
            idx += 1
            q.alignment = WD_ALIGN_PARAGRAPH.CENTER if centered else WD_ALIGN_PARAGRAPH.LEFT
            q.paragraph_format.space_before = Pt(3)
            q.paragraph_format.space_after = Pt(0)
            _set_font(q.add_run(str(basics["headline"]).strip()), name_font,
                      float(ct.get("size", 9)) + 0.6, color=accent)

        sep = ct.get("sep", "·")
        for i, line in enumerate(lines):
            q = pool[idx]
            idx += 1
            q.alignment = WD_ALIGN_PARAGRAPH.CENTER if centered else WD_ALIGN_PARAGRAPH.LEFT
            q.paragraph_format.space_before = Pt(4 if i == 0 else 1)
            q.paragraph_format.space_after = Pt(0)
            q.paragraph_format.line_spacing = float(ct.get("line", 1.55))
            for j, (label, value, kind) in enumerate(line):
                if j:
                    if kind == "item":
                        _set_font(q.add_run(f"  {sep}  "), name_font, ct.get("size", 9), color=muted)
                    elif layout == "rows":
                        q.add_run("    ")
                if label:
                    _set_font(q.add_run(label + " "), name_font, ct.get("label", 8.4), color=muted)
                    _set_font(q.add_run(value), name_font, ct.get("size", 9), color=soft)
                else:
                    _set_font(q.add_run(value), name_font, ct.get("size", 9), color=soft)

        # 预建的段落池没用完的必须删掉，否则头部下面会多出一片空行
        for extra in pool[idx:]:
            parent = extra._element.getparent()
            if parent is not None:
                parent.remove(extra._element)

    if photo is None:
        fill([doc.add_paragraph() for _ in range(12)])
        return

    table = doc.add_table(rows=1, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    table.autofit = False
    content_w = 210 - 2 * float((spec.get("page") or {}).get("side", 17))
    photo_w = float((spec.get("photo") or {}).get("w", 26))
    text_w = max(60.0, content_w - photo_w - 8)
    table.columns[0].width = _mm(text_w)
    table.columns[1].width = _mm(photo_w + 8)
    left, right = table.rows[0].cells
    left.width = _mm(text_w)
    right.width = _mm(photo_w + 8)
    fill([left.paragraphs[0]] + [left.add_paragraph() for _ in range(11)])
    photo_p = right.paragraphs[0]
    photo_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    photo_p.add_run().add_picture(str(photo), **_photo_size(photo, spec))


# ---------------------------------------------------------------- 章节与条目

def _section_heading(doc, spec: dict, title: str, index: int, content_w: float) -> None:
    sec = spec.get("section") or {}
    colors = spec.get("color") or {}
    ink = _color(colors.get("ink", "#1A1917"))
    font = _font_name(spec.get("family"))
    style = sec.get("style", "rule")
    size = float(sec.get("size", 10))
    weight = float(sec.get("weight", 700))
    tracking = float(sec.get("tracking", 0) or 0)

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(float(sec.get("before", 5)) * 2.83465)
    p.paragraph_format.space_after = Pt(float(sec.get("after", 2.5)) * 2.83465)
    p.paragraph_format.keep_with_next = True

    if style == "bar":
        _shade(p, colors.get("bar", "#3D3D3D"))
        _exact_line(p, float(sec.get("height", 7.2)))
        _set_font(p.add_run("   " + title), font, size, bold=weight >= 600,
                  color=_color(colors.get("barText", "#FFFFFF")), spacing_em=tracking)
    elif style == "tint":
        _shade(p, colors.get("tint", "#EFEDE6"))
        _exact_line(p, float(sec.get("height", 5.6)))
        _set_font(p.add_run("  " + title), font, size, bold=weight >= 600, color=ink, spacing_em=tracking)
    elif style == "index":
        _set_font(p.add_run(f"{index:02d}  "), _font_name("mono"), max(7.0, size - 1.4),
                  color=_color(colors.get("accent", "#3F4A56")))
        _set_font(p.add_run(title), font, size, bold=weight >= 600, color=ink, spacing_em=tracking)
        _bottom_border(p, colors.get("rule", "#D8D5CF"), float(sec.get("rule", 0.4)))
    elif style == "plain":
        _set_font(p.add_run(title), font, size, bold=weight >= 600, color=ink, spacing_em=tracking)
    else:  # rule
        _set_font(p.add_run(title), font, size, bold=weight >= 600,
                  color=_color(colors.get("accent", "#1E5B4F")), spacing_em=tracking)
        _bottom_border(p, colors.get("rule", "#1E5B4F"), float(sec.get("rule", 0.8)))


def _entry_head(doc, spec: dict, header: str, meta: str, content_w: float) -> None:
    entry = spec.get("entry") or {}
    colors = spec.get("color") or {}
    ink = _color(colors.get("ink", "#1A1917"))
    meta_color = _color(colors.get(
        "muted" if entry.get("metaColor") == "muted" else "soft",
        colors.get("muted", "#867F72")))
    font = _font_name(spec.get("family"))
    title_size = float(entry.get("title", 10))
    meta_size = float(entry.get("meta", 8.8))

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(float(entry.get("before", 2.4)) * 2.83465)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.tab_stops.add_tab_stop(_mm(content_w), WD_TAB_ALIGNMENT.RIGHT)

    if header and meta and entry.get("order") == "time-first":
        _set_font(p.add_run(meta), font, meta_size, color=meta_color)
        p.add_run("\t")
        _set_font(p.add_run(header), font, title_size, bold=float(entry.get("titleWeight", 700)) >= 600, color=ink)
    elif header and meta:
        _set_font(p.add_run(header), font, title_size, bold=float(entry.get("titleWeight", 700)) >= 600, color=ink)
        p.add_run("\t")
        _set_font(p.add_run(meta), font, meta_size, color=meta_color)
    elif header:
        _set_font(p.add_run(header), font, title_size, bold=float(entry.get("titleWeight", 700)) >= 600, color=ink)
    elif meta:
        _set_font(p.add_run(meta), font, meta_size, color=meta_color)


def _bullet(doc, spec: dict, text: str) -> None:
    bullet = spec.get("bullet") or {}
    colors = spec.get("color") or {}
    font = _font_name(spec.get("family"))
    indent = float(bullet.get("indent", 3.2))
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = _mm(indent)
    p.paragraph_format.first_line_indent = _mm(-indent)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(float(bullet.get("space", 0.6)) * 2.83465)
    p.paragraph_format.line_spacing = float(bullet.get("line", 1.62))
    p.paragraph_format.tab_stops.add_tab_stop(_mm(indent), WD_TAB_ALIGNMENT.LEFT)
    glyph = bullet.get("glyph", "•")
    _set_font(p.add_run(glyph + "\t"), font, float(bullet.get("size", 9.2)),
              color=_color(colors.get("muted", "#867F72")))
    _set_font(p.add_run(text), font, float(bullet.get("size", 9.2)),
              color=_color(colors.get("soft", colors.get("ink", "#1A1917"))))


# ---------------------------------------------------------------- 入口

def build_docx(data: dict, photo: Path | None = None) -> tuple[bytes, str]:
    key, spec = _resolve(data)
    colors = spec.get("color") or {}
    page = spec.get("page") or {}
    family = spec.get("family", "sans")
    body_font = _font_name(family)
    para = spec.get("para") or {}

    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    side = float(page.get("side", 17))
    top = float(page.get("top", 13))
    section.top_margin = _mm(top)
    section.bottom_margin = _mm(top)
    section.left_margin = _mm(side)
    section.right_margin = _mm(side)
    content_w = 210 - 2 * side

    normal = doc.styles["Normal"]
    normal.font.name = body_font
    normal.font.size = Pt(float(para.get("size", 9.2)))
    normal.font.color.rgb = _color(colors.get("ink", "#1A1917"))
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = 1.0

    basics = data.get("basics", {})
    _header(doc, spec, basics, photo)

    visible_index = 0
    for sec in data.get("sections", []):
        if sec.get("hidden"):
            continue
        title = (sec.get("title") or "").strip()
        if not title:
            continue
        entries = sec.get("entries") or []
        has_entry = any(
            (str(e.get("header") or "").strip() or str(e.get("meta") or "").strip()
             or any(str(b).strip() for b in (e.get("bullets") or [])))
            for e in entries
        )
        body_exists = (sec.get("type") == "text" and (sec.get("text") or "").strip()) or (
            sec.get("type") == "entries" and has_entry
        )
        if not body_exists:
            continue
        visible_index += 1
        _section_heading(doc, spec, title, visible_index, content_w)

        if sec.get("type") == "text":
            for raw in (sec.get("text") or "").splitlines():
                if not raw.strip():
                    continue
                q = doc.add_paragraph()
                q.paragraph_format.line_spacing = float(para.get("line", 1.7))
                q.paragraph_format.space_after = Pt(1)
                _set_font(q.add_run(strip_bullet(raw)), body_font,
                          float(para.get("size", 9.2)),
                          color=_color(colors.get("soft", colors.get("ink", "#1A1917"))))
            continue

        for entry in entries:
            header = (entry.get("header") or "").strip()
            meta = (entry.get("meta") or "").strip()
            bullets = [strip_bullet(b) for b in (entry.get("bullets") or []) if str(b).strip()]
            bullets = [b for b in bullets if b]
            if not header and not meta and not bullets:
                continue
            if header or meta:
                _entry_head(doc, spec, header, meta, content_w)
            if bullets and (header or meta):
                gap = Pt(float((spec.get("entry") or {}).get("gap", 1.4)) * 2.83465)
                doc.paragraphs[-1].paragraph_format.space_after = gap
            for bullet in (entry.get("bullets") or []):
                if not isinstance(bullet, str) or not bullet.strip():
                    continue
                _bullet(doc, spec, strip_bullet(bullet))

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue(), _safe_filename((basics.get("name") or "简历").strip())
