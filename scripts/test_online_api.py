# -*- coding: utf-8 -*-
"""网申 Excel 导入导出的接口测试。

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
BASIC_VALUE_COL = 5      # 基本信息：字段ID | 字段 | 类型 | 必填 | 值 | 填写说明
MODULE_VALUE_COL = 8     # 经历模块：模块ID | 模块 | 条目 | 字段ID | 字段 | 类型 | 必填 | 值

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def fill(ws, key: str, value) -> int:
    for row in ws.iter_rows(min_row=2):
        if row[0].value == key:
            row[BASIC_VALUE_COL - 1].value = value
            return row[0].row
    raise AssertionError(f"模板里没有字段 {key}")


def fill_module(ws, mkey: str, entry: int, fkey: str, value) -> None:
    for row in ws.iter_rows(min_row=2):
        if row[0].value == mkey and row[2].value == entry and row[3].value == fkey:
            row[MODULE_VALUE_COL - 1].value = value
            return
    raise AssertionError(f"模板里没有 {mkey}/{entry}/{fkey}")


def main() -> int:
    with httpx.Client(base_url=BASE, timeout=60) as client:
        health = client.get("/api/health").json()
        check("服务可用", health.get("app") == "resume-workbench", str(health))

        created = client.post("/api/resumes/new", json={"name": "接口测试-网申模板"}).json()
        rid, revision = created["id"], created.get("revision") or 0
        print(f"[新建] {rid} revision={revision}")

        try:
            resp = client.get(f"/api/resumes/{rid}/online-export")
            check("导出返回 xlsx", resp.status_code == 200 and XLSX in resp.headers.get("content-type", ""),
                  f"{resp.status_code} {resp.headers.get('content-type')}")
            check("导出文件名带 UTF-8 标记", "filename*=UTF-8''" in resp.headers.get("content-disposition", ""))
            wb = load_workbook(BytesIO(resp.content))
            check("导出工作表固定", wb.sheetnames == ["基本信息", "经历模块", "示例", "字段说明", "说明"],
                  str(wb.sheetnames))
            help_rows = {str(r[0].value): str(r[1].value) for r in wb["说明"].iter_rows(min_row=2) if r[0].value}
            check("模板版本是 2", help_rows.get("模板版本") == "2", help_rows.get("模板版本"))

            # 正常文件：填姓名、电话、一条教育经历
            fill(wb["基本信息"], "name", "测试张明")
            fill(wb["基本信息"], "phone_number", "13800000000")
            fill(wb["基本信息"], "email", "test@example.com")
            fill(wb["基本信息"], "ID_number", "430102200201011234")
            fill_module(wb["经历模块"], "education_background", 1, "school", "长沙理工大学")
            fill_module(wb["经历模块"], "education_background", 1, "major", "交通运输")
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
            check("预览统计 1 条记录", body["diff"]["entries"] == 1, str(body["diff"]))
            check("预览带模板信息", (body.get("template") or {}).get("file_version") == "2", str(body.get("template")))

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
            check("日期/文本已写入", online["basic"].get("ID_number") == "430102200201011234")
            check("模块已写入", online["modules"]["education_background"][0].get("school") == "长沙理工大学",
                  str(online["modules"])[:160])
            check("只动 online", got["data"]["design"] == created["data"]["design"]
                  and len(got["data"]["sections"]) == len(created["data"]["sections"]))

            stale = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("网申填写.xlsx", raw, XLSX)},
                data={"apply": "true", "mode": "merge", "revision": "0"},
            )
            check("过期 revision 被 409 挡住", stale.status_code == 409, f"{stale.status_code} {stale.text[:80]}")

            # 取值错误：枚举越界 + 日期不存在
            bad = load_workbook(BytesIO(raw))
            fill(bad["基本信息"], "gender", "未知")
            fill(bad["基本信息"], "date_of_birth", "2026-02-31")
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
            check("错误带行号与原因", bad_body.get("error_count", 0) >= 2
                  and all(e.get("row") and e.get("field") and e.get("message") for e in bad_body.get("errors", [])),
                  str(bad_body.get("errors"))[:240])
            check("错误文件不给 diff", "diff" not in bad_body, str(bad_body.keys()))

            bad_apply = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("坏值.xlsx", bad_raw, XLSX)},
                data={"apply": "true", "mode": "merge", "revision": str(new_revision)},
            )
            check("带错写入被 400 拒绝", bad_apply.status_code == 400, f"{bad_apply.status_code} {bad_apply.text[:80]}")

            # 结构错误：表头顺序被改
            struct = load_workbook(BytesIO(raw))
            ws = struct["基本信息"]
            ws["A1"].value, ws["B1"].value = ws["B1"].value, ws["A1"].value
            sbuf = BytesIO()
            struct.save(sbuf)
            struct_preview = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("坏结构.xlsx", sbuf.getvalue(), XLSX)},
                data={"apply": "false"},
            ).json()
            check("结构错误 ok=False", struct_preview.get("ok") is False, str(struct_preview)[:160])
            check("结构错误提示列顺序", "列顺序" in str(struct_preview.get("errors")), str(struct_preview.get("errors")))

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

            # 存量简历逐个导出，确认真实数据里的空值/异形字段不会出错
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
