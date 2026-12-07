# -*- coding: utf-8 -*-
"""才立方（91wllm / 江西省大学生就业服务平台子站）引擎：纯标准库 HTTP，不启动浏览器。

适用站点（省平台给每所学校开的子站，域名同一套、路径前缀不同）：
  https://jxdxsjy.jx.edu.cn/nchu/   南昌航空大学
  https://jxdxsjy.jx.edu.cn/ecjtu/  华东交通大学
  https://jxdxsjy.jx.edu.cn/jci/    景德镇陶瓷大学

为什么之前抓不到：列表页的 HTML 里没有行数据，行被塞在一个压缩块里，
页面用 `Base64.decode(unzip("..."))` 在前端还原（模板里的 j.core.js / base64.min.js）。
这个块本身还是两层的：zlib( base64 ) 之后得到 "view2d"+base64，再解一次才是真正的 <ul>。

本引擎的还原顺序（实测 2026-11-15）：
  1) 页面里取 unzip("...") 的 base64 → zlib.decompress(wbits=15)
  2) 若结果以 viewNd 开头：去掉前 6 个字符再 base64 解一次（最多 8 层，实际 1~2 层）
  3) 得到 <ul class="infoList teachinList"> / jobfairList 行块

行结构（解压后）：
  宣讲会  <li class="span8"><span status>线下</span><a href=".../teachin/view/id/223707" title="名称">…</a></li>
          <li class="span5">大学生活动中心302</li><li>2026-11-16 10:30-11:20（周一）</li>
  双选会  <li class="span9"><a href=".../jobfair/view/id/66187" title="名称">…</a></li>
          <li class="span4">南昌航空大学前湖校区大学生活动中心312外厅</li><li class="span6">2026-11-14 09:00-12:00（周六）</li>

分页：?page=1 起，每页 20 条，实测 nchu 第 1~6 页都有数据；按「翻到空页为止」处理，
MAX_PAGES 只是上限。
"""

import base64
import re
import ssl
import time
import urllib.parse
import urllib.request
import zlib

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
TIMEOUT = 30
_CTX = ssl.create_default_context()

_COMPRESSED = re.compile(r'unzip\("([A-Za-z0-9+/=]+)"\)')
_ROW_BLOCK = re.compile(r'<ul class="infoList (?:teachinList|jobfairList)">([\s\S]*?)</ul>')
_DATE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})\s*(\d{1,2}:\d{2})?")
_TITLE_HREF = re.compile(r'href="([^"]+)"\s+title="([^"]*)"')
_SPAN = re.compile(r'<li class="span(?:5|4)">([\s\S]*?)</li>')


def _get(url, referer, attempts=3):
    last = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": referer})
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=_CTX) as resp:
                return resp.read().decode("utf-8", "ignore")
        except Exception as e:  # noqa: BLE001
            last = e
            if i < attempts - 1:
                time.sleep(1.0 + i * 2)
    raise last


def _unwrap(html):
    """把 j.core.js 里 unzip(Base64.decode(...)) 的压缩块还原成 HTML；没有压缩块返回空串。"""
    m = _COMPRESSED.search(html)
    if not m:
        return ""
    blob = base64.b64decode(m.group(1) + "=" * (-len(m.group(1)) % 4))
    text = zlib.decompress(blob, 15).decode("utf-8", "ignore")
    for _ in range(8):
        if "<ul" in text or "<div" in text:
            return text
        body = text[6:] if text[:6].startswith("view") else text
        body = re.sub(r"\s+", "", body)
        try:
            text = base64.b64decode(body + "=" * (-len(body) % 4)).decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            return ""
    return ""


def _items(html, kind):
    """从还原后的 HTML 里抽出条目。"""
    out = []
    for block in _ROW_BLOCK.findall(html):
        m = _TITLE_HREF.search(block)
        if not m:
            continue
        href, title = m.group(1), m.group(2)
        name = re.sub(r"<[^>]+>", "", title).strip() or re.sub(r"<[^>]+>", "", block).strip()[:60]
        d = _DATE.search(re.sub(r"<[^>]+>", " ", block))
        if not d:
            continue
        ymd = f"{d.group(1)}-{int(d.group(2)):02d}-{int(d.group(3)):02d}"
        tm = d.group(4) or ""
        sp = _SPAN.search(block)
        loc = re.sub(r"<[^>]+>", "", sp.group(1)).strip() if sp else ""
        out.append({
            "name": name,
            "ymd": ymd,
            "tm": tm,
            "loc": loc,
            "host": "",
            "box": re.sub(r"<[^>]+>", " ", block).strip(),
            "href": href,
            "kind": kind,
        })
    return out


def _pull_list(base, path, kind, max_pages):
    rows = []
    referer = base + "/"
    for page in range(1, max_pages + 1):
        url = base + path + ("" if page == 1 else "?" + urllib.parse.urlencode({"page": page}))
        html = _get(url, referer)
        batch = _items(_unwrap(html), kind)
        if not batch:
            break
        rows.extend(batch)
    return rows


def fetch_events(school, max_pages):
    """返回该校的宣讲会 + 双选会原始条目（日期窗口与归属过滤交给 parse_records）。"""
    base = school["base"].rstrip("/")
    talks = _pull_list(base, "/teachin/index", "宣讲会", max_pages)
    fairs = _pull_list(base, "/jobfair/index", "双选会", max_pages)
    print(f"    宣讲会 {len(talks)} 条，双选会 {len(fairs)} 条")
    return talks + fairs
