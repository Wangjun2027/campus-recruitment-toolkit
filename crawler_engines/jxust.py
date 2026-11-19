# -*- coding: utf-8 -*-
"""江西理工大学自建站（jy.jxust.edu.cn）引擎：纯标准库 HTTP，不启动浏览器。

站点是 Vue SPA（Vite 打包），页面本身没有渲染好的 HTML，但列表数据走的是匿名 GET 接口：

  宣讲会  /api/portal/zp/lectureList?more=true&pageNum=<页>&pageSize=100
          字段 lectureId / lectureName / lectureDate / lectureTimeSlot / lectureVenue /
               enterpriseName / industry / enterpriseNature / enterpriseSize / views
          按 lectureDate 倒序（第 1 页最新），total≈1035，翻到日期落进过去即可停。
  双选会  /api/portal/zp/zpList?more=true&pageNum=<页>&pageSize=100
          字段 recruitmentId / name / address / organizer / holdTimeBegin / holdTimeEnd /
               joinCount / stallCount …
          total≈78，pageSize=100 一次拿完。

说明：
  * 详情不在独立 URL 上，前端是弹层（路由表只有 /recruitment/xnxjh、/recruitment/xnzph、
    /recruitment/zxzp 三个列表页），所以 href 指向对应列表页，用户点开能在站内找到该场。
  * 不用猜参数：接口路径来自打包产物 assets/recruitment-*.js 里的
    url:"/portal/zp/lectureList" / "/portal/zp/zpList"，实测匿名 200 且返回 JSON。
"""

import json
import ssl
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
TIMEOUT = 25
PAGE_SIZE = 100

_CTX = ssl.create_default_context()


def _get_json(url, referer, attempts=3):
    last = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": referer})
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=_CTX) as resp:
                return json.loads(resp.read().decode("utf-8", "ignore"))
        except Exception as e:  # noqa: BLE001
            last = e
            if i < attempts - 1:
                time.sleep(1.0 + i * 2)
    raise last


def _page(base, path, page, referer):
    q = urllib.parse.urlencode({"more": "true", "pageNum": page, "pageSize": PAGE_SIZE})
    body = _get_json(f"{base}{path}?{q}", referer)
    if not isinstance(body, dict) or str(body.get("code")) != "200":
        return [], 0
    return body.get("rows") or [], int(body.get("total") or 0)


def _lecture_item(r):
    name = (r.get("lectureName") or r.get("enterpriseName") or "").strip()
    company = (r.get("enterpriseName") or "").strip()
    slot = (r.get("lectureTimeSlot") or "").strip()
    venue = (r.get("lectureVenue") or "").strip()
    return {
        "name": name,
        "ymd": (r.get("lectureDate") or "").strip(),
        "tm": slot,
        "loc": venue,
        "host": company,
        "box": " ".join(x for x in (company, venue, slot) if x),
        "href": "#/recruitment/xnxjh",
        "kind": "宣讲会",
    }


def _fair_item(r):
    begin = (r.get("holdTimeBegin") or "").strip()
    end = (r.get("holdTimeEnd") or "").strip()
    ymd = begin.split(" ")[0] if " " in begin else begin[:10]
    tm = ""
    if " " in begin and " " in end:
        tm = f"{begin.split(' ')[1]}-{end.split(' ')[1]}"
    org = (r.get("organizer") or "").strip()
    addr = (r.get("address") or "").strip()
    return {
        "name": (r.get("name") or "").strip(),
        "ymd": ymd,
        "tm": tm,
        "loc": addr,
        "host": org,
        "box": " ".join(x for x in (org, addr, tm) if x),
        "href": "#/recruitment/xnzph",
        "kind": "双选会",
    }


def fetch_events(school, max_pages):
    """返回该校宣讲会 + 双选会原始条目（日期窗口过滤交给 parse_records）。"""
    base = school["base"].rstrip("/")
    referer = base + "/"
    today = date.today()
    cut = today - timedelta(days=7)

    lectures, n1 = [], 0
    for page in range(1, max_pages + 1):
        batch, n1 = _page(base, "/api/portal/zp/lectureList", page, referer)
        if not batch:
            break
        lectures.extend(batch)
        # 列表按日期倒序：本页最旧一条已经落进过去，后面的页只会更旧
        dates = [(r.get("lectureDate") or "")[:10] for r in batch]
        oldest = min(d for d in dates if d) if any(dates) else ""
        if oldest and oldest <= cut.isoformat():
            break

    fairs, n2 = [], 0
    batch, n2 = _page(base, "/api/portal/zp/zpList", 1, referer)
    fairs.extend(batch)

    print(f"    宣讲会 {len(lectures)}/{n1} 条，双选会 {len(fairs)}/{n2} 条")
    return [_lecture_item(r) for r in lectures] + [_fair_item(r) for r in fairs]
