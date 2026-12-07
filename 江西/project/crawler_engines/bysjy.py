# -*- coding: utf-8 -*-
"""云就业（bysjy）引擎：纯标准库 HTTP，不启动浏览器。

取数位置（两处都是匿名 GET，页面 Vue 渲染的正是这两份 JSON）：

  宣讲会  /module/getcareers
          type=inner  → 本校「校内宣讲会」。返回行里 school_name 是空的，
                        因为这份列表在服务端就按站点所属学校过滤了；
                        type=outer / mixed 才是外校与全省混合，本引擎不用。
          参数  k / day / status / order 必须存在（可为空串），缺了会 400。
  双选会  /module/getjobfairs
          type=1      → 本校双选会，返回行带 school_name，可直接核对归属；
                        type 留空或 inner 拿到的是全省大厅（300+ 条外校场次）。
          参数  keyword / status 同上，必须存在。

  两个接口都支持 start_page=1&start=<页码>&count=100，count=100 实测可用，
  一次 100 条能把请求量压到原来的 1/6；with_counts=1 时 data 里同时给 total，
  翻页按 total 算，不靠“猜页数”。

详情页链接：
  宣讲会 /detail/career?id=<career_talk_id>
  双选会 /detail/jobfair?id=<fair_id>
  两个详情页都是 Vue 渲染（岗位要走另一套接口），本项目只登记链接、不解析正文。
"""

import json
import ssl
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
TIMEOUT = 25
PAGE_SIZE = 100

# 部分校级子站（jxufe / jxutcm）的证书签的是平台主域名，https 会 hostname mismatch；
# config 里对这两家用 http，这里对 https 站点保持默认校验，不全局关校验。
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
                import time
                time.sleep(1.0 + i * 2)
    raise last


def _pull(base, path, params, referer, max_pages):
    """按 total 翻页，返回 (行列表, 原始总条数)。"""
    rows, total, page = [], 0, 1
    while page <= max_pages:
        q = dict(params)
        q.update({"start_page": 1, "start": page, "count": PAGE_SIZE, "with_counts": 1})
        body = _get_json(base + path + "?" + urllib.parse.urlencode(q), referer)
        data = body.get("data") if isinstance(body, dict) else None
        if isinstance(data, dict):
            batch = data.get("list") or data.get("data") or []
            total = int(data.get("total") or total or 0)
        else:
            batch = data or []
        if not batch:
            break
        rows.extend(batch)
        if total and len(rows) >= total:
            break
        page += 1
    return rows, total


def _career_item(base, r):
    tid = str(r.get("career_talk_id") or "")
    meet = (r.get("meet_name") or "").strip()
    company = (r.get("company_name") or "").strip()
    address = (r.get("address") or "").strip()
    online = str(r.get("is_yun") or "0") == "1" or bool((r.get("online_career_type") or "").strip())
    box_lines = [x for x in (company, address, "线上宣讲" if online else "") if x]
    return {
        "name": meet or company,
        "ymd": (r.get("meet_day") or "").strip(),
        "tm": (r.get("meet_time") or "").strip(),
        "loc": "线上" if online and not address else address,
        "host": company,
        "box": " ".join(box_lines),
        "href": f"/detail/career?id={tid}" if tid else "",
        "kind": "宣讲会",
    }


def _fair_item(base, r):
    fid = str(r.get("fair_id") or "")
    title = (r.get("title") or "").strip()
    address = (r.get("address") or "").strip()
    organisers = (r.get("organisers") or "").strip()
    school = (r.get("school_name") or "").strip()
    box_lines = [x for x in (organisers, school, address) if x]
    return {
        "name": title,
        "ymd": (r.get("meet_day") or "").strip(),
        "tm": (r.get("meet_time") or "").strip(),
        "loc": address,
        "host": organisers or school,
        "box": " ".join(box_lines),
        "href": f"/detail/jobfair?id={fid}" if fid else "",
        "kind": "双选会",
    }


def fetch_events(school, max_pages):
    """返回该校的宣讲会 + 双选会原始条目（未做日期窗口过滤，交给 parse_records）。"""
    base = school["base"].rstrip("/")
    out = []

    careers, n1 = _pull(base, "/module/getcareers",
                        {"type": "inner", "k": "", "day": "", "status": "", "order": ""},
                        base + "/module/careers", max_pages)
    out.extend(_career_item(base, r) for r in careers)

    fairs, n2 = _pull(base, "/module/getjobfairs",
                      {"type": "1", "keyword": "", "status": ""},
                      base + "/module/jobfairs", max_pages)
    out.extend(_fair_item(base, r) for r in fairs)

    print(f"    宣讲会 {len(careers)}/{n1} 条，双选会 {len(fairs)}/{n2} 条")
    return out
