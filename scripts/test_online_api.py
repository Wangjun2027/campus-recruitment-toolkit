# -*- coding: utf-8 -*-
"""网申填写导出/导入的接口测试（跑在 127.0.0.1:8765 的本机工作台）。

跑法：.venv\\Scripts\\python.exe scripts\\test_online_api.py
会新建一份临时简历，测完删掉，不碰已有的简历。
"""
from __future__ import annotations

import sys
from io import BytesIO

import httpx
from openpyxl import load_workbook

BASE = "http://127.0.0.1:8765"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def fill(ws, key, value) -> None:
    for row in ws.iter_rows(min_row=2):
        if row[0].value == key:
            row[2].value = value
            return
    raise AssertionError(f"模板里没有字段 {key}")


def main() -> int:
    with httpx.Client(base_url=BASE, timeout=30) as client:
        health = client.get("/api/health").json()
        assert health.get("app") == "resume-workbench", health

        created = client.post("/api/resumes/new", json={"name": "接口测试-网申导出"}).json()
        rid, revision = created["id"], created.get("revision") or 0
        print(f"[新建] {rid} revision={revision}")

        try:
            resp = client.get(f"/api/resumes/{rid}/online-export")
            assert resp.status_code == 200, resp.text
            assert XLSX in resp.headers.get("content-type", ""), resp.headers
            assert "filename*=UTF-8''" in resp.headers.get("content-disposition", ""), resp.headers
            print(f"[导出] {len(resp.content)} 字节")
            wb = load_workbook(BytesIO(resp.content))
            fill(wb["基本信息"], "name", "测试张明")
            fill(wb["基本信息"], "phone_number", "13800000000")
            modules = wb["模块"]
            for row in modules.iter_rows(min_row=2):
                if row[0].value == "education_background" and row[2].value == 1:
                    if row[3].value == "school":
                        row[5].value = "长沙理工大学"
                    elif row[3].value == "major":
                        row[5].value = "交通运输"
            buf = BytesIO()
            wb.save(buf)
            raw = buf.getvalue()

            preview = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("网申填写.xlsx", raw, XLSX)},
                data={"apply": "false"},
            )
            print(f"[预检] {preview.status_code} {preview.json()['diff']}")
            assert preview.status_code == 200, preview.text
            body = preview.json()
            assert body["ok"] and body["apply"] is False
            assert body["diff"]["basic_new"] == 2, body["diff"]
            assert body["diff"]["entries"] == 1, body["diff"]
            assert body["stats"]["ignored"] == 0, body["stats"]

            applied = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("网申填写.xlsx", raw, XLSX)},
                data={"apply": "true", "mode": "merge", "revision": str(revision)},
            )
            print(f"[导入] {applied.status_code} revision={applied.json().get('revision')}")
            assert applied.status_code == 200, applied.text
            assert applied.json()["revision"] == revision + 1

            got = client.get(f"/api/resumes/{rid}").json()
            online = got["data"]["online"]
            assert online["basic"]["name"] == "测试张明", online["basic"]
            assert online["basic"]["phone_number"] == "13800000000", online["basic"]
            assert online["modules"]["education_background"][0]["school"] == "长沙理工大学", online["modules"]
            # 只动 online，不碰简历其它部分
            assert got["data"]["design"] == created["data"]["design"]
            assert len(got["data"]["sections"]) == len(created["data"]["sections"])

            stale = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("网申填写.xlsx", raw, XLSX)},
                data={"apply": "true", "mode": "merge", "revision": "0"},
            )
            assert stale.status_code == 409, (stale.status_code, stale.text)
            print("[冲突] 过期 revision 被 409 挡住")

            broken = client.post(
                f"/api/resumes/{rid}/online-import",
                files={"file": ("坏文件.xlsx", b"not really a workbook", XLSX)},
                data={"apply": "false"},
            )
            assert broken.status_code == 400, (broken.status_code, broken.text)
            print("[坏文件] 400：" + broken.json()["detail"][:40])

            # 已有简历逐个导出，确认新接口不会因为真实数据里的空值/异形字段出错
            for item in client.get("/api/resumes").json()["items"]:
                if item["id"] == rid:
                    continue
                r = client.get(f"/api/resumes/{item['id']}/online-export")
                assert r.status_code == 200, (item["id"], r.status_code, r.text)
            print("[存量] 已有简历全部可导出")
        finally:
            client.delete(f"/api/resumes/{rid}")
            print("[清理] 临时简历已删除")

    print("[OK] 接口测试通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
