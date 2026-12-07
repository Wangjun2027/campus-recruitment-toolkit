# -*- coding: utf-8 -*-
"""网申 Excel 标准模板（v3：一个模块一张表）回归测试。

跑法：
    .venv\\Scripts\\python.exe scripts\\test_online_sheet.py

表头、工作表名、字段ID 一律从 app/online_sheet.py 的契约取，测试不另抄一份。
"""
from __future__ import annotations

import sys
from io import BytesIO
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))

from openpyxl import load_workbook  # noqa: E402

from app import online_sheet as sheet, tata  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def edit(raw: bytes, fn) -> bytes:
    wb = load_workbook(BytesIO(raw))
    fn(wb)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def sheet_of(schema: dict, module_key: str) -> str:
    module = next(m for m in schema["modules"] if m["key"] == module_key)
    return sheet.module_sheet_name(module)


SCHEMA: dict = {}


def col_of(ws, field_key: str) -> int:
    """模块表列序 = schema 字段顺序（A 列是条目），按工作表名找到对应模块。"""
    module = next((m for m in SCHEMA.get("modules") or []
                   if sheet.module_sheet_name(m) == ws.title), None)
    if module is None:
        raise AssertionError(f"没有对应模块的工作表 {ws.title}")
    keys = [f["key"] for f in module["fields"]]
    return keys.index(field_key) + 2


def basic_row(ws, field_key: str) -> int:
    for row in ws.iter_rows(min_row=2):
        if row[0].value == field_key:
            return row[0].row
    raise AssertionError(f"基本信息里没有 {field_key}")


SAMPLE = {
    "basic": {
        "name": "张明", "phone_number": "13800000000", "email": "zhangming@example.com",
        "ID_number": "430102200201011234", "gender": "男", "date_of_birth": "2003-05-18",
    },
    "modules": {
        "education_background": [
            {"school": "长沙理工大学", "major": "交通运输", "start_time": "2022-09", "end_time": "2026-06"},
            {"school": "长沙理工大学", "major": "交通运输", "degree": "硕士"},
        ],
        "self_evaluation": [{"self_evaluation": "熟悉交通规划，做过三个路网优化项目。"}],
    },
}


