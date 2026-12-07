"""冒烟测试：生成一份样例校招简历 -> 上传解析 -> JD 分析 -> 导出 DOCX。

用法：.venv\\Scripts\\python.exe scripts\\smoke_test.py   （需先启动服务）
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import httpx
from docx import Document

BASE = "http://127.0.0.1:8765"
ROOT = Path(__file__).resolve().parent.parent

SAMPLE = """张明
求职意向：交通运输规划 / 数据分析
手机：13800001111    邮箱：zhangming@example.com    城市：长沙
教育背景
长沙理工大学 | 交通运输（本科） | 2021.09 - 2025.06
- 主修交通规划、交通调查与数据分析，GPA 3.6/4.0
工作/实习经历
长沙市交通运输局 | 规划科实习生 | 2024.07 - 2024.09
- 参与五一商圈交通调查，完成 1200 份问卷回收与清洗
- 用 Excel 与 SPSS 分析高峰时段客流，输出 8 页分析报告
项目经历
校园周边交通优化方案 | 课程项目 | 2024.03 - 2024.06
- 负责数据采集与建模，用 TransCAD 完成 3 条道路流量分配
- 方案被评为学院优秀课程项目
技能证书
英语 CET-6；熟练使用 SPSS、Excel、TransCAD；Python 基础
"""

JD = """岗位职责：
1. 负责城市交通运行数据的采集、清洗与分析，输出拥堵研判报告；
2. 参与交通规划项目，使用 TransCAD、VISUM 完成交通模型搭建与方案比选；
3. 配合团队完成数据可视化看板。
任职要求：
1. 交通运输、城乡规划、统计学等相关专业本科及以上；
2. 熟练掌握 SPSS、Excel、SQL，了解 Python 数据分析；
3. 具备较强的报告撰写与沟通能力，有交通调查项目经验优先。
"""


def make_docx(text: str) -> bytes:
    doc = Document()
    for line in text.splitlines():
        if line.startswith("- "):
            doc.add_paragraph(line[2:], style="List Bullet")
        else:
            doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def main() -> int:
    client = httpx.Client(base_url=BASE, timeout=30)
    assert client.get("/api/health").json()["ok"], "服务未启动"

    raw = make_docx(SAMPLE)
    files = {"file": ("样例简历.docx", raw, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}
    r = client.post("/api/resumes/upload", files=files)
    r.raise_for_status()
    resume = r.json()
    print("== 解析结果 ==")
    print(json.dumps(resume["data"], ensure_ascii=False, indent=2)[:2600])

    assert resume["data"]["basics"]["name"], "没识别到姓名"

    r = client.post("/api/analyze", json={"resume_id": resume["id"], "jd": JD})
    r.raise_for_status()
    analysis = r.json()
    print("\n== JD 分析 ==")
    print("mode:", analysis["mode"], "score:", analysis["score"])
    print("missing:", analysis.get("missing"))
    print("risks:", analysis.get("risks"))

    r = client.post("/api/export", json={"resume_id": resume["id"]})
    r.raise_for_status()
    out = ROOT / "data" / "exports" / "_smoke.docx"
    out.write_bytes(r.content)
    doc = Document(io.BytesIO(r.content))
    print(f"\n== 导出 ==  {len(r.content)} bytes, {len(doc.paragraphs)} 段 -> {out}")
    print("首段:", doc.paragraphs[0].text)

    r = client.post(f"/api/resumes/{resume['id']}/versions", json={})
    print("版本:", r.json())
    client.delete(f"/api/resumes/{resume['id']}")
    print("\n冒烟测试通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
