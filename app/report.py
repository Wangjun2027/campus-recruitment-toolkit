r"""投递库导出 Excel：openpyxl 生成 xlsx，列与投递库页面一致。"""
from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEADERS = ("分类", "状态", "企业", "岗位", "学校", "日期", "时间", "地点", "备注", "链接", "加入时间")
WIDTHS = (9, 10, 28, 30, 16, 11, 9, 22, 30, 46, 19)

HEADER_FILL = PatternFill("solid", fgColor="1E5B4F")
HEADER_FONT = Font(name="微软雅黑", size=10, bold=True, color="F6F3EA")
BODY_FONT = Font(name="微软雅黑", size=10)
THIN = Side(style="thin", color="CEC3AB")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
KIND_FILLS = {
    "宣讲会": PatternFill("solid", fgColor="E7EFEA"),
    "非校内": PatternFill("solid", fgColor="FCF3E2"),
}


def applications_workbook(items: list[dict]) -> BytesIO:
    wb = Workbook()
    ws = wb.active
    ws.title = "投递库"
    ws.append(HEADERS)
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = BORDER
    ws.row_dimensions[1].height = 24

    for it in items:
        link = it.get("event_url") or it.get("job_url") or ""
        ws.append([
            it.get("kind") or "宣讲会",
            it.get("status") or "已投递",
            it.get("company") or "",
            it.get("title") or "",
            it.get("school") or "",
            it.get("date") or "",
            it.get("time") or "",
            it.get("loc") or "",
            it.get("note") or "",
            link,
            it.get("created_at") or "",
        ])
        row = ws[ws.max_row]
        for cell in row:
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = Alignment(vertical="center", wrap_text=cell.column in (4, 9, 10))
        kind_cell = row[0]
        fill = KIND_FILLS.get(kind_cell.value)
        if fill:
            kind_cell.fill = fill
        if link:
            row[9].hyperlink = link
            row[9].font = Font(name="微软雅黑", size=10, color="1E5B4F", underline="single")

    for idx, width in enumerate(WIDTHS, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio
