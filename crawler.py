# -*- coding: utf-8 -*-
"""校内岗位独立爬虫（云就业 / 中南大学 / 华中科技大学）。

设计口径：
- 只抓“岗位”，不抓宣讲会、双选会的时间地点；不读 data.json / jobs_history.json。
- 每所学校走自己的岗位列表接口，产物只写本目录的 jobs.json。
- 与 `extract_jobs_xuanjiang.py` 完全解耦：宣讲会爬虫停跑、重跑都不影响这里。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import ssl
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from html import unescape

from config import (
    PROVINCE, TITLE, SUBTITLE, SCHOOLS, MAX_PAGES, CSU_PAGES,
    PAGE_SIZE, DAYS, REQUEST_DELAY,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(BASE_DIR, "jobs.json")
HTML_PATH = os.path.join(BASE_DIR, "index.html")
TEMPLATE_PATH = os.path.join(BASE_DIR, "template.html")

# 公司—岗位两级索引由 <仓库根目录>\jobkit 提供，三个省共用同一份实现
_ROOT = os.path.dirname(os.path.dirname(BASE_DIR))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE


# ------------------------------------------------------------------ 基础请求
def fetch(url: str, referer: str = "", json_mode: bool = False, timeout: int = 30):
    last = None
    for attempt in range(2):
        try:
            headers = {"User-Agent": UA}
            if referer:
                headers["Referer"] = referer
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as resp:
                text = resp.read().decode("utf-8", "ignore")
            return json.loads(text) if json_mode else text
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt == 0:
                time.sleep(1.0)
    raise last


def fetch_json(url: str, referer: str = ""):
    return fetch(url, referer=referer, json_mode=True)


def post_form(url: str, data: dict, referer: str = "", token: str = "") -> dict:
    body = urllib.parse.urlencode(data).encode("utf-8")
    headers = {
        "User-Agent": UA,
        "Content-Type": "application/x-www-form-urlencoded",
        "Referer": referer,
    }
    if token:
        headers["token"] = token
    last = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=30, context=_CTX) as resp:
                return json.loads(resp.read().decode("utf-8", "ignore"))
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt == 0:
                time.sleep(1.0)
    raise last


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
    t = re.sub(r"(?:校园招聘|校招|招聘|诚聘|急聘|公告|简章|启事|信息|专场).*$", "", t).strip(" ，,、;；。.!！·-—–|｜:：\"“”「」『』【】")
    if not t or len(t) > 45:
        return ""
    for suffix in ("股份有限公司", "有限责任公司", "有限公司", "集团公司", "集团", "公司", "银行", "分行", "支行", "医院", "大学", "学院", "学校", "研究院", "研究所", "设计院", "事务所"):
        if t.endswith(suffix):
            return t
    return ""


# ------------------------------------------------------------------ 云就业
def bysjy_jobs(school: dict, pages: int, cutoff: str) -> list[dict]:
    base = school["base"].rstrip("/")
    referer = base + "/module/jobs"
    out: list[dict] = []
    today = date.today().isoformat()
    for page in range(1, pages + 1):
        q = {
            "type_id": -1, "k": "", "is_practice": 0, "city_name": "全部",
            "start_page": 1, "start": page, "count": PAGE_SIZE, "with_counts": 1,
        }
        body = fetch_json(base + "/module/getjobs?" + urllib.parse.urlencode(q), referer)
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
            # 平台已标过期的不再进库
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
        time.sleep(REQUEST_DELAY)
    return out


# ------------------------------------------------------------------ 中南大学
CSU_CARD_RE = re.compile(
    r'<ul class="infoList">([\s\S]*?)</ul>', re.I
)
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


def csu_jobs(school: dict, pages: int, cutoff: str) -> list[dict]:
    base = school["base"].rstrip("/")
    host = urllib.parse.urlparse(base).netloc
    out: list[dict] = []
    for page in range(1, pages + 1):
        if page == 1:
            url = base + "/job/search"
        else:
            url = f"{base}/job/search/doxxx1/{host}/page/{page}"
        html = fetch(url, referer=base + "/job/search")
        cards = _parse_csu_list(html, base)
        if not cards:
            break
        for card in cards:
            if card["publish_date"] and card["publish_date"] < cutoff:
                continue
            try:
                detail = _parse_csu_detail(fetch(card["job_url"], referer=base + "/job/search"))
            except Exception as exc:  # noqa: BLE001
                print(f"      详情失败 {card['job_url']} {type(exc).__name__}")
                detail = {}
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
            time.sleep(0.2)
        print(f"    {school['name']} 第 {page} 页 {len(cards)} 条")
        if cards and cards[-1]["publish_date"] and cards[-1]["publish_date"] < cutoff:
            break
        time.sleep(REQUEST_DELAY)
    return out


# ------------------------------------------------------------------ 华中科技大学
HUST_LIST_RE = re.compile(
    r'<li>\s*<h4><a href="([^"]+)"[^>]*>([\s\S]*?)</a>\s*</h4>\s*<time>\[([^\]]+)\]</time>',
    re.I,
)


def hust_jobs(school: dict, pages: int, cutoff: str) -> list[dict]:
    base = school["base"].rstrip("/")
    out: list[dict] = []
    for page in range(1, pages + 1):
        url = base + "/zpxx123123/index.htm" if page == 1 else base + f"/zpxx123123/index_{page}.htm"
        html = fetch(url, referer=base + "/zpxx123123/index.htm")
        cards = HUST_LIST_RE.findall(html)
        if not cards:
            break
        for href, raw_title, raw_date in cards:
            title = clean_html(raw_title)
            pub = clean_html(raw_date)
            if pub and pub < cutoff:
                continue
            job_url = base + href if href.startswith("/") else href
            detail = ""
            degree = ""
            salary = ""
            city = ""
            try:
                page_html = fetch(job_url, referer=base + "/")
                text = clean_html(page_html)
                detail = text[:2500]
                degree = field(text, "学历要求")
                salary = field(text, "薪资") or field(text, "月薪")
                city = field(text, "工作地点") or field(text, "地点")
            except Exception as exc:  # noqa: BLE001
                print(f"      详情失败 {job_url} {type(exc).__name__}")
            out.append({
                "school": school["name"],
                "company": infer_company(title),
                "title": title,
                "salary": salary,
                "degree": degree,
                "majors": [],
                "city": city,
                "headcount": "",
                "descript": detail,
                "require": "",
                "keywords": "",
                "welfare": "",
                "category": "",
                "publish_id": href.rsplit("/", 1)[-1].split(".")[0],
                "job_url": job_url,
                "publish_date": pub,
                "end_date": "",
                "source": "华中科技大学 招聘信息",
                "source_host": base,
            })
            time.sleep(0.25)
        print(f"    {school['name']} 第 {page} 页 {len(cards)} 条")
        if cards and clean_html(cards[-1][2]) and clean_html(cards[-1][2]) < cutoff:
            break
        time.sleep(REQUEST_DELAY)
    return out


# ------------------------------------------------------------------ 武汉大学
def _whu_token(base: str) -> str:
    try:
        body = fetch_json(base + "/f/ajaxHome/getToken?ts=" + str(int(time.time())))
        token = (body or {}).get("data")
        if token:
            return str(token)
    except Exception:  # noqa: BLE001
        pass
    return "111"


def _whu_detail(base: str, rid: str, token: str) -> dict:
    referer = f"{base}/f/recruitmentinfo/show?recruitmentId={rid}"
    body = post_form(base + "/f/recruitmentinfo/ajax_show?ts=" + str(int(time.time())), {"recruitmentId": rid}, referer, token)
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


def whu_jobs(school: dict, pages: int, cutoff: str) -> list[dict]:
    base = school["base"].rstrip("/")
    token = _whu_token(base)
    out: list[dict] = []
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
        )
        if body.get("state") != 1:
            break
        items = (body.get("object") or {}).get("list") or []
        if not items:
            break
        for item in items:
            rid = str(item.get("id") or "")
            pub = (item.get("startTime") or "")[:10]
            if pub and pub < cutoff:
                continue
            company = (item.get("corporationName") or "").strip()
            title = (item.get("title") or "").strip()
            if not title:
                continue
            meta = _whu_company(item, base)
            detail = _whu_detail(base, rid, token) if rid else {}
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
            time.sleep(0.15)
        print(f"    {school['name']} 第 {page} 页 {len(items)} 条招聘信息")
        if items and (items[-1].get("startTime") or "")[:10] < cutoff:
            break
        time.sleep(REQUEST_DELAY)
    return out


# ------------------------------------------------------------------ 合并/输出
def _job_key(job: dict) -> tuple:
    return (
        job.get("school", ""), job.get("company", ""), job.get("title", ""),
        job.get("job_url", "") or job.get("publish_id", ""),
    )


def _load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            payload = json.load(fh)
        return payload if isinstance(payload, dict) else {}
    except (OSError, ValueError):
        return {}


def merge_previous(path: str, jobs: list[dict]) -> list[dict]:
    merged: dict[tuple, dict] = {}
    for job in _load(path).get("data") or []:
        if isinstance(job, dict) and job.get("title"):
            merged[_job_key(job)] = job
    for job in jobs:
        merged[_job_key(job)] = job
    return sorted(
        merged.values(),
        key=lambda j: (j.get("publish_date", ""), j.get("school", ""), j.get("company", ""), j.get("title", "")),
        reverse=True,
    )


def _build_index_legacy(payload: dict) -> None:
    """旧版平铺页面。仅在 jobkit 不可用时兜底。"""
    with open(TEMPLATE_PATH, encoding="utf-8") as fh:
        template = fh.read()
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = (template
            .replace("__TITLE__", TITLE)
            .replace("__SUBTITLE__", SUBTITLE)
            .replace("__UPDATED__", payload.get("updated_at", ""))
            .replace("__DATA__", data))
    with open(HTML_PATH, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"  index → {HTML_PATH}")


def build_index(payload: dict) -> dict | None:
    """生成「公司—岗位」两级索引与页面（实现来自 jobkit，三个省共用）。"""
    try:
        from jobkit.render import write_province_index
    except ImportError as exc:
        print(f"  [warn] jobkit 不可用（{exc}），回退旧版平铺页面")
        _build_index_legacy(payload)
        return None

    index, html_size, json_size = write_province_index(
        payload.get("data") or [], province=PROVINCE, title=TITLE, subtitle=SUBTITLE,
        base_dir=BASE_DIR, updated_at=payload.get("updated_at", ""),
    )
    stats = index["stats"]
    print(f"  index → {HTML_PATH} ({html_size / 1048576:.1f} MB)")
    print(f"  companies → companies.json ({json_size / 1048576:.1f} MB)："
          f"{stats['companies']} 家公司 / {stats['unique_jobs']} 个岗位"
          f"（合并重复 {stats['duplicates_merged']} 条）")
    return index


def main() -> None:
    ap = argparse.ArgumentParser(description=f"{PROVINCE}校内岗位独立抓取")
    ap.add_argument("--pages", type=int, default=MAX_PAGES, help="每校最多翻页")
    ap.add_argument("--csu-pages", type=int, default=CSU_PAGES, help="中南大学翻页")
    ap.add_argument("--whu-pages", type=int, default=getattr(__import__("config"), "WHU_PAGES", 4), help="武汉大学招聘信息翻页")
    ap.add_argument("--days", type=int, default=DAYS, help="发布时间窗口（天）")
    ap.add_argument("--school", default="", help="只跑名称含该词的学校")
    args = ap.parse_args()
    cutoff = (date.today() - timedelta(days=args.days)).isoformat()
    targets = [s for s in SCHOOLS if not args.school or args.school in s["name"]]
    print(f"{PROVINCE}校内岗位：{len(targets)} 所学校，发布时间 >= {cutoff}")

    all_jobs: list[dict] = []
    failed: list[str] = []
    for school in targets:
        try:
            if school["provider"] == "bysjy":
                jobs = bysjy_jobs(school, args.pages, cutoff)
            elif school["provider"] == "csu":
                jobs = csu_jobs(school, args.csu_pages, cutoff)
            elif school["provider"] == "hust":
                jobs = hust_jobs(school, args.pages, cutoff)
            elif school["provider"] == "whu":
                jobs = whu_jobs(school, args.whu_pages, cutoff)
            else:
                print(f"    跳过 {school['name']}：未知 provider {school['provider']}")
                continue
            all_jobs.extend(jobs)
            print(f"  {school['name']}: {len(jobs)} 条")
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{school['name']}: {type(exc).__name__}: {exc}")
            print(f"  {school['name']} 失败：{type(exc).__name__}: {exc}")

    merged = merge_previous(DATA_PATH, all_jobs)
    payload = {
        "schema_version": 2,
        "kind": "校内岗位",
        "province": PROVINCE,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "scope": f"学校就业网岗位接口独立抓取；本次窗口 {cutoff} 之后，旧记录保留",
        "count": len(merged),
        "data": merged,
    }
    old = _load(DATA_PATH)
    if os.path.exists(DATA_PATH) and old != payload:
        stamp = datetime.fromtimestamp(os.path.getmtime(DATA_PATH)).strftime("%Y%m%d-%H%M")
        shutil.copy2(DATA_PATH, os.path.join(BASE_DIR, f"jobs.备份-{stamp}.json"))
    with open(DATA_PATH, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    build_index(payload)
    by_school: dict[str, int] = {}
    for job in merged:
        by_school[job["school"]] = by_school.get(job["school"], 0) + 1
    print(f"\n共 {len(merged)} 条岗位；按校：{by_school}")
    if failed:
        print("失败：")
        for item in failed:
            print("  -", item)


if __name__ == "__main__":
    main()
