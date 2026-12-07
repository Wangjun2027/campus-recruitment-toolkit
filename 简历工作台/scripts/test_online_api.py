# -*- coding: utf-8 -*-
"""网申 Excel 导入导出的接口测试（模板 v3：一个模块一张表）。

跑法（先启动工作台）：
    .venv\\Scripts\\python.exe scripts\\test_online_api.py
    set WB_BASE=http://127.0.0.1:8799 && .venv\\Scripts\\python.exe scripts\\test_online_api.py

会新建一份临时简历，测完删掉，不碰已有简历。
"""
from __future__ import annotations

import os
import sys
from io import BytesIO

import httpx
from openpyxl import load_workbook

BASE = os.environ.get("WB_BASE", "http://127.0.0.1:8765")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
BASIC_VALUE_COL = 5      # 字段ID | 字段 | 类型 | 必填 | 值 | 填写说明

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def fill_basic(ws, key: str, value) -> None:
    for row in ws.iter_rows(min_row=2):
        if row[0].value == key:
            row[BASIC_VALUE_COL - 1].value = value
            return
    raise AssertionError(f"模板里没有字段 {key}")


def col_of(schema: dict, module_key: str, field_key: str) -> int:
    """模块表列序 = schema 字段顺序，A 列是条目。"""
    module = next(m for m in schema["modules"] if m["key"] == module_key)
    keys = [f["key"] for f in module["fields"]]
    return keys.index(field_key) + 2


