# -*- coding: utf-8 -*-
"""云就业平台（bysjy）引擎。

同一个平台有两种卡片：career（宣讲会）与 jobfair（双选会）。
两者都是 ElementUI 动态渲染、按钮翻页，因此共用一套参数化实现。
"""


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
