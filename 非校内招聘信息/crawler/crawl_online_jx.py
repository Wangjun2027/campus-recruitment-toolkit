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
      失败清单 `江西\failed-online.json`（与公告的 failed.json 分开，避免互相覆盖）
      旧届归档 `江西\jobs-online_history.json`（移动，不销毁）

用法
  python crawl_online_jx.py                 # 10 所；默认抓最近 90 天
  python crawl_online_jx.py --days 30       # 改抓最近 30 天
  python crawl_online_jx.py --school nchu
"""

import argparse
import base64
import json
import os
import re
import ssl
import sys
import time
import urllib.request
import zlib
from datetime import date, datetime, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_DIR)                  # <仓库根目录>\非校内招聘信息
DEFAULT_DAYS = 90   # 默认只抓最近 90 天
JOBKIT_ROOT = os.path.dirname(ROOT)               # <仓库根目录>
if JOBKIT_ROOT not in sys.path:
    sys.path.insert(0, JOBKIT_ROOT)

from jobkit.cohort import cohort_of, cohort_window, recruit_cohort_of_record  # noqa: E402
from jobkit.expiry import drop_expired  # noqa: E402
from jobkit.fsutil import FileLock, atomic_write_json, backup_json  # noqa: E402
from crawl import (  # noqa: E402
    CrawlError, _same_content, dedupe_jobs, fetch, merge_previous,
)

OUT_PATH = os.path.join(ROOT, "江西", "jobs-online.json")
HISTORY_PATH = os.path.join(ROOT, "江西", "jobs-online_history.json")
FAILED_PATH = os.path.join(ROOT, "江西", "failed-online.json")
LOCK_PATH = os.path.join(ROOT, ".crawler.lock")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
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
MAX_PAGES = 150  # nchu 实测第100页仍为2026-09-03，第140页已到2024年；40页会截断90天窗口

# 实测 2026-11-18：jxdxsjy.jx.edu.cn 用默认证书校验可正常访问（200），
# 因此这里默认全校验；只有确认证书异常的域名才加进来降级，降级时日志会留一行。
INSECURE_HOSTS: set[str] = set()

CARD = re.compile(
    r'<a[^>]+href="([^"]*/company/view/id/\d+)"[^>]*>(?P<company>[^<]+)</a>'
    r'[\s\S]{0,600}?<div class="name">\s*<a[^>]+href="(?P<url>[^"]*/job/view/id/\d+)"[^>]*title="(?P<title>[^"]*)"'
    r'[\s\S]{0,300}?<span>(?P<date>\d{4}-\d{1,2}-\d{1,2})</span>'
    r'[\s\S]{0,300}?<div class="salary">\s*<p[^>]*>(?P<salary>[^<]*)</p>\s*<ul>'
    r'\s*<li>(?P<city>[^<]*)</li>\s*<li>(?P<nature>[^<]*)</li>\s*<li>(?P<degree>[^<]*)</li>'
)

EXIT_OK = 0
EXIT_PARTIAL = 2
EXIT_LOCKED = 3
EXIT_OLD_DATA = 4


def _context_for(url: str):
    """默认用系统证书校验；只有白名单域名降级，并打印一行日志。"""
    from urllib.parse import urlparse
    host = (urlparse(url).hostname or "").lower()
    if host in INSECURE_HOSTS:
        print(f"    [提示] {host} 证书校验已关闭（白名单）")
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    return None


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


def _failure(school, stage, target, exc):
    return {
        "school": school,
        "stage": stage,
        "target": target,
        "error": f"{type(exc).__name__}: {exc}",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def school_jobs(school, sub, cutoff, failed):
    events, pages = [], 0
    stopped_by_cutoff = False
    for page in range(1, MAX_PAGES + 1):
        url = list_url(sub, page)
        try:
            raw = fetch(url, context=_context_for(url))
            inner = decode(raw)
        except Exception as exc:  # noqa: BLE001
            failed.append(_failure(school, "列表", url, exc))
            print(f"  {school} 第 {page} 页失败 {type(exc).__name__}（已记录，继续下一页）")
            if page == 1:
                break
            continue
        cards = [m.groupdict() for m in CARD.finditer(inner)]
        if not cards:
            if page == 1:
                hint = ("统一身份认证/SSO 登录页" if "统一身份认证" in raw
                        else "登录页，需登录态" if "登录" in raw
                        else "列表结构可能改版")
                print(f"  {school} 第 1 页无卡片（{hint}）")
                failed.append(_failure(school, "列表", url,
                                       ValueError(f"列表解析为空（{hint}）")))
            else:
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
            stopped_by_cutoff = True
            break
        time.sleep(DELAY)
    if pages >= MAX_PAGES and not stopped_by_cutoff:
        failed.append(_failure(
            school, "列表", list_url(sub, MAX_PAGES),
            ValueError(f"达到页数上限 {MAX_PAGES}，cutoff {cutoff} 内记录可能未抓全"),
        ))
        print(f"  [WARNING] {school} 翻到页数上限 {MAX_PAGES}，"
              f"cutoff {cutoff} 可能早于平台可翻页范围")
    return events, pages


def _apply_cohort(events, cohort, warnings):
    for ev in events:
        value = cohort_of(ev.get("date") or "")
        if value:
            ev["cohort"] = value
        else:
            ev["cohort"] = cohort
            warnings["missing_date"] = warnings.get("missing_date", 0) + 1
    return events


def _archive_old(rows):
    if not rows:
        return 0
    old = {}
    if os.path.exists(HISTORY_PATH):
        try:
            with open(HISTORY_PATH, encoding="utf-8") as fh:
                old = json.load(fh)
        except (OSError, ValueError):
            old = {}
    merged = {}
    for ev in (old.get("data") if isinstance(old, dict) else []) or []:
        if isinstance(ev, dict) and ev.get("title"):
            merged[(ev.get("school"), re.sub(r"\s+", "", ev.get("title") or ""), ev.get("date"), ev.get("url"))] = ev
    for ev in rows:
        merged[(ev.get("school"), re.sub(r"\s+", "", ev.get("title") or ""), ev.get("date"), ev.get("url"))] = ev
    payload = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "kind": "江西在线职位（历史归档）",
        "cohorts": sorted({ev.get("cohort") or "" for ev in merged.values()} - {""}),
        "announcements": len(merged),
        "count": sum(len(ev.get("jobs") or []) for ev in merged.values()),
        "data": sorted(merged.values(), key=lambda ev: (ev.get("date") or "", ev.get("school") or ""), reverse=True),
    }
    atomic_write_json(HISTORY_PATH, payload)
    print(f"  旧届移入 jobs-online_history.json：{len(rows)} 条（累计 {len(merged)} 条）")
    return len(rows)


def _write_failed(failed):
    atomic_write_json(FAILED_PATH, {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total": len(failed),
        "data": failed,
    })
    if failed:
        print(f"failed-online.json：{len(failed)} 处失败")


def main():
    ap = argparse.ArgumentParser(description="江西 10 校在线职位抽取")
    ap.add_argument("--days", type=int, default=DEFAULT_DAYS,
                    help=f"抓取最近 N 天，默认 {DEFAULT_DAYS} 天")
    ap.add_argument("--school", help="只跑含该关键词的子站前缀，如 nchu")
    args = ap.parse_args()

    _, _, cohort = cohort_window(date.today())
    days = max(1, args.days or DEFAULT_DAYS)
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    window_start = cutoff
    window_end = date.today().isoformat()
    window_note = f"抓取近 {days} 天（{window_start} ~ {window_end}）；届别 {cohort}"

    lock = FileLock(LOCK_PATH)
    if not lock.acquire():
        print(f"[跳过] 已有实例在跑：{LOCK_PATH}；本次未做任何写入")
        return EXIT_LOCKED
    try:
        print(f"{datetime.now():%Y-%m-%d %H:%M:%S} 江西在线职位")
        print(f"当前届别 {cohort}；{window_note}")
        targets = [(n, s) for n, s in SCHOOLS if not args.school or args.school in s]
        print(f"目标 {len(targets)} 所")

        all_events, failed = [], []
        for name, sub in targets:
            evs, pages = school_jobs(name, sub, cutoff, failed)
            print(f"{name}: {len(evs)} 条职位，翻了 {pages} 页")
            all_events.extend(evs)

        seen, deduped = set(), []
        for ev in all_events:
            key = (ev["school"], ev["company"], ev["jobs"][0]["title"], ev["date"])
            if key in seen:
                continue
            seen.add(key)
            deduped.append(ev)

        old_payload = {}
        if os.path.exists(OUT_PATH):
            try:
                with open(OUT_PATH, encoding="utf-8") as fh:
                    old_payload = json.load(fh)
            except (OSError, ValueError) as exc:
                raise CrawlError(
                    f"旧数据读取失败，已停止写入：{OUT_PATH}（{type(exc).__name__}: {exc}）；"
                    f"请从最近一份 jobs-online.备份-*.json 恢复后重跑"
                ) from exc

        # 同一岗位会被多个子站各挂一次（id 相同），按企业+岗位+薪资+城市再合一次；
        # 旧在线职位先并入，再由 dedupe_jobs 合并
        deduped = dedupe_jobs(merge_previous(OUT_PATH, deduped, old_payload=old_payload if isinstance(old_payload, dict) else {}))
        deduped, expired = drop_expired(deduped)
        if expired:
            print(f"  剔除已过截止日期 {expired} 条（未标截止日期的不动）")

        warnings = {}
        deduped = _apply_cohort(deduped, cohort, warnings)
        for ev in deduped:
            ev.update(recruit_cohort_of_record(ev, current=cohort))
        history = [ev for ev in deduped if ev.get("cohort") != cohort]
        deduped = [ev for ev in deduped if ev.get("cohort") == cohort]
        archived = _archive_old(history)
        deduped.sort(key=lambda e: (e["date"], e["school"]), reverse=True)

        payload = {
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "cohort": cohort,
            "window_start": window_start,
            "window_end": window_end,
            "cutoff": cutoff,
            "history_archived": archived,
            "warnings": warnings,
            "announcements": len(deduped),
            "count": sum(len(e.get("jobs") or []) for e in deduped),
            "scope": (f"江西省平台 10 校在线职位；当前届别 {cohort}，抓取窗口 {window_start} ~ {window_end}"
                      f"（cutoff {cutoff}）；旧届记录移入 jobs-online_history.json"),
            "data": deduped,
        }
        if os.path.exists(OUT_PATH) and not _same_content(old_payload, payload):
            backup_json(OUT_PATH)
        elif os.path.exists(OUT_PATH):
            print("  在线职位无新增/变化，跳过本次备份")
        os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
        atomic_write_json(OUT_PATH, payload)
        _write_failed(failed)
        print(f"\n共 {len(deduped)} 条，已写入 {OUT_PATH}")
        by_school = {}
        for ev in deduped:
            by_school[ev["school"]] = by_school.get(ev["school"], 0) + 1
        print("按校:", by_school)
        if failed:
            print(f"[完成] 有 {len(failed)} 处页面失败（见 failed-online.json），其余数据已写入")
            return EXIT_PARTIAL
        print("[完成] 全部成功")
        return EXIT_OK
    except CrawlError as exc:
        print(f"\n[中止] {exc}")
        return EXIT_OLD_DATA
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
