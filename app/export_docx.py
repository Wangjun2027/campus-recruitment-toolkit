"""导出 ATS 友好的单列 DOCX。不用表格、不用文本框，招聘系统能直接读到正文。

三套模板只改字体、字号、行距、标题样式和页边距，不改版式结构：
- classic 经典：微软雅黑标题 + 宋体正文，标题带绿色下划线
- modern 现代：全无衬线，标题编号 + 细灰线，名字更大
- compact 紧凑：宋体小字号、窄边距，适合把内容压到一页

照片只在名字旁边多一个无边框的两列布局，正文仍是单列。
"""
from __future__ import annotations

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

INK = RGBColor(0x1A, 0x19, 0x17)
MUTED = RGBColor(0x6B, 0x66, 0x5C)
ACCENT = RGBColor(0x1E, 0x5B, 0x4F)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

THEMES: dict[str, dict] = {
    "wangsh": {
        "name_font": "微软雅黑", "name_size": 26, "name_bold": True,
        "meta_font": "微软雅黑", "meta_size": 9.5,
        "sec_font": "微软雅黑", "sec_size": 10, "sec_color": WHITE, "heading": "bar",
        "body_font": "微软雅黑", "body_size": 9.5, "line": 1.35,
        "sec_before": 12, "sec_after": 5,
        "margin_top": 1.5, "margin_side": 1.8,
        "photo_height": 4.2,
    },
    "classic": {
        "name_font": "微软雅黑", "name_size": 19, "name_bold": True,
        "meta_font": "微软雅黑", "meta_size": 9.5,
        "sec_font": "微软雅黑", "sec_size": 11.5, "sec_color": ACCENT, "heading": "rule",
        "body_font": "宋体", "body_size": 10.5, "line": 1.25,
        "sec_before": 10, "sec_after": 4,
        "margin_top": 1.8, "margin_side": 2.1,
    },
    "modern": {
        "name_font": "微软雅黑", "name_size": 22, "name_bold": True,
        "meta_font": "微软雅黑", "meta_size": 9,
        "sec_font": "微软雅黑", "sec_size": 9, "sec_color": INK, "heading": "caps",
        "body_font": "微软雅黑", "body_size": 9.5, "line": 1.32,
        "sec_before": 13, "sec_after": 5,
        "margin_top": 1.5, "margin_side": 1.9,
    },
    "compact": {
        "name_font": "宋体", "name_size": 16, "name_bold": True,
        "meta_font": "宋体", "meta_size": 8.5,
        "sec_font": "宋体", "sec_size": 10.5, "sec_color": INK, "heading": "plain",
        "body_font": "宋体", "body_size": 9.5, "line": 1.12,
        "sec_before": 7, "sec_after": 2,
        "margin_top": 1.2, "margin_side": 1.6,
    },
}


def _theme(data: dict) -> tuple[str, dict]:
    key = data.get("design") if isinstance(data.get("design"), str) else "wangsh"
    if key not in THEMES:
        key = "wangsh"
    return key, THEMES[key]


def _set_font(run, name: str, size: float, bold: bool = False, color: RGBColor = INK) -> None:
    run.font.name = name
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)


def _letter_spacing(run, twips: int) -> None:
    rpr = run._element.get_or_add_rPr()
    el = OxmlElement("w:spacing")
    el.set(qn("w:val"), str(twips))
    rpr.append(el)


def _bottom_border(paragraph, color: str = "1E5B4F", sz: str = "6") -> None:
    ppr = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), sz)
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color)
    borders.append(bottom)
    ppr.append(borders)


def _shade(paragraph, color: str = "414141") -> None:
    ppr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color)
    ppr.append(shd)


def _safe_filename(name: str) -> str:
    name = re.sub(r"[\\/:*?\"<>|]", "_", name or "简历").strip() or "简历"
    return f"{name}_{datetime.now().strftime('%Y%m%d')}.docx"


