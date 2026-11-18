# -*- coding: utf-8 -*-
r"""江西省 10 所推免高校「在线职位」抽取（补充岗位池 + 非校内页面）。

背景：这 10 所在省平台 `jxdxsjy.jx.edu.cn` 都有子站（`/ncu`、`/ecjtu`、`/ecut`、`/nchu`、
`/jxust`、`/jci`、`/jxau`、`/jxutcm`、`/jxnu`、`/jxufejob`），子站导航里有独立的「岗位搜索」：
`/<子站>/job/search`，20 条/页，按发布日期倒序，分页 `/<子站>/job/search/doma/<子站>/domain/<子站>/page/N`。
云就业那几所（南昌大学、江西财经等）公告接口本来就通，这份在线职位是给「公告接口不通/没有公告」的学校兜底，
同时也让非校内页面能看到全部 10 所（页面学校筛选按 schools 命中）。

卡片结构（解压后，`unzip(Base64.decode(...))` 与列表页同款）：
  <a href=".../company/view/id/21226">苏州金螳螂建筑装饰股份有限公司</a>
  <div><ul><li>建筑业</li><li>1000-5000人</li></ul></div>
  <div class="name"><a href=".../job/view/id/231115" title="装饰深化设计">…</a><span>2026-11-13</span></div>
  <div class="salary"><p class="text-orange">7000-8000</p><ul><li>江苏省苏州市市辖区</li><li>全职</li><li>本科</li></ul></div>

职位详情页 `/job/view/id/...` 正文用私有区字体码（&#xE9F2; 之类），解出来是乱码，不可用；
所以只取列表页字段（公司 / 岗位 / 日期 / 薪资 / 城市 / 学历），职责与要求留空。

产物：`<仓库根目录>\非校内招聘信息\江西\jobs-online.json`
（放在「非校内」目录下，简历工作台按路径判定 kind=非校内，与公告岗位分开统计）

用法
  python crawl_online_jx.py                 # 三校，30 天窗口
  python crawl_online_jx.py --days 90
  python crawl_online_jx.py --school nchu
"""

import argparse
import base64
import json
import os
import re
import shutil
import ssl
import time
import urllib.request
import zlib
from datetime import datetime, timedelta

from crawl import _same_content, dedupe_jobs, merge_previous

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_PATH = os.path.join(os.path.dirname(BASE_DIR), "江西", "jobs-online.json")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

SCHOOLS = [
    ("南昌大学", "ncu"),
    ("华东交通大学", "ecjtu"),
    ("东华理工大学", "ecut"),
    ("南昌航空大学", "nchu"),
    ("江西理工大学", "jxust"),
    ("景德镇陶瓷大学", "jci"),
    ("江西农业大学", "jxau"),
    ("江西中医药大学", "jxutcm"),
    ("江西师范大学", "jxnu"),
    ("江西财经大学", "jxufejob"),
]
HOST = "https://jxdxsjy.jx.edu.cn"
DELAY = 0.5
MAX_PAGES = 40

CARD = re.compile(
    r'<a[^>]+href="([^"]*/company/view/id/\d+)"[^>]*>(?P<company>[^<]+)</a>'
    r'[\s\S]{0,600}?<div class="name">\s*<a[^>]+href="(?P<url>[^"]*/job/view/id/\d+)"[^>]*title="(?P<title>[^"]*)"'
    r'[\s\S]{0,300}?<span>(?P<date>\d{4}-\d{1,2}-\d{1,2})</span>'
    r'[\s\S]{0,300}?<div class="salary">\s*<p[^>]*>(?P<salary>[^<]*)</p>\s*<ul>'
    r'\s*<li>(?P<city>[^<]*)</li>\s*<li>(?P<nature>[^<]*)</li>\s*<li>(?P<degree>[^<]*)</li>'
)


def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30, context=CTX) as r:
        return r.read().decode("utf-8", "ignore")


def decode(page):
    out = []
    for blob in re.findall(r'unzip\("([A-Za-z0-9+/=]+)"\)', page):
        try:
            text = zlib.decompress(base64.b64decode(blob + "=" * (-len(blob) % 4)), 15).decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            continue
        for _ in range(10):
            if "<" in text:
                break
            body = re.sub(r"\s+", "", text[6:] if text[:6].startswith("view") else text)
            text = base64.b64decode(body + "=" * (-len(body) % 4)).decode("utf-8", "ignore")
        out.append(text)
    return "\n".join(out)


