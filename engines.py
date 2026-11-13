# -*- coding: utf-8 -*-
"""
引擎插件：每个引擎暴露 extract(page) 和 next(page) 两个函数。
加新平台：在这里写一对函数，然后在 ENGINES 字典里注册。
"""

import time


# ---------------- bysjy 云就业平台（参数化） ----------------
# card_prefix 决定抓哪种卡片：
#   "career"   → 宣讲会列表（li.career-card）
#   "jobfair"  → 双选会列表（li.jobfair-card）
# 两者都是 ElementUI 动态渲染、按钮翻页，逻辑完全一致。

def make_bysjy_engine(card_prefix="career"):
    sel_card = f"li.{card_prefix}-card"
    sel_name_a = f".{card_prefix}-name a"
    sel_loc = 'span[title="宣讲地点"], span[title="举办地址"], span[title="地点"]'
    sel_host = 'span[title="主办方"]'
    sel_md = f".{card_prefix}-date-md"
    sel_tm = f".{card_prefix}-date-time"
    detail_href = f"/detail/{card_prefix}"

    def extract(page):
        return page.evaluate(r"""([selCard, selNameA, selLoc, selHost, selMd, selTm, detailHref]) => {
            const out = [];
            for (const card of document.querySelectorAll(selCard)) {
                if (card.querySelector('.careers-status--ended')) continue;
                const st = card.querySelector('[class*="status"]');
                if (st && /已结束|已过期|已截止/.test(st.innerText)) continue;
                let ended = false;
                for (const badge of card.querySelectorAll("span[class*='tag'], span[class*='status']")) {
                    const cls = badge.className || '';
                    if ((cls.includes('gray') || cls.includes('status')) &&
                        ['已结束','已过期','过','已截止','报名截止'].includes(badge.innerText.trim())) {
                        ended = true; break;
                    }
                }
                if (ended) continue;
                const a = card.querySelector(selNameA);
                if (!a) continue;
                const name = (a.getAttribute('title') || a.innerText || '').trim();
                if (!name) continue;
                out.push({
                    name,
                    loc: (card.querySelector(selLoc)?.innerText || '').trim(),
                    host: (card.querySelector(selHost)?.innerText || '').trim(),
                    md: (card.querySelector(selMd)?.innerText || '').trim(),
                    tm: (card.querySelector(selTm)?.innerText || '').trim(),
                    box: card.innerText,
                    href: a.getAttribute('href') || '',
                });
            }
            // 兜底：直接找详情链接
            if (out.length === 0) {
                for (const a of document.querySelectorAll(`a[href*="${detailHref}"]`)) {
                    const name = (a.getAttribute('title') || a.innerText || '').trim();
                    if (!name) continue;
                    out.push({
                        name, loc: '', host: '', md: '', tm: '',
                        box: a.closest('tr, li, dd, div')?.innerText || a.innerText,
                        href: a.getAttribute('href') || '',
                    });
                }
            }
            return out;
        }""", [sel_card, sel_name_a, sel_loc, sel_host, sel_md, sel_tm, detail_href])

    def next_page(page):
        first_before = page.evaluate(r"""(selNameA) => {
            const card = document.querySelector(selNameA);
            return card ? (card.getAttribute('title') || card.innerText || '') : '';
        }""", sel_name_a)

        clicked = page.evaluate(r"""() => {
            const sels = ['.el-pagination .btn-next', '.el-pagination__next', 'button.btn-next'];
            for (const s of sels) {
                const el = document.querySelector(s);
                if (el && !el.disabled && !el.classList.contains('disabled')) {
                    el.click();
                    return true;
                }
            }
            return false;
        }""")
        if not clicked:
            return False

        for _ in range(8):
            page.wait_for_timeout(1000)
            first_after = page.evaluate(r"""(selNameA) => {
                const card = document.querySelector(selNameA);
                return card ? (card.getAttribute('title') || card.innerText || '') : '';
            }""", sel_name_a)
            if first_after and first_after != first_before:
                return True
        return False

    return {"extract": extract, "next": next_page}


