# -*- coding: utf-8 -*-
"""武汉大学就业信息网引擎。

页面只渲染 15 条（页面写“共 957 条”却无翻页控件），真实数据在接口：
  POST /f/recruitmentFair/ajax_frontRecruitfair             (宣讲会)
  POST /f/bilateralchosefair/ajax_frontBilateralchosefair   (双选会)
  表单：pageNo / pageSize / title；返回 object.list[]，按举办日期升序
  字段：title、startTime "2026-11-11 09:30:00"、field.name（地点）、url
"""


def make_whu_engine(endpoint):
    def extract(page):
        return page.evaluate(r"""async ([ep]) => {
            const out = [];
            const far = new Date(); far.setDate(far.getDate() + 180);
            for (let no = 1; no <= 80; no++) {
                let j = null;
                try {
                    const r = await fetch(`/f/${ep}?ts=` + Date.now(), {
                        method: 'POST',
                        headers: {'Content-Type': 'application/x-www-form-urlencoded'},
                        body: `pageNo=${no}&pageSize=15&title=`
                    });
                    j = await r.json();
                } catch (e) { break; }
                const o = j && j.object;
                if (!o) break;
                const list = o.list || [];
                if (!list.length) break;
                let reachedFar = false;
                for (const it of list) {
                    const st = (it.startTime || '').trim();
                    const m = st.match(/(\d{4})-(\d{1,2})-(\d{1,2})\s*(\d{1,2}:\d{2})?/);
                    if (!m) continue;
                    const name = (it.title || '').trim();
                    if (!name || name.length < 4) continue;
                    const loc = ((it.field && it.field.name) || it.place || '').trim();
                    out.push({
                        name, loc,
                        ymd: `${m[1]}-${String(m[2]).padStart(2,'0')}-${String(m[3]).padStart(2,'0')}`,
                        tm: m[4] || '',
                        href: it.url || '',
                        box: name + ' ' + loc + ' ' + st
                    });
                    if (new Date(`${m[1]}-${m[2]}-${m[3]}`) > far) reachedFar = true;
                }
                if (reachedFar) break;
                if (o.totalPage && no >= o.totalPage) break;
            }
            return out;
        }""", [endpoint])

    return {"extract": extract, "next": lambda page: False}
