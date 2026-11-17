# -*- coding: utf-8 -*-
"""网申填写 Excel 导入导出的往返测试。

跑法：.venv\\Scripts\\python.exe scripts\\test_online_sheet.py
"""
from __future__ import annotations

import sys
from io import BytesIO
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))

from openpyxl import load_workbook  # noqa: E402

from app import online_sheet, tata  # noqa: E402


def main() -> int:
    schema = tata.schema_summary()
    basic = schema["basic"]
    modules = schema["modules"]
    print(f"[schema] 基础字段 {len(basic)} 个，模块 {len(modules)} 个，"
          f"下拉字段 {sum(1 for f in basic if f.get('options'))} 个")

    sample = {
        "basic": {
            "name": "张明",
            "phone_number": "13800000000",
            "ID_number": "430102200201011234",
            "gender": "男",
            "political_affiliation": "中共党员",
        },
        "modules": {
            "education_background": [
                {"school": "长沙理工大学", "major": "交通运输", "degree": "本科",
                 "start_time": "2022-09", "end_time": "2026-06"},
                {"school": "长沙理工大学", "major": "交通运输", "degree": "硕士"},
            ],
            "self_evaluation": [{"self_evaluation": "熟悉交通规划，做过三个项目。"}],
        },
    }

    raw = online_sheet.build_workbook(schema, sample, {"name": "张明", "resume_id": "test123"})
    print(f"[导出] {len(raw)} 字节")

    wb = load_workbook(BytesIO(raw))
    assert wb.sheetnames == ["基本信息", "模块", "说明"], wb.sheetnames
    ws = wb["基本信息"]
    # 值列必须是文本格式，否则 18 位身份证会被 Excel 转科学记数法
    assert ws["C2"].number_format == "@", ws["C2"].number_format
    validations = len(ws.data_validations.dataValidation)
    expected_dd = sum(1 for f in basic if f.get("options"))
    assert validations == expected_dd, (validations, expected_dd)
    # 空字段也要保留：行数应等于字段数
    assert ws.max_row == len(basic) + 1, (ws.max_row, len(basic))

    parsed = online_sheet.parse_workbook(raw, schema)
    assert parsed["basic"]["name"] == "张明", parsed["basic"].get("name")
    assert parsed["basic"]["ID_number"] == "430102200201011234", parsed["basic"].get("ID_number")
    assert len(parsed["modules"]["education_background"]) == 2, parsed["modules"]["education_background"]
    assert parsed["modules"]["education_background"][0]["school"] == "长沙理工大学"
    assert parsed["stats"]["ignored"] == 0, parsed["stats"]

    # 往返：导入回同一份 online，应当没有新增/修改
    merged, diff = online_sheet.apply_to_online(sample, parsed, "merge")
    assert diff["basic_new"] == 0, diff
    assert diff["basic_changed"] == 0, diff
    assert diff["basic_same"] == 5, diff
    assert diff["entries"] == 3, diff
    assert merged["modules"]["self_evaluation"][0]["self_evaluation"].startswith("熟悉交通规划")

    # 模拟用户编辑：改一个值、清空一个值、新增一条没有条目号的记录
    wb2 = load_workbook(BytesIO(raw))
    ws2 = wb2["基本信息"]
    for row in ws2.iter_rows(min_row=2):
        if row[0].value == "phone_number":
            row[2].value = "13900001111"
        elif row[0].value == "gender":
            row[2].value = None          # 清空：合并模式应保留原值，替换模式才清掉
    ws3 = wb2["模块"]
    # 找一条预留的空条目行（条目=3，教育经历）
    for row in ws3.iter_rows(min_row=2):
        if row[0].value == "education_background" and row[2].value == 3 and row[3].value == "school":
            row[5].value = "中南大学"
            break
    else:
        raise AssertionError("没找到预留的空条目行")
    edited = BytesIO()
    wb2.save(edited)

    parsed2 = online_sheet.parse_workbook(edited.getvalue(), schema)
    merged2, diff2 = online_sheet.apply_to_online(sample, parsed2, "merge")
    assert diff2["basic_changed"] == 1, diff2
    assert merged2["basic"]["phone_number"] == "13900001111"
    assert merged2["basic"]["ID_number"] == "430102200201011234"   # 未填的不清空
    assert len(merged2["modules"]["education_background"]) == 3, merged2["modules"]["education_background"]
    assert merged2["modules"]["education_background"][2]["school"] == "中南大学"

    # replace 模式：文件里没填的基础字段会被清空
    replaced, diff3 = online_sheet.apply_to_online(sample, parsed2, "replace")
    assert replaced["basic"].get("gender") is None, replaced["basic"]
    assert diff3["dropped"] == 1, diff3          # 只有被清空的「性别」被丢掉

    # 坏文件：缺表
    broken = BytesIO()
    wb3 = load_workbook(BytesIO(raw))
    del wb3["模块"]
    wb3.save(broken)
    try:
        online_sheet.parse_workbook(broken.getvalue(), schema)
    except online_sheet.SheetError as exc:
        assert "模块" in str(exc), exc
    else:
        raise AssertionError("缺表应当报错")

    print("[OK] 导出、解析、合并、替换、坏文件全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
