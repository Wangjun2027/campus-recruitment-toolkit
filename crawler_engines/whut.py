# -*- coding: utf-8 -*-
"""武汉理工大学（scc.whut.edu.cn 按月接口）引擎。

说明：/mobile.php/preach/getlist 是倒序列表，翻页取不到未来场次。
正确入口是按月查询：POST /mobile.php/preach/dategetlist3
  body {year, month, is_history:0, login_user_id, school_id, ...}
  需要 auth 头（页面 sessionStorage.api_auth）
返回 [{key:"2026-11-12", preach_list:[...], jobfair_list:[...]}]。
详情路由：宣讲会 /#/preachMeeting/<id>/1；双选会 /#/doubleElection/<id>。
"""


def engine_whut_extract(page):
    return page.evaluate(r"""async () => {
        const auth = sessionStorage.getItem('api_auth') || '';
        const base = {
            login_user_id: 1, login_admin_school_code: 10497,
            school_id: "b525083d-b83c-4c7e-892f-29909421d961",
            login_admin_school_id: "b525083d-b83c-4c7e-892f-29909421d961"
        };
        const headers = {'Content-Type': 'application/json;charset=UTF-8', auth: auth, token: ''};
        const out = [];
        const now = new Date();
        for (let i = 0; i < 4; i++) {
            const d = new Date(now.getFullYear(), now.getMonth() + i, 1);
            const y = d.getFullYear(), m = d.getMonth() + 1;
            let j = null;
            try {
                const r = await fetch('/mobile.php/preach/dategetlist3', {method: 'POST', headers: headers,
                    body: JSON.stringify(Object.assign({year: y, month: m, is_history: 0}, base))});
                j = await r.json();
            } catch (e) {
                continue;
            }
            if (!j || j.code !== 0 || !j.data) continue;
            for (const day of j.data) {
                const ymd = day.key;
                for (const it of (day.preach_list || [])) {
                    if (String(it.is_cancel) === '1') continue;
                    const name = (it.title || '').trim();
                    if (!name || name.length < 4) continue;
                    out.push({name, ymd, tm: (it.hold_starttime || '').slice(0, 5),
                              loc: (it.address || '').trim(), kind: '宣讲会',
                              href: it.id ? `/#/preachMeeting/${it.id}/1` : '',
                              box: name + ' ' + (it.address || '')});
                }
                for (const it of (day.jobfair_list || [])) {
                    const name = (it.title || '').trim();
                    if (!name || name.length < 4) continue;
                    let tm = '';
                    if (it.start_time) {
                        const t = new Date(Number(it.start_time) * 1000);
                        tm = String(t.getHours()).padStart(2, '0') + ':' + String(t.getMinutes()).padStart(2, '0');
                    }
                    out.push({name, ymd, tm, loc: (it.address || '').trim(), kind: '双选会',
                              href: it.id ? `/#/doubleElection/${it.id}` : '',
                              box: name + ' ' + (it.address || '')});
                }
            }
        }
        return out;
    }""")
