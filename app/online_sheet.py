# -*- coding: utf-8 -*-
r"""网申填写（data.online）的 Excel 导入导出。

字段清单来自 tata.schema_summary()，和「网申填写」弹窗同源，不另维护一份字段表。

为什么选 xlsx，而不是 CSV / JSON：
- CSV：Windows 上 Excel 默认按 ANSI 打开无 BOM 的 CSV，中文乱码；18 位身份证号
  和 11 位手机号会被自动转成科学记数法（3.4E+17），写回就还原不了；「要点」这类
  长文本里的换行还会把一行撑成两行。
- JSON：要手写引号和转义，错一个字符整份文件就解析失败，也没法在表格里逐项填。
- xlsx：整列可以预设文本格式，不存在编码问题；字段清单固定，能区分「没填」和
  「没有这个字段」；下拉字段还能带候选值校验，填错时 Excel 当场拦住。
"""
from __future__ import annotations

import re
from datetime import datetime
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

SHEET_BASIC = "基本信息"
SHEET_MODULE = "模块"
SHEET_HELP = "说明"
SHEET_VERSION = "online-v1"

BASIC_HEADERS = ("字段ID", "字段", "值", "填法")
MODULE_HEADERS = ("模块ID", "模块", "条目", "字段ID", "字段", "值")
WIDTH_BASIC = (26, 16, 48, 26)
WIDTH_MODULE = (24, 14, 7, 24, 16, 48)

EXTRA_ENTRIES = 2       # 每个模块多留两条空条目，用户直接往下填，不用自己复制行
MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 3000         # 行数上限，防手滑粘进几万行把服务拖死

HINTS = {
    "time": "日期，如 2026-09 或 2026-09-01",
    "unit_input": "只填数字，不带单位",
    "drop_down_box": "从下拉里选",
}

HEADER_FILL = PatternFill("solid", fgColor="1E5B4F")
HEADER_FONT = Font(name="微软雅黑", size=10, bold=True, color="F6F3EA")
BODY_FONT = Font(name="微软雅黑", size=10)
HINT_FONT = Font(name="微软雅黑", size=9, color="6B7280")
THIN = Side(style="thin", color="CEC3AB")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


class SheetError(ValueError):
    """文件结构不对，抛给接口层转成 400，文案直接给用户看。"""


# ---------------------------------------------------------------- helpers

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


def _int(text: str) -> int | None:
    """条目号转整数；空、非数字、非正数一律当成「没编号」。"""
    text = _text(text)
    if not text:
        return None
    try:
        number = int(float(text))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _style_header(ws, headers, widths) -> None:
    ws.append(list(headers))
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = BORDER
    ws.row_dimensions[1].height = 24
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    ws.freeze_panes = "A2"


def _style_body(ws, from_row: int, cols, text_cols) -> None:
    for row in ws.iter_rows(min_row=from_row, max_row=ws.max_row, max_col=len(cols)):
        for cell in row:
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = Alignment(vertical="top", wrap_text=cell.column in text_cols)
            if cell.column in text_cols:
                cell.number_format = "@"      # 文本格式：身份证号不会被转科学记数法


def _validate(ws, cell, options) -> None:
    """给下拉字段挂候选值校验。列表里带逗号或引号、或总长超 255 就放弃校验。"""
    options = [str(o) for o in options or [] if str(o)]
    if not options:
        return
    if any("," in o or '"' in o for o in options):
        return          # 候选值本身带逗号/引号，Excel 的列表会被切错，宁可不加校验
    joined = ",".join(options)
    if len(joined) > 245:
        return
    dv = DataValidation(type="list", formula1=f'"{joined}"', allow_blank=True)
    dv.showErrorMessage = True
    dv.errorTitle = "值不在候选列表"
    dv.error = "塔塔网申只接受下拉里的值，请从列表中选择。"
    dv.showInputMessage = True
    dv.promptTitle = "可选值"
    dv.prompt = "从下拉里选，或输入列表中的值。"
    ws.add_data_validation(dv)
    dv.add(cell)


# ---------------------------------------------------------------- 导出

