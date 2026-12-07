# -*- coding: utf-8 -*-
"""岗位库构建入口。

用法：
    python -m jobkit.build                  # 全量：合并库 + 三个省页
    python -m jobkit.build --province 湖南   # 只重建湖南
    python -m jobkit.build --no-page        # 只出 JSON，不生成页面
    python -m jobkit.build --report         # 附带字段完整度报告

产物：
    E:/就业/岗位库/companies.json           合并全部来源的「公司—岗位」索引
    E:/就业/岗位库/index.html               按公司浏览的统一页面
    E:/就业/{省}/校内岗位/companies.json     该省校内岗位索引（页面只放校内岗位）
    E:/就业/{省}/校内岗位/index.html         该省按公司浏览的页面
"""
from __future__ import annotations

import argparse
import json
import os

from .company_index import build, build_lite
from .render import write_page
from .sources import PROVINCES, load_all

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE_DIR = os.path.join(ROOT, "岗位库")

PROVINCE_TITLES = {
    "湖南": ("湖南高校校内岗位", "按公司浏览，点击展开该公司全部岗位；数据来自各校就业网岗位接口"),
    "湖北": ("湖北高校校内岗位", "按公司浏览，点击展开该公司全部岗位；数据来自各校就业网岗位接口"),
    "江西": ("江西高校校内岗位", "按公司浏览，点击展开该公司全部岗位；数据来自各校就业网岗位接口"),
}


def _write_json(path: str, payload: dict) -> int:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return os.path.getsize(path)


def _summary(index: dict) -> str:
    stats = index["stats"]
    return (
        f"{stats['raw_records']} 条原始记录 → 有效 {stats['valid_records']} → "
        f"去重后 {stats['unique_jobs']} 个岗位 / {stats['companies']} 家公司"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="构建公司—岗位两级岗位库")
    parser.add_argument("--province", default="", help="只重建某个省")
    parser.add_argument("--no-page", action="store_true", help="只写 JSON，不生成 HTML")
    parser.add_argument("--report", action="store_true", help="打印字段完整度报告")
    parser.add_argument("--max-jobs", type=int, default=0,
                        help="页面内每家公司最多内联多少个岗位（0 = 全部）")
    parser.add_argument("--merged-page", action="store_true",
                        help="额外生成合并库的 HTML（数据量大，默认只出 JSON）")
    args = parser.parse_args()

    provinces = [args.province] if args.province else list(PROVINCES)

    # ---------- 合并库：给工作台和程序读，默认不生成页面 ----------
    # 19918 条源记录内联成一个 HTML 会到 5MB 以上，页面加载不划算；
    # 人看的界面由简历工作台提供，这里只留结构化数据。
    records, sources = load_all()
    merged = build(records)
    size = _write_json(os.path.join(STORE_DIR, "companies.json"), merged)
    print(f"[合并] {_summary(merged)}  → 岗位库/companies.json ({size/1048576:.1f} MB)")
    lite = build_lite(merged)
    lite_size = _write_json(os.path.join(STORE_DIR, "companies-lite.json"), lite)
    print(f"[合并] 轻量投影（公司画像 + publish_id） → 岗位库/companies-lite.json "
          f"({lite_size/1048576:.1f} MB，供简历工作台读取)")

    if args.merged_page and not args.no_page:
        html_size = write_page(
            merged, os.path.join(STORE_DIR, "index.html"),
            title="就业岗位库",
            subtitle="全部省份、全部来源的岗位按公司聚合，点击公司展开其岗位",
            updated_at=merged.get("generated_at", ""),
            max_jobs=args.max_jobs,
        )
        print(f"[合并] 页面 → 岗位库/index.html ({html_size/1048576:.1f} MB)")

    # ---------- 各省校内岗位 ----------
    for province in provinces:
        if province not in PROVINCES:
            print(f"[跳过] 未知省份 {province}")
            continue
        rows, _ = load_all(only_province=province, only_kinds=("校内",))
        if not rows:
            print(f"[{province}] 没有校内岗位数据，跳过")
            continue
        index = build(rows)
        base = os.path.join(ROOT, province, "校内岗位")
        json_size = _write_json(os.path.join(base, "companies.json"), index)
        print(f"[{province}] {_summary(index)}  → companies.json ({json_size/1048576:.1f} MB)")
        if not args.no_page:
            title, subtitle = PROVINCE_TITLES.get(province, (f"{province}高校校内岗位", ""))
            html_size = write_page(
                index, os.path.join(base, "index.html"),
                title=title, subtitle=subtitle,
                updated_at=index.get("generated_at", ""),
                max_jobs=args.max_jobs,
            )
            print(f"[{province}] 页面 → index.html ({html_size/1048576:.1f} MB)")

    if args.report:
        print("\n--- 来源文件 ---")
        for item in sources:
            flag = "OK " if item["exists"] else "缺失"
            print(f"  {flag} {item['province']}/{item['kind']}  {item['count']:>5} 条  {item['path']}")
        stats = merged["stats"]
        print("\n--- 清理结果 ---")
        print(f"  原始记录      {stats['raw_records']}")
        print(f"  有效记录      {stats['valid_records']}")
        print(f"  剔除无效      {stats['dropped_total']}  {stats['dropped'] or ''}")
        print(f"  合并重复      {stats['duplicates_merged']}")
        print(f"  唯一岗位      {stats['unique_jobs']}")
        print(f"  公司          {stats['companies']}（有平台 company_id {stats['companies_with_platform_id']}）")
        print(f"  无企业归属    {stats['jobs_without_company']}")
        print("\n--- 岗位字段完整度 ---")
        for key, value in stats["job_coverage"].items():
            print(f"  {key:14s} {value:5.1f}%")
        print("\n--- 公司字段完整度 ---")
        for key, value in stats["company_coverage"].items():
            print(f"  {key:14s} {value:5.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