def main() -> int:
    schema = tata.schema_summary()
    SCHEMA.update(schema)
    fields = sheet.ordered_basic(schema)
    modules = schema.get("modules") or []
    raw = sheet.build_workbook(schema, SAMPLE, {"name": "张明", "resume_id": "test123"})
    print(f"[导出] {len(raw)} 字节 · 基础字段 {len(fields)} · 模块 {len(modules)}")

    # ---------------- 导出结构
    wb = load_workbook(BytesIO(raw))
    expected_sheets = ["基本信息"] + [sheet.module_sheet_name(m) for m in modules] + ["字段说明", "说明"]
    check("工作表与模块列表一一对应", wb.sheetnames == expected_sheets, str(wb.sheetnames))
    check("工作表数量 = 1 + 模块数 + 2", len(wb.sheetnames) == len(modules) + 3, str(len(wb.sheetnames)))
    check("模块表名合法（无 / \\ ? * [ ] :）",
          all(not set(name) & set('\\/?*[]:') for name in wb.sheetnames), str(wb.sheetnames))

    ws = wb["基本信息"]
    check("基本信息表头", [c.value for c in ws[1]] == list(sheet.BASIC_HEADERS))
    keys = [r[0].value for r in ws.iter_rows(min_row=2)]
    check("基础字段不重复且顺序与 schema 一致",
          keys == [f["key"] for f in fields] and len(keys) == len(set(keys)))
    check("值列是文本格式", ws["E2"].number_format == "@", ws["E2"].number_format)
    check("必填列只标四个",
          sorted(r[0].value for r in ws.iter_rows(min_row=2) if r[3].value == "必填")
          == sorted(k for k, _ in sheet.REQUIRED_BASIC))

    edu = wb[sheet_of(schema, "education_background")]
    edu_fields = next(m for m in modules if m["key"] == "education_background")["fields"]
    check("模块表第 1 行是中文表头",
          [c.value for c in edu[1]][:3] == ["条目", edu_fields[0]["chinese"], edu_fields[1]["chinese"]])
    check("模块表只有一行表头",
          edu["A1"].value == "条目" and edu["A2"].value == 1, f"{edu['A1'].value}/{edu['A2'].value}")
    check("模块表第 2 行起是数据",
          edu["A2"].value == 1 and edu["A3"].value == 2, f"{edu['A2'].value}/{edu['A3'].value}")
    check("模块表冻结表头与条目列", edu.freeze_panes == "B2", str(edu.freeze_panes))
    check("条目列整数格式", edu["A2"].number_format == "0", edu["A2"].number_format)
    check("模块值列是文本格式", edu.cell(row=2, column=2).number_format == "@",
          edu.cell(row=2, column=2).number_format)

    fields_ws = wb["字段说明"]
    check("字段说明表头", [c.value for c in fields_ws[1]] == list(sheet.FIELDS_HEADERS))
    check("字段说明覆盖全量字段",
          fields_ws.max_row - 1 == len(fields) + sum(len(m["fields"]) for m in modules),
          str(fields_ws.max_row - 1))
    check("字段说明启用自动换行", fields_ws["F2"].alignment.wrap_text is True)
    check("字段说明列宽够放校验规则", (fields_ws.column_dimensions["H"].width or 0) >= 36,
          str(fields_ws.column_dimensions["H"].width))

    help_rows = {str(r[0].value): str(r[1].value) for r in wb["说明"].iter_rows(min_row=2) if r[0].value}
    check("说明表写入模板ID", help_rows.get("模板ID") == sheet.TEMPLATE_ID)
    check("说明表写入模板版本 3", help_rows.get("模板版本") == str(sheet.TEMPLATE_VERSION))

    # ---------------- 往返
    parsed = sheet.parse_workbook(raw, schema)
    check("往返无错误", parsed["ok"] and parsed["error_count"] == 0, str(parsed["errors"][:3]))
    check("往返基础字段一致", all(parsed["basic"].get(k) == v for k, v in SAMPLE["basic"].items()),
          str(parsed["basic"]))
    edu_parsed = parsed["modules"].get("education_background") or []
    check("往返条目数一致", len(edu_parsed) == 2, str(edu_parsed))
    check("往返字段值一致",
          edu_parsed[0].get("school") == "长沙理工大学" and edu_parsed[0].get("start_time") == "2022-09",
          str(edu_parsed[0]))
    merged, diff = sheet.apply_to_online(SAMPLE, parsed, "merge")
    check("往返无新增无修改", diff["basic_new"] == 0 and diff["basic_changed"] == 0, str(diff))
    check("往返条目统计正确", diff["entries"] == 3, str(diff))

    # ---------------- 用户编辑：改值、清空、新增一条经历
    def patch(wb2) -> None:
        ws2 = wb2["基本信息"]
        ws2.cell(row=basic_row(ws2, "phone_number"), column=5).value = "13900001111"
        ws2.cell(row=basic_row(ws2, "gender"), column=5).value = None
        edu2 = wb2[sheet_of(schema, "education_background")]
        row = 4                                      # 第 2、3 行是已有两条，第 4 行是预留的第 3 条
        edu2.cell(row=row, column=1).value = 3
        edu2.cell(row=row, column=col_of(edu2, "school")).value = "中南大学"
        edu2.cell(row=row, column=col_of(edu2, "major")).value = "交通运输"

    parsed2 = sheet.parse_workbook(edit(raw, patch), schema)
    check("编辑后仍无错误", parsed2["ok"], str(parsed2["errors"][:3]))
    merged2, diff2 = sheet.apply_to_online(SAMPLE, parsed2, "merge")
    check("改值被识别", merged2["basic"]["phone_number"] == "13900001111", str(diff2))
    check("空单元格不覆盖原值", merged2["basic"].get("gender") == "男", str(merged2["basic"].get("gender")))
    check("新增经历按条目号落位", len(merged2["modules"]["education_background"]) == 3,
          str(merged2["modules"]["education_background"]))
    check("新增经历内容正确", merged2["modules"]["education_background"][2]["school"] == "中南大学")

    replaced, diff3 = sheet.apply_to_online(SAMPLE, parsed2, "replace")
    check("替换模式清空未填字段", replaced["basic"].get("gender") is None)
    check("替换模式统计被清空字段", diff3["dropped"] == 1, str(diff3))

    # ---------------- 结构错误
    def drop_basic(wb3) -> None:
        del wb3["基本信息"]

    p = sheet.parse_workbook(edit(raw, drop_basic), schema)
    check("缺基本信息被判错", not p["ok"] and "工作表" in p["errors"][0]["field"], str(p["errors"]))

    def swap_basic(wb3) -> None:
        ws3 = wb3["基本信息"]
        ws3["A1"].value, ws3["B1"].value = ws3["B1"].value, ws3["A1"].value

    p = sheet.parse_workbook(edit(raw, swap_basic), schema)
    check("基本信息表头顺序被改判错", not p["ok"] and "列顺序" in p["errors"][0]["message"], str(p["errors"]))

    def swap_module_header(wb3) -> None:
        wb3[sheet_of(schema, "education_background")].cell(row=1, column=2).value = "起始时间"

    p = sheet.parse_workbook(edit(raw, swap_module_header), schema)
    check("模块表中文表头被改判错", not p["ok"] and "表头被改动" in p["errors"][0]["message"], str(p["errors"]))

    def extra_column(wb3) -> None:
        edu3 = wb3[sheet_of(schema, "education_background")]
        edu3.cell(row=1, column=edu3.max_column + 1).value = "备注"

    p = sheet.parse_workbook(edit(raw, extra_column), schema)
    check("模块表多出模板外的列被判错",
          not p["ok"] and "多出" in p["errors"][0]["message"], str(p["errors"]))

    def drop_module_sheet(wb3) -> None:
        del wb3[sheet_of(schema, "education_background")]

    p = sheet.parse_workbook(edit(raw, drop_module_sheet), schema)
    check("缺模块表只提醒不拦", p["ok"] and any("缺少工作表" in w for w in p["warnings"]), str(p["warnings"]))
    check("缺模块表被标记出来", p.get("missing_module_sheets") == [sheet_of(schema, "education_background")],
          str(p.get("missing_module_sheets")))
    check("缺模块表提醒里点明替换模式会清空",
          any("替换模式" in w for w in p["warnings"]), str(p["warnings"]))

    def old_version(wb3) -> None:
        for row in wb3["说明"].iter_rows(min_row=2):
            if row[0].value == "模板版本":
                row[1].value = "2"

    p = sheet.parse_workbook(edit(raw, old_version), schema)
    check("旧版本被判错", not p["ok"] and "模板版本" in p["errors"][0]["message"], str(p["errors"]))

    def foreign(wb3) -> None:
        for row in wb3["说明"].iter_rows(min_row=2):
            if row[0].value == "模板ID":
                row[1].value = "someone-else.template"

    p = sheet.parse_workbook(edit(raw, foreign), schema)
    check("非本工作台模板被判错", not p["ok"] and "不是本工作台" in p["errors"][0]["message"], str(p["errors"]))

    # ---------------- 数据错误
    def bad_values(wb3) -> None:
        ws3 = wb3["基本信息"]
        ws3.cell(row=basic_row(ws3, "gender"), column=5).value = "未知"
        ws3.cell(row=basic_row(ws3, "email"), column=5).value = "not-an-email"
        ws3.cell(row=basic_row(ws3, "ID_number"), column=5).value = "4.30102E+17"
        edu3 = wb3[sheet_of(schema, "education_background")]
        edu3.cell(row=2, column=col_of(edu3, "start_time")).value = "2026-02-31"
        job = wb3[sheet_of(schema, "job_intention")]
        job.cell(row=3, column=1).value = 1
        job.cell(row=3, column=col_of(job, "expected_salary")).value = "8000元"

    p = sheet.parse_workbook(edit(raw, bad_values), schema)
    messages = " | ".join(e["message"] for e in p["errors"])
    check("枚举越界被拦", "不在候选值内" in messages, messages)
    check("邮箱格式被拦", "邮箱格式" in messages, messages)
    check("科学记数法被拦", "科学记数法" in messages, messages)
    check("日期不存在被拦", "日期不存在" in messages, messages)
    check("数字带单位被拦", "只填数字" in messages, messages)
    check("错误带工作表与行号",
          all(e["sheet"] and isinstance(e["row"], int) and e["row"] >= 2 for e in p["errors"]), str(p["errors"]))

    def numeric_id(wb3) -> None:
        ws3 = wb3["基本信息"]
        ws3.cell(row=basic_row(ws3, "ID_number"), column=5).value = 430102200201011234   # 数字写法

    p = sheet.parse_workbook(edit(raw, numeric_id), schema)
    check("身份证被存成数字被判错",
          not p["ok"] and any("存成了数字" in e["message"] for e in p["errors"]), str(p["errors"]))

    def missing_entry(wb3) -> None:
        edu3 = wb3[sheet_of(schema, "education_background")]
        edu3.cell(row=4, column=1).value = None
        edu3.cell(row=4, column=col_of(edu3, "school")).value = "中南大学"

    p = sheet.parse_workbook(edit(raw, missing_entry), schema)
    check("有内容没条目号被判错", not p["ok"] and any("条目号" in e["message"] for e in p["errors"]),
          str(p["errors"]))

    def dup_entry(wb3) -> None:
        edu3 = wb3[sheet_of(schema, "education_background")]
        edu3.cell(row=3, column=1).value = 1
        edu3.cell(row=3, column=col_of(edu3, "school")).value = "中南大学"

    p = sheet.parse_workbook(edit(raw, dup_entry), schema)
    check("条目号重复被判错", not p["ok"] and any("重复" in e["message"] for e in p["errors"]),
          str(p["errors"]))

    def dup_row(wb3) -> None:
        edu3 = wb3[sheet_of(schema, "education_background")]
        # 先把第 2 条清空，再照抄第 1 条，确保「整条内容」真的相同
        for cell in edu3[3][1:]:
            cell.value = None
        edu3.cell(row=3, column=1).value = 2
        for key in ("school", "major", "start_time", "end_time"):
            edu3.cell(row=3, column=col_of(edu3, key)).value = edu3.cell(row=2, column=col_of(edu3, key)).value

    p = sheet.parse_workbook(edit(raw, dup_row), schema)
    check("整条内容重复给提醒", any("内容完全相同" in w for w in p["warnings"]), str(p["warnings"]))

    def duplicate_basic(wb3) -> None:
        ws3 = wb3["基本信息"]
        ws3.cell(row=basic_row(ws3, "name"), column=5).value = "张明"
        row = ws3.max_row + 1
        ws3.cell(row=row, column=1).value = "name"
        ws3.cell(row=row, column=5).value = "李四"

    p = sheet.parse_workbook(edit(raw, duplicate_basic), schema)
    check("同一字段异值被判错", not p["ok"] and any("重复且值不同" in e["message"] for e in p["errors"]),
          str(p["errors"]))

    # ---------------- 规范化与必填
    def normalize(wb3) -> None:
        ws3 = wb3["基本信息"]
        ws3.cell(row=basic_row(ws3, "date_of_birth"), column=5).value = "2026/9"
        ws3.cell(row=basic_row(ws3, "ID_number"), column=5).value = "43010220020101123x"
        edu3 = wb3[sheet_of(schema, "education_background")]
        edu3.cell(row=2, column=col_of(edu3, "start_time")).value = "2022/9"

    p = sheet.parse_workbook(edit(raw, normalize), schema)
    check("斜杠日期被规范", p["basic"].get("date_of_birth") == "2026-09", str(p["basic"].get("date_of_birth")))
    check("身份证末位大写", p["basic"].get("ID_number", "").endswith("X"))
    check("模块日期也被规范",
          (p["modules"].get("education_background") or [{}])[0].get("start_time") == "2022-09",
          str(p["modules"].get("education_background")))
    check("规范化有提醒", any("已规范为 2026-09" in w for w in p["warnings"]), str(p["warnings"]))

    empty = sheet.parse_workbook(sheet.build_workbook(schema, {}, {}), schema)
    check("空模板导入不报错", empty["ok"], str(empty["errors"][:2]))
    check("必填缺失只提醒", any("必填项未填" in w for w in empty["warnings"]), str(empty["warnings"]))

    try:
        sheet.parse_workbook(b"not an xlsx", schema)
    except sheet.SheetError as exc:
        check("非 xlsx 文件报错", "不是有效的 xlsx" in str(exc), str(exc))
    else:
        check("非 xlsx 文件报错", False)

    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项：" + "、".join(FAILS))
        return 1
    print("全部通过：一模块一表、表头与列序、类型、重复、必填、规范化、往返")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
