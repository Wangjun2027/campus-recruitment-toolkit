# -*- coding: utf-8 -*-
r"""网申填写（data.online）的标准表格模板：导出与导入共用同一份字段契约。

模板版本 3 起改成「一个模块一张工作表」，与网申填写弹窗左侧的模块列表一一对应：

    基本信息 | 求职意向 | 教育经历 | 实习经历 | 工作经历 | … | 自我描述 | 字段说明 | 说明

- 基本信息：一行一个字段，`字段ID | 字段 | 类型 | 必填 | 值 | 填写说明`；
- 模块表：一行一条经历。第 1 行是中文表头（导入按列序校验），第 2 行起填数据。
  `条目` 是这条经历的序号，同一模块内从 1 开始；
- 字段说明：全量字段契约（工作表 / 字段ID / 字段 / 类型 / 必填 / 枚举或格式 / 示例 / 校验规则）；
- 说明：模板ID、版本、填写与导入规则。

导入顺序：先认模板ID与版本 → 再认每张表的表头 → 最后逐行校验取值。
结构不对直接停；数据问题按「工作表 + 行号 + 字段 + 原因」列清楚，有错不写库。

为什么选 xlsx 而不是 CSV / JSON：CSV 在 Windows 上中文乱码、身份证会变科学记数法、
换行会把一行撑成两行；JSON 没法在表格里逐项填。xlsx 能预设文本格式，枚举字段可挂下拉。
"""
from __future__ import annotations

import re
from datetime import datetime
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

TEMPLATE_ID = "resume-workbench.online-form"
TEMPLATE_VERSION = 3
TEMPLATE_NAME = "网申填写标准模板"

SHEET_BASIC = "基本信息"
SHEET_FIELDS = "字段说明"
SHEET_HELP = "说明"
ENTRY_HEADER = "条目"

BASIC_HEADERS = ("字段ID", "字段", "类型", "必填", "值", "填写说明")
FIELDS_HEADERS = ("工作表", "字段ID", "字段", "类型", "必填", "枚举/格式", "示例", "校验规则")
HELP_HEADERS = ("项", "内容")

WIDTH_BASIC = (24, 18, 8, 7, 42, 30)
WIDTH_FIELDS = (20, 24, 16, 8, 6, 34, 22, 40)
WIDTH_HELP = (12, 104)

TYPE_TEXT = "文本"
TYPE_ENUM = "枚举"
TYPE_DATE = "日期"
TYPE_NUMBER = "数字"

REQUIRED_BASIC = (("name", "姓名"), ("phone_number", "电话"), ("email", "邮箱"), ("ID_number", "身份证号"))

EXTRA_ENTRIES = 2       # 每个模块多留两条空行，直接往下填
MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 3000
MAX_ERRORS = 60
MAX_WARNINGS = 30

HEADER_FILL = PatternFill("solid", fgColor="1E5B4F")
HEADER_FONT = Font(name="微软雅黑", size=10, bold=True, color="F6F3EA")
BODY_FONT = Font(name="微软雅黑", size=10)
ZEBRA_FILL = PatternFill("solid", fgColor="F7F4EC")
THIN = Side(style="thin", color="CEC3AB")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

_DATE_RE = re.compile(r"^(\d{4})[-/.年](\d{1,2})(?:[-/.月](\d{1,2})日?)?$")
_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_ID_RE = re.compile(r"^(?:\d{15}|\d{17}[\dXx])$")

EXAMPLES = {
    "name": "张明", "english_name": "Zhang Ming", "phone_number": "13800000000",
    "email": "zhangming@example.com", "ID_number": "430102200201011234",
    "date_of_birth": "2003-05-18", "school": "长沙理工大学", "major": "交通运输",
    "degree": "本科", "start_time": "2022-09", "end_time": "2026-06",
    "company": "中国建筑第五工程局", "position": "工程技术岗", "city": "长沙",
    "expected_city": "长沙", "intended_position": "工程技术岗",
    "expected_salary": "8000", "current_salary": "6000",
    "self_evaluation": "熟悉交通规划与 GIS 分析，做过三个路网优化项目。",
    "certification_name": "大学英语六级证书", "language_type": "英语", "score": "512",
}
_TYPE_EXAMPLE = {TYPE_TEXT: "示例文本", TYPE_DATE: "2026-09", TYPE_NUMBER: "8000"}
_LONG_KEYS = ("description", "content", "duties", "course", "evaluation", "reason", "requirement")


