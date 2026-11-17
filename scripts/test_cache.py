"""查询缓存回归：同一简历二次查询必须走缓存，且结果与首次一致。

用法：
    .venv\\Scripts\\python.exe scripts\\test_cache.py

全池 19847 条首次打分约 4~5 秒（术语抽取占大头），这是缓存建立成本；
这里验证第二次查询、翻页、换筛选都在 300ms 内，并且排序结果不变。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import db, jobs  # noqa: E402


def main() -> int:
    resumes = db.list_resumes()
    if not resumes:
        print("跳过：简历库为空")
        return 0
    rid = next((r["id"] for r in resumes if "张伟" in (r.get("name") or "")), resumes[0]["id"])
    data = db.get_resume(rid)["data"]

    start = time.perf_counter()
    first = jobs.query(data=data, limit=120)
    first_cost = time.perf_counter() - start

    start = time.perf_counter()
    second = jobs.query(data=data, limit=120)
    second_cost = time.perf_counter() - start

    start = time.perf_counter()
    page2 = jobs.query(data=data, limit=120, offset=120)
    page2_cost = time.perf_counter() - start

    start = time.perf_counter()
    filtered = jobs.query(data=data, limit=120, school="湖南")
    filtered_cost = time.perf_counter() - start

    start = time.perf_counter()
    companies = jobs.company_rows(data=data, limit=30)
    company_cost = time.perf_counter() - start

    top_first = [(item["id"], item["match"]["score"]) for item in first["items"]]
    top_second = [(item["id"], item["match"]["score"]) for item in second["items"]]
    print(f"首次 {first_cost:.2f}s / 二次 {second_cost:.3f}s / 第2页 {page2_cost:.3f}s "
          f"/ 换筛选 {filtered_cost:.3f}s / 公司 {company_cost:.3f}s")
    print("缓存条数:", len(jobs._CACHE_STATE["terms"]), "术语,", len(jobs._CACHE_STATE["scores"]), "分数")

    wrong = []
    if top_first != top_second:
        wrong.append("二次查询排序结果与首次不一致")
    if len(page2["items"]) > 120:
        wrong.append("第 2 页返回条数超过 limit")
    if set(item["id"] for item in first["items"]) & set(item["id"] for item in page2["items"]):
        wrong.append("第 1 页与第 2 页出现重复岗位")
    if second_cost > 0.3:
        wrong.append(f"二次查询 {second_cost:.3f}s，超过 300ms")
    if page2_cost > 0.3:
        wrong.append(f"翻页 {page2_cost:.3f}s，超过 300ms")
    if filtered_cost > 0.3:
        wrong.append(f"换筛选 {filtered_cost:.3f}s，超过 300ms")
    if company_cost > 0.5:
        wrong.append(f"公司聚合 {company_cost:.3f}s，超过 500ms")

    if wrong:
        print("缓存回归失败：")
        for line in wrong:
            print(" -", line)
        return 1
    print("缓存回归通过：结果一致，二次查询与翻页/换筛选 <300ms，公司聚合 <500ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