# ---------------- teachin 独立站（中南大学/南华大学同款） ----------------
def engine_teachin_extract(page):
    return page.evaluate(r"""() => {
        const out = [];
        for (const ul of document.querySelectorAll('ul.infoList')) {
            const a = ul.querySelector('a[href*="/teachin/view"]');
            if (!a) continue;
            const name = (a.getAttribute('title') || a.innerText || '').trim();
            if (!name || name.length < 3) continue;
            const href = a.getAttribute('href') || '';
            const lis = Array.from(ul.querySelectorAll('li'))
                .filter(li => !li.querySelector('a'))
                .map(li => li.innerText.trim());
            let md = '', tm = '', loc = '';
            const allText = ul.innerText;
            if (/线上|空中宣讲|云宣讲/.test(allText) && !/线下|校区|楼|厅|教室|馆/.test(allText)) {
                loc = '线上';
            }
            for (const t of lis) {
                const dm = t.match(/(\d{4})[-/](\d{1,2})[-/](\d{1,2})\s+(\d{1,2}:\d{2})?/);
                if (dm && !md) {
                    md = dm[1] + '-' + dm[2].padStart(2,'0') + '-' + dm[3].padStart(2,'0');
                    if (dm[4]) tm = dm[4];
                }
                if (t && !dm && !/^(线上|线下|宣讲|招聘|双选|第.场)/.test(t) && t.length > 2) {
                    if (!loc) loc = t;
                }
            }
            out.push({ name, loc, md, tm, box: ul.innerText, href });
        }
        return out;
    }""")


def engine_teachin_next(page):
    next_url = page.evaluate(r"""() => {
        const m = location.pathname.match(/\/page\/(\d+)/);
        const n = m ? parseInt(m[1]) + 1 : 2;
        for (const a of document.querySelectorAll('a')) {
            if (a.href && a.href.includes('/page/' + n)) return a.href;
        }
        return null;
    }""")
    if next_url:
        try:
            page.goto(next_url, wait_until="domcontentloaded", timeout=15000)
            try:
                page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                pass
            time.sleep(1)
            return True
        except Exception:
            return False
    return False


# ---------------- teachin 双选会（中南大学/南华大学 /jobfair 列表） ----------------
def engine_teachin_jobfair_extract(page):
    return page.evaluate(r"""() => {
        const out = [];
        for (const ul of document.querySelectorAll('ul.infoList')) {
            const a = ul.querySelector("a[href*='/jobfair/view']");
            if (!a) continue;
            const name = (a.getAttribute('title') || a.innerText || '').trim();
            if (!name || name.length < 3) continue;

            let md = '', tm = '', loc = '';
            const lis = Array.from(ul.querySelectorAll('li'))
                .filter(li => !li.querySelector('a'))
                .map(li => ({ cls: li.className, text: li.innerText.trim() }));

            for (const li of lis) {
                const dm = li.text.match(/(\d{4})[-/](\d{1,2})[-/](\d{1,2})\s+(\d{1,2}:\d{2})?/);
                if (dm && !md) {
                    md = dm[1] + '-' + dm[2].padStart(2,'0') + '-' + dm[3].padStart(2,'0');
                    if (dm[4]) tm = dm[4];
                }
            }

            const span3 = ul.querySelector('li.span3');
            if (span3) loc = span3.innerText.trim();
            if (!loc) {
                const span4 = ul.querySelector('li.span4');
                if (span4) {
                    const t = span4.innerText.trim();
                    if (!/招聘会|双选会|供需见面会/.test(t)) loc = t;
                }
            }
            if (!loc) {
                for (const li of lis) {
                    const t = li.text;
                    if (!t) continue;
                    if (/^\d{4}[-/]/.test(t)) continue;
                    if (/^(现场|线上|线下)/.test(t)) continue;
                    if (/^[\u4e00-\u9fa5]+省\s*-\s*[\u4e00-\u9fa5]+市$/.test(t)) continue;
                    if (/招聘会|双选会|供需见面会|专场|组团/.test(t)) continue;
                    loc = t.slice(0, 60);
                    break;
                }
            }

            out.push({ name, loc, md, tm, box: ul.innerText, href: a.getAttribute('href') || '' });
        }
        return out;
    }""")


# ---------------- bysjy 旧版表格布局（湖南师范大学同款） ----------------
def engine_bysjy_table_extract(page):
    return page.evaluate(r"""() => {
        const out = [];
        for (const tr of document.querySelectorAll('#data_html tr[data-id]')) {
            const id = tr.getAttribute('data-id');
            const nameDiv = tr.querySelector('div.text-eps.w140');
            const locDiv = tr.querySelector('div.text-eps.w160');
            const dateTd = tr.querySelector('td.pub-orange-text');
            if (!nameDiv) continue;
            const name = (nameDiv.getAttribute('title') || nameDiv.innerText || '').trim();
            if (!name) continue;
            let md = '', tm = '';
            if (dateTd) {
                const dt = dateTd.innerText.trim().split('\n');
                if (dt.length >= 1) md = dt[0].trim();
                if (dt.length >= 2) tm = dt[1].trim();
            }
            const loc = (locDiv?.getAttribute('title') || locDiv?.innerText || '').trim();
            out.push({
                name, loc,
                md: md.replace(/^\d{4}[-年]/, '').replace(/[-月]/, '/').replace(/日$/, ''),
                tm, box: tr.innerText,
                href: '/detail/career?career_talk_id=' + id,
                fullDate: md,
            });
        }
        return out;
    }""")