def list_url(sub, page):
    base = f"{HOST}/{sub}/job/search"
    return base if page == 1 else f"{base}/doma/{sub}/domain/{sub}/page/{page}"


def school_jobs(school, sub, cutoff):
    events, pages = [], 0
    for page in range(1, MAX_PAGES + 1):
        try:
            inner = decode(fetch(list_url(sub, page)))
        except Exception as exc:  # noqa: BLE001
            print(f"  {school} 第 {page} 页失败 {type(exc).__name__}")
            break
        cards = [m.groupdict() for m in CARD.finditer(inner)]
        if not cards:
            print(f"  {school} 第 {page} 页无卡片（停止）")
            break
        pages = page
        oldest = min(c["date"] for c in cards)
        fresh = [c for c in cards if c["date"] >= cutoff]
        for c in fresh:
            events.append({
                "school": school,
                "company": c["company"].strip(),
                "date": c["date"],
                "time": "",
                "loc": c["city"].strip(),
                "url": c["url"],
                "jobs": [{
                    "title": c["title"].strip(),
                    "salary": c["salary"].strip(),
                    "degree": c["degree"].strip(),
                    "majors": [],
                    "city": c["city"].strip(),
                    "headcount": "",
                    "descript": "",
                    "require": "",
                    "keywords": c["nature"].strip(),
                    "welfare": "",
                    "publish_id": c["url"].rsplit("/", 1)[-1],
                    "job_url": c["url"],
                }],
            })
        print(f"  {school} 第 {page} 页 {len(cards)} 条，窗口内 {len(fresh)} 条，最早 {oldest}")
        if oldest < cutoff:
            break
        time.sleep(DELAY)
    return events, pages


def main():
    ap = argparse.ArgumentParser(description="江西三校在线职位抽取")
    ap.add_argument("--days", type=int, default=30, help="本次抓取发布时间窗口（天，默认 30）；旧记录保留")
    ap.add_argument("--school", help="只跑含该关键词的子站前缀，如 nchu")
    args = ap.parse_args()

    cutoff = (datetime.now() - timedelta(days=args.days)).strftime("%Y-%m-%d")
    targets = [(n, s) for n, s in SCHOOLS if not args.school or args.school in s]
    print(f"窗口 {cutoff} 之后，目标 {len(targets)} 所")

    all_events = []
    for name, sub in targets:
        evs, pages = school_jobs(name, sub, cutoff)
        print(f"{name}: {len(evs)} 条职位，翻了 {pages} 页")
        all_events.extend(evs)

    seen, deduped = set(), []
    for ev in all_events:
        key = (ev["school"], ev["company"], ev["jobs"][0]["title"], ev["date"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(ev)

    # 同一岗位会被三个子站各挂一次（id 相同），按企业+岗位+薪资+城市再合一次，
    # 只留信息最全的一份，学校名并进 schools（index 的学校筛选按 schools 命中）。
    # 旧在线职位全部保留；新抓到的重复岗位交给 dedupe_jobs 合并
    deduped = dedupe_jobs(merge_previous(OUT_PATH, deduped))

    payload = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "announcements": len(deduped),
        "count": sum(len(e.get("jobs") or []) for e in deduped),
        "scope": f"江西省平台三校在线职位，本次抓取发布 {cutoff} 之后；旧记录保留",
        "data": sorted(deduped, key=lambda e: (e["date"], e["school"]), reverse=True),
    }
    old_payload = {}
    if os.path.exists(OUT_PATH):
        try:
            with open(OUT_PATH, encoding="utf-8") as fh:
                old_payload = json.load(fh)
        except (OSError, ValueError):
            old_payload = {}
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    if os.path.exists(OUT_PATH) and not _same_content(old_payload, payload):
        stamp = datetime.fromtimestamp(os.path.getmtime(OUT_PATH)).strftime("%Y%m%d-%H%M")
        shutil.copy2(OUT_PATH, os.path.join(os.path.dirname(OUT_PATH), f"jobs-online.备份-{stamp}.json"))
    elif os.path.exists(OUT_PATH):
        print("  在线职位无新增/变化，跳过本次备份")
    json.dump(payload, open(OUT_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"\n共 {len(deduped)} 条，已写入 {OUT_PATH}")
    by_school = {}
    for ev in deduped:
        by_school[ev["school"]] = by_school.get(ev["school"], 0) + 1
    print("按校:", by_school)


if __name__ == "__main__":
    main()
