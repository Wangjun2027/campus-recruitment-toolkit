# -*- coding: utf-8 -*-
"""网申 Excel 标准模板回归：结构、表头、版本、类型、重复、必填、往返。

跑法：
    .venv\\Scripts\\python.exe scripts\\test_online_sheet.py

模板契约只认 app/online_sheet.py 里的常量；本文件不另抄一份表头，
避免「测试通过但模板已改」。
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


def basic_index(ws) -> dict[str, int]:
    return {str(r[0].value): r[0].row for r in ws.iter_rows(min_row=2) if r[0].value}


def module_row(ws, mkey: str, entry: int, fkey: str):
    for row in ws.iter_rows(min_row=2):
        if row[0].value == mkey and row[2].value == entry and row[3].value == fkey:
            return row
    return None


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
    fields = sheet.ordered_basic(schema)
    modules = schema.get("modules") or []
    raw = sheet.build_workbook(schema, SAMPLE, {"name": "张明", "resume_id": "test123"})
    print(f"[导出] {len(raw)} 字节 · 基础字段 {len(fields)} · 模块 {len(modules)}")

    # ---------------- 导出结构
    wb = load_workbook(BytesIO(raw))
    check("工作表顺序固定", wb.sheetnames == list(sheet.SHEET_ORDER), str(wb.sheetnames))
    check("基本信息表头", [c.value for c in wb[sheet.SHEET_BASIC][1]] == list(sheet.BASIC_HEADERS))
    check("经历模块表头", [c.value for c in wb[sheet.SHEET_MODULE][1]] == list(sheet.MODULE_HEADERS))
    check("字段说明表头", [c.value for c in wb[sheet.SHEET_FIELDS][1]] == list(sheet.FIELDS_HEADERS))
    check("说明表头", [c.value for c in wb[sheet.SHEET_HELP][1]] == list(sheet.HELP_HEADERS))

    ws = wb[sheet.SHEET_BASIC]
    keys = [r[0].value for r in ws.iter_rows(min_row=2)]
    check("基础字段每行一个且不重复", len(keys) == len(fields) == len(set(keys)),
          f"{len(keys)}/{len(fields)}/{len(set(keys))}")
    check("字段顺序与 schema 一致", keys == [f["key"] for f in fields])
    check("值列是文本格式", ws["E2"].number_format == "@", ws["E2"].number_format)
    check("必填列标出四个必填",
          sorted(r[0].value for r in ws.iter_rows(min_row=2) if r[3].value == "必填")
          == sorted(k for k, _ in sheet.REQUIRED_BASIC))

    ws_mod = wb[sheet.SHEET_MODULE]
    enum_basic = sum(1 for f in fields if sheet.field_type(f) == sheet.TYPE_ENUM)
    dv_basic = len(ws.data_validations.dataValidation)
    check("枚举字段挂了可用的下拉校验", 0 < dv_basic <= enum_basic, f"{dv_basic}/{enum_basic}")
    check("条目列是整数格式", ws_mod["C2"].number_format == "0", ws_mod["C2"].number_format)

    fields_rows = wb[sheet.SHEET_FIELDS].max_row - 1
    check("字段说明覆盖全部字段", fields_rows == len(fields) + sum(len(m["fields"]) for m in modules),
          f"{fields_rows}")

    help_rows = {str(r[0].value): str(r[1].value) for r in wb[sheet.SHEET_HELP].iter_rows(min_row=2)
                 if r[0].value}
    check("说明表写入模板ID", help_rows.get("模板ID") == sheet.TEMPLATE_ID)
    check("说明表写入模板版本", help_rows.get("模板版本") == str(sheet.TEMPLATE_VERSION))
    check("示例表有样例行", wb[sheet.SHEET_SAMPLE].max_row > 1)

    # ---------------- 往返
    parsed = sheet.parse_workbook(raw, schema)
    check("往返无错误", parsed["ok"] and parsed["error_count"] == 0, str(parsed["errors"][:3]))
    check("往返基础字段一致",
          all(parsed["basic"].get(k) == v for k, v in SAMPLE["basic"].items()), str(parsed["basic"]))
    edu = parsed["modules"].get("education_background") or []
    check("往返模块条目数一致", len(edu) == 2, str(edu))
    check("往返日期保留月精度", edu[0].get("start_time") == "2022-09", str(edu[0]))

    merged, diff = sheet.apply_to_online(SAMPLE, parsed, "merge")
    check("往返无新增无修改", diff["basic_new"] == 0 and diff["basic_changed"] == 0, str(diff))
    check("往返未丢条目", diff["entries"] == 3, str(diff))

    # ---------------- 用户编辑
    def patch(wb2) -> None:
        ws2 = wb2[sheet.SHEET_BASIC]
        at = basic_index(ws2)
        ws2.cell(row=at["phone_number"], column=5).value = "13900001111"
        ws2.cell(row=at["gender"], column=5).value = None          # 清空：合并模式应保留原值
        row = module_row(wb2[sheet.SHEET_MODULE], "education_background", 3, "school")
        row[7].value = "中南大学"

    parsed2 = sheet.parse_workbook(edit(raw, patch), schema)
    check("编辑后仍无错误", parsed2["ok"], str(parsed2["errors"][:3]))
    merged2, diff2 = sheet.apply_to_online(SAMPLE, parsed2, "merge")
    check("改值被识别", merged2["basic"]["phone_number"] == "13900001111", str(diff2))
    check("空单元格不覆盖原值", merged2["basic"].get("gender") == "男", str(merged2["basic"].get("gender")))
    check("新增条目按条目号落位", len(merged2["modules"]["education_background"]) == 3,
          str(merged2["modules"]["education_background"]))
    check("新增条目内容正确", merged2["modules"]["education_background"][2]["school"] == "中南大学")

    replaced, diff3 = sheet.apply_to_online(SAMPLE, parsed2, "replace")
    check("替换模式清空未填字段", replaced["basic"].get("gender") is None, str(replaced["basic"].get("gender")))
    check("替换模式统计被清空字段", diff3["dropped"] == 1, str(diff3))

    # ---------------- 结构错误
    def drop_module(wb3) -> None:
        del wb3[sheet.SHEET_MODULE]

    p = sheet.parse_workbook(edit(raw, drop_module), schema)
    check("缺工作表被判错", not p["ok"] and "缺少工作表" in p["errors"][0]["message"], str(p["errors"]))

    def swap_headers(wb3) -> None:
        ws3 = wb3[sheet.SHEET_BASIC]
        ws3["A1"].value, ws3["B1"].value = ws3["B1"].value, ws3["A1"].value

    p = sheet.parse_workbook(edit(raw, swap_headers), schema)
    check("表头顺序被改判错", not p["ok"] and "列顺序" in p["errors"][0]["message"], str(p["errors"]))

    def old_version(wb3) -> None:
        for row in wb3[sheet.SHEET_HELP].iter_rows(min_row=2):
            if row[0].value == "模板版本":
                row[1].value = "1"

    p = sheet.parse_workbook(edit(raw, old_version), schema)
    check("旧版本被判错", not p["ok"] and "模板版本" in p["errors"][0]["message"], str(p["errors"]))

    def foreign_id(wb3) -> None:
        for row in wb3[sheet.SHEET_HELP].iter_rows(min_row=2):
            if row[0].value == "模板ID":
                row[1].value = "someone-else.template"

    p = sheet.parse_workbook(edit(raw, foreign_id), schema)
    check("非本工作台模板被判错", not p["ok"] and "不是本工作台" in p["errors"][0]["message"], str(p["errors"]))

    def legacy(wb3) -> None:
        wb3[sheet.SHEET_MODULE].title = "模块"     # 旧版工作表名：改标题而不是新增一张表

    p = sheet.parse_workbook(edit(raw, legacy), schema)
    check("旧版表名给出人话提示", not p["ok"] and "旧版模板" in p["errors"][0]["message"], str(p["errors"]))

    # ---------------- 数据错误
    def bad_values(wb3) -> None:
        ws3 = wb3[sheet.SHEET_BASIC]
        at = basic_index(ws3)
        ws3.cell(row=at["gender"], column=5).value = "未知"
        ws3.cell(row=at["date_of_birth"], column=5).value = "2026-02-31"
        ws3.cell(row=at["email"], column=5).value = "not-an-email"
        row = module_row(wb3[sheet.SHEET_MODULE], "job_intention", 1, "expected_salary")
        row[7].value = "8000元"

    p = sheet.parse_workbook(edit(raw, bad_values), schema)
    messages = " | ".join(e["message"] for e in p["errors"])
    fields_hit = {e["field"] for e in p["errors"]}
    check("枚举越界被拦", "不在候选值内" in messages and "gender" in fields_hit, messages)
    check("日期不存在被拦", "日期不存在" in messages, messages)
    check("邮箱格式被拦", "邮箱格式" in messages, messages)
    check("数字带单位被拦", "只填数字" in messages, messages)
    check("错误带行号", all(isinstance(e["row"], int) and e["row"] > 1 for e in p["errors"]), str(p["errors"]))

    def unknown_field(wb3) -> None:
        ws3 = wb3[sheet.SHEET_BASIC]
        ws3.cell(row=ws3.max_row + 1, column=1).value = "not_a_field"
        ws3.cell(row=ws3.max_row, column=5).value = "x"

    p = sheet.parse_workbook(edit(raw, unknown_field), schema)
    check("未知字段ID被判错", not p["ok"] and any("不在模板里" in e["message"] for e in p["errors"]),
          str(p["errors"]))

    def missing_entry(wb3) -> None:
        row = module_row(wb3[sheet.SHEET_MODULE], "education_background", 1, "school")
        row[7].value = "长沙理工大学"
        row[2].value = None

    p = sheet.parse_workbook(edit(raw, missing_entry), schema)
    check("有值没条目号被判错", not p["ok"] and any("条目号" in e["message"] for e in p["errors"]),
          str(p["errors"]))

    def dup_conflict(wb3) -> None:
        ws3 = wb3[sheet.SHEET_BASIC]
        at = basic_index(ws3)
        ws3.cell(row=at["name"], column=5).value = "张明"
        row = ws3.max_row + 1
        ws3.cell(row=row, column=1).value = "name"
        ws3.cell(row=row, column=5).value = "李四"

    p = sheet.parse_workbook(edit(raw, dup_conflict), schema)
    check("同一字段异值被判错", not p["ok"] and any("重复且值不同" in e["message"] for e in p["errors"]),
          str(p["errors"]))

    def dup_same(wb3) -> None:
        ws3 = wb3[sheet.SHEET_BASIC]
        at = basic_index(ws3)
        ws3.cell(row=at["name"], column=5).value = "张明"
        row = ws3.max_row + 1
        ws3.cell(row=row, column=1).value = "name"
        ws3.cell(row=row, column=5).value = "张明"

    p = sheet.parse_workbook(edit(raw, dup_same), schema)
    check("同一字段同值只提醒", p["ok"] and p["stats"]["duplicated"] == 1
          and any("重复" in w for w in p["warnings"]), str(p["warnings"]))

    # ---------------- 规范化与提醒
    def normalize(wb3) -> None:
        ws3 = wb3[sheet.SHEET_BASIC]
        at = basic_index(ws3)
        ws3.cell(row=at["date_of_birth"], column=5).value = "2026/9"
        ws3.cell(row=at["ID_number"], column=5).value = "43010220020101123x"
        row = module_row(wb3[sheet.SHEET_MODULE], "job_intention", 1, "expected_salary")
        row[7].value = "8,000"

    p = sheet.parse_workbook(edit(raw, normalize), schema)
    check("斜杠日期被规范", p["basic"].get("date_of_birth") == "2026-09", str(p["basic"].get("date_of_birth")))
    check("身份证末位大写", p["basic"].get("ID_number", "").endswith("X"), str(p["basic"].get("ID_number")))
    check("千分位数字被去掉", (p["modules"].get("job_intention") or [{}])[0].get("expected_salary") == "8000",
          str(p["modules"].get("job_intention")))
    check("规范化有提醒", any("已规范为 2026-09" in w for w in p["warnings"]), str(p["warnings"]))

    empty = sheet.parse_workbook(sheet.build_workbook(schema, {}, {}), schema)
    check("空模板导入不报错", empty["ok"], str(empty["errors"][:2]))
    check("必填缺失只提醒", any("必填项未填" in w for w in empty["warnings"]), str(empty["warnings"]))

    def dup_entry(wb3) -> None:
        ws3 = wb3[sheet.SHEET_MODULE]
        # 与第 1 条完全一样，用来验证「整条重复」提醒
        for key, value in (("school", "长沙理工大学"), ("major", "交通运输"),
                           ("start_time", "2022-09"), ("end_time", "2026-06")):
            row = module_row(ws3, "education_background", 3, key)
            row[7].value = value

    p = sheet.parse_workbook(edit(raw, dup_entry), schema)
    check("整条内容重复给提醒", any("内容完全相同" in w for w in p["warnings"]), str(p["warnings"]))

    # ---------------- 坏文件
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
    print("全部通过：结构、表头、版本、类型、重复、必填、规范化、往返")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
