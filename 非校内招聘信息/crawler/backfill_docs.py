# -*- coding: utf-8 -*-
"""定向补字段：只对“已有岗位但缺专业/人数/学历”的公告重取一次详情，
把附件（PDF/DOCX/图片）或 HTML 岗位表里的对应字段按岗位名补进空缺。

原则：
- 只补空，不覆盖已有值；
- 只增不删，岗位条数保持不变；
- 新值要过基本校验（专业不能是城市名、人数必须带数字、学历必须是常见档）。

用法：
    python crawler/backfill_docs.py --sample 60      # 抽样估算补全率，不写盘
    python crawler/backfill_docs.py --apply          # 全量执行并写回（自动备份）
"""
from __future__ import annotations

import json
import os
import random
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
from jobkit.docread import _CITY_WORDS  # noqa: E402
from jobkit.fsutil import atomic_write_json, backup_json  # noqa: E402

FIELDS = ("majors", "headcount", "degree")
DEGREES = re.compile(r"博士|硕士|本科|大专|不限|研究生")
# 只认真正的表头，避免“按招聘岗位人数择优”这类叙述误命中
TABLE_HEADER = re.compile(
    r"岗位名称?[\s　]*(?:人数|招聘人数)|(?:招聘人数|需求人数)[\s　]*学历|学历[\s　]*专业")


def _norm(s):
    return re.sub(r"[\s\u3000·•\-—_/（）()]+", "", str(s or ""))


def _source(province, school):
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


def _valid(field, value):
    if field == "majors":
        vals = [v for v in value or [] if v and v not in _CITY_WORDS
                and not re.fullmatch(r"[\u4e00-\u9fa5]{2,4}市", v)]
        return vals if vals else None
    text = str(value or "").strip()
    if field == "headcount":
        return text if re.search(r"\d", text) and len(text) <= 12 else None
    if field == "degree":
        return text if DEGREES.search(text) and len(text) <= 20 else None
    return text or None


def _plan(ann, new_jobs):
    """返回 [(job, field, value)]，只针对能按岗位名对上、且原值为空的情况。"""
    old_jobs = ann.get("jobs") or []
    pairs, used = [], set()
    for job in old_jobs:
        t = _norm(job.get("title"))
        if len(t) < 2:
            continue
        exact = [i for i, nj in enumerate(new_jobs or []) if _norm(nj.get("title")) == t]
        loose = [i for i, nj in enumerate(new_jobs or [])
                 if i not in exact and _norm(nj.get("title"))
                 and (t in _norm(nj.get("title")) or _norm(nj.get("title")) in t)]
        idx = exact[0] if exact else (loose[0] if len(loose) == 1 else None)
        if idx is None or idx in used:
            continue
        nj = new_jobs[idx]
        used.add(idx)
        for f in FIELDS:
            if job.get(f):
                continue
            v = _valid(f, nj.get(f))
            if v:
                pairs.append((job, f, v))
    return pairs


def _process(province, ann):
    src = _source(province, ann.get("school") or "")
    if not src:
        return [], "无来源配置"
    try:
        detail = _refetch(src, ann)
    except Exception as exc:  # noqa: BLE001
        return [], f"{type(exc).__name__}: {exc}"
    if not detail:
        return [], "空详情"
    pairs = _plan(ann, detail.get("jobs") or [])
    return pairs, "ok" if pairs else "无新增"


def main(sample=0, apply=False, tables_only=False):
    stats = {"targets": 0, "done": 0, "improved": 0,
             "majors": 0, "headcount": 0, "degree": 0, "errors": 0}
    for province in ("湖南", "湖北", "江西"):
        path = os.path.join(ROOT, province, "jobs.json")
        if not os.path.exists(path):
            continue
        payload = json.loads(open(path, encoding="utf-8").read())
        rows = payload.get("data") or []
        targets = [a for a in rows
                   if a.get("jobs") and any(
                       (not j.get("majors")) or (not j.get("headcount")) for j in a["jobs"])]
        if tables_only:
            targets = [a for a in targets if TABLE_HEADER.search(a.get("body") or "")]
        if sample:
            targets = random.Random(7).sample(targets, min(sample, len(targets)))
        print(f"{province}: 目标 {len(targets)} 条")
        stats["targets"] += len(targets)
        if not sample and not apply:
            continue
        changed = 0
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda a: _process(province, a), targets))
        for ann, (pairs, msg) in zip(targets, results):
            stats["done"] += 1
            if msg not in ("ok", "无新增"):
                stats["errors"] += 1
                if stats["errors"] <= 10:
                    print(f"  × {ann.get('url')} {msg}")
                continue
            if not pairs:
                continue
            for job, f, v in pairs:
                job[f] = v
                stats[f] += 1
            changed += 1
            print(f"  ✓ {ann.get('school')} {(ann.get('title') or '')[:24]} 补 {len(pairs)} 项")
        print(f"  {province}: 补全 {changed}/{len(targets)} 条公告")
        if changed:
            stats["improved"] += changed
            if sample:
                continue
            backup_json(path)
            payload["updated_at"] = datetime.now().isoformat(timespec="seconds")
            atomic_write_json(path, payload)
    print(json.dumps(stats, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    args = sys.argv
    n = 0
    if "--sample" in args:
        n = int(args[args.index("--sample") + 1])
    raise SystemExit(main(sample=n, apply="--apply" in args, tables_only="--tables" in args))