def _photo_size(path: Path, theme: dict) -> dict:
    """证件照按竖版给高度，横图改按宽度限制，避免撑破右侧单元格。"""
    try:
        img = DocxImage.from_file(str(path))
        ratio = img.px_width / img.px_height if img.px_height else 0.75
    except Exception:  # noqa: BLE001
        ratio = 0.75
    if ratio >= 0.95:
        return {"width": Cm(3.2)}
    return {"height": Cm(theme.get("photo_height", 2.9))}


def _wangsh_rows(basics: dict) -> list[list[tuple[str, str]]]:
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


def _header_lines(theme_key: str, basics: dict) -> list[str]:
    lines: list[str] = []
    if theme_key == "wangsh":
        return lines
    else:
        meta = " · ".join([x for x in (basics.get("headline"), basics.get("phone"), basics.get("email"), basics.get("city")) if x])
        if meta:
            lines.append(meta)
        if basics.get("links"):
            lines.append(" / ".join(basics["links"]))
    intent = " · ".join([x for x in (basics.get("intent_role"), basics.get("intent_city"),
                                      basics.get("intent_available"), basics.get("intent_salary")) if x])
    if intent:
        lines.append("求职意向：" + intent)
    if basics.get("show_extra"):
        extra = []
        for key, label in (
            ("gender", "性别"), ("birth", "出生"), ("ethnicity", "民族"), ("political", "政治面貌"),
            ("native_place", "籍贯"), ("household", "户籍"), ("marital", "婚姻"), ("health", "健康"),
            ("specialty", "特长"),
        ):
            if basics.get(key):
                extra.append(f"{label}：{basics[key]}")
        if extra:
            lines.append("    ".join(extra))
    return lines


