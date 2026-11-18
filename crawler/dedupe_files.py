# -*- coding: utf-8 -*-
r"""把已入库的非校内数据按岗位去重，不重新联网。

crawl.py 里原来的 dedupe_rows() 只按「公告标题 + 日期」合并同一条公告的多校转载，
公告被同一家企业隔几天重发时（湖北中基汇程连发 5 次、湖南南华科林电气连发 2 次），
岗位还是会在页面上重复出现；省平台三校的在线职位也会把同一个岗位挂在三个子站各一次。
crawl.py 已补 dedupe_jobs()（企业 + 岗位名 + 薪资 + 事件身份），本脚本把它套用到
已经抓好的四份数据上，省一次全量重抓：

    <仓库根目录>\非校内招聘信息\湖北\jobs.json
    <仓库根目录>\非校内招聘信息\湖南\jobs.json
    <仓库根目录>\非校内招聘信息\江西\jobs.json
    <仓库根目录>\非校内招聘信息\江西\jobs-online.json

做三件事：逐份去重 → 原子写回（写前备份成 jobs.备份-时间.json）→ 重建 index.html。
简历工作台下次 `/api/jobs/sync` 或重启时会读去重后的文件。

用法
  python crawler/dedupe_files.py
  python crawler/dedupe_files.py --dry-run     # 只报数，不改文件
  python crawler/dedupe_files.py --no-index    # 不重建页面
"""

import argparse
import json
import os
import shutil
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from crawl import build_index, dedupe_jobs  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = [
    os.path.join(ROOT, "湖北", "jobs.json"),
    os.path.join(ROOT, "湖南", "jobs.json"),
    os.path.join(ROOT, "江西", "jobs.json"),
    os.path.join(ROOT, "江西", "jobs-online.json"),
]


def dedupe_file(path, dry_run=False):
    with open(path, encoding="utf-8") as fh:
        payload = json.load(fh)
    old_events = len(payload.get("data") or [])
    old_jobs = sum(len(ev.get("jobs") or []) for ev in payload.get("data") or [])
    old_data = payload.get("data") or []
    old_count = payload.get("count")
    data = dedupe_jobs(payload.get("data") or [])
    new_jobs = sum(len(ev.get("jobs") or []) for ev in data)
    payload["data"] = data
    payload["count"] = new_jobs
    if "announcements" in payload:
        payload["announcements"] = len(data)
    print(f"{os.path.relpath(path, ROOT)}: 公告 {old_events}→{len(data)}，岗位 {old_jobs}→{new_jobs}（去掉 {old_jobs - new_jobs}）")
    if dry_run:
        return
    if data == old_data and old_count == new_jobs:
        print("  无重复可去，跳过备份和写回")
        return
    payload["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    payload["dedupe_note"] = "岗位级去重：企业+岗位名+薪资+事件身份，重复只留信息最全的一份"
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    shutil.copy2(path, os.path.join(os.path.dirname(path), f"jobs.备份-{stamp}.json"))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser(description="非校内数据岗位级去重（不联网）")
    ap.add_argument("--dry-run", action="store_true", help="只报数，不改文件")
    ap.add_argument("--no-index", action="store_true", help="不重建 index.html")
    args = ap.parse_args()

    for path in FILES:
        if not os.path.exists(path):
            print(f"跳过（不存在）：{path}")
            continue
        dedupe_file(path, args.dry_run)
    if not args.dry_run and not args.no_index:
        build_index()


if __name__ == "__main__":
    main()
