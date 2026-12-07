# -*- coding: utf-8 -*-
"""华中科技大学（job.hust.edu.cn 招聘会列表）引擎。

结构：<ul class="zplist"><li><span class="n1"><a href title>名称</a></span>
       <span class="n2">2026-11-11 14:30</span><span class="n3">大学生活动中心B座302</span></li>
注意：不能取列表页的 [YYYY-MM-DD]（那是发布日期），span.n2 才是举办时间。
分页：searchJob.do -> searchJob_2.do -> searchJob_3.do ...
"""

import re
from urllib.parse import urlsplit


def engine_hust_extract(page):
    return page.evaluate(r"""() => {
        const out = [];
        for (const li of document.querySelectorAll('ul.zplist li')) {
            // 医科等子列表的 span.n1 里有两个 a：第一个是「[医科]」分类链接，第二个才是场次
            let a = null;
            for (const x of li.querySelectorAll('span.n1 a')) {
                if ((x.getAttribute('href') || '').indexOf('searchJob.do') >= 0) continue;
                if (x.getAttribute('title')) { a = x; break; }
                if (!a) a = x;
            }
            if (!a) continue;
            const name = (a.getAttribute('title') || a.innerText || '').trim();
            if (!name || name.length < 4) continue;
            const tmRaw = (li.querySelector('span.n2')?.innerText || '').trim();
            const m = tmRaw.match(/(\d{4})-(\d{1,2})-(\d{1,2})\s*(\d{1,2}:\d{2})?/);
            if (!m) continue;
            const href = a.getAttribute('href') || '';
            const isFair = /招聘会|双选会|供需见面会|组团/.test(name);
            out.push({
                name: name,
                ymd: `${m[1]}-${String(m[2]).padStart(2,'0')}-${String(m[3]).padStart(2,'0')}`,
                tm: m[4] || '',
                loc: (() => {
                    const t = (li.querySelector('span.n3')?.innerText || '').trim();
                    // 空中宣讲会列表的 n3 是结束时间（YYYY-MM-DD HH:MM），不是地点
                    if (/^\d{4}-\d{1,2}-\d{1,2}/.test(t)) return '线上宣讲';
                    return t;
                })(),
                kind: isFair ? '双选会' : '宣讲会',
                href: href,
                box: name + ' ' + tmRaw + ' ' + (li.querySelector('span.n3')?.innerText || '')
            });
        }
        return out;
    }""")


def engine_hust_next(page):
    # searchJob.do → searchJob_2.do → searchJob_3.do，必须保留原 type 查询串，
    # 否则第 2 页起会串成 type=0 总表（曾导致医科/空中子列表混入总表数据）。
    m = re.search(r"searchJob(?:_(\d+))?\.do(\?.*)?$", page.url)
    if not m:
        return False
    cur = int(m.group(1)) if m.group(1) else 1
    query = m.group(2) or ""
    nxt = cur + 1
    if nxt > 10:
        return False
    parts = urlsplit(page.url)
    origin = f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else "https://job.hust.edu.cn"
    page.goto(f"{origin}/searchJob_{nxt}.do{query}",
              wait_until="domcontentloaded", timeout=20000)
    page.wait_for_timeout(500)
    return True
