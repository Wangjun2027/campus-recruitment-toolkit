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
                href: '/detail/career?id=' + id,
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