def main() -> int:
    with httpx.Client(base_url=BASE, timeout=60) as client:
        health = client.get("/api/health").json()
        check("服务可用", health.get("app") == "resume-workbench", str(health))

        schema = client.get("/api/tata/schema").json()
        created = client.post("/api/resumes/new", json={"name": "接口测试-网申模板"}).json()
        rid, revision = created["id"], created.get("revision") or 0
        print(f"[新建] {rid} revision={revision}")

        try:
            resp = client.get(f"/api/resumes/{rid}/online-export")
            check("导出返回 xlsx", resp.status_code == 200 and XLSX in resp.headers.get("content-type", ""),
                  f"{resp.status_code} {resp.headers.get('content-type')}")
            check("导出文件名带 UTF-8 标记", "filename*=UTF-8''" in resp.headers.get("content-disposition", ""))
            wb = load_workbook(BytesIO(resp.content))
            help_rows = {str(r[0].value): str(r[1].value) for r in wb["说明"].iter_rows(min_row=2) if r[0].value}
            check("模板版本是 3", help_rows.get("模板版本") == "3", help_rows.get("模板版本"))
            check("首表是基本信息", wb.sheetnames[0] == "基本信息", str(wb.sheetnames[:3]))
            check("每个模块一张表", {"教育经历", "实习经历", "自我描述"} <= set(wb.sheetnames),
                  str(wb.sheetnames))
            check("末尾是字段说明与说明", wb.sheetnames[-2:] == ["字段说明", "说明"], str(wb.sheetnames[-3:]))

            # 正常文件：基础字段 4 个 + 教育经历 1 条
            fill_basic(wb["基本信息"], "name", "测试张明")
            fill_basic(wb["基本信息"], "phone_number", "13800000000")
            fill_basic(wb["基本信息"], "email", "test@example.com")
            fill_basic(wb["基本信息"], "ID_number", "430102200201011234")
            edu = wb["教育经历"]
            edu.cell(row=2, column=col_of(schema, "education_background", "school")).value = "长沙理工大学"
            edu.cell(row=2, column=col_of(schema, "education_background", "major")).value = "交通运输"
            buf = BytesIO()
            wb.save(buf)
            raw = buf.getvalue()

            preview = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("网申填写.xlsx", raw, XLSX)},
                data={"apply": "false"},
            )
            body = preview.json()
            check("正常文件预览 200", preview.status_code == 200, preview.text)
            check("预览 ok 且有 diff", body.get("ok") is True and body.get("apply") is False, str(body)[:200])
            check("预览统计新增 4 项", body["diff"]["basic_new"] == 4, str(body["diff"]))
            check("预览统计 1 条经历", body["diff"]["entries"] == 1, str(body["diff"]))
            check("预览带模板版本", (body.get("template") or {}).get("file_version") == "3", str(body.get("template")))

            applied = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("网申填写.xlsx", raw, XLSX)},
                data={"apply": "true", "mode": "merge", "revision": str(revision)},
            )
            check("写入 200", applied.status_code == 200, applied.text)
            check("revision 递增", applied.json().get("revision") == revision + 1, str(applied.json())[:200])
            new_revision = applied.json().get("revision")

            got = client.get(f"/api/resumes/{rid}").json()
            online = got["data"]["online"]
            check("姓名已写入", online["basic"].get("name") == "测试张明", str(online["basic"])[:160])
            check("身份证已写入", online["basic"].get("ID_number") == "430102200201011234")
            check("经历已写入", online["modules"]["education_background"][0].get("school") == "长沙理工大学",
                  str(online["modules"])[:160])
            check("只动 online", got["data"]["design"] == created["data"]["design"]
                  and len(got["data"]["sections"]) == len(created["data"]["sections"]))

            stale = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("网申填写.xlsx", raw, XLSX)},
                data={"apply": "true", "mode": "merge", "revision": "0"},
            )
            check("过期 revision 被 409 挡住", stale.status_code == 409, f"{stale.status_code} {stale.text[:80]}")

            # 取值错误：枚举越界 + 模块日期不存在
            bad = load_workbook(BytesIO(raw))
            fill_basic(bad["基本信息"], "gender", "未知")
            edu_bad = bad["教育经历"]
            edu_bad.cell(row=2, column=col_of(schema, "education_background", "start_time")).value = "2026-02-31"
            bbuf = BytesIO()
            bad.save(bbuf)
            bad_raw = bbuf.getvalue()

            bad_preview = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("坏值.xlsx", bad_raw, XLSX)},
                data={"apply": "false"},
            )
            bad_body = bad_preview.json()
            check("错误文件预览仍 200", bad_preview.status_code == 200, bad_preview.text)
            check("错误文件 ok=False", bad_body.get("ok") is False, str(bad_body)[:160])
            check("错误带工作表/行号/字段/原因",
                  bad_body.get("error_count", 0) >= 2
                  and all(e.get("sheet") and e.get("row") and e.get("field") and e.get("message")
                          for e in bad_body.get("errors", [])),
                  str(bad_body.get("errors"))[:240])
            check("错误文件不给 diff", "diff" not in bad_body, str(bad_body.keys()))

            bad_apply = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("坏值.xlsx", bad_raw, XLSX)},
                data={"apply": "true", "mode": "merge", "revision": str(new_revision)},
            )
            check("带错写入被 400 拒绝", bad_apply.status_code == 400, f"{bad_apply.status_code} {bad_apply.text[:80]}")

            # 结构错误：基本信息表头顺序被改
            struct = load_workbook(BytesIO(raw))
            ws_struct = struct["基本信息"]
            ws_struct["A1"].value, ws_struct["B1"].value = ws_struct["B1"].value, ws_struct["A1"].value
            sbuf = BytesIO()
            struct.save(sbuf)
            struct_body = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("坏结构.xlsx", sbuf.getvalue(), XLSX)},
                data={"apply": "false"},
            ).json()
            check("结构错误 ok=False", struct_body.get("ok") is False, str(struct_body)[:160])
            check("结构错误提示列顺序", "列顺序" in str(struct_body.get("errors")), str(struct_body.get("errors")))

            # 模块表多出一列（表头是契约）
            extra = load_workbook(BytesIO(raw))
            ws_extra = extra["教育经历"]
            ws_extra.cell(row=1, column=ws_extra.max_column + 1).value = "备注"
            xbuf = BytesIO()
            extra.save(xbuf)
            extra_body = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("多一列.xlsx", xbuf.getvalue(), XLSX)},
                data={"apply": "false"},
            ).json()
            check("模块表多出列 ok=False", extra_body.get("ok") is False
                  and "多出" in str(extra_body.get("errors")), str(extra_body.get("errors")))

            # 缺模块表：合并允许（只提醒），替换拒绝（会清空该模块）
            missing = load_workbook(BytesIO(raw))
            del missing["教育经历"]
            mbuf = BytesIO()
            missing.save(mbuf)
            missing_preview = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("缺表.xlsx", mbuf.getvalue(), XLSX)},
                data={"apply": "false"},
            ).json()
            check("缺模块表预览 ok 且有提醒", missing_preview.get("ok") is True
                  and any("缺少工作表" in w for w in missing_preview.get("warnings", [])),
                  str(missing_preview.get("warnings")))
            merge_missing = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("缺表.xlsx", mbuf.getvalue(), XLSX)},
                data={"apply": "true", "mode": "merge", "revision": str(new_revision)},
            )
            check("缺模块表合并模式允许写入", merge_missing.status_code == 200,
                  f"{merge_missing.status_code} {merge_missing.text[:80]}")
            if merge_missing.status_code == 200:
                new_revision = merge_missing.json().get("revision")
            replace_missing = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("缺表.xlsx", mbuf.getvalue(), XLSX)},
                data={"apply": "true", "mode": "replace", "revision": str(new_revision)},
            )
            check("缺模块表替换模式被 400 拒绝", replace_missing.status_code == 400,
                  f"{replace_missing.status_code} {replace_missing.text[:100]}")

            # 替换模式 + 必填为空：拒绝
            empty_wb = load_workbook(BytesIO(client.get(f"/api/resumes/{rid}/online-export").content))
            for row in empty_wb["基本信息"].iter_rows(min_row=2):
                row[BASIC_VALUE_COL - 1].value = None
            ebuf = BytesIO()
            empty_wb.save(ebuf)
            replace = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("空模板.xlsx", ebuf.getvalue(), XLSX)},
                data={"apply": "true", "mode": "replace", "revision": str(new_revision)},
            )
            check("替换模式缺必填被 400 拒绝", replace.status_code == 400, f"{replace.status_code} {replace.text[:80]}")

            broken = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("坏文件.xlsx", b"not really a workbook", XLSX)},
                data={"apply": "false"},
            )
            check("非 xlsx 返回 400", broken.status_code == 400, f"{broken.status_code} {broken.text[:80]}")

            exported = 0
            for item in client.get("/api/resumes").json()["items"]:
                if item["id"] == rid:
                    continue
                r = client.get(f"/api/resumes/{item['id']}/online-export")
                check(f"存量导出 {item['name'] or item['id']}", r.status_code == 200, f"{r.status_code}")
                exported += 1
            print(f"[存量] {exported} 份简历可导出")
        finally:
            client.delete(f"/api/resumes/{rid}")
            print("[清理] 临时简历已删除")

    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项：" + "、".join(FAILS))
        return 1
    print("接口测试全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
