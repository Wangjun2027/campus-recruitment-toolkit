# -*- coding: utf-8 -*-
"""给已抓到的公告回填薪资（不联网，只读 body 重新提取）。

用法：
    python crawler/backfill_salary.py          # 干跑，只统计
    python crawler/backfill_salary.py --apply  # 写回 jobs.json（自动备份）
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, os.path.dirname(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from jobkit.fsutil import atomic_write_json, backup_json  # noqa: E402
from salary_fallback import extract_salary  # noqa: E402

PROVINCES = ("湖南", "湖北", "江西")
FILES = ("jobs.json", "jobs-online.json")


def main(apply: bool) -> int:
    total_jobs = total_filled = 0
    for prov in PROVINCES:
        for name in FILES:
            path = os.path.join(ROOT, prov, name)
            if not os.path.exists(path):
                continue
            payload = json.loads(open(path, encoding="utf-8").read())
            rows = payload.get("data") or []
            filled = 0
            for ann in rows:
                body = ann.get("body") or ""
                if not body:
                    continue
                salary = extract_salary(body)
                if not salary:
                    continue
                for job in ann.get("jobs") or []:
                    if (job.get("salary") or "").strip():
                        continue
                    job["salary"] = salary
                    filled += 1
            total_jobs += sum(len(a.get("jobs") or []) for a in rows)
            total_filled += filled
            if filled:
                print(f"{prov}/{name}: 回填 {filled} 条")
                if apply:
                    backup_json(path)
                    payload["updated_at"] = datetime.now().isoformat(timespec="seconds")
                    atomic_write_json(path, payload)
    print(f"共 {total_jobs} 个岗位，{'已回填' if apply else '可回填'} {total_filled} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main("--apply" in sys.argv))