class SheetError(ValueError):
    """文件读不了或超出大小上限，接口层转 400；表结构/数据问题走 errors 列表。"""


# ---------------------------------------------------------------- 字段契约

def field_type(field: dict) -> str:
    strategy = (field.get("strategy") or "").strip()
    if strategy == "drop_down_box" and field.get("options"):
        return TYPE_ENUM
    if strategy == "time":
        return TYPE_DATE
    if strategy == "unit_input":
        return TYPE_NUMBER
    return TYPE_TEXT


def field_rule(field: dict) -> str:
    kind = field_type(field)
    key = field.get("key") or ""
    if kind == TYPE_ENUM:
        return "只能取候选值之一（逐字比对，含全角/半角差异）"
    if kind == TYPE_DATE:
        return "YYYY-MM 或 YYYY-MM-DD，须为真实日期；2026/9、2026.09、2026年9月 会被规范"
    if kind == TYPE_NUMBER:
        return "只填数字，不带单位；可含小数，千分位逗号会被去掉"
    if key == "phone_number":
        return "数字，常见 11 位手机号；含字母报错，位数异常提醒"
    if key == "email":
        return "形如 name@example.com"
    if key == "ID_number":
        return "15 或 18 位，18 位末位可为 X；科学记数法判错"
    return "自由文本，保留换行，首尾空白去掉"


def field_example(field: dict) -> str:
    key = field.get("key") or ""
    if key in EXAMPLES:
        return EXAMPLES[key]
    if field_type(field) == TYPE_ENUM:
        return (field.get("options") or [""])[0]
    return _TYPE_EXAMPLE.get(field_type(field), "")


def field_format(field: dict) -> str:
    kind = field_type(field)
    if kind == TYPE_ENUM:
        options = [str(o) for o in field.get("options") or []]
        shown = "、".join(options[:12])
        return shown + (f" 等 {len(options)} 项" if len(options) > 12 else "")
    if kind == TYPE_DATE:
        return "YYYY-MM / YYYY-MM-DD"
    if kind == TYPE_NUMBER:
        return "数字，不带单位"
    return ""


def field_hint(field: dict) -> str:
    kind = field_type(field)
    if kind == TYPE_ENUM:
        return f"下拉选择（{len(field.get('options') or [])} 项）"
    if kind == TYPE_DATE:
        return "YYYY-MM / YYYY-MM-DD"
    if kind == TYPE_NUMBER:
        return "只填数字，不带单位"
    key = field.get("key") or ""
    if key == "phone_number":
        return "11 位手机号"
    if key == "email":
        return "name@example.com"
    if key == "ID_number":
        return "15 或 18 位"
    return ""


def is_required_basic(key: str) -> bool:
    return any(key == item[0] for item in REQUIRED_BASIC)


