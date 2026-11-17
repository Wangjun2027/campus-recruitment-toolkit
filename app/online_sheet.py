# -*- coding: utf-8 -*-
r"""网申填写（data.online）的标准表格模板：导出与导入共用同一份字段契约。

模板一旦被填过再导回，表头和字段顺序就是对外契约，不能随手改：改了就说明模板版本变了。
本模块把「表结构 + 字段类型 + 必填 + 枚举 + 日期/数字格式 + 校验规则」集中定义在下面的
常量与 `field_spec()`，导出按它生成，导入按它校验，测试也按它断言——三处不各写一份。

模板结构（工作表顺序固定）：

1. 基本信息   字段ID | 字段 | 类型 | 必填 | 值 | 填写说明
2. 经历模块   模块ID | 模块 | 条目 | 字段ID | 字段 | 类型 | 必填 | 值
3. 示例       填写位置 | 模块ID | 条目 | 字段ID | 字段 | 示例值 | 说明
4. 字段说明   填写位置 | 模块ID | 字段ID | 字段 | 类型 | 必填 | 枚举/格式 | 示例 | 校验规则
5. 说明       项 | 内容（含模板ID、模板版本；导入时先读它认版本）

导入顺序：先认工作表与表头（含顺序）→ 再认模板ID/版本 → 最后逐行校验取值。
结构不对直接停，不逐行报错；数据问题按「工作表 + 行号 + 字段 + 原因」列清楚，有错不写库。

为什么选 xlsx 而不是 CSV / JSON：
- CSV：Windows 上 Excel 默认按 ANSI 打开无 BOM 的 CSV，中文乱码；18 位身份证号会被转成
  科学记数法；「要点」里的换行会把一行撑成两行。
- JSON：要手写引号和转义，错一个字符整份文件就解析失败，也没法在表格里逐项填。
- xlsx：整列可预设文本格式，字段清单固定，枚举字段能挂下拉校验，填错当场拦住。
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
TEMPLATE_VERSION = 2
TEMPLATE_NAME = "网申填写标准模板"

SHEET_BASIC = "基本信息"
SHEET_MODULE = "经历模块"
SHEET_SAMPLE = "示例"
SHEET_FIELDS = "字段说明"
SHEET_HELP = "说明"
SHEET_ORDER = (SHEET_BASIC, SHEET_MODULE, SHEET_SAMPLE, SHEET_FIELDS, SHEET_HELP)

BASIC_HEADERS = ("字段ID", "字段", "类型", "必填", "值", "填写说明")
MODULE_HEADERS = ("模块ID", "模块", "条目", "字段ID", "字段", "类型", "必填", "值")
SAMPLE_HEADERS = ("填写位置", "模块ID", "条目", "字段ID", "字段", "示例值", "说明")
FIELDS_HEADERS = ("填写位置", "模块ID", "字段ID", "字段", "类型", "必填", "枚举/格式", "示例", "校验规则")
HELP_HEADERS = ("项", "内容")

WIDTH_BASIC = (24, 18, 8, 7, 44, 30)
WIDTH_MODULE = (24, 16, 6, 22, 16, 8, 7, 44)
WIDTH_SAMPLE = (10, 22, 6, 22, 16, 30, 34)
WIDTH_FIELDS = (10, 22, 22, 16, 8, 7, 46, 22, 40)
WIDTH_HELP = (12, 96)

TYPE_TEXT = "文本"
TYPE_ENUM = "枚举"
TYPE_DATE = "日期"
TYPE_NUMBER = "数字"

# 必填只覆盖「没有它网申基本提交不了」的基础字段；模块里的经历一律选填。
# 导入建的是合并补丁，空单元格表示「不修改」，所以缺必填只提醒、不拦；替换模式下才会升级为错误。
REQUIRED_BASIC = (("name", "姓名"), ("phone_number", "电话"), ("email", "邮箱"), ("ID_number", "身份证号"))

EXTRA_ENTRIES = 2       # 每个模块多留两条空条目，直接往下填，不用自己复制行
MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 3000         # 行数上限，防手滑粘进几万行把服务拖死
MAX_ERRORS = 60         # 返回给界面的错误条数上限，超出只报总数
MAX_WARNINGS = 30

HEADER_FILL = PatternFill("solid", fgColor="1E5B4F")
HEADER_FONT = Font(name="微软雅黑", size=10, bold=True, color="F6F3EA")
BODY_FONT = Font(name="微软雅黑", size=10)
HINT_FONT = Font(name="微软雅黑", size=9, color="6B7280")
ZEBRA_FILL = PatternFill("solid", fgColor="F7F4EC")
THIN = Side(style="thin", color="CEC3AB")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

_DATE_RE = re.compile(r"^(\d{4})[-/.年](\d{1,2})(?:[-/.月](\d{1,2})日?)?$")
_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_ID_RE = re.compile(r"^(?:\d{15}|\d{17}[\dXx])$")

# 示例值：常见字段给真实写法，其余按类型给占位；示例表与字段说明共用
EXAMPLES = {
    "name": "张明", "english_name": "Zhang Ming", "phone_number": "13800000000",
    "email": "zhangming@example.com", "ID_number": "430102200201011234",
    "date_of_birth": "2003-05-18", "school": "长沙理工大学", "major": "交通运输",
    "degree": "本科", "start_time": "2022-09", "end_time": "2026-06",
    "company": "中国建筑第五工程局", "position": "工程技术岗", "city": "长沙",
    "expected_city": "长沙", "intended_position": "工程技术岗",
    "expected_salary": "8000", "current_salary": "6000",
    "self_evaluation": "熟悉交通规划与 GIS 分析，做过三个路网优化项目。",
    "certificate_name": "大学英语六级证书", "language": "英语", "level": "六级",
}
_TYPE_EXAMPLE = {TYPE_TEXT: "示例文本", TYPE_DATE: "2026-09", TYPE_NUMBER: "8000"}


class SheetError(ValueError):
    """文件读不了或远超大小上限，接口层转 400；表结构/数据问题走 errors 列表。"""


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
    """校验规则的人话说明，导出到「字段说明」表。"""
    kind = field_type(field)
    key = field.get("key") or ""
    if kind == TYPE_ENUM:
        return "只能取候选值之一（导入时逐字比对，含全角/半角差异）"
    if kind == TYPE_DATE:
        return "YYYY-MM 或 YYYY-MM-DD，须为真实日期；2026/9、2026.09、2026年9月 会被规范"
    if kind == TYPE_NUMBER:
        return "只填数字，不带单位；可含小数，千分位逗号会被去掉"
    if key == "phone_number":
        return "数字，常见 11 位手机号；含字母或位数异常会被提示"
    if key == "email":
        return "形如 name@example.com"
    if key == "ID_number":
        return "15 或 18 位，18 位末位可为 X；科学记数法会被判错"
    return "自由文本，保留换行，首尾空白会被去掉"


def field_example(field: dict) -> str:
    key = field.get("key") or ""
    if key in EXAMPLES:
        return EXAMPLES[key]
    if field_type(field) == TYPE_ENUM:
        return (field.get("options") or [""])[0]
    return _TYPE_EXAMPLE.get(field_type(field), "")


def field_format(field: dict) -> str:
    """「枚举/格式」列的取值：枚举列候选值，日期/数字写格式，文本留空。"""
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
    """基本信息表「填写说明」列的短提示。"""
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
    """基础字段按 schema 顺序，去重保序：同一个字段ID只能出现一次，否则导入会互相覆盖。"""
    seen: set[str] = set()
    fields: list[dict] = []
    for field in schema.get("basic") or []:
        key = (field.get("key") or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        fields.append(field)
    return fields


# ---------------------------------------------------------------- 单元格工具

def _text(value) -> str:
    """单元格 → 字符串。整数型 float 不带 .0，避免 13800000000.0 这种写法回写。"""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    text = str(value).replace("\u00a0", " ").strip()
    return re.sub(r"[ \t]+", " ", text)


def normalize_date(text: str) -> tuple[str, str]:
    """返回 (规范值, 错误)。月精度保留到月，日精度保留到日。"""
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


# ---------------------------------------------------------------- 样式

def _style_header(ws, headers, widths) -> None:
    ws.append(list(headers))
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
    ws.row_dimensions[1].height = 26
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    ws.freeze_panes = "A2"


def _style_body(ws, from_row: int, cols: int, text_cols, int_cols=()) -> None:
    for index, row in enumerate(ws.iter_rows(min_row=from_row, max_row=ws.max_row, max_col=cols)):
        for cell in row:
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = Alignment(vertical="top", wrap_text=cell.column in text_cols)
            if cell.column in text_cols:
                cell.number_format = "@"      # 文本格式：身份证号不会被转科学记数法
            elif cell.column in int_cols:
                cell.number_format = "0"
            if index % 2 == 1:
                cell.fill = ZEBRA_FILL


def _attach_validation(ws, cell, field: dict) -> None:
    """给枚举字段挂下拉校验。候选值带逗号/引号或总长超 255 就放弃，靠导入校验兜底。"""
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
    dv.add(cell)


# ---------------------------------------------------------------- 导出

def build_workbook(schema: dict, online: dict, meta: dict | None = None) -> bytes:
    """严格按模板生成 xlsx。空字段也保留，用户才知道哪些还没填。"""
    meta = meta or {}
    online = online if isinstance(online, dict) else {}
    basic_values = online.get("basic") if isinstance(online.get("basic"), dict) else {}
    module_values = online.get("modules") if isinstance(online.get("modules"), dict) else {}
    basic_fields = ordered_basic(schema)

    wb = Workbook()

    # 1) 基本信息
    ws = wb.active
    ws.title = SHEET_BASIC
    _style_header(ws, BASIC_HEADERS, WIDTH_BASIC)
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
        _attach_validation(ws, ws.cell(row=row, column=5), field)
    _style_body(ws, 2, len(BASIC_HEADERS), (5,))

    # 2) 经历模块
    ws2 = wb.create_sheet(SHEET_MODULE)
    _style_header(ws2, MODULE_HEADERS, WIDTH_MODULE)
    for module in schema.get("modules") or []:
        entries = module_values.get(module["key"])
        entries = [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
        count = len(entries) + EXTRA_ENTRIES
        for index in range(count):
            entry = entries[index] if index < len(entries) else {}
            for field in module.get("fields") or []:
                row = ws2.max_row + 1
                ws2.append([
                    module["key"],
                    module.get("chinese") or module["key"],
                    index + 1,
                    field["key"],
                    field.get("chinese") or field["key"],
                    field_type(field),
                    "选填",
                    _text(entry.get(field["key"])),
                ])
                _attach_validation(ws2, ws2.cell(row=row, column=8), field)
    _style_body(ws2, 2, len(MODULE_HEADERS), (8,), int_cols=(3,))

    # 3) 示例：只作示范，导入时整张表忽略
    ws3 = wb.create_sheet(SHEET_SAMPLE)
    _style_header(ws3, SAMPLE_HEADERS, WIDTH_SAMPLE)
    for row in _sample_rows(schema):
        ws3.append(list(row))
    _style_body(ws3, 2, len(SAMPLE_HEADERS), (6,), int_cols=(3,))

    # 4) 字段说明：完整契约，导出与导入都以它为准
    ws4 = wb.create_sheet(SHEET_FIELDS)
    _style_header(ws4, FIELDS_HEADERS, WIDTH_FIELDS)
    for field in basic_fields:
        ws4.append(["基本信息", "", field["key"], field.get("chinese") or field["key"],
                    field_type(field), "必填" if is_required_basic(field["key"]) else "选填",
                    field_format(field), field_example(field), field_rule(field)])
    for module in schema.get("modules") or []:
        for field in module.get("fields") or []:
            ws4.append(["经历模块", module["key"], field["key"], field.get("chinese") or field["key"],
                        field_type(field), "选填", field_format(field),
                        field_example(field), field_rule(field)])
    _style_body(ws4, 2, len(FIELDS_HEADERS), ())

    # 5) 说明：模板ID/版本是导入时的第一道校验
    ws5 = wb.create_sheet(SHEET_HELP)
    _style_header(ws5, HELP_HEADERS, WIDTH_HELP)
    for item, content in _help_rows(meta, schema):
        ws5.append([item, content])
        ws5.cell(row=ws5.max_row, column=2).alignment = Alignment(vertical="top", wrap_text=True)
    _style_body(ws5, 2, len(HELP_HEADERS), (2,))

    bio = BytesIO()
    wb.save(bio)
    return bio.getvalue()


def _sample_rows(schema: dict) -> list[tuple]:
    rows: list[tuple] = [
        ("基本信息", "", "", "name", "姓名", EXAMPLES["name"], "与证件一致"),
        ("基本信息", "", "", "phone_number", "电话", EXAMPLES["phone_number"], "11 位手机号，文本格式"),
        ("基本信息", "", "", "email", "邮箱", EXAMPLES["email"], "含 @ 与域名"),
        ("基本信息", "", "", "date_of_birth", "出生日期", EXAMPLES["date_of_birth"], "日期：YYYY-MM-DD"),
        ("基本信息", "", "", "gender", "性别", "男", "枚举：只能从下拉选"),
    ]
    by_key = {m["key"]: m for m in schema.get("modules") or []}
    education = by_key.get("education_background")
    if education:
        for key in ("school", "major", "degree", "start_time", "end_time"):
            field = next((f for f in education.get("fields") or [] if f["key"] == key), None)
            if not field:
                continue
            rows.append(("经历模块", education["key"], 1, key, field.get("chinese") or key,
                         field_example(field), "同一模块内条目号从 1 开始，同一条记录用同一个号"))
    rows.append(("经历模块", "self_evaluation", 1, "self_evaluation", "自我描述",
                 EXAMPLES["self_evaluation"], "长文本可换行；换行不会被当成新记录"))
    return rows


def _help_rows(meta: dict, schema: dict) -> list[tuple[str, str]]:
    basic_count = len(ordered_basic(schema))
    module_count = len(schema.get("modules") or [])
    return [
        ("模板ID", TEMPLATE_ID),
        ("模板版本", str(TEMPLATE_VERSION)),
        ("模板名称", TEMPLATE_NAME),
        ("生成时间", datetime.now().strftime("%Y-%m-%d %H:%M")),
        ("简历", meta.get("name") or ""),
        ("简历ID", meta.get("resume_id") or ""),
        ("表结构",
         f"{SHEET_BASIC}（{basic_count} 个基础字段）/ {SHEET_MODULE}（{module_count} 个模块）/ "
         f"{SHEET_SAMPLE}（示例）/ {SHEET_FIELDS}（字段契约）/ {SHEET_HELP}（本表）"),
        ("怎么填", "只改「值」列。字段ID、字段、类型、必填、填写说明、模块ID、条目都不要改；"
                   "不要删列、不要改工作表名、不要调整表头顺序。"),
        ("枚举字段", "只能填「字段说明」里列出的候选值；有下拉的直接选。"),
        ("日期字段", "YYYY-MM 或 YYYY-MM-DD，须为真实日期；2026/9、2026.09、2026年9月 会被规范成 2026-09。"),
        ("数字字段", "只填数字，不带单位；可含小数，千分位逗号会去掉。"),
        ("模块条目", "同一模块内「条目」从 1 开始连续编号；一条记录的所有字段用同一个条目号。"),
        ("空单元格", "合并模式下表示「不修改」并保留原值；替换模式下表示「清空」。"),
        ("导入校验", "先校验工作表、表头顺序、模板ID与版本，再逐行校验字段ID、类型、枚举、日期、数字、"
                    "重复与必填；有任何错误都不会写入。"),
        ("错误处理", "导入时会弹出核对窗口，按「工作表 + 行号 + 字段 + 原因」逐条列出；修改后重新导入。"),
        ("重复数据", "同一字段/同一条目同一字段出现两次：值相同只提醒并保留第一行，值不同直接报错。"),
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
        "basic": {},
        "modules": {},
    }


def _headers(ws) -> list[str]:
    row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
    names = [_text(v) for v in row]
    while names and not names[-1]:
        names.pop()
    return names


def _check_headers(ws, expected, sheet: str, errors: _Issues) -> bool:
    actual = _headers(ws)
    want = list(expected)
    if actual == want:
        return True
    missing = [name for name in want if name not in actual]
    extra = [name for name in actual if name not in want]
    if missing:
        errors.add(sheet, 1, "表头", "缺少列：" + "、".join(missing) + "；应为：" + " | ".join(want))
    elif extra:
        errors.add(sheet, 1, "表头", "多出模板外的列：" + "、".join(extra) + "；应为：" + " | ".join(want))
    else:
        errors.add(sheet, 1, "表头", "列顺序被调整；应为：" + " | ".join(want))
    return False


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
    help_rows = _read_help(wb)
    file_id = help_rows.get("模板ID", "")
    file_version = help_rows.get("模板版本", "") or help_rows.get("版本", "")
    template.update(file_id=file_id, file_version=file_version)
    if not file_id:
        errors.add(SHEET_HELP, "-", "模板ID", "「说明」里没有模板ID；请重新导出模板，不要手工拼表")
        return False
    if file_id != TEMPLATE_ID:
        errors.add(SHEET_HELP, "-", "模板ID", f"这不是本工作台的网申模板（识别到 {file_id}）")
        return False
    if not file_version:
        errors.add(SHEET_HELP, "-", "模板版本", "「说明」里没有模板版本；请重新导出模板")
        return False
    if file_version != str(TEMPLATE_VERSION):
        errors.add(SHEET_HELP, "-", "模板版本",
                   f"模板版本是 {file_version}，当前需要 {TEMPLATE_VERSION}；请重新导出模板再填")
        return False
    return True


def _legacy_hint(wb) -> str:
    """旧版（v1）工作表名是「模块」、说明里写的是 online-v1，单独给一句人话。"""
    if SHEET_MODULE not in wb.sheetnames and "模块" in wb.sheetnames:
        return "检测到旧版模板（工作表「模块」）。请在工作台重新导出模板后再填。"
    return ""


# ---------------------------------------------------------------- 导入：数据

def _check_value(field: dict, value: str) -> tuple[str, str, str]:
    """返回 (规范值, 错误, 提醒)。错误非空表示这行不能用。"""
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
        warn = "" if value in (fixed, fixed.replace("-0", "-")) else f"已规范为 {fixed}"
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


def parse_workbook(raw: bytes, schema: dict) -> dict:
    """读回 xlsx：先校验结构与模板版本，再逐行校验数据。

    结构不通过直接返回 errors（不再逐行扫）；数据问题收集到 errors，有错时调用方不应写库。
    `示例` / `字段说明` 两张表只作参考，导入时忽略。
    """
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

    missing_sheets = [name for name in (SHEET_BASIC, SHEET_MODULE) if name not in wb.sheetnames]
    if missing_sheets:
        legacy = _legacy_hint(wb)
        detail = "缺少工作表：" + "、".join(missing_sheets) + "。请用工作台导出的模板，不要改工作表名。"
        errors.add("工作簿", "-", "工作表", legacy or detail)
        return _empty_result(template, errors, warnings)

    if not _check_template(wb, errors, template):
        return _empty_result(template, errors, warnings)

    ws_basic, ws_module = wb[SHEET_BASIC], wb[SHEET_MODULE]
    if not _check_headers(ws_basic, BASIC_HEADERS, SHEET_BASIC, errors):
        return _empty_result(template, errors, warnings)
    if not _check_headers(ws_module, MODULE_HEADERS, SHEET_MODULE, errors):
        return _empty_result(template, errors, warnings)

    basic_fields = ordered_basic(schema)
    known_basic = {f["key"]: f for f in basic_fields}
    modules_schema = {m["key"]: m for m in schema.get("modules") or []}

    stats = {"basic_rows": 0, "basic_filled": 0, "basic_blank": 0,
             "module_rows": 0, "module_filled": 0, "ignored": 0, "duplicated": 0}

    # ---- 基本信息
    parsed_basic: dict[str, str] = {}
    seen_basic: dict[str, tuple[int, str]] = {}
    idx = {name: position for position, name in enumerate(BASIC_HEADERS)}
    for number, row in enumerate(ws_basic.iter_rows(min_row=2, values_only=True), start=2):
        if stats["basic_rows"] >= MAX_ROWS:
            warnings.append(f"{SHEET_BASIC} 超过 {MAX_ROWS} 行，后面的行没有读取")
            break
        if not row or not any(_text(v) for v in row):
            continue
        key = _text(row[idx["字段ID"]])
        value = _text(row[idx["值"]])
        stats["basic_rows"] += 1
        if not key:
            if value:
                errors.add(SHEET_BASIC, number, "字段ID", "填了值但没有字段ID，不知道要写进哪个字段")
            continue
        field = known_basic.get(key)
        if not field:
            errors.add(SHEET_BASIC, number, key, "字段ID 不在模板里，可能改过字段ID或用了旧模板")
            continue
        if not value:
            stats["basic_blank"] += 1
            continue
        fixed, err, warn = _check_value(field, value)
        if err:
            errors.add(SHEET_BASIC, number, key, err)
            continue
        if warn and len(warnings) < MAX_WARNINGS:
            warnings.append(f"{SHEET_BASIC} 第 {number} 行 {key}：{warn}")
        first = seen_basic.get(key)
        if first:
            stats["duplicated"] += 1
            if first[1] != fixed:
                errors.add(SHEET_BASIC, number, key,
                           f"该字段重复且值不同（第 {first[0]} 行是「{first[1]}」），请只保留一行")
            elif len(warnings) < MAX_WARNINGS:
                warnings.append(f"{SHEET_BASIC} 第 {number} 行与第 {first[0]} 行重复，已保留第一行")
            continue
        seen_basic[key] = (number, fixed)
        parsed_basic[key] = fixed
        stats["basic_filled"] += 1

    # ---- 经历模块
    idx2 = {name: position for position, name in enumerate(MODULE_HEADERS)}
    groups: dict[tuple[str, int], dict[str, str]] = {}
    seen_cell: dict[tuple[str, int, str], tuple[int, str]] = {}
    for number, row in enumerate(ws_module.iter_rows(min_row=2, values_only=True), start=2):
        if stats["module_rows"] >= MAX_ROWS:
            warnings.append(f"{SHEET_MODULE} 超过 {MAX_ROWS} 行，后面的行没有读取")
            break
        if not row or not any(_text(v) for v in row):
            continue
        mkey = _text(row[idx2["模块ID"]])
        fkey = _text(row[idx2["字段ID"]])
        value = _text(row[idx2["值"]])
        stats["module_rows"] += 1
        if not mkey:
            if value or fkey:
                errors.add(SHEET_MODULE, number, "模块ID", "填了字段或值但没有模块ID")
            continue
        module = modules_schema.get(mkey)
        if not module:
            errors.add(SHEET_MODULE, number, mkey, "模块ID 不在模板里，可能改过或用了旧模板")
            continue
        field = next((f for f in module.get("fields") or [] if f.get("key") == fkey), None)
        if not fkey or not field:
            errors.add(SHEET_MODULE, number, fkey or "字段ID", "该模块下没有这个字段ID")
            continue
        entry_text = _text(row[idx2["条目"]])
        if not entry_text:
            if value:
                errors.add(SHEET_MODULE, number, fkey, "填了值但没有条目号；同一模块内从 1 开始编号")
            continue
        if not re.fullmatch(r"\d+", entry_text) or int(entry_text) < 1:
            errors.add(SHEET_MODULE, number, "条目", f"条目号必须是正整数（现在是「{entry_text}」）")
            continue
        entry = int(entry_text)
        if not value:
            continue
        fixed, err, warn = _check_value(field, value)
        if err:
            errors.add(SHEET_MODULE, number, f"{mkey}/{entry}/{fkey}", err)
            continue
        if warn and len(warnings) < MAX_WARNINGS:
            warnings.append(f"{SHEET_MODULE} 第 {number} 行 {fkey}：{warn}")
        cell_key = (mkey, entry, fkey)
        first = seen_cell.get(cell_key)
        if first:
            stats["duplicated"] += 1
            if first[1] != fixed:
                errors.add(SHEET_MODULE, number, f"{mkey}/{entry}/{fkey}",
                           f"同一条目的同一字段重复且值不同（第 {first[0]} 行），请只保留一行")
            elif len(warnings) < MAX_WARNINGS:
                warnings.append(f"{SHEET_MODULE} 第 {number} 行与第 {first[0]} 行重复，已保留第一行")
            continue
        seen_cell[cell_key] = (number, fixed)
        groups.setdefault((mkey, entry), {})[fkey] = fixed
        stats["module_filled"] += 1

    modules: dict[str, list[dict]] = {}
    for module in schema.get("modules") or []:
        items = []
        for (mkey, entry), values in sorted(groups.items(), key=lambda item: (item[0][0], item[0][1])):
            if mkey == module["key"]:
                items.append({"__entry": entry, **values})
        if items:
            modules[module["key"]] = items
            # 整条记录重复：很少见，但复制粘贴一整块时会发生
            seen_content: dict[tuple, int] = {}
            for item in items:
                content = tuple(sorted((k, v) for k, v in item.items() if k != "__entry" and v))
                if not content:
                    continue
                if content in seen_content:
                    warnings.append(f"{module['chinese']} 第 {seen_content[content]} 条与第 {item['__entry']} 条"
                                    f"内容完全相同，可能是重复数据")
                else:
                    seen_content[content] = item["__entry"]

    missing_required = [label for key, label in REQUIRED_BASIC if not parsed_basic.get(key)]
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
        "basic": parsed_basic,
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
                entry = target[index]
                entry.update(fields)
            diff["entries"] += 1
            diff["fields"] += len(fields)

    # 清掉没有任何内容的空条目，避免来回导入堆出空行
    for key, items in list(new["modules"].items()):
        new["modules"][key] = [e for e in items if any(_text(v) for v in e.values())]

    if notes:
        diff["notes"] = notes
    return new, diff
