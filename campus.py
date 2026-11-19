# -*- coding: utf-8 -*-
"""校内岗位爬虫共享实现（湖南 / 湖北 / 江西共用）。

三份 ``crawler.py`` 只保留“省份配置 → run_province()”的入口；抓取、合并、
写入、渲染都在这里维护一份。产物仍是 ``schema_version=2`` 的扁平 jobs.json，
工作台按 ``data[]`` 读取，字段集合与重构前保持一致。

批次二口径：
- 2.1 原子写 + 单实例锁（复用 jobkit.fsutil）；旧 jobs.json 损坏时拒绝覆盖。
- 2.3 备份只比较 ``data``，忽略 ``updated_at``；文件名带秒，按“最近 N 份 +
  最近 D 个日期各 1 份”保留。
- 2.4 只重试超时 / 连接错误 / 5xx；4xx、JSON 解析错误直接失败；退避带抖动。
- 2.5 TLS 默认校验证书，只对 ``TLS_INSECURE_HOSTS`` 显式列出的域名降级。
- 2.6 详情按域名小并发（默认 2），请求起始仍按 ``DETAIL_DELAY`` 限速。
- 不实现届别时间规则（2.0）：窗口仍是 ``DAYS`` 天，cutoff = today - days。
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from html import unescape

from .fsutil import FileLock, atomic_write_json, backup_json
from .render import write_province_index

# 退出码（写进各省 README；调度侧据此判断成败）
EXIT_OK = 0        # 全部学校成功
EXIT_PARTIAL = 2   # 有学校失败；已抓到的学校与旧数据已完整写入
EXIT_LOCKED = 3    # 已有实例在跑，本次未写任何文件
EXIT_OLD_DATA = 4  # 旧 jobs.json 损坏，拒绝覆盖写入

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
TIMEOUT = 30
RETRIES = 1                    # 首次 + 1 次重试，与原实现一致
BACKOFF = (1.0, 3.0)           # 第 1/2 次重试的基础等待秒数
RETRYABLE_STATUS = {500, 502, 503, 504, 520, 521, 522, 523, 524}

_VERIFY_CTX = ssl.create_default_context()
_UNVERIFIED_CTX = ssl.create_default_context()
_UNVERIFIED_CTX.check_hostname = False
_UNVERIFIED_CTX.verify_mode = ssl.CERT_NONE
_TLS_WARNED: set[str] = set()
_TLS_LOCK = threading.Lock()

_GATE_LOCK = threading.Lock()
_GATES: dict[str, tuple[threading.Lock, list[float]]] = {}


class CrawlError(RuntimeError):
    """旧数据不可读等必须终止、且不能覆盖写入的错误。"""


@dataclass
class CrawlOptions:
    page_size: int = 100
    request_delay: float = 0.35   # 列表页之间的间隔
    detail_delay: float = 0.2     # 详情请求的起始间隔（按域名）
    detail_workers: int = 2       # 每个域名的详情并发；1 = 串行
    insecure_hosts: tuple[str, ...] = ()


# ------------------------------------------------------------------ 基础请求
def _host_of(url: str) -> str:
    return (urllib.parse.urlparse(url).hostname or "").lower()


def _netloc_of(url: str) -> str:
    return (urllib.parse.urlparse(url).netloc or "").lower()


def _short(url: str, limit: int = 90) -> str:
    url = (url or "").split("#", 1)[0]
    return url if len(url) <= limit else url[: limit - 3] + "..."


def _context_for(host: str, insecure_hosts: tuple[str, ...]):
    if insecure_hosts and host.lower() in {h.lower() for h in insecure_hosts}:
        with _TLS_LOCK:
            if host not in _TLS_WARNED:
                _TLS_WARNED.add(host)
                print(f"  [TLS] {host} 证书校验已关闭（白名单）")
        return _UNVERIFIED_CTX
    return _VERIFY_CTX


def _should_retry(exc: Exception) -> bool:
    """只对超时、连接错误、5xx 重试；4xx 与解析错误重试也不会变好。"""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in RETRYABLE_STATUS
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return True
        if isinstance(reason, (ConnectionError, socket.gaierror)):
            return True
        return False
    if isinstance(exc, (ConnectionError, socket.timeout)):
        return True
    return False


def _request(url: str, *, data: bytes | None = None, headers: dict | None = None,
             timeout: int = TIMEOUT, insecure_hosts: tuple[str, ...] = ()):
    host = _host_of(url)
    req = urllib.request.Request(url, data=data, headers=headers or {"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout,
                                context=_context_for(host, insecure_hosts)) as resp:
        return resp.read().decode("utf-8", "ignore")


def _with_retry(call, url: str, what: str = ""):
    """执行 call()，按 2.4 的规则重试；失败时抛出最后一次异常。"""
    last: Exception | None = None
    for attempt in range(RETRIES + 1):
        try:
            return call()
        except Exception as exc:  # noqa: BLE001
            last = exc
            retryable = _should_retry(exc)
            if attempt >= RETRIES or not retryable:
                reason = "不可重试" if not retryable else "重试已用尽"
                print(f"  [失败] {reason} {type(exc).__name__} {_short(url)}"
                      + (f"（{what}）" if what else ""))
                raise
            delay = BACKOFF[min(attempt, len(BACKOFF) - 1)] + random.uniform(0, 0.5)
            print(f"  [重试 {attempt + 1}/{RETRIES}] {type(exc).__name__} "
                  f"{_short(url)} {delay:.1f}s" + (f"（{what}）" if what else ""))
            time.sleep(delay)
    raise last  # pragma: no cover - 循环内必然 raise


def fetch(url: str, referer: str = "", json_mode: bool = False, timeout: int = TIMEOUT,
          insecure_hosts: tuple[str, ...] = ()):
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer

    def call():
        return _request(url, headers=headers, timeout=timeout,
                        insecure_hosts=insecure_hosts)

    text = _with_retry(call, url)
    return json.loads(text) if json_mode else text


def fetch_json(url: str, referer: str = "", insecure_hosts: tuple[str, ...] = ()):
    return fetch(url, referer=referer, json_mode=True, insecure_hosts=insecure_hosts)


def post_form(url: str, data: dict, referer: str = "", token: str = "",
              insecure_hosts: tuple[str, ...] = ()) -> dict:
    body = urllib.parse.urlencode(data).encode("utf-8")
    headers = {
        "User-Agent": UA,
        "Content-Type": "application/x-www-form-urlencoded",
        "Referer": referer,
    }
    if token:
        headers["token"] = token

    def call():
        return _request(url, data=body, headers=headers,
                        insecure_hosts=insecure_hosts)

    return json.loads(_with_retry(call, url))


def _gate(host: str, interval: float) -> None:
    """同一域名两次请求的起始间隔不小于 interval；并发时串行排队。"""
    if interval <= 0 or not host:
        return
    with _GATE_LOCK:
        entry = _GATES.get(host)
        if entry is None:
            entry = (threading.Lock(), [0.0])
            _GATES[host] = entry
    lock, state = entry
    with lock:
        now = time.monotonic()
        wait = state[0] + interval - now
        if wait > 0:
            time.sleep(wait)
        state[0] = time.monotonic()


def _parallel_map(items: list, fn, workers: int) -> list:
    if workers <= 1:
        return [fn(item) for item in items]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fn, items))


def _detail_map(items: list, worker, label_of, opts: CrawlOptions, host: str,
                referer: str = "") -> list:
    """详情抓取：按域名限速 + 小并发；单条失败只丢该条字段，不影响整页/整校。"""
    def task(item):
        _gate(host, opts.detail_delay)
        try:
            return worker(item)
        except Exception as exc:  # noqa: BLE001
            print(f"      详情失败 {label_of(item)} {type(exc).__name__}")
            return None

    results = _parallel_map(items, task, opts.detail_workers)
    failed = sum(1 for result in results if result is None)
    if failed:
        print(f"      详情失败合计 {failed} 条（记录已保留，详情字段为空）")
    return results


# ------------------------------------------------------------------ 文本清洗
def clean_html(text: str) -> str:
    text = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", text or "", flags=re.I)
    text = re.sub(r"<br\s*/>|</p>|</div>|</li>|</tr>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = unescape(text)
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def field(text: str, name: str, limit: int = 120) -> str:
    m = re.search(rf"{re.escape(name)}\s*[：:]\s*([^\n]{{0,{limit}}})", text or "")
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""


def split_majors(raw: str) -> list[str]:
    raw = (raw or "").strip()
    if raw in ("不限", "不限专业", "专业不限"):
        return ["不限专业"]
    out = []
    for seg in re.split(r"[、,，;；/|]", raw):
        name = seg.strip()
        if not name or name in ("不限", "不限专业", "专业不限"):
            continue
        if name not in out:
            out.append(name)
    return out


def infer_company(title: str, school: str = "") -> str:
    """从公告标题中取单一主体；招聘会/汇总/多企业标题返回空。"""
    t = re.sub(r"【[^】]{1,40}】", "", title or "").strip()
    t = re.sub(r"^\s*(?:20\d{2}|2\d)\s*届?\s*(?:春季|秋季|春|秋)?\s*", "", t)
    if any(k in t for k in ("招聘会", "双选会", "宣讲会", "专场活动", "邀请函", "对接会")):
        return ""
    for sep in (" | ", "｜", "—", "–", "-"):
        if sep in t:
            t = t.split(sep)[-1].strip()
    t = re.sub(r"(?:校园招聘|校招|招聘|诚聘|急聘|公告|简章|启事|信息|专场).*$", "", t).strip(
        " ，,、;；。.!！·-—–|｜:：\"“”「」『』【】"
    )
    if not t or len(t) > 45:
        return ""
    for suffix in ("股份有限公司", "有限责任公司", "有限公司", "集团公司", "集团", "公司",
                   "银行", "分行", "支行", "医院", "大学", "学院", "学校", "研究院",
                   "研究所", "设计院", "事务所"):
        if t.endswith(suffix):
            return t
    return ""


# ------------------------------------------------------------------ 云就业
def bysjy_jobs(school: dict, pages: int, cutoff: str, opts: CrawlOptions) -> list[dict]:
    base = school["base"].rstrip("/")
    referer = base + "/module/jobs"
    out: list[dict] = []
    today = date.today().isoformat()
    for page in range(1, pages + 1):
        q = {
            "type_id": -1, "k": "", "is_practice": 0, "city_name": "全部",
            "start_page": 1, "start": page, "count": opts.page_size, "with_counts": 1,
        }
        body = fetch_json(base + "/module/getjobs?" + urllib.parse.urlencode(q), referer,
                          insecure_hosts=opts.insecure_hosts)
        batch = body.get("data") if isinstance(body, dict) else None
        if not isinstance(batch, list) or not batch:
            break
        stop = False
        for r in batch:
            pub = (r.get("publish_time") or "").strip()
            end = (r.get("end_time") or "").strip()
            if pub and pub < cutoff:
                stop = True
                continue
            if end and end < today:
                continue
            # 平台已标过期的不再进库：这类记录留着只会让岗位池变脏
            if str(r.get("overdue", "")).lower() in ("true", "1"):
                continue
            title = (r.get("job_name") or "").strip()
            company = (r.get("company_name") or "").strip()
            if not title:
                continue
            pid = str(r.get("publish_id") or "")
            out.append({
                "school": school["name"],
                "company": company,
                "title": title,
                "salary": (r.get("salary") or "").strip(),
                "degree": (r.get("degree_require") or "").strip(),
                "majors": split_majors(r.get("about_major")),
                "city": (r.get("city_name") or "").strip(),
                "headcount": str(r.get("job_number") or "").strip(),
                "descript": "",
                "require": "",
                "keywords": (r.get("keywords") or "").strip(),
                "welfare": (r.get("welfare") or "").strip(),
                "category": (r.get("category") or "").strip(),
                "publish_id": pid,
                "job_url": f"{base}/detail/job?id={pid}" if pid else "",
                "publish_date": pub,
                "end_date": end,
                "source": "云就业 getjobs",
                "source_host": base,
                # 平台已返回、原实现丢掉的字段；没有它们就没有「公司」这一级
                "company_id": str(r.get("company_id") or "").strip(),
                "company_property": (r.get("company_property") or "").strip(),
                "company_industry": (r.get("industry_category") or "").strip(),
                "company_scale": (r.get("scale") or "").strip(),
                "company_logo": (r.get("logo_url") or "").strip(),
                "salary_min": r.get("salary_min") if r.get("salary_min") not in (None, "") else "",
                "salary_max": r.get("salary_max") if r.get("salary_max") not in (None, "") else "",
            })
        print(f"    {school['name']} 第 {page} 页 {len(batch)} 条")
        if stop:
            break
        time.sleep(opts.request_delay)
    return out


# ------------------------------------------------------------------ 中南大学
CSU_CARD_RE = re.compile(r'<ul class="infoList">([\s\S]*?)</ul>', re.I)
CSU_TITLE_RE = re.compile(r'<li class="span1"><a href="(/job/view/id/(\d+))" title="([^"]*)"', re.I)
CSU_COMPANY_RE = re.compile(r'<li class="span2"><a[^>]*>([\s\S]*?)</a>', re.I)
CSU_CITY_RE = re.compile(r'<li class="span3">([\s\S]*?)</li>', re.I)
CSU_DATE_RE = re.compile(r'<li class="span4">([\s\S]*?)</li>', re.I)


def _parse_csu_list(html: str, base: str) -> list[dict]:
    out = []
    for block in CSU_CARD_RE.findall(html):
        m = CSU_TITLE_RE.search(block)
        if not m:
            continue
        company = CSU_COMPANY_RE.search(block)
        city = CSU_CITY_RE.search(block)
        day = CSU_DATE_RE.search(block)
        out.append({
            "title": re.sub(r"\s+", " ", m.group(3)).strip(),
            "publish_id": m.group(2),
            "job_url": base + m.group(1),
            "company": clean_html(company.group(1)) if company else "",
            "city": clean_html(city.group(1)) if city else "",
            "publish_date": clean_html(day.group(1)) if day else "",
        })
    return out


def _parse_csu_detail(html: str) -> dict:
    text = clean_html(html)
    return {
        "salary": field(text, "月薪"),
        "headcount": field(text, "招聘人数").replace("人", "").strip(),
        "degree": field(text, "学历要求"),
        "city": field(text, "工作地点"),
        "keywords": field(text, "职位类别"),
        "require": "",
        "descript": text[:2500],
    }


def csu_jobs(school: dict, pages: int, cutoff: str, opts: CrawlOptions) -> list[dict]:
    base = school["base"].rstrip("/")
    host = _netloc_of(base)
    referer = base + "/job/search"
    cards_all: list[dict] = []
    for page in range(1, pages + 1):
        if page == 1:
            url = base + "/job/search"
        else:
            url = f"{base}/job/search/doxxx1/{urllib.parse.urlparse(base).netloc}/page/{page}"
        html = fetch(url, referer=referer, insecure_hosts=opts.insecure_hosts)
        cards = _parse_csu_list(html, base)
        if not cards:
            break
        cards_all.extend(
            card for card in cards
            if not (card["publish_date"] and card["publish_date"] < cutoff)
        )
        print(f"    {school['name']} 第 {page} 页 {len(cards)} 条")
        if cards and cards[-1]["publish_date"] and cards[-1]["publish_date"] < cutoff:
            break
        time.sleep(opts.request_delay)

    details = _detail_map(
        cards_all,
        lambda card: _parse_csu_detail(fetch(card["job_url"], referer=referer,
                                             insecure_hosts=opts.insecure_hosts)),
        lambda card: card["job_url"],
        opts, host,
    )
    out: list[dict] = []
    for card, detail in zip(cards_all, details):
        detail = detail or {}
        out.append({
            "school": school["name"],
            "company": card["company"],
            "title": card["title"],
            "salary": detail.get("salary", ""),
            "degree": detail.get("degree", ""),
            "majors": [],
            "city": detail.get("city") or card["city"],
            "headcount": detail.get("headcount", ""),
            "descript": detail.get("descript", ""),
            "require": "",
            "keywords": detail.get("keywords", ""),
            "welfare": "",
            "category": detail.get("keywords", ""),
            "publish_id": card["publish_id"],
            "job_url": card["job_url"],
            "publish_date": card["publish_date"],
            "end_date": "",
            "source": "中南大学 job/search",
            "source_host": base,
        })
    return out


# ------------------------------------------------------------------ 华中科技大学
HUST_LIST_RE = re.compile(
    r'<li>\s*<h4><a href="([^"]+)"[^>]*>([\s\S]*?)</a>\s*</h4>\s*<time>\[([^\]]+)\]</time>',
    re.I,
)


def _parse_hust_detail(html: str) -> dict:
    text = clean_html(html)
    return {
        "detail": text[:2500],
        "degree": field(text, "学历要求"),
        "salary": field(text, "薪资") or field(text, "月薪"),
        "city": field(text, "工作地点") or field(text, "地点"),
    }


def hust_jobs(school: dict, pages: int, cutoff: str, opts: CrawlOptions) -> list[dict]:
    base = school["base"].rstrip("/")
    host = _netloc_of(base)
    referer = base + "/zpxx123123/index.htm"
    cards_all: list[dict] = []
    for page in range(1, pages + 1):
        url = base + "/zpxx123123/index.htm" if page == 1 else base + f"/zpxx123123/index_{page}.htm"
        html = fetch(url, referer=referer, insecure_hosts=opts.insecure_hosts)
        cards = HUST_LIST_RE.findall(html)
        if not cards:
            break
        for href, raw_title, raw_date in cards:
            title = clean_html(raw_title)
            pub = clean_html(raw_date)
            if pub and pub < cutoff:
                continue
            job_url = base + href if href.startswith("/") else href
            cards_all.append({"href": href, "title": title, "pub": pub, "url": job_url})
        print(f"    {school['name']} 第 {page} 页 {len(cards)} 条")
        if cards and clean_html(cards[-1][2]) and clean_html(cards[-1][2]) < cutoff:
            break
        time.sleep(opts.request_delay)

    details = _detail_map(
        cards_all,
        lambda card: _parse_hust_detail(fetch(card["url"], referer=base + "/",
                                              insecure_hosts=opts.insecure_hosts)),
        lambda card: card["url"],
        opts, host,
    )
    out: list[dict] = []
    for card, detail in zip(cards_all, details):
        detail = detail or {}
        out.append({
            "school": school["name"],
            "company": infer_company(card["title"]),
            "title": card["title"],
            "salary": detail.get("salary", ""),
            "degree": detail.get("degree", ""),
            "majors": [],
            "city": detail.get("city", ""),
            "headcount": "",
            "descript": detail.get("detail", ""),
            "require": "",
            "keywords": "",
            "welfare": "",
            "category": "",
            "publish_id": card["href"].rsplit("/", 1)[-1].split(".")[0],
            "job_url": card["url"],
            "publish_date": card["pub"],
            "end_date": "",
            "source": "华中科技大学 招聘信息",
            "source_host": base,
        })
    return out


# ------------------------------------------------------------------ 武汉大学
def _whu_token(base: str, insecure_hosts: tuple[str, ...]) -> str:
    try:
        body = fetch_json(base + "/f/ajaxHome/getToken?ts=" + str(int(time.time())),
                          insecure_hosts=insecure_hosts)
        token = (body or {}).get("data")
        if token:
            return str(token)
    except Exception:  # noqa: BLE001
        pass
    return "111"


def _whu_detail(base: str, rid: str, token: str, insecure_hosts: tuple[str, ...]) -> dict:
    referer = f"{base}/f/recruitmentinfo/show?recruitmentId={rid}"
    body = post_form(
        base + "/f/recruitmentinfo/ajax_show?ts=" + str(int(time.time())),
        {"recruitmentId": rid}, referer, token, insecure_hosts=insecure_hosts,
    )
    if body.get("state") != 1:
        return {}
    obj = body.get("object") or {}
    info = obj.get("recruitmentinfo") or {}
    return info if isinstance(info, dict) else {}


def _whu_company(item: dict, base: str) -> dict:
    """从招聘信息里取企业维度：武大接口把公司信息挂在 corporationinfo 下。

    企业 id 藏在 corporationinfo.url 的 corporationinfoId 参数里（形如 JG0023178），
    这是该平台唯一稳定的企业身份，不能从公司名推。
    """
    info = item.get("corporationinfo") or {}
    if not isinstance(info, dict):
        info = {}
    url = (info.get("url") or "").strip()
    match = re.search(r"corporationinfoId=([A-Za-z0-9]+)", url)
    logo = (info.get("logoUrl") or "").strip()
    if logo.startswith("/"):
        logo = base + logo
    if "companyDefault" in logo:
        logo = ""
    return {
        "company_id": match.group(1) if match else "",
        "company_property": (info.get("corporationNatureValue") or "").strip(),
        "company_industry": "",
        "company_scale": (info.get("corporationScaleValue") or "").strip(),
        "company_logo": logo,
    }


def whu_jobs(school: dict, pages: int, cutoff: str, opts: CrawlOptions) -> list[dict]:
    base = school["base"].rstrip("/")
    host = _netloc_of(base)
    token = _whu_token(base, opts.insecure_hosts)
    items_all: list[dict] = []
    list_url = base + "/f/recruitmentinfo/ajax_frontRecruitinfo?ts=" + str(int(time.time()))
    for page in range(1, pages + 1):
        body = post_form(
            list_url,
            {
                "pageNo": page, "pageSize": 30, "positionType": 1,
                "city": "", "title": "", "corporationNature": "",
                "corporationinfo.industry": "",
            },
            base + "/frontpage/whu/html/recruitmentinfoList.html?type=1",
            token,
            insecure_hosts=opts.insecure_hosts,
        )
        if body.get("state") != 1:
            break
        items = (body.get("object") or {}).get("list") or []
        if not items:
            break
        for item in items:
            pub = (item.get("startTime") or "")[:10]
            if pub and pub < cutoff:
                continue
            if not (item.get("title") or "").strip():
                continue
            items_all.append(item)
        print(f"    {school['name']} 第 {page} 页 {len(items)} 条招聘信息")
        if items and (items[-1].get("startTime") or "")[:10] < cutoff:
            break
        time.sleep(opts.request_delay)

    details = _detail_map(
        items_all,
        lambda item: _whu_detail(base, str(item.get("id") or ""), token, opts.insecure_hosts),
        lambda item: f"recruitmentId={item.get('id')}",
        opts, host,
    )
    out: list[dict] = []
    for item, detail in zip(items_all, details):
        detail = detail or {}
        rid = str(item.get("id") or "")
        pub = (item.get("startTime") or "")[:10]
        company = (item.get("corporationName") or "").strip()
        title = (item.get("title") or "").strip()
        meta = _whu_company(item, base)
        positions = detail.get("recruitmentPositionList") or []
        if positions:
            for pos in positions:
                pname = (pos.get("positionName") or "").strip()
                if not pname:
                    continue
                out.append({
                    "school": school["name"],
                    "company": company,
                    "title": pname,
                    "salary": (pos.get("salaryMonth") or "").strip(),
                    "degree": (pos.get("studentType") or "").strip(),
                    "majors": split_majors(pos.get("majorName") or ""),
                    "city": (pos.get("cityName") or "").strip(),
                    "headcount": str(pos.get("demandNumber") or "").strip(),
                    "descript": clean_html(pos.get("positionDescription") or "")[:2500],
                    "require": "",
                    "keywords": (pos.get("positionCategory") or "").strip(),
                    "welfare": "",
                    "category": (pos.get("positionCategory") or "").strip(),
                    "publish_id": str(pos.get("id") or ""),
                    "job_url": f"{base}{item.get('url') or ''}",
                    "publish_date": pub,
                    "end_date": (item.get("endTime") or "")[:10],
                    "source": "武汉大学 招聘信息",
                    "source_host": base,
                    **meta,
                })
        else:
            # 少数招聘信息没有结构化职位表，保留一条“招聘信息”级记录
            out.append({
                "school": school["name"],
                "company": company,
                "title": title,
                "salary": "",
                "degree": (item.get("education") or "").strip(),
                "majors": split_majors(item.get("majorName") or ""),
                "city": "",
                "headcount": str(item.get("positionNum") or "").strip(),
                "descript": "",
                "require": "",
                "keywords": "",
                "welfare": "",
                "category": "",
                "publish_id": rid,
                "job_url": f"{base}{item.get('url') or ''}",
                "publish_date": pub,
                "end_date": (item.get("endTime") or "")[:10],
                "source": "武汉大学 招聘信息（无职位表）",
                "source_host": base,
                **meta,
            })
    return out


# ------------------------------------------------------------------ 合并/输出
def _job_key(job: dict) -> tuple:
    return (
        job.get("school", ""), job.get("company", ""), job.get("title", ""),
        job.get("job_url", "") or job.get("publish_id", ""),
    )


def load_payload(path: str) -> dict:
    """读取旧 jobs.json；文件不存在返回 {}，存在但损坏则终止，绝不静默覆盖。"""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            payload = json.load(fh)
    except (OSError, ValueError) as exc:
        raise CrawlError(
            f"旧数据无法读取：{path}（{type(exc).__name__}: {exc}）；"
            "请先从 jobs.备份-*.json 恢复，本次不覆盖写入"
        ) from exc
    if not isinstance(payload, dict):
        raise CrawlError(f"旧数据顶层不是对象：{path}；本次不覆盖写入")
    return payload


def merge_previous(path: str, jobs: list[dict], old_payload: dict | None = None) -> list[dict]:
    merged: dict[tuple, dict] = {}
    old = old_payload if old_payload is not None else load_payload(path)
    for job in old.get("data") or []:
        if isinstance(job, dict) and job.get("title"):
            merged[_job_key(job)] = job
    for job in jobs:
        merged[_job_key(job)] = job
    return sorted(
        merged.values(),
        key=lambda j: (j.get("publish_date", ""), j.get("school", ""),
                       j.get("company", ""), j.get("title", "")),
        reverse=True,
    )


def same_content(old: dict, new: dict) -> bool:
    """备份判断只看数据本身；updated_at / scope 每天都会变，不参与比较。"""
    return (old.get("data") or []) == (new.get("data") or [])


def build_index(payload: dict, *, base_dir: str, province: str, title: str,
                subtitle: str) -> dict | None:
    """生成「公司—岗位」两级索引与页面（实现来自 jobkit，三个省共用）。"""
    try:
        index, html_size, json_size = write_province_index(
            payload.get("data") or [], province=province, title=title, subtitle=subtitle,
            base_dir=base_dir, updated_at=payload.get("updated_at", ""),
        )
    except ImportError as exc:
        print(f"  [warn] jobkit.render 不可用（{exc}），跳过页面重建")
        return None
    stats = index["stats"]
    print(f"  index → {os.path.join(base_dir, 'index.html')} ({html_size / 1048576:.1f} MB)")
    print(f"  companies → companies.json ({json_size / 1048576:.1f} MB)："
          f"{stats['companies']} 家公司 / {stats['unique_jobs']} 个岗位"
          f"（合并重复 {stats['duplicates_merged']} 条）")
    return index


# ------------------------------------------------------------------ 入口流程
def run_province(*, base_dir: str, province: str, title: str, subtitle: str,
                 schools: list[dict], max_pages: int, csu_pages: int = 0,
                 whu_pages: int = 0, page_size: int = 100, days: int = 365,
                 request_delay: float = 0.35, detail_workers: int = 2,
                 detail_delay: float = 0.2,
                 insecure_hosts: tuple[str, ...] = (), argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=f"{province}校内岗位独立抓取")
    ap.add_argument("--pages", type=int, default=max_pages, help="每校最多翻页")
    ap.add_argument("--csu-pages", type=int, default=csu_pages, help="中南大学翻页")
    ap.add_argument("--whu-pages", type=int, default=whu_pages, help="武汉大学招聘信息翻页")
    ap.add_argument("--days", type=int, default=days, help="发布时间窗口（天）")
    ap.add_argument("--school", default="", help="只跑名称含该词的学校")
    ap.add_argument("--detail-workers", type=int, default=detail_workers,
                    help="每个域名的详情并发；1 为串行")
    args = ap.parse_args(argv)

    cutoff = (date.today() - timedelta(days=max(1, args.days))).isoformat()
    targets = [s for s in schools if not args.school or args.school in s["name"]]
    print(f"{province}校内岗位：{len(targets)} 所学校，发布时间 >= {cutoff}"
          f"（详情并发 {args.detail_workers}/域名）")

    data_path = os.path.join(base_dir, "jobs.json")
    lock = FileLock(os.path.join(base_dir, ".crawler.lock"))
    if not lock.acquire():
        print(f"[跳过] 已有实例在跑：{lock.path}；本次未做任何写入")
        return EXIT_LOCKED

    try:
        try:
            old = load_payload(data_path)
        except CrawlError as exc:
            print(f"[终止] {exc}")
            return EXIT_OLD_DATA

        opts = CrawlOptions(
            page_size=page_size, request_delay=request_delay,
            detail_delay=detail_delay, detail_workers=max(1, args.detail_workers),
            insecure_hosts=tuple(insecure_hosts),
        )
        all_jobs: list[dict] = []
        failed: list[str] = []
        for school in targets:
            try:
                provider = school["provider"]
                if provider == "bysjy":
                    jobs = bysjy_jobs(school, args.pages, cutoff, opts)
                elif provider == "csu":
                    jobs = csu_jobs(school, args.csu_pages, cutoff, opts)
                elif provider == "hust":
                    jobs = hust_jobs(school, args.pages, cutoff, opts)
                elif provider == "whu":
                    jobs = whu_jobs(school, args.whu_pages, cutoff, opts)
                else:
                    print(f"    跳过 {school['name']}：未知 provider {school['provider']}")
                    continue
                all_jobs.extend(jobs)
                print(f"  {school['name']}: {len(jobs)} 条")
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{school['name']}: {type(exc).__name__}: {exc}")
                print(f"  {school['name']} 失败：{type(exc).__name__}: {exc}")

        merged = merge_previous(data_path, all_jobs, old_payload=old)
        payload = {
            "schema_version": 2,
            "kind": "校内岗位",
            "province": province,
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "scope": f"学校就业网岗位接口独立抓取；本次窗口 {cutoff} 之后，旧记录保留",
            "count": len(merged),
            "data": merged,
        }

        if os.path.exists(data_path):
            if same_content(old, payload):
                print("  数据无新增/变化，跳过本次备份")
            else:
                backup_json(data_path)
        atomic_write_json(data_path, payload)
        build_index(payload, base_dir=base_dir, province=province,
                    title=title, subtitle=subtitle)

        by_school: dict[str, int] = {}
        for job in merged:
            by_school[job["school"]] = by_school.get(job["school"], 0) + 1
        print(f"\n共 {len(merged)} 条岗位；按校：{by_school}")
        if failed:
            print("失败：")
            for item in failed:
                print("  -", item)
        return EXIT_PARTIAL if failed else EXIT_OK
    finally:
        lock.release()
