# -*- coding: utf-8 -*-
"""中南财经政法大学（jyzx.zuel.edu.cn 公开 API）引擎。

GET /api/publicly/calendar/month/list?date=YYYY-MM-01
data: [ { "2": [ {id, title, holdTime:"2026-11-02 14:00", holdAddress, type:"1"|"2"} ] }, ... ]
type: 1=线下宣讲会, 2=空中宣讲会；标题含“双选会/招聘会”的按双选会归类。
详情：type=1 -> /home/career/preachmore?id=<id>；type=2 -> /home/career/cloudmore?id=<id>。
"""


def engine_zuel_extract(page):
    return page.evaluate(r"""async () => {
        const out = [];
        const now = new Date();
        const months = [];
        for (let i = 0; i < 4; i++) {
            const d = new Date(now.getFullYear(), now.getMonth() + i, 1);
            months.push(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-01`);
        }
        for (const m of months) {
            try {
                const r = await fetch(`/api/publicly/calendar/month/list?date=${m}`, {headers: {'Accept': 'application/json'}});
                const j = await r.json();
                for (const blk of (j.data || [])) {
                    for (const day of Object.keys(blk)) {
                        for (const it of (blk[day] || [])) {
                            const ht = (it.holdTime || '').trim();
                            const mm = ht.match(/(\d{4})-(\d{1,2})-(\d{1,2})\s*(\d{1,2}:\d{2})?/);
                            if (!mm) continue;
                            const title = (it.title || '').trim();
                            if (!title || title.length < 4) continue;
                            const kind = /双选会|供需见面会|招聘会/.test(title) ? '双选会' : '宣讲会';
                            const href = it.id
                                ? (String(it.type) === '2'
                                    ? `/home/career/cloudmore?id=${it.id}`
                                    : `/home/career/preachmore?id=${it.id}`)
                                : '';
                            out.push({
                                name: title,
                                ymd: `${mm[1]}-${String(mm[2]).padStart(2,'0')}-${String(mm[3]).padStart(2,'0')}`,
                                tm: mm[4] || '',
                                loc: (it.holdAddress || '').trim(),
                                kind: kind,
                                href: href, box: title + ' ' + (it.holdAddress || '')
                            });
                        }
                    }
                }
            } catch (e) {
                // 单月接口失败不应让整所学校静默变成 0 条；把错误留在页面控制台便于排查。
                console.warn('zuel month failed', m, e);
            }
        }
        return out;
    }""")