def engine_bysjy_table_next(page):
    first_before = page.evaluate(r"""() => {
        const tr = document.querySelector('#data_html tr[data-id]');
        return tr ? tr.getAttribute('data-id') : '';
    }""")
    clicked = page.evaluate(r"""() => {
        const el = document.querySelector('a.pb-next');
        if (el && !el.classList.contains('disabled')) { el.click(); return true; }
        return false;
    }""")
    if not clicked:
        return False
    for _ in range(8):
        page.wait_for_timeout(1000)
        first_after = page.evaluate(r"""() => {
            const tr = document.querySelector('#data_html tr[data-id]');
            return tr ? tr.getAttribute('data-id') : '';
        }""")
        if first_after and first_after != first_before:
            return True
    return False


# ---------------- bysjy 旧版表格布局 · 双选会（湖南师范大学同款 jobfairs 表格） ----------------
def engine_bysjy_table_jobfair_extract(page):
    return page.evaluate(r"""() => {
        const out = [];
        for (const tr of document.querySelectorAll('#data_html tr[data-id]')) {
            const id = tr.getAttribute('data-id');
            const nameDiv = tr.querySelector('div.text-eps.w240');
            const hostDiv = tr.querySelector('div.text-eps.w180');
            const locDiv = tr.querySelector('div.text-eps.w140');
            const dateTd = tr.querySelector('td:nth-child(2)');
            if (!nameDiv) continue;
            const name = (nameDiv.getAttribute('title') || nameDiv.innerText || '').trim();
            if (!name) continue;
            let tm = '';
            if (dateTd) {
                const t = dateTd.innerText.replace(/\u00a0/g, ' ').trim();
                const m = t.match(/(\d{1,2}:\d{2})/);
                if (m) tm = m[1];
            }
            const host = (hostDiv?.getAttribute('title') || hostDiv?.innerText || '').trim();
            const loc = (locDiv?.getAttribute('title') || locDiv?.innerText || '').trim();
            out.push({
                name, host, loc, md: '', tm, box: tr.innerText,
                href: '/detail/jobfair?id=' + id,
            });
        }
        return out;
    }""")


# ---------------- 引擎注册表 ----------------
ENGINES = {
    "bysjy": make_bysjy_engine("career"),
    "bysjy_jobfair": make_bysjy_engine("jobfair"),
    "bysjy_table": {"extract": engine_bysjy_table_extract, "next": engine_bysjy_table_next},
    "bysjy_table_jobfair": {"extract": engine_bysjy_table_jobfair_extract, "next": engine_bysjy_table_next},
    "teachin": {"extract": engine_teachin_extract, "next": engine_teachin_next},
    "teachin_jobfair": {"extract": engine_teachin_jobfair_extract, "next": engine_teachin_next},
}


# ---------------- 才立方平台 · 招聘活动日历（湖北高校通用） ----------------
# 站点：https://<school>.91wllm.cn/default/calendarList?page=N（N=周偏移，0=本周）
# 结构：<div class="conduct_datetime">2026.11.12 （星期四）</div> + 若干 <ul class="infoList">
#   li.span1 名称(a[href]) / li.span2 地点 / li.span3 类型 / li.span4 时间区间
# 类型：专场宣讲会 → 宣讲会；线下招聘会 / 双选会 → 双选会
# 该页为静态 HTML，无需等待 JS；日期由页面直接给出，不做跨年猜测。
import re as _re

_CD = _re.compile(r'<div class="conduct_datetime">(.*?)</div>', _re.S)
_UL = _re.compile(r'<ul class="infoList">(.*?)</ul>', _re.S)
_SP = _re.compile(r'<li class="(span\d)"[^>]*>(.*?)</li>', _re.S)
_A = _re.compile(r'<a[^>]*href="([^"]*)"[^>]*>(.*?)</a>', _re.S)


def _strip_tags(s):
    return _re.sub(r'<[^>]+>', '', s or '').replace('&nbsp;', ' ').strip()


def engine_cailifang_extract(page):
    html = page.content()
    rows = []
    ymd = None
    pos = 0
    for m in _re.finditer(r'<div class="conduct_datetime">(.*?)</div>|<ul class="infoList">(.*?)</ul>', html, _re.S):
        if m.group(1) is not None:
            raw = _strip_tags(m.group(1))
            mm = _re.match(r'(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})', raw)
            ymd = f"{mm.group(1)}-{int(mm.group(2)):02d}-{int(mm.group(3)):02d}" if mm else None
            continue
        if not ymd:
            continue
        body = m.group(2)
        a = _A.search(body)
        if not a:
            continue
        spans = {k: _strip_tags(v) for k, v in _SP.findall(body)}
        name = _re.sub(r'^\d+[.、]\s*', '', _strip_tags(a.group(2))).strip()
        if not name or len(name) < 4:
            continue
        tm_raw = spans.get('span4', '')
        tm = ''
        mt = _re.search(r'(\d{1,2}:\d{2})', tm_raw)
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
    m = _re.search(r'[?&]page=(\d+)', page.url)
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