def ordered_basic(schema: dict) -> list[dict]:
    """基础字段按 schema 顺序去重：同一个字段ID只能出现一次，否则导入会互相覆盖。"""
    seen: set[str] = set()
    fields: list[dict] = []
    for field in schema.get("basic") or []:
        key = (field.get("key") or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        fields.append(field)
    return fields


def module_sheet_name(module: dict) -> str:
    """模块 → 工作表名。Excel 不允许 \\ / ? * [ ] :，换全角；最长 31 字符。"""
    name = (module.get("chinese") or module.get("key") or "").strip()
    for bad, good in (("/", "／"), ("\\", "＼"), ("?", "？"), ("*", "＊"),
                      ("[", "［"), ("]", "］"), (":", "：")):
        name = name.replace(bad, good)
    return (name or module.get("key") or "模块")[:31]


# ---------------------------------------------------------------- 单元格工具

def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    text = str(value).replace("\u00a0", " ").strip()
    return re.sub(r"[ \t]+", " ", text)


def normalize_date(text: str) -> tuple[str, str]:
    raw = (text or "").strip()
    match = _DATE_RE.match(raw)
    if not match:
        return "", "日期格式应为 YYYY-MM 或 YYYY-MM-DD"
    year, month = int(match.group(1)), int(match.group(2))
    day = int(match.group(3)) if match.group(3) else 0
    try:
        datetime(year, month, day or 1)
    except ValueError:
        return "", "日期不存在，请核对月份与天数"
    if day:
        return f"{year:04d}-{month:02d}-{day:02d}", ""
    return f"{year:04d}-{month:02d}", ""


def normalize_number(text: str) -> tuple[str, str]:
    cleaned = (text or "").replace(",", "").replace("，", "").replace(" ", "")
    if _NUMBER_RE.match(cleaned):
        return cleaned, ""
    return "", "只填数字，不带单位（如 8000 或 8000.50）"


def _field_width(field: dict) -> int:
    kind = field_type(field)
    key = field.get("key") or ""
    if kind == TYPE_DATE:
        return 12
    if kind == TYPE_NUMBER:
        return 10
    if kind == TYPE_ENUM:
        options = [str(o) for o in field.get("options") or []]
        return 14 if len(options) > 20 else 16
    if any(word in key for word in _LONG_KEYS):
        return 38
    if key in ("school", "company", "project_name", "organization_name", "journal_name",
               "certification_name", "patent_name", "training_name", "award_name"):
        return 24
    return 18


# ---------------------------------------------------------------- 样式

def _header_row(ws, headers, widths=None, height: int | None = None) -> None:
    ws.append(list(headers))
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
    # 不写死行高：长表头（证书名称（技能名称）这类）要让 Excel 自己按换行撑开，
    # 固定 28 会把第二行裁掉。只有短表头才给固定高度。
    if height:
        ws.row_dimensions[1].height = height
    if widths:
        for idx, width in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(idx)].width = width


def _style_body(ws, from_row: int, cols: int, text_cols, int_cols=(), zebra: bool = False) -> None:
    for index, row in enumerate(ws.iter_rows(min_row=from_row, max_row=ws.max_row, max_col=cols)):
        for cell in row:
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = Alignment(vertical="top", wrap_text=cell.column in text_cols)
            if cell.column in text_cols:
                cell.number_format = "@"
            elif cell.column in int_cols:
                cell.number_format = "0"
            if zebra and index % 2 == 1:
                cell.fill = ZEBRA_FILL


def _attach_list(ws, ref: str, field: dict) -> None:
    """给枚举列挂下拉。候选值带逗号/引号或总长超 255 就放弃，靠导入校验兜底。"""
    options = [str(o) for o in field.get("options") or [] if str(o)]
    if field_type(field) != TYPE_ENUM or not options:
        return
    if any("," in o or '"' in o for o in options):
        return
    joined = ",".join(options)
    if len(joined) > 245:
        return
    dv = DataValidation(type="list", formula1=f'"{joined}"', allow_blank=True)
    dv.showErrorMessage = True
    dv.errorTitle = "值不在候选列表"
    dv.error = "只能填「字段说明」里列出的候选值，请从下拉中选择。"
    dv.showInputMessage = True
    dv.promptTitle = "可选值"
    dv.prompt = "从下拉里选，或输入列表中的值。"
    ws.add_data_validation(dv)
    dv.add(ref)


# ---------------------------------------------------------------- 导出

