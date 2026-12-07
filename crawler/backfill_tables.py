# -*- coding: utf-8 -*-
"""定向重抓：正文里带岗位表、但现有 jobs 缺专业/人数字段的公告。

只处理命中的公告，重新取一次详情、用新的 HTML 表格解析补岗位；
新结果字段更全才替换，否则原样保留。

用法：
    python crawler/backfill_tables.py --dry-run   # 只统计会重抓多少条
    python crawler/backfill_tables.py             # 执行并写回（自动备份）
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, os.path.dirname(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

import crawl  # noqa: E402
from jobkit.fsutil import atomic_write_json, backup_json  # noqa: E402

PAT = re.compile(r"岗位\s*人数|人数\s*学历|学历\s*专业|专业\s*(?:工作经验|相关要求)")
FIELDS = ("majors", "headcount", "degree", "require")


def _score(jobs) -> int:
    n = 0
    for j in jobs or []:
        for f in FIELDS:
            v = j.get(f)
            if v:
                n += 1
    return n


def _weak(jobs) -> bool:
    return any((not (j.get("majors") or [])) or not (j.get("headcount") or "") for j in jobs or [])


def _source(province: str, school: str):
    for src in crawl.SOURCES.get(province, []):
        if src["school"] == school:
            return src
    return None


def _refetch(src, ann):
    if src["kind"] == "whu":
        rid = re.search(r"recruitmentId=([0-9a-f]+)", ann.get("url") or "")
        if not rid:
            return None
        it = {"id": rid.group(1), "url": ann["url"], "company": ann.get("company") or "",
              "title": ann.get("title") or "", "date": ann.get("date") or "", "type": 1}
        return crawl.parse_whu_detail(src, it)
    html = crawl.fetch(ann["url"], retry_404=True, quick_404=True)
    if src["kind"] == "cailifang":
        return crawl.parse_cailifang_detail(html, ann["url"])
    return crawl.parse_hust_detail(html, ann["url"])


def _process(province: str, ann: dict) -> tuple[int, int, str]:
    src = _source(province, ann.get("school") or "")
    if not src:
        return 0, 0, "无来源配置"
    try:
        detail = _refetch(src, ann)
    except Exception as exc:  # noqa: BLE001
        return 0, 0, f"{type(exc).__name__}: {exc}"
    if not detail:
        return 0, 0, "空详情"
    new_jobs = detail.get("jobs") or []
    new_jobs = crawl.refine_jobs(new_jobs, detail.get("body") or "")
    old_score, new_score = _score(ann.get("jobs")), _score(new_jobs)
    if new_score <= old_score:
        return new_score, old_score, "无提升"
    ann["jobs"] = new_jobs
    if len(detail.get("body") or "") > len(ann.get("body") or ""):
        ann["body"] = detail["body"]
    if detail.get("expired"):
        ann["expired"] = detail["expired"]
    return new_score, old_score, "已替换"


def main(dry: bool) -> int:
    total = 0
    for province in ("湖南", "湖北", "江西"):
        for name in ("jobs.json", "jobs-online.json"):
            path = os.path.join(ROOT, province, name)
            if not os.path.exists(path):
                continue
            payload = json.loads(open(path, encoding="utf-8").read())
            rows = payload.get("data") or []
            targets = [a for a in rows
                       if PAT.search(a.get("body") or "") and _weak(a.get("jobs"))]
            if not targets:
                continue
            print(f"{province}/{name}: 命中 {len(targets)} 条")
            if dry:
                total += len(targets)
                continue
            changed = 0
            with ThreadPoolExecutor(max_workers=4) as pool:
                for ann, (new_s, old_s, msg) in zip(targets, pool.map(lambda a: _process(province, a), targets)):
                    if msg == "已替换":
                        changed += 1
                        print(f"  ✓ {ann.get('school')} {ann.get('title','')[:24]} {old_s}→{new_s}")
                    elif msg not in ("无提升",):
                        print(f"  × {ann.get('url')} {msg}")
                    time.sleep(0.05)
            print(f"  {province}/{name}: 替换 {changed}/{len(targets)}")
            total += changed
            if changed:
                backup_json(path)
                payload["updated_at"] = datetime.now().isoformat(timespec="seconds")
                atomic_write_json(path, payload)
    print(f"合计{'将重抓' if dry else '替换'} {total} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main("--dry-run" in sys.argv))