def build_workbook(schema: dict, online: dict, meta: dict | None = None) -> bytes:
    """按塔塔字段清单生成 xlsx。空字段也保留，用户才知道哪些还没填。"""
    meta = meta or {}
    online = online if isinstance(online, dict) else {}
    basic_values = online.get("basic") if isinstance(online.get("basic"), dict) else {}
    module_values = online.get("modules") if isinstance(online.get("modules"), dict) else {}

    wb = Workbook()

    ws = wb.active
    ws.title = SHEET_BASIC
    _style_header(ws, BASIC_HEADERS, WIDTH_BASIC)
    for field in schema.get("basic") or []:
        key = field["key"]
        row = ws.max_row + 1
        ws.append([key, field.get("chinese") or key, _text(basic_values.get(key)),
                   HINTS.get(field.get("strategy") or "", "")])
        ws.cell(row=row, column=4).font = HINT_FONT
        _validate(ws, ws.cell(row=row, column=3), field.get("options"))
    _style_body(ws, 2, BASIC_HEADERS, (3,))

    ws2 = wb.create_sheet(SHEET_MODULE)
    _style_header(ws2, MODULE_HEADERS, WIDTH_MODULE)
    for module in schema.get("modules") or []:
        entries = module_values.get(module["key"])
        entries = [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
        count = max(len(entries), 0) + EXTRA_ENTRIES
        for index in range(count):
            entry = entries[index] if index < len(entries) else {}
            for field in module.get("fields") or []:
                row = ws2.max_row + 1
                ws2.append([
                    module["key"], module.get("chinese") or module["key"], index + 1,
                    field["key"], field.get("chinese") or field["key"],
                    _text(entry.get(field["key"])),
                ])
                _validate(ws2, ws2.cell(row=row, column=6), field.get("options"))
    _style_body(ws2, 2, MODULE_HEADERS, (6,))

    help_ws = wb.create_sheet(SHEET_HELP)
    help_ws.append(["项", "内容"])
    for cell in help_ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.border = BORDER
    help_ws.column_dimensions["A"].width = 16
    help_ws.column_dimensions["B"].width = 96
    lines = [
        ("版本", SHEET_VERSION),
        ("生成时间", datetime.now().strftime("%Y-%m-%d %H:%M")),
        ("简历", meta.get("name") or ""),
        ("简历ID", meta.get("resume_id") or ""),
        ("怎么填", "只改「值」这一列。字段ID、字段、模块ID、模块、条目不要改，也不要删列。"),
        ("基本信息", "51 个基础字段全部列出，空着就是没填；下拉字段请从列表里选。"),
        ("模块", "15 个经历模块，每个模块预留了 2 条空条目；要加条就把整块字段填上，"
                 "并把「条目」写成一个新数字。"),
        ("导回方式", "在「网申填写」弹窗点「导入 Excel」，确认后写入；默认合并，"
                 "空单元格不会清空原有内容。"),
        ("注意", "如果身份证号显示成 3.4E+17，说明这列被 Excel 转成了数字格式："
                 "选中整列 → 设置单元格格式 → 文本，再重新填一次。"),
    ]
    for item, content in lines:
        help_ws.append([item, content])
        cell = help_ws.cell(row=help_ws.max_row, column=2)
        cell.alignment = Alignment(vertical="top", wrap_text=True)
        cell.font = BODY_FONT
        help_ws.cell(row=help_ws.max_row, column=1).font = BODY_FONT

    bio = BytesIO()
    wb.save(bio)
    return bio.getvalue()


# ---------------------------------------------------------------- 导入

def _sheet(wb, name: str):
    if name not in wb.sheetnames:
        raise SheetError(f"缺少「{name}」工作表。请用工作台导出的模板填写，不要改工作表名。")
    return wb[name]


def _columns(ws, required) -> dict:
    header = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
    index = {}
    for position, value in enumerate(header):
        name = _text(value)
        if name:
            index[name] = position
    missing = [name for name in required if name not in index]
    if missing:
        raise SheetError("表头被改动，缺少列：" + "、".join(missing) + "。请重新导出模板再填。")
    return index


def parse_workbook(raw: bytes, schema: dict) -> dict:
    """读回 xlsx。只认字段ID 和值，未识别的行计入 ignored，不写库、不报错。"""
    if not raw:
        raise SheetError("文件是空的")
    if len(raw) > MAX_BYTES:
        raise SheetError(f"文件超过 {MAX_BYTES // 1024 // 1024} MB，可能选错了文件")
    try:
        wb = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - openpyxl 抛的类型不统一
        raise SheetError("不是有效的 xlsx 文件。.xls 或改过扩展名的文件读不了，请用 .xlsx。") from exc

    known_basic = {f["key"]: f for f in schema.get("basic") or []}
    known_module = {
        m["key"]: {f["key"] for f in m.get("fields") or []}
        for m in schema.get("modules") or []
    }

    stats = {
        "basic_rows": 0, "basic_filled": 0, "basic_blank": 0,
        "module_rows": 0, "module_filled": 0,
        "ignored": 0, "duplicated": 0,
        "unknown_basic": [], "unknown_module_fields": [],
    }
    warnings: list[str] = []

    ws = _sheet(wb, SHEET_BASIC)
    cols = _columns(ws, ("字段ID", "字段", "值"))
    parsed_basic: dict[str, str] = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        if stats["basic_rows"] >= MAX_ROWS:
            break
        if not row:
            continue
        key = _text(row[cols["字段ID"]])
        if not key:
            continue
        stats["basic_rows"] += 1
        if key not in known_basic:
            stats["ignored"] += 1
            if len(stats["unknown_basic"]) < 8 and key not in stats["unknown_basic"]:
                stats["unknown_basic"].append(key)
            continue
        value = _text(row[cols["值"]])
        if not value:
            stats["basic_blank"] += 1
            continue
        if key in parsed_basic:
            stats["duplicated"] += 1
        parsed_basic[key] = value
        stats["basic_filled"] += 1

    ws2 = _sheet(wb, SHEET_MODULE)
    cols2 = _columns(ws2, ("模块ID", "条目", "字段ID", "值"))
    groups: dict[tuple[str, int | None], dict[str, str]] = {}
    loose_order: list[tuple[str, int | None]] = []
    for row in ws2.iter_rows(min_row=2, values_only=True):
        if stats["module_rows"] >= MAX_ROWS:
            break
        if not row:
            continue
        mkey = _text(row[cols2["模块ID"]])
        if not mkey:
            continue
        stats["module_rows"] += 1
        fkey = _text(row[cols2["字段ID"]])
        if mkey not in known_module or fkey not in known_module[mkey]:
            stats["ignored"] += 1
            label = f"{mkey}/{fkey}"
            if len(stats["unknown_module_fields"]) < 8 and label not in stats["unknown_module_fields"]:
                stats["unknown_module_fields"].append(label)
            continue
        value = _text(row[cols2["值"]])
        if not value:
            continue
        entry = _int(row[cols2["条目"]])
        if _text(row[cols2["条目"]]) and entry is None:
            entry = None      # 写了但解析不出数字，按新增条目处理，并在下面提示
            if "条目号不是数字，已按新增条目处理" not in warnings:
                warnings.append("有条目的「条目」列不是数字，这些行按新增条目处理")
        slot = (mkey, entry)
        if slot not in groups:
            groups[slot] = {}
            if entry is None:
                loose_order.append(slot)
        if fkey in groups[slot]:
            stats["duplicated"] += 1
        groups[slot][fkey] = value
        stats["module_filled"] += 1

    modules: dict[str, list[dict]] = {}
    for module in schema.get("modules") or []:
        numbered, loose = [], []
        for slot, values in groups.items():
            if slot[0] != module["key"]:
                continue
            if slot[1] is None:
                loose.append((loose_order.index(slot), values))
            else:
                numbered.append((slot[1], values))
        numbered.sort(key=lambda item: item[0])
        ordered = [{"__entry": number, **values} for number, values in numbered]
        ordered += [{"__entry": None, **values} for _, values in sorted(loose, key=lambda x: x[0])]
        if ordered:
            modules[module["key"]] = ordered

    version = ""
    if SHEET_HELP in wb.sheetnames:
        for row in wb[SHEET_HELP].iter_rows(values_only=True):
            if row and _text(row[0]) == "版本":
                version = _text(row[1]) if len(row) > 1 else ""
                break
    if version and version != SHEET_VERSION:
        warnings.append(f"文件模板版本是 {version}，当前是 {SHEET_VERSION}；"
                        "建议重新导出模板再填，旧文件的字段可能对不上")

    for key, label in (("ID_number", "身份证号"), ("phone_number", "手机号")):
        value = parsed_basic.get(key, "")
        if value and "E+" in value.upper():
            warnings.append(f"{label}像是被 Excel 转成了科学记数法（{value}）。"
                            "把该列设为文本格式后重新填写，否则会写错")
        elif key == "ID_number" and value and len(value) not in (15, 18):
            warnings.append(f"身份证号是 {len(value)} 位，常见为 18 位，请核对")
        elif key == "phone_number" and value:
            digits = re.sub(r"\D", "", value)
            if len(digits) not in (11, 13):
                warnings.append(f"手机号是 {len(digits)} 位数字，常见为 11 位，请核对")

    if stats["unknown_basic"]:
        warnings.append("未识别的字段ID：" + "、".join(stats["unknown_basic"]))
    if stats["unknown_module_fields"]:
        warnings.append("未识别的模块字段：" + "、".join(stats["unknown_module_fields"]))

    return {
        "basic": parsed_basic,
        "modules": modules,
        "stats": stats,
        "warnings": warnings,
        "version": version,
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