# ---------------- 武汉大学就业信息网（xsjy.whu.edu.cn） ----------------
# 页面只渲染 15 条（页面写“共 957 条”却无翻页控件），真实数据在接口：
#   POST /f/recruitmentFair/ajax_frontRecruitfair             (宣讲会)
#   POST /f/bilateralchosefair/ajax_frontBilateralchosefair   (双选会)
#   表单：pageNo / pageSize / title；返回 object.list[]，按举办日期升序
#   字段:title、startTime "2026-11-11 09:30:00"、field.name（地点）、url
def _whu_api_engine(endpoint):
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


ENGINES.update({
    "cailifang": {"extract": engine_cailifang_extract, "next": engine_cailifang_next},
    "whu": _whu_api_engine("recruitmentFair/ajax_frontRecruitfair"),
    "whu_jobfair": _whu_api_engine("bilateralchosefair/ajax_frontBilateralchosefair"),
})


# ---------------- 中南财经政法大学（jyzx.zuel.edu.cn 公开 API） ----------------
# GET /api/publicly/calendar/month/list?date=YYYY-MM-01
# data: [ { "2": [ {title, holdTime:"2026-11-02 14:00", holdAddress, type:"1"|"2", companyName} ] }, ... ]
# type: 1=线下宣讲会, 2=空中宣讲会；标题含“双选会/招聘会”的按双选会归类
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
            } catch (e) {}
        }
        return out;
    }""")


# ---------------- 武汉理工大学（scc.whut.edu.cn 按月接口） ----------------
# 说明：/mobile.php/preach/getlist 是**倒序**列表（第 1 页从今天往过去排），翻页取不到未来场次。
# 正确入口是按月查询：POST /mobile.php/preach/dategetlist3
#   body {year, month, is_history:0, login_user_id, school_id, ...}，需 auth 头（sessionStorage.api_auth）
#   返回 [{key:"2026-11-12", preach_list:[{title,hold_starttime,hold_endtime,address,is_cancel}],
#          jobfair_list:[{title,start_time,address}]}]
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
            } catch (e) { continue; }
            if (!j || j.code !== 0 || !j.data) continue;
            for (const day of j.data) {
                const ymd = day.key;
                for (const it of (day.preach_list || [])) {
                    if (String(it.is_cancel) === '1') continue;
                    const name = (it.title || '').trim();
                    if (!name || name.length < 4) continue;
                    out.push({name, ymd, tm: (it.hold_starttime || '').slice(0, 5),
                              loc: (it.address || '').trim(), kind: '宣讲会',
                              href: it.id ? `/#/preachMeeting/${it.id}/1` : '', box: name + ' ' + (it.address || '')});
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
                              href: it.id ? `/#/doubleElection/${it.id}` : '', box: name + ' ' + (it.address || '')});
                }
            }
        }
        return out;
    }""")


# ---------------- 华中科技大学（job.hust.edu.cn 招聘会列表） ----------------
# URL：/searchJob.do?type=0&fbsj=0（招聘会总表，含宣讲会/双选会）
# 结构：<ul class="zplist"><li><span class="n1"><a href title>名称</a></span>
#        <span class="n2">2026-11-11 14:30</span><span class="n3">大学生活动中心B座302</span></li>
# 注意：不能取列表页的 [YYYY-MM-DD]（那是发布日期），此表 n2 才是举办时间。
# 分页：searchJob_2.do?type=0&fbsj=0 …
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
    m = _re.search(r"searchJob(?:_(\d+))?\.do(\?.*)?$", page.url)
    if not m:
        return False
    cur = int(m.group(1)) if m.group(1) else 1
    query = m.group(2) or ""
    nxt = cur + 1
    if nxt > 10:
        return False
    page.goto(f"https://job.hust.edu.cn/searchJob_{nxt}.do{query}",
              wait_until="domcontentloaded", timeout=20000)
    page.wait_for_timeout(500)
    return True


# 华科分页：index.htm → index_2.htm → index_3.htm ...
import urllib.request as _urllib
from concurrent.futures import ThreadPoolExecutor as _ThreadPoolExecutor

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/122.0 Safari/537.36")

ENGINES.update({
    "zuel": {"extract": engine_zuel_extract, "next": lambda page: False},
    "whut": {"extract": engine_whut_extract, "next": lambda page: False},
    "hust": {"extract": engine_hust_extract, "next": engine_hust_next},
})
