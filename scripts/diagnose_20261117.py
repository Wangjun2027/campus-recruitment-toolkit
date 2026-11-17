# -*- coding: utf-8 -*-
"""诊断脚本（只读，不写库）：复跑《系统诊断与优化方案-20261117.md》里的实测项。

用法：
    .venv\\Scripts\\python.exe scripts\\diagnose_20261117.py

覆盖：
1) 三份真实 PDF 的解析结果与结构异常（重复章节、空章节、断句、符号残留）
2) 章节标题判定边界
3) 学校名对姓名/城市字段的污染
4) 岗位库匹配字段的空值率与取值分布
5) 真实简历的匹配上下文与典型误判（全国岗、城市后缀）
6) 带简历查询的耗时
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import db, jobs, parsing  # noqa: E402

UPLOADS = ROOT / "data" / "uploads"
DB = ROOT / "data" / "workbench.db"


def line(title: str) -> None:
    print(f"\n== {title} ==")


def probe_parse() -> None:
    line("1. 真实 PDF 解析")
    for path in sorted(UPLOADS.glob("*.pdf")):
        try:
            text = parsing.extract_text(path.name, path.read_bytes())
            data = parsing.parse_resume_text(text)
        except Exception as exc:  # noqa: BLE001
            print(f"{path.name}: ERROR {type(exc).__name__}: {exc}")
            continue
        titles = [s["title"] for s in data["sections"]]
        dup = sorted({t for t in titles if titles.count(t) > 1})
        issues = []
        if dup:
            issues.append(f"重复章节 {dup}")
        for sec in data["sections"]:
            if sec["type"] == "entries":
                for entry in sec.get("entries", []):
                    if not entry.get("header") and not entry.get("bullets"):
                        issues.append(f"[{sec['title']}] 空条目")
                    if str(entry.get("header") or "").endswith(("。", "；", ";")):
                        issues.append(f"[{sec['title']}] 断句成条目头: {entry['header'][:30]}")
                    for bullet in entry.get("bullets") or []:
                        if str(bullet).lstrip().startswith(("●", "•")):
                            issues.append(f"[{sec['title']}] 符号残留: {str(bullet)[:20]}")
        print(f"\n{path.name}")
        print("  basics:", json.dumps(data["basics"], ensure_ascii=False))
        print("  sections:", [(s["title"], len(s.get("entries", []))) for s in data["sections"]])
        print("  issues:", issues or "无")


def probe_section_rules() -> None:
    line("2. 章节标题判定边界")
    for raw in ("熟悉技能要求", "获得荣誉", "参与项目", "任职要求", "个人简历", "专业技能"):
        print(f"  {raw!r} -> {parsing._is_section_header(raw)}")


def probe_basics() -> None:
    line("3. 学校名对 basics 的污染")
    sample = "长沙理工大学\n交通运输 本科\n电话 13800000000\n邮箱 a@b.com"
    print(" ", json.dumps(parsing.parse_resume_text(sample)["basics"], ensure_ascii=False))


def probe_fields() -> None:
    line("4. 岗位库匹配字段")
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    total = conn.execute("select count(*) from jobs").fetchone()[0]
    print("  jobs:", total)
    for col in ("degree", "majors", "city", "keywords", "descript", "require"):
        empty = conn.execute(
            f"select count(*) from jobs where trim(coalesce({col},''))=''"
        ).fetchone()[0]
        print(f"  {col}: 空 {empty}/{total} = {empty / total * 100:.1f}%")
    print("  degree top:", [(r["degree"], r["c"]) for r in conn.execute(
        "select degree, count(*) c from jobs group by degree order by c desc limit 6")])
    print("  city top:", [(r["city"], r["c"]) for r in conn.execute(
        "select city, count(*) c from jobs group by city order by c desc limit 6")])
    print("  city='全国':", conn.execute("select count(*) from jobs where city='全国'").fetchone()[0])


def probe_match() -> None:
    line("5. 匹配上下文与典型误判")
    rid = None
    for row in sqlite3.connect(f"file:{DB}?mode=ro", uri=True).execute(
            "select id, name, source from resumes"):
        if row[2] and row[2].endswith(".pdf"):
            rid = row[0]
            print(f"  使用简历 {row[1]} ({row[2]})")
            break
    if not rid:
        print("  库里没有 PDF 来源的简历，跳过")
        return
    data = db.get_resume(rid)["data"]
    ctx = jobs.resume_context(data)
    print("  resume_context:", json.dumps(ctx, ensure_ascii=False))
    print("  major:", repr(jobs.resume_major(data)), "degree:", jobs.resume_degree(data))

    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    data_nation = json.loads(json.dumps(data))
    data_nation["basics"]["city"] = "长沙"
    for row in conn.execute("select * from jobs where city='全国' limit 2"):
        res = jobs.match_one(data_nation, dict(row))
        gate = [(g["name"], g["status"], g["note"]) for g in res["gates"] if g["name"] == "工作地"]
        print(f"  全国岗 {row['title'][:18]} -> score {res['score']} {gate}")

    data_suffix = json.loads(json.dumps(data))
    data_suffix["basics"]["city"] = "长沙市"
    for row in conn.execute("select * from jobs where city='长沙' limit 2"):
        res = jobs.match_one(data_suffix, dict(row))
        gate = [(g["name"], g["status"], g["note"]) for g in res["gates"] if g["name"] == "工作地"]
        print(f"  长沙岗 {row['title'][:18]} -> {gate}")


def probe_perf() -> None:
    line("6. 带简历查询耗时")
    rid = None
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    for row in conn.execute("select id, source from resumes"):
        if row[1] and row[1].endswith(".pdf"):
            rid = row[0]
            break
    data = db.get_resume(rid)["data"] if rid else None
    for label, fn in (("query(limit=120)", lambda: jobs.query(limit=120, data=data)),
                      ("company_rows(limit=30)", lambda: jobs.company_rows(limit=30, data=data))):
        t0 = time.perf_counter()
        fn()
        print(f"  {label}: {time.perf_counter() - t0:.3f}s")


def main() -> int:
    probe_parse()
    probe_section_rules()
    probe_basics()
    probe_fields()
    probe_match()
    probe_perf()
    return 0


if __name__ == "__main__":
    sys.exit(main())