def _header(doc, theme: dict, theme_key: str, basics: dict, photo: Path | None) -> None:
    name = (basics.get("name") or "姓名").strip()
    if theme_key == "wangsh":
        rows = _wangsh_rows(basics)
    else:
        rows = [[(None, line)] for line in _header_lines(theme_key, basics)]

    def fill(paragraphs) -> None:
        p = paragraphs[0]
        p.paragraph_format.space_after = Pt(4)
        _set_font(p.add_run(name), theme["name_font"], theme["name_size"], bold=theme["name_bold"])
        for i, row in enumerate(rows):
            q = paragraphs[i + 1] if len(paragraphs) > i + 1 else p.add_paragraph()
            q.paragraph_format.space_after = Pt(2 if i < len(rows) - 1 else 8)
            q.paragraph_format.line_spacing = 1.45
            for j, (label, value) in enumerate(row):
                if j:
                    _set_font(q.add_run("  ·  "), theme["meta_font"], theme["meta_size"],
                              color=RGBColor(0xB7, 0xAF, 0x9F))
                if label:
                    _set_font(q.add_run(label + "  "), theme["meta_font"], theme["meta_size"] - 0.5,
                              color=MUTED)
                    _set_font(q.add_run(value), theme["meta_font"], theme["meta_size"],
                              color=RGBColor(0x26, 0x24, 0x1F))
                else:
                    _set_font(q.add_run(value), theme["meta_font"], theme["meta_size"], color=MUTED)

    if photo is None:
        paras = [doc.add_paragraph()] + [doc.add_paragraph() for _ in rows]
        fill(paras)
        return

    table = doc.add_table(rows=1, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    table.autofit = False
    text_w = 13.0 if theme_key == "wangsh" else 13.4
    photo_w = 21 - 2 * theme["margin_side"] - text_w
    table.columns[0].width = Cm(text_w)
    table.columns[1].width = Cm(photo_w)
    left, right = table.rows[0].cells
    left.width = Cm(text_w)
    right.width = Cm(photo_w)
    fill([left.paragraphs[0]] + [left.add_paragraph() for _ in rows])
    photo_p = right.paragraphs[0]
    photo_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    photo_p.add_run().add_picture(str(photo), **_photo_size(photo, theme))


def _section_heading(doc, theme: dict, title: str, index: int) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(theme["sec_before"])
    p.paragraph_format.space_after = Pt(theme["sec_after"])
    p.paragraph_format.keep_with_next = True
    if theme["heading"] == "caps":
        num = p.add_run(f"{index:02d}  ")
        _set_font(num, "Consolas", theme["sec_size"], bold=True, color=MUTED)
        run = p.add_run(title)
        _set_font(run, theme["sec_font"], theme["sec_size"], bold=True, color=theme["sec_color"])
        _letter_spacing(run, 40)
        _bottom_border(p, color="B9B2A3", sz="4")
    elif theme["heading"] == "plain":
        run = p.add_run(title)
        _set_font(run, theme["sec_font"], theme["sec_size"], bold=True, color=theme["sec_color"])
    elif theme["heading"] == "bar":
        _shade(p, "414141")
        p.paragraph_format.left_indent = Cm(0.2)
        run = p.add_run("▍ " + title)
        _set_font(run, theme["sec_font"], theme["sec_size"], bold=True, color=WHITE)
    else:
        run = p.add_run(title)
        _set_font(run, theme["sec_font"], theme["sec_size"], bold=True, color=theme["sec_color"])
        _bottom_border(p)


def build_docx(data: dict, photo: Path | None = None) -> tuple[bytes, str]:
    theme_key, theme = _theme(data)
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.top_margin = Cm(theme["margin_top"])
    section.bottom_margin = Cm(theme["margin_top"])
    section.left_margin = Cm(theme["margin_side"])
    section.right_margin = Cm(theme["margin_side"])

    normal = doc.styles["Normal"]
    normal.font.name = theme["body_font"]
    normal.font.size = Pt(theme["body_size"])
    normal.font.color.rgb = INK

    basics = data.get("basics", {})
    _header(doc, theme, theme_key, basics, photo)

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
        _section_heading(doc, theme, title, visible_index)

        if sec.get("type") == "text":
            for raw in (sec.get("text") or "").splitlines():
                if raw.strip():
                    q = doc.add_paragraph()
                    q.paragraph_format.space_after = Pt(1)
                    q.paragraph_format.line_spacing = theme["line"]
                    _set_font(q.add_run(raw.strip()), theme["body_font"], theme["body_size"])
            continue

        for entry in sec.get("entries", []):
            header = (entry.get("header") or "").strip()
            meta = (entry.get("meta") or "").strip()
            bullets = [str(b).strip() for b in (entry.get("bullets") or []) if str(b).strip()]
            if not header and not meta and not bullets:
                continue
            if header or meta:
                q = doc.add_paragraph()
                q.paragraph_format.space_before = Pt(4)
                q.paragraph_format.space_after = Pt(1)
                q.paragraph_format.keep_with_next = True
                q.paragraph_format.tab_stops.add_tab_stop(Cm(21 - 2 * theme["margin_side"]), WD_TAB_ALIGNMENT.RIGHT)
                if theme_key == "wangsh":
                    if meta:
                        _set_font(q.add_run(meta), theme["name_font"], theme["body_size"], bold=True)
                    if header:
                        q.add_run("\t")
                        _set_font(q.add_run(header), theme["body_font"], theme["body_size"], bold=True)
                else:
                    if header:
                        _set_font(q.add_run(header), theme["name_font"], theme["body_size"], bold=True)
                    if meta:
                        q.add_run("\t")
                        _set_font(q.add_run(meta), theme["meta_font"], max(8, theme["body_size"] - 1.2), color=MUTED)
            for bullet in entry.get("bullets", []):
                if not isinstance(bullet, str) or not bullet.strip():
                    continue
                r = doc.add_paragraph()
                r.paragraph_format.left_indent = Cm(0.5)
                r.paragraph_format.first_line_indent = Cm(-0.3)
                r.paragraph_format.space_after = Pt(1)
                r.paragraph_format.line_spacing = theme["line"]
                _set_font(r.add_run("· " + bullet.strip()), theme["body_font"], theme["body_size"])

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue(), _safe_filename((basics.get("name") or "简历").strip())
