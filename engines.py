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
    sel_loc = f'span[title="宣讲地点"]'
    sel_md = f".{card_prefix}-date-md"
    sel_tm = f".{card_prefix}-date-time"
    detail_href = f"/detail/{card_prefix}"

    def extract(page):
        return page.evaluate(r"""([selCard, selNameA, selLoc, selMd, selTm, detailHref]) => {
            const out = [];
            for (const card of document.querySelectorAll(selCard)) {
                const a = card.querySelector(selNameA);
                if (!a) continue;
                const name = (a.getAttribute('title') || a.innerText || '').trim();
                if (!name) continue;
                out.push({
                    name,
                    loc: (card.querySelector(selLoc)?.innerText || '').trim(),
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
                        name, loc: '', md: '', tm: '',
                        box: a.closest('tr, li, dd, div')?.innerText || a.innerText,
                        href: a.getAttribute('href') || '',
                    });
                }
            }
            return out;
        }""", [sel_card, sel_name_a, sel_loc, sel_md, sel_tm, detail_href])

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
            // 从不含链接的 li 里找日期和地点（含 a 的 li 是企业名本身，跳过）
            const lis = Array.from(ul.querySelectorAll('li'))
                .filter(li => !li.querySelector('a'))
                .map(li => li.innerText.trim());
            let md = '', tm = '', loc = '';
            // 检测是否线上宣讲
            const allText = ul.innerText;
            if (/线上/.test(allText) && !/线下|校区|楼|厅|教室|馆/.test(allText)) {
                loc = '线上';
            }
            for (const t of lis) {
                const dm = t.match(/(\d{4})[-/](\d{1,2})[-/](\d{1,2})\s+(\d{1,2}:\d{2})?/);
                if (dm && !md) {
                    md = dm[1] + '-' + dm[2].padStart(2,'0') + '-' + dm[3].padStart(2,'0');
                    if (dm[4]) tm = dm[4];
                }
                // 地点：不是日期、不是纯标签、不是"线上宣讲"这种类型描述
                if (t && !dm && !/^(线上|线下|宣讲|招聘|双选|第.场)/.test(t) && t.length > 2) {
                    if (!loc) loc = t;
                }
            }
            out.push({
                name, loc, md, tm,
                box: ul.innerText, href,
            });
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


# ---------------- bysjy 旧版表格布局（湖南师范大学同款） ----------------
# 表格 table.tb-pub-list，tbody #data_html，每行 tr[data-id]
# 企业名在 div.text-eps 的 title 属性，日期在 td.pub-orange-text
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
            // 日期格式: "2026-10-28<br>14:30"
            let md = '', tm = '';
            if (dateTd) {
                const dt = dateTd.innerText.trim().split('\n');
                if (dt.length >= 1) md = dt[0].trim();
                if (dt.length >= 2) tm = dt[1].trim();
            }
            const loc = (locDiv?.getAttribute('title') || locDiv?.innerText || '').trim();
            out.push({
                name,
                loc,
                md: md.replace(/^\d{4}[-年]/, '').replace(/[-月]/, '/').replace(/日$/, ''),
                tm,
                box: tr.innerText,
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


# ---------------- 引擎注册表 ----------------
# config.py 里 school["engine"] 填这里的 key
ENGINES = {
    "bysjy": make_bysjy_engine("career"),
    "bysjy_jobfair": make_bysjy_engine("jobfair"),
    "bysjy_table": {"extract": engine_bysjy_table_extract, "next": engine_bysjy_table_next},
    "teachin": {"extract": engine_teachin_extract, "next": engine_teachin_next},
}
