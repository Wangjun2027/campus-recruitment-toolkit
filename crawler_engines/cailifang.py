# -*- coding: utf-8 -*-
"""才立方平台 · 招聘活动日历引擎。

站点：https://<school>.91wllm.cn/default/calendarList?page=N（N=周偏移，0=本周）
结构：<div class="conduct_datetime">2026.11.12 （星期四）</div> + 若干 <ul class="infoList">
  li.span1 名称(a[href]) / li.span2 地点 / li.span3 类型 / li.span4 时间区间
该页为静态 HTML，无需等待 JS；日期由页面直接给出，不做跨年猜测。
"""

import re


_SP = re.compile(r'<li class="(span\d)"[^>]*>(.*?)</li>', re.S)
_A = re.compile(r'<a[^>]*href="([^"]*)"[^>]*>(.*?)</a>', re.S)


def _strip_tags(s):
    return re.sub(r'<[^>]+>', '', s or '').replace('&nbsp;', ' ').strip()


def engine_cailifang_extract(page):
    page_html = page.content()
    rows = []
    ymd = None
    for m in re.finditer(r'<div class="conduct_datetime">(.*?)</div>|<ul class="infoList">(.*?)</ul>',
                         page_html, re.S):
        if m.group(1) is not None:
            raw = _strip_tags(m.group(1))
            mm = re.match(r'(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})', raw)
            ymd = f"{mm.group(1)}-{int(mm.group(2)):02d}-{int(mm.group(3)):02d}" if mm else None
            continue
        if not ymd:
            continue
        body = m.group(2)
        a = _A.search(body)
        if not a:
            continue
        spans = {k: _strip_tags(v) for k, v in _SP.findall(body)}
        name = re.sub(r'^\d+[.、]\s*', '', _strip_tags(a.group(2))).strip()
        if not name or len(name) < 4:
            continue
        tm_raw = spans.get('span4', '')
        tm = ''
        mt = re.search(r'(\d{1,2}:\d{2})', tm_raw)
        if mt:
            tm = mt.group(1).zfill(5) if len(mt.group(1)) == 4 else mt.group(1)
        kind_raw = spans.get('span3', '')
        kind = '双选会' if ('双选' in kind_raw or '招聘会' in kind_raw) else '宣讲会'
        href = a.group(1)
        if href.startswith('/'):
            href = href[1:]
        rows.append({
            "name": name, "ymd": ymd, "tm": tm,
            "loc": spans.get('span2', ''), "kind": kind,
            "href": href, "type_raw": kind_raw,
            "box": f"{name} {spans.get('span2','')} {kind_raw} {tm_raw}",
        })
    return rows


def engine_cailifang_next(page):
    m = re.search(r'[?&]page=(\d+)', page.url)
    cur = int(m.group(1)) if m else 0
    nxt = cur + 1
    if nxt > 16:          # 最多向前看 16 周
        return False
    base = page.url.split('?')[0]
    page.goto(f"{base}?page={nxt}", wait_until="domcontentloaded", timeout=20000)
    try:
        page.wait_for_load_state("networkidle", timeout=3000)
    except Exception:
        pass
    page.wait_for_timeout(400)
    return True