def build_workbook(schema: dict, online: dict, meta: dict | None = None) -> bytes:
    """严格按模板生成 xlsx：一个模块一张表，一行一条经历。"""
    meta = meta or {}
    online = online if isinstance(online, dict) else {}
    basic_values = online.get("basic") if isinstance(online.get("basic"), dict) else {}
    module_values = online.get("modules") if isinstance(online.get("modules"), dict) else {}
    basic_fields = ordered_basic(schema)
    modules = schema.get("modules") or []

    wb = Workbook()

    # 1) 基本信息：一行一个字段
    ws = wb.active
    ws.title = SHEET_BASIC
    _header_row(ws, BASIC_HEADERS, WIDTH_BASIC, height=26)
    for field in basic_fields:
        key = field["key"]
        row = ws.max_row + 1
        ws.append([
            key,
            field.get("chinese") or key,
            field_type(field),
            "必填" if is_required_basic(key) else "选填",
            _text(basic_values.get(key)),
            field_hint(field),
        ])
        _attach_list(ws, f"E{row}", field)
    _style_body(ws, 2, len(BASIC_HEADERS), (5,))
    ws.freeze_panes = "A2"

    # 2) 每个模块一张表：一行一条经历
    for module in modules:
        fields = module.get("fields") or []
        entries = module_values.get(module["key"])
        entries = [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
        count = len(entries) + EXTRA_ENTRIES
        sheet = wb.create_sheet(module_sheet_name(module))
        headers = [ENTRY_HEADER] + [f.get("chinese") or f["key"] for f in fields]
        _header_row(sheet, headers)
        sheet.column_dimensions["A"].width = 6
        for idx, field in enumerate(fields, start=2):
            sheet.column_dimensions[get_column_letter(idx)].width = _field_width(field)
        for index in range(count):
            entry = entries[index] if index < len(entries) else {}
            sheet.append([index + 1] + [_text(entry.get(f["key"])) for f in fields])
        last_row = 1 + count
        for idx, field in enumerate(fields, start=2):
            letter = get_column_letter(idx)
            _attach_list(sheet, f"{letter}2:{letter}{last_row}", field)
        _style_body(sheet, 2, len(fields) + 1, tuple(range(2, len(fields) + 2)), int_cols=(1,), zebra=True)
        sheet.freeze_panes = "B2"

    # 3) 字段说明：列宽固定、全部换行，不再挤成一团
    ws_fields = wb.create_sheet(SHEET_FIELDS)
    _header_row(ws_fields, FIELDS_HEADERS, WIDTH_FIELDS, height=30)
    for field in basic_fields:
        ws_fields.append([SHEET_BASIC, field["key"], field.get("chinese") or field["key"],
                          field_type(field), "必填" if is_required_basic(field["key"]) else "选填",
                          field_format(field), field_example(field), field_rule(field)])
    for module in modules:
        name = module_sheet_name(module)
        for field in module.get("fields") or []:
            ws_fields.append([name, field["key"], field.get("chinese") or field["key"],
                              field_type(field), "选填", field_format(field),
                              field_example(field), field_rule(field)])
    for row in ws_fields.iter_rows(min_row=2, max_row=ws_fields.max_row, max_col=len(FIELDS_HEADERS)):
        for cell in row:
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    ws_fields.freeze_panes = "A2"

    # 4) 说明：模板ID/版本 + 填写与校验规则
    ws_help = wb.create_sheet(SHEET_HELP)
    _header_row(ws_help, HELP_HEADERS, WIDTH_HELP, height=24)
    for item, content in _help_rows(meta, schema):
        ws_help.append([item, content])
        ws_help.cell(row=ws_help.max_row, column=2).alignment = Alignment(vertical="top", wrap_text=True)
    _style_body(ws_help, 2, len(HELP_HEADERS), (2,))

    bio = BytesIO()
    wb.save(bio)
    return bio.getvalue()


def _help_rows(meta: dict, schema: dict) -> list[tuple[str, str]]:
    basic_count = len(ordered_basic(schema))
    modules = schema.get("modules") or []
    sheet_names = ["基本信息"] + [module_sheet_name(m) for m in modules] + [SHEET_FIELDS, SHEET_HELP]
    return [
        ("模板ID", TEMPLATE_ID),
        ("模板版本", str(TEMPLATE_VERSION)),
        ("模板名称", TEMPLATE_NAME),
        ("生成时间", datetime.now().strftime("%Y-%m-%d %H:%M")),
        ("简历", meta.get("name") or ""),
        ("简历ID", meta.get("resume_id") or ""),
        ("表结构", f"基本信息（{basic_count} 个字段）+ {len(modules)} 个经历模块（每个模块一张表，"
                  f"一行一条经历）+ 字段说明 + 本表"),
        ("工作表顺序", " / ".join(sheet_names)),
        ("怎么填", "每个模块表一行就是一条经历。第 1 行中文表头不要改、不要删，从第 2 行开始填；"
                   "「条目」是这条经历的序号，同一张表内从 1 开始连续编号。"),
        ("基本信息", "一行一个字段，只改「值」列；字段ID、字段、类型、必填不要改。"),
        ("枚举字段", "只能填「字段说明」里列出的候选值；有下拉的直接选。"),
        ("日期字段", "YYYY-MM 或 YYYY-MM-DD，须为真实日期；2026/9、2026.09、2026年9月 会被规范。"),
        ("数字字段", "只填数字，不带单位；可含小数，千分位逗号会去掉。"),
        ("空行", "整行为空会被跳过；只填了「条目」没填内容的行也会跳过。"),
        ("空单元格", "合并模式下表示「不修改」并保留原值；替换模式下表示「清空」。"),
        ("导入校验", "先校验工作表、每张表的表头、模板ID与版本，再逐行校验字段、"
                    "枚举、日期、数字、重复与必填；有任何错误都不会写入。"),
        ("错误处理", "导入时弹出核对窗口，按「工作表 + 行号 + 字段 + 原因」逐条列出；修改后重新导入。"),
        ("重复数据", "同一张表里条目号重复，或两条经历内容完全相同，都会被指出来。"),
        ("示例", "教育经历第 1 条：条目=1，开始时间=2022-09，结束时间=2026-06，"
                "学校=长沙理工大学，专业=交通运输；其余字段按「字段说明」的格式填。"),
        ("兼容", f"这是模板版本 {TEMPLATE_VERSION}；版本不一致的旧文件会被拒绝，请重新导出后再填。"),
    ]


# ---------------------------------------------------------------- 导入：结构

class _Issues:
    def __init__(self, limit: int = MAX_ERRORS):
        self.items: list[dict] = []
        self.count = 0
        self.limit = limit

    def add(self, sheet: str, row, field: str, message: str) -> None:
        self.count += 1
        if len(self.items) < self.limit:
            self.items.append({"sheet": sheet, "row": row, "field": field, "message": message})

    @property
    def ok(self) -> bool:
        return self.count == 0


def _empty_result(template: dict, errors: _Issues, warnings: list[str]) -> dict:
    return {
        "ok": False,
        "template": template,
        "errors": errors.items,
        "error_count": errors.count,
        "warnings": warnings,
        "stats": {"basic_rows": 0, "basic_filled": 0, "basic_blank": 0,
                  "module_rows": 0, "module_filled": 0,
                  "ignored": 0, "duplicated": 0},
        "missing_required": [],
        "missing_module_sheets": [],
        "basic": {},
        "modules": {},
    }


def _row_values(ws, row: int) -> list[str]:
    for item in ws.iter_rows(min_row=row, max_row=row, values_only=True):
        return [_text(v) for v in item]
    return []


def _read_help(wb) -> dict[str, str]:
    out: dict[str, str] = {}
    for row in wb[SHEET_HELP].iter_rows(min_row=2, values_only=True):
        if not row:
            continue
        key = _text(row[0])
        if key:
            out[key] = _text(row[1]) if len(row) > 1 else ""
    return out


def _check_template(wb, errors: _Issues, template: dict) -> bool:
    if SHEET_HELP not in wb.sheetnames:
        errors.add(SHEET_HELP, "-", "工作表", f"缺少「{SHEET_HELP}」工作表，无法确认模板版本；请重新导出模板")
        return False
    rows = _read_help(wb)
    file_id = rows.get("模板ID", "")
    file_version = rows.get("模板版本", "")
    template.update(file_id=file_id, file_version=file_version)
    if not file_id:
        errors.add(SHEET_HELP, "-", "模板ID", "「说明」里没有模板ID；请重新导出模板，不要手工拼表")
        return False
    if file_id != TEMPLATE_ID:
        errors.add(SHEET_HELP, "-", "模板ID", f"这不是本工作台的网申模板（识别到 {file_id}）")
        return False
    if not file_version:
        errors.add(SHEET_HELP, "-", "版本", "「说明」里没有模板版本；请重新导出模板")
        return False
    if file_version != str(TEMPLATE_VERSION):
        errors.add(SHEET_HELP, "-", "版本",
                   f"模板版本是 {file_version}，当前需要 {TEMPLATE_VERSION}；请重新导出模板再填")
        return False
    return True


# ---------------------------------------------------------------- 导入：数据

def _check_value(field: dict, value: str) -> tuple[str, str, str]:
    """返回 (规范值, 错误, 提醒)。错误非空表示这格不能用。"""
    kind = field_type(field)
    key = field.get("key") or ""
    if kind == TYPE_ENUM:
        options = [str(o) for o in field.get("options") or []]
        if value not in options:
            shown = "、".join(options[:8]) + (f" 等 {len(options)} 项" if len(options) > 8 else "")
            return "", f"不在候选值内（{shown}）", ""
        return value, "", ""
    if kind == TYPE_DATE:
        fixed, err = normalize_date(value)
        if err:
            return "", err, ""
        warn = "" if value == fixed else f"已规范为 {fixed}"
        return fixed, "", warn
    if kind == TYPE_NUMBER:
        fixed, err = normalize_number(value)
        if err:
            return "", err, ""
        return fixed, "", ""
    if key == "email" and value and not _EMAIL_RE.match(value):
        return "", "邮箱格式不对（应形如 name@example.com）", ""
    if key == "phone_number" and value:
        if re.search(r"[^\d\-+ ]", value):
            return "", "电话只能是数字，不要带文字或括号", ""
        digits = re.sub(r"\D", "", value)
        if len(digits) not in (11, 13):
            return value, "", f"电话是 {len(digits)} 位数字，常见为 11 位，请核对"
        return value, "", ""
    if key == "ID_number" and value:
        if "E+" in value.upper():
            return "", "身份证号被 Excel 转成了科学记数法，请把该列设为文本格式后重填", ""
        if not _ID_RE.match(value):
            return "", "身份证号应为 15 或 18 位（18 位末位可为 X）", ""
        return value.upper(), "", ""
    return value, "", ""


def _parse_basic(ws, schema, errors: _Issues, warnings: list[str], stats: dict) -> dict[str, str]:
    raw_header = _row_values(ws, 1)
    extra = [name for name in raw_header[len(BASIC_HEADERS):] if name]
    if extra:
        errors.add(SHEET_BASIC, 1, "表头", "多出模板外的列：" + "、".join(extra)
                   + "；应为：" + " | ".join(BASIC_HEADERS))
        return {}
    header = raw_header[:len(BASIC_HEADERS)]
    if header != list(BASIC_HEADERS):
        missing = [name for name in BASIC_HEADERS if name not in header]
        if missing:
            errors.add(SHEET_BASIC, 1, "表头", "缺少列：" + "、".join(missing)
                       + "；应为：" + " | ".join(BASIC_HEADERS))
        else:
            errors.add(SHEET_BASIC, 1, "表头", "列顺序被调整；应为：" + " | ".join(BASIC_HEADERS))
        return {}
    fields = {f["key"]: f for f in ordered_basic(schema)}
    parsed: dict[str, str] = {}
    seen: dict[str, tuple[int, str]] = {}
    for number, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if stats["basic_rows"] >= MAX_ROWS:
            warnings.append(f"{SHEET_BASIC} 超过 {MAX_ROWS} 行，后面的行没有读取")
            break
        if not row or not any(_text(v) for v in row):
            continue
        raw_value = row[4] if len(row) > 4 else ""
        key, value = _text(row[0]), _text(raw_value)
        stats["basic_rows"] += 1
        if not key:
            if value:
                errors.add(SHEET_BASIC, number, "字段ID", "填了值但没有字段ID，不知道要写进哪个字段")
            continue
        field = fields.get(key)
        if not field:
            errors.add(SHEET_BASIC, number, key, "字段ID 不在模板里，可能改过字段ID或用了旧模板")
            continue
        if not value:
            stats["basic_blank"] += 1
            continue
        if key == "ID_number" and isinstance(raw_value, (int, float)) and not isinstance(raw_value, bool):
            errors.add(SHEET_BASIC, number, key,
                       "身份证号被 Excel 存成了数字，18 位会丢精度（末几位被舍入）；"
                       "请把该列设为文本格式后重新填写")
            continue
        fixed, err, warn = _check_value(field, value)
        if err:
            errors.add(SHEET_BASIC, number, key, err)
            continue
        if warn and len(warnings) < MAX_WARNINGS:
            warnings.append(f"{SHEET_BASIC} 第 {number} 行 {key}：{warn}")
        first = seen.get(key)
        if first:
            stats["duplicated"] += 1
            if first[1] != fixed:
                errors.add(SHEET_BASIC, number, key,
                           f"该字段重复且值不同（第 {first[0]} 行是「{first[1]}」），请只保留一行")
            elif len(warnings) < MAX_WARNINGS:
                warnings.append(f"{SHEET_BASIC} 第 {number} 行与第 {first[0]} 行重复，已保留第一行")
            continue
        seen[key] = (number, fixed)
        parsed[key] = fixed
        stats["basic_filled"] += 1
    return parsed


def _parse_module(ws, module: dict, errors: _Issues, warnings: list[str], stats: dict) -> list[dict]:
    fields = module.get("fields") or []
    sheet = module_sheet_name(module)
    expected = [ENTRY_HEADER] + [f.get("chinese") or f["key"] for f in fields]
    raw_header = _row_values(ws, 1)
    extra = [name for name in raw_header[len(expected):] if name]
    if extra:
        errors.add(sheet, 1, "表头", "多出模板外的列：" + "、".join(extra)
                   + "；应为：" + " | ".join(expected))
        return []
    header = raw_header[:len(expected)]
    if header != expected:
        errors.add(sheet, 1, "表头", "表头被改动；应为：" + " | ".join(expected))
        return []
    items: list[dict] = []
    seen_entry: dict[int, int] = {}
    seen_content: dict[tuple, int] = {}
    for number, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if stats["module_rows"] >= MAX_ROWS:
            warnings.append(f"{sheet} 超过 {MAX_ROWS} 行，后面的行没有读取")
            break
        if not row or not any(_text(v) for v in row):
            continue
        raw_values = list(row)
        values = [_text(v) for v in raw_values]
        entry_text = values[0]
        filled = values[1:len(fields) + 1]
        raw_filled = raw_values[1:len(fields) + 1]
        stats["module_rows"] += 1
        if not entry_text:
            if any(filled):
                errors.add(sheet, number, ENTRY_HEADER, "填了内容但没有条目号；同一张表内从 1 开始编号")
            continue
        if not re.fullmatch(r"\d+", entry_text) or int(entry_text) < 1:
            errors.add(sheet, number, ENTRY_HEADER, f"条目号必须是正整数（现在是「{entry_text}」）")
            continue
        entry = int(entry_text)
        values_map: dict[str, str] = {}
        for idx, field in enumerate(fields):
            raw = filled[idx] if idx < len(filled) else ""
            if not raw:
                continue
            raw_cell = raw_filled[idx] if idx < len(raw_filled) else ""
            if field.get("key") == "ID_number" and isinstance(raw_cell, (int, float)) \
                    and not isinstance(raw_cell, bool):
                errors.add(sheet, number, field.get("chinese") or "ID_number",
                           "身份证号被 Excel 存成了数字，18 位会丢精度（末几位被舍入）；"
                           "请把该列设为文本格式后重新填写")
                continue
            fixed, err, warn = _check_value(field, raw)
            if err:
                errors.add(sheet, number, field.get("chinese") or field["key"], err)
                continue
            if warn and len(warnings) < MAX_WARNINGS:
                warnings.append(f"{sheet} 第 {number} 行 {field.get('chinese') or field['key']}：{warn}")
            values_map[field["key"]] = fixed
            stats["module_filled"] += 1
        if not values_map:
            continue
        if entry in seen_entry:
            errors.add(sheet, number, ENTRY_HEADER,
                       f"条目号 {entry} 重复（第 {seen_entry[entry]} 行已用过）；一行就是一条经历")
            continue
        seen_entry[entry] = number
        content = tuple(sorted(values_map.items()))
        if content in seen_content:
            warnings.append(f"{sheet} 第 {number} 行与第 {seen_content[content]} 行内容完全相同，可能是重复数据")
        else:
            seen_content[content] = number
        items.append({"__entry": entry, **values_map})
    items.sort(key=lambda item: item["__entry"])
    return items


def parse_workbook(raw: bytes, schema: dict) -> dict:
    """读回 xlsx：先校验模板版本与每张表的表头，再逐行校验。"""
    if not raw:
        raise SheetError("文件是空的")
    if len(raw) > MAX_BYTES:
        raise SheetError(f"文件超过 {MAX_BYTES // 1024 // 1024} MB，可能选错了文件")
    try:
        wb = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - openpyxl 抛的类型不统一
        raise SheetError("不是有效的 xlsx 文件。.xls 或改过扩展名的文件读不了，请用 .xlsx。") from exc

    errors = _Issues()
    warnings: list[str] = []
    template = {"id": TEMPLATE_ID, "version": TEMPLATE_VERSION, "file_id": "",
                "file_version": "", "sheets": list(wb.sheetnames)}

    if SHEET_BASIC not in wb.sheetnames:
        errors.add("工作簿", "-", "工作表",
                   "检测到旧版模板（没有「基本信息」工作表）。请在工作台重新导出模板后再填。")
        return _empty_result(template, errors, warnings)
    if not _check_template(wb, errors, template):
        return _empty_result(template, errors, warnings)

    stats = {"basic_rows": 0, "basic_filled": 0, "basic_blank": 0,
             "module_rows": 0, "module_filled": 0, "ignored": 0, "duplicated": 0}
    basic = _parse_basic(wb[SHEET_BASIC], schema, errors, warnings, stats)

    modules: dict[str, list[dict]] = {}
    missing_sheets: list[str] = []
    for module in schema.get("modules") or []:
        sheet_name = module_sheet_name(module)
        if sheet_name not in wb.sheetnames:
            missing_sheets.append(sheet_name)
            warnings.append(f"缺少工作表「{sheet_name}」，该模块按无数据处理；"
                            "替换模式下这些模块会被清空，请确认不是改了表名")
            continue
        items = _parse_module(wb[sheet_name], module, errors, warnings, stats)
        if items:
            modules[module["key"]] = items

    missing_required = [label for key, label in REQUIRED_BASIC if not basic.get(key)]
    if missing_required:
        warnings.append("必填项未填：" + "、".join(missing_required)
                        + "（合并模式下保留原有内容；替换模式下会清空，请确认）")

    return {
        "ok": errors.ok,
        "template": template,
        "errors": errors.items,
        "error_count": errors.count,
        "warnings": warnings,
        "stats": stats,
        "missing_required": missing_required,
        "missing_module_sheets": missing_sheets,
        "basic": basic,
        "modules": modules,
    }


# ---------------------------------------------------------------- 合并

def apply_to_online(existing: dict, parsed: dict, mode: str = "merge") -> tuple[dict, dict]:
    """把解析结果并进 data.online。

    merge（默认）：只写非空值，空单元格保留原内容，最不容易误删。
    replace：整份替换，文件里空着的字段会被清空。
    """
    if mode not in ("merge", "replace"):
        raise SheetError("mode 只能是 merge 或 replace")
    existing = existing if isinstance(existing, dict) else {}
    old_basic = existing.get("basic") if isinstance(existing.get("basic"), dict) else {}
    old_modules = existing.get("modules") if isinstance(existing.get("modules"), dict) else {}

    if mode == "replace":
        new: dict = {"basic": {}, "modules": {}}
    else:
        new = {
            "basic": {str(k): v for k, v in old_basic.items()},
            "modules": {
                str(k): [dict(e) for e in v if isinstance(e, dict)]
                for k, v in old_modules.items() if isinstance(v, list)
            },
        }

    diff = {"basic_new": 0, "basic_changed": 0, "basic_same": 0,
            "entries": 0, "fields": 0, "dropped": 0}
    notes: list[str] = []

    for key, value in (parsed.get("basic") or {}).items():
        old = _text(old_basic.get(key))
        if not old:
            diff["basic_new"] += 1
        elif old != value:
            diff["basic_changed"] += 1
        else:
            diff["basic_same"] += 1
        new["basic"][key] = value

    if mode == "replace":
        kept = set((parsed.get("basic") or {}).keys())
        diff["dropped"] = sum(1 for k, v in old_basic.items() if _text(v) and k not in kept)

    for mkey, items in (parsed.get("modules") or {}).items():
        target = new["modules"].setdefault(mkey, [])
        for item in items:
            fields = {k: v for k, v in item.items() if k != "__entry"}
            number = item.get("__entry")
            if number is None:
                target.append(fields)
                diff["entries"] += 1
                diff["fields"] += len(fields)
                continue
            index = number - 1
            if index >= len(target) + 20:
                target.append(fields)
                notes.append(f"{mkey} 的条目号 {number} 超出已有记录太多，已按新增追加")
            else:
                while len(target) <= index:
                    target.append({})
                target[index].update(fields)
            diff["entries"] += 1
            diff["fields"] += len(fields)

    # 清掉没有任何内容的空条目，避免来回导入堆出空行
    for key, items in list(new["modules"].items()):
        new["modules"][key] = [e for e in items if any(_text(v) for v in e.values())]

    if notes:
        diff["notes"] = notes
    return new, diff
