"""JD 分析回归：普通岗位的「招聘」版头不能算硬性要求。

用法：
    .venv\\Scripts\\python.exe scripts\\test_analysis.py

复现 2026-11-17 截图里的误判：JD 写「招聘岗位 / 招聘要求」时，旧逻辑把
「招聘岗位」里的「招聘岗」当成招聘岗（HR）证据，于是「招聘」进了关键词、
硬性要求和「简历里没有证据」，还推高了缺失比例。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import analysis  # noqa: E402

DATA = {
    "basics": {"name": "测试", "city": "长沙"},
    "sections": [{
        "title": "教育经历",
        "type": "entries",
        "entries": [{
            "header": "某大学 | 土木工程（本科）",
            "meta": "2020.09 - 2024.06",
            "bullets": ["主修结构力学、混凝土结构设计"],
        }],
    }],
}


def main() -> int:
    wrong = []

    def check(name: str, got, want):
        if got != want:
            wrong.append(f"{name}: 期望 {want!r}，实际 {got!r}")

    jd = """招聘岗位：土木工程师
岗位职责：负责混凝土道面结构设计。
招聘要求：
1. 本科及以上，土木工程专业；
2. 熟悉 ABAQUS、CAD。"""
    normal = analysis.analyze_rule(DATA, jd)
    check("普通岗位不抽「招聘」", "招聘" in normal["terms"], False)
    check("普通岗位硬性要求不含「招聘」",
          [m["term"] for m in normal["must_have"] if m["term"] == "招聘"], [])
    check("普通岗位缺失项不含「招聘」", [t for t in normal["missing"] if t == "招聘"], [])
    check("土木要求仍被识别", "土木" in normal["terms"], True)

    hr = """招聘专员
岗位职责：负责校园招聘渠道维护。
任职要求：1. 本科及以上；2. 熟悉招聘流程与渠道。"""
    recruiting = analysis.analyze_rule(DATA, hr)
    check("招聘岗保留「招聘」", "招聘" in recruiting["terms"], True)

    if wrong:
        print("JD 分析回归失败：")
        for line in wrong:
            print(" -", line)
        return 1
    print("JD 分析回归通过：普通岗位的「招聘」版头已被过滤，招聘岗保留")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
