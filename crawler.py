# -*- coding: utf-8 -*-
"""
高校校招宣讲会聚合爬虫
架构：配置驱动 + 引擎插件 + 多进程并发
加新学校：跑 `python detector.py <URL>` 探测，然后在 config.py 加一行
"""

import os
import re
import sys
import csv
import json
import time
import random
import logging
import argparse
from datetime import datetime, timedelta
from multiprocessing import Pool, cpu_count

from playwright.sync_api import sync_playwright

from config import (SCHOOLS, MAX_PAGES, MAX_DAYS_FUTURE, RETRY_IF_LESS_THAN,
                    CONCURRENCY, REQUEST_DELAY, DEBUG_DUMP, HEADLESS)
from engines import ENGINES

# ---------------- 路径（跨平台，不写死盘符） ----------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEBUG_DIR = os.path.join(BASE_DIR, "debug")
os.makedirs(DEBUG_DIR, exist_ok=True)

# ---------------- 时间常量 ----------------
TODAY = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
CUTOFF = TODAY
MAX_DATE = TODAY + timedelta(days=MAX_DAYS_FUTURE)

# ---------------- UA 池 ----------------
UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
]

# ---------------- 日志 ----------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(BASE_DIR, "run.log"), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("crawler")


# ---------------- 工具函数 ----------------
def clean_name(raw):
    """清理企业名：去日期前缀、去后缀、提取标签。"""
    tags = []
    name = raw
    # 提取【线上】【专场】等有用标签
    for m in re.finditer(r"【([^】]+)】", name):
        t = m.group(1).strip()
        if t in ("线上", "专场", "研究生", "硕士", "博士", "校外", "空中"):
            tags.append(t)
    name = re.sub(r"【[^】]*】", "", name).strip()
    # 去开头日期
    name = re.sub(r"^\d{1,2}[月/\-]\d{1,2}[日]?\s*", "", name).strip()
    name = re.sub(r"\d{4}[-年]\d{1,2}[-月]\d{1,2}[日]?\s*", "", name).strip()
    # 只删"20xx届"本身，不删后面的内容（避免把活动名主体截断）
    name = re.sub(r"20\d{2}届", "", name).strip()
    # 去后缀
    name = re.sub(r"(校园招聘|宣讲会|招聘会|招聘简章|招聘启事|双选会|招聘)$", "", name).strip()
    name = re.sub(r"\s+", " ", name).strip()
    return name, tags


def guess_year(mm, dd):
    """根据月日猜测年份（跨年处理，45天回看窗口）。"""
    lo = CUTOFF - timedelta(days=45)
    try:
        d = datetime(TODAY.year, mm, dd)
        if d >= lo:
            return TODAY.year
    except ValueError:
        pass
    try:
        return TODAY.year + 1
    except Exception:
        return TODAY.year


def parse_records(raw_items, school):
    """把原始提取项转成标准记录，做过滤。"""
    results = []
    for item in raw_items:
        raw_name = item.get("name", "")
        if not raw_name or len(raw_name) < 4:
            continue

        name, tags = clean_name(raw_name)
        # 过度清洗保护：清洗后太短说明正则把标题主体删了，回退到原始标题
        if len(name) < 6:
            name = re.sub(r"【[^】]*】", "", raw_name).strip()
            name = re.sub(r"\s+", " ", name)
        if not name or len(name) < 3:
            continue

        md = item.get("md", "") or ""
        tm = item.get("tm", "") or ""
        box = item.get("box", "") or ""
        loc = (item.get("loc", "") or "").strip()

        dt = None
        date_str = ""
        time_str = ""

        # 优先用卡片上的 MM/DD
        if md:
            parts = md.split("/")
            if len(parts) == 2:
                try:
                    mm, dd = int(parts[0]), int(parts[1])
                    year = guess_year(mm, dd)
                    dt = datetime(year, mm, dd)
                    date_str = f"{year}-{mm:02d}-{dd:02d}"
                except ValueError:
                    pass

        # 从 box 兜底找完整日期
        if not dt:
            m = re.search(r"(\d{4})[-年/](\d{1,2})[-月/](\d{1,2})", box)
            if m:
                try:
                    dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                    date_str = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
                except ValueError:
                    pass

        # 日期过滤
        if not dt or dt < CUTOFF or dt > MAX_DATE:
            continue

        # 时间
        if tm and re.match(r"^\d{1,2}:\d{2}", tm):
            time_str = tm[:5]
        if not time_str:
            tm_m = re.search(r"(\d{1,2}:\d{2})", box)
            if tm_m:
                time_str = tm_m.group(1)

        # 地点兜底：跳过包含企业名本身的行
        if not loc:
            for line in box.split("\n"):
                line = line.strip()
                if not line or name in line:
                    continue
                if any(k in line for k in ("校区", "厅", "楼", "馆", "教室", "报告厅", "礼堂", "活动中心", "腾讯会议", "ZOOM", "zoom")):
                    loc = line[:60]
                    break

        # 详情页 URL
        href = item.get("href", "") or ""
        if href and not href.startswith("http"):
            href = school["base"].rstrip("/") + "/" + href.lstrip("/")

        # 类型标签
        kind = "双选会" if "双选会" in school["name"] else "宣讲会"

        results.append({
            "name": name,
            "date": date_str,
            "time": time_str,
            "loc": loc,
            "tags": tags,
            "kind": kind,
            "source": school["name"],
            "url": href,
        })

    return results


# ---------------- 单校爬取（worker 进程内调用） ----------------
def crawl_school(school):
    """爬一所学校，返回 (记录列表, 错误信息)。worker 入口。"""
    engine = ENGINES.get(school["engine"])
    if not engine:
        return [], f"未知引擎: {school['engine']}"

    url = school["base"].rstrip("/") + school["list_path"]
    ua = random.choice(UA_POOL)
    log.info(f"爬 {school['name']} ...")
    t0 = time.time()

    rows = []
    err = None
    try:
        with sync_playwright() as p:
            # 优先用 msedge，失败回退到 chromium
            browser = None
            for channel in ("msedge", "chrome", None):
                try:
                    if channel:
                        browser = p.chromium.launch(headless=HEADLESS, channel=channel)
                    else:
                        browser = p.chromium.launch(headless=HEADLESS)
                    break
                except Exception:
                    continue
            if not browser:
                return [], "无法启动浏览器（请跑 playwright install chromium）"

            ctx = browser.new_context(user_agent=ua, viewport={"width": 1366, "height": 900})
            page = ctx.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(3000)

            # dump 第一页（调试用）
            if DEBUG_DUMP:
                try:
                    safe = re.sub(r"[\\/:*?\"<>|]", "_", school["name"])
                    with open(os.path.join(DEBUG_DIR, f"{safe}_p1.html"), "w", encoding="utf-8") as f:
                        f.write(page.content())
                except Exception:
                    pass

            seen = set()
            empty_streak = 0

            for pg in range(1, MAX_PAGES + 1):
                raw_items = engine["extract"](page)
                records = parse_records(raw_items, school)

                valid = 0
                for r in records:
                    key = (r["name"], r["date"], r["time"])
                    if key in seen:
                        continue
                    seen.add(key)
                    rows.append(r)
                    valid += 1

                if valid == 0:
                    empty_streak += 1
                    if empty_streak >= 2:
                        break
                else:
                    empty_streak = 0

                if not engine["next"](page):
                    break

            ctx.close()
            browser.close()
    except Exception as e:
        err = str(e)

    elapsed = time.time() - t0
    if err:
        log.warning(f"  {school['name']} 失败: {err}")
    else:
        log.info(f"  {school['name']} 完成: {len(rows)} 条, {elapsed:.1f}s")

    # 礼貌延迟
    time.sleep(random.uniform(0.5, REQUEST_DELAY))
    return rows, err


# ---------------- HTML 输出 ----------------
def gen_html(rows):
    today_str = TODAY.strftime("%Y-%m-%d")
    n_schools = len({r["source"] for r in rows})
    data_js = "const data = " + json.dumps(rows, ensure_ascii=False)

    return f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>校招宣讲会聚合</title>
<style>
* {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ font-family:-apple-system,"Microsoft YaHei",sans-serif; background:#f5f6fa; color:#2d3436; padding:20px; }}
.container {{ max-width:900px; margin:0 auto; }}
h1 {{ font-size:22px; margin-bottom:6px; }}
.sub {{ color:#636e72; font-size:13px; margin-bottom:20px; }}
.toolbar {{ background:#fff; border-radius:10px; padding:14px 16px; margin-bottom:16px; box-shadow:0 1px 3px rgba(0,0,0,.06); }}
.search {{ width:100%; padding:9px 12px; border:1px solid #dfe6e9; border-radius:8px; font-size:14px; outline:none; margin-bottom:10px; }}
.search:focus {{ border-color:#0984e3; }}
.quickrow {{ display:flex; gap:6px; flex-wrap:wrap; margin-bottom:10px; align-items:center; }}
.qbtn {{ padding:4px 12px; border:1px solid #dfe6e9; background:#f5f6fa; border-radius:6px; font-size:12px; cursor:pointer; color:#636e72; }}
.qbtn.active {{ background:#0984e3; color:#fff; border-color:#0984e3; }}
.schoolselect {{ padding:6px 8px; border:1px solid #dfe6e9; border-radius:6px; font-size:12px; max-width:200px; }}
.count {{ font-size:12px; color:#b2bec3; margin-left:auto; }}
.calendar {{ background:#fff; border-radius:10px; padding:16px; margin-bottom:16px; box-shadow:0 1px 3px rgba(0,0,0,.06); }}
.cal-header {{ display:flex; align-items:center; justify-content:space-between; margin-bottom:12px; }}
.cal-title {{ font-size:16px; font-weight:600; }}
.cal-nav {{ background:#f5f6fa; border:none; width:32px; height:32px; border-radius:8px; cursor:pointer; font-size:16px; color:#636e72; }}
.cal-nav:hover {{ background:#dfe6e9; }}
.cal-grid {{ display:grid; grid-template-columns:repeat(7,1fr); gap:4px; text-align:center; }}
.cal-week {{ font-size:12px; color:#b2bec3; padding:4px 0; }}
.cal-day {{ aspect-ratio:1; display:flex; flex-direction:column; align-items:center; justify-content:center; font-size:14px; border-radius:8px; cursor:pointer; position:relative; }}
.cal-day:hover {{ background:#f5f6fa; }}
.cal-day.other {{ color:#dfe6e9; cursor:default; }}
.cal-day.today {{ font-weight:600; color:#0984e3; }}
.cal-day.active {{ background:#0984e3; color:#fff; font-weight:600; }}
.cal-day .n {{ font-size:9px; color:#fdcb6e; margin-top:1px; }}
.cal-day.active .n {{ color:#fff; }}
.card {{ background:#fff; border-radius:10px; padding:14px 18px; margin-bottom:10px; box-shadow:0 1px 3px rgba(0,0,0,.06); transition:transform .15s, box-shadow .15s; }}
a.card {{ display:block; text-decoration:none; color:inherit; }}
a.card:hover {{ transform:translateY(-2px); box-shadow:0 4px 12px rgba(0,0,0,.1); }}
.card .name {{ font-size:15px; font-weight:600; margin-bottom:6px; }}
a.card:hover .name {{ color:#0984e3; }}
.card .meta {{ font-size:12px; color:#636e72; display:flex; gap:6px; flex-wrap:wrap; align-items:center; }}
.tag {{ padding:2px 7px; border-radius:4px; font-size:11px; }}
.tag.time {{ background:#ffeaa7; color:#6c5ce7; }}
.tag.loc {{ background:#dfe6e9; color:#636e72; }}
.tag.school {{ background:#74b9ff; color:#fff; }}
.tag.online {{ background:#55efc4; color:#00b894; }}
.tag.kind {{ background:#ffeaa7; color:#e17055; }}
.cal-clear {{ margin-top:10px; text-align:center; }}
.cal-clear button {{ background:none; border:none; color:#0984e3; cursor:pointer; font-size:13px; text-decoration:underline; }}
@media (max-width: 600px) {{
  body {{ padding:12px; }}
  .card {{ padding:12px 14px; }}
}}
</style>
</head>
<body>
<div class="container">
  <h1>校招宣讲会聚合</h1>
  <div class="sub">{today_str} · {n_schools} 所高校 · {len(rows)} 场</div>
  <div class="toolbar">
    <input class="search" id="search" placeholder="搜索企业名、地点、学校...">
    <div class="quickrow">
      <button class="qbtn active" data-q="">全部</button>
      <button class="qbtn" data-q="today">今天</button>
      <button class="qbtn" data-q="tomorrow">明天</button>
      <button class="qbtn" data-q="week">本周</button>
      <select class="schoolselect" id="schoolSelect"><option value="">全部学校</option></select>
      <span class="count" id="count"></span>
    </div>
  </div>
  <div class="calendar" id="calendar"></div>
  <div id="cards"></div>
</div>
<script>
{data_js}

const container = document.getElementById('cards');
const searchEl = document.getElementById('search');
const countEl = document.getElementById('count');
const schoolSel = document.getElementById('schoolSelect');
let activeDate = '';
let quickFilter = '';

// 学校下拉
const schools = [...new Set(data.map(r => r.source))].sort();
for (const s of schools) {{
  const opt = document.createElement('option');
  opt.value = s; opt.textContent = s;
  schoolSel.appendChild(opt);
}}
schoolSel.addEventListener('change', render);
searchEl.addEventListener('input', render);

// 快捷过滤（与日历日期互斥：点一个自动清另一个）
function setQuickFilter(q) {{
  quickFilter = q;
  if (q) activeDate = '';  // 选了快捷范围就取消日历单日
  document.querySelectorAll('.qbtn').forEach(b => {{
    b.classList.toggle('active', b.dataset.q === q);
  }});
  renderCalendar();
  render();
}}
document.querySelectorAll('.qbtn').forEach(btn => {{
  btn.onclick = () => setQuickFilter(btn.dataset.q);
}});

// 日历
const calEl = document.getElementById('calendar');
const today = new Date();
let calYear = today.getFullYear();
let calMonth = today.getMonth();
const eventCount = {{}};
data.forEach(r => {{ if (r.date) eventCount[r.date] = (eventCount[r.date]||0)+1; }});

function fmtDate(d) {{
  if (!d) return '';
  const p = d.split('-');
  return parseInt(p[1]) + '月' + parseInt(p[2]) + '日';
}}

function renderCalendar() {{
  const firstDay = new Date(calYear, calMonth, 1);
  const lastDay = new Date(calYear, calMonth + 1, 0);
  const startWeekday = firstDay.getDay();
  const daysInMonth = lastDay.getDate();
  const prevLastDay = new Date(calYear, calMonth, 0).getDate();

  let html = `<div class="cal-header">
    <button class="cal-nav" id="calPrev">‹</button>
    <div class="cal-title">${{calYear}}年${{calMonth + 1}}月</div>
    <button class="cal-nav" id="calNext">›</button>
  </div><div class="cal-grid">`;
  ['日','一','二','三','四','五','六'].forEach(d => html += `<div class="cal-week">${{d}}</div>`);

  for (let i = startWeekday - 1; i >= 0; i--)
    html += `<div class="cal-day other">${{prevLastDay - i}}</div>`;

  for (let d = 1; d <= daysInMonth; d++) {{
    const ds = `${{calYear}}-${{String(calMonth+1).padStart(2,'0')}}-${{String(d).padStart(2,'0')}}`;
    const n = eventCount[ds] || 0;
    const isToday = ds === '{today_str}';
    const isActive = ds === activeDate;
    let cls = 'cal-day';
    if (isToday) cls += ' today';
    if (isActive) cls += ' active';
    html += `<div class="${{cls}}" data-date="${{ds}}">${{d}}${{n ? `<div class="n">${{n}}</div>` : ''}}</div>`;
  }}

  const totalCells = startWeekday + daysInMonth;
  const trailing = (7 - (totalCells % 7)) % 7;
  for (let i = 1; i <= trailing; i++) html += `<div class="cal-day other">${{i}}</div>`;
  html += `</div>`;
  if (activeDate) html += `<div class="cal-clear"><button id="calClear">清除日期筛选</button></div>`;
  calEl.innerHTML = html;

  document.getElementById('calPrev').onclick = () => {{ calMonth--; if (calMonth<0){{calMonth=11;calYear--;}} renderCalendar(); }};
  document.getElementById('calNext').onclick = () => {{ calMonth++; if (calMonth>11){{calMonth=0;calYear++;}} renderCalendar(); }};
  calEl.querySelectorAll('.cal-day:not(.other)').forEach(el => {{
    el.onclick = () => {{
      activeDate = el.dataset.date;
      quickFilter = '';  // 选了日历单日就取消快捷范围
      document.querySelectorAll('.qbtn').forEach(b => b.classList.toggle('active', b.dataset.q === ''));
      renderCalendar(); render();
    }};
  }});
  const cb = document.getElementById('calClear');
  if (cb) cb.onclick = () => {{
    activeDate=''; quickFilter='';
    document.querySelectorAll('.qbtn').forEach(b => b.classList.toggle('active', b.dataset.q === ''));
    renderCalendar(); render();
  }};
}}
renderCalendar();

function render() {{
  const q = searchEl.value.trim().toLowerCase();
  let list = data;
  if (schoolSel.value) list = list.filter(r => r.source === schoolSel.value);
  if (activeDate) list = list.filter(r => r.date === activeDate);
  if (quickFilter) {{
    const todayStr = '{today_str}';
    if (quickFilter === 'today') list = list.filter(r => r.date === todayStr);
    else if (quickFilter === 'tomorrow') {{
      const t = new Date(); t.setDate(t.getDate()+1);
      const ts = t.getFullYear()+'-'+String(t.getMonth()+1).padStart(2,'0')+'-'+String(t.getDate()).padStart(2,'0');
      list = list.filter(r => r.date === ts);
    }} else if (quickFilter === 'week') {{
      const t = new Date(); t.setDate(t.getDate()+7);
      const ts = t.getFullYear()+'-'+String(t.getMonth()+1).padStart(2,'0')+'-'+String(t.getDate()).padStart(2,'0');
      list = list.filter(r => r.date >= today_str_placeholder && r.date <= ts);
    }}
  }}
  if (q) list = list.filter(r =>
    r.name.toLowerCase().includes(q) ||
    (r.loc||'').toLowerCase().includes(q) ||
    r.source.toLowerCase().includes(q)
  );
  list = [...list].sort((a,b) => (a.date+a.time).localeCompare(b.date+b.time));

  container.innerHTML = list.map(r => {{
    const tagsHtml = (r.tags||[]).map(t => `<span class="tag online">${{t}}</span>`).join('');
    const inner = `
      <div class="name">${{fmtDate(r.date)}} ${{r.name}}</div>
      <div class="meta">
        <span class="tag kind">${{r.kind}}</span>
        ${{r.time ? `<span class="tag time">🕐 ${{r.time}}</span>` : ''}}
        ${{r.loc ? `<span class="tag loc">📍 ${{r.loc}}</span>` : ''}}
        <span class="tag school">🏫 ${{r.source}}</span>
        ${{tagsHtml}}
      </div>`;
    return r.url
      ? `<a class="card" href="${{r.url}}" target="_blank" rel="noopener">${{inner}}</a>`
      : `<div class="card">${{inner}}</div>`;
  }}).join('');
  countEl.textContent = list.length + ' 场';
}}
render();
</script>
</body>
</html>'''.replace("today_str_placeholder", "'{today_str}'")


# ---------------- 主流程 ----------------
def main():
    parser = argparse.ArgumentParser(description="高校校招宣讲会聚合爬虫")
    parser.add_argument("--retry-failed", action="store_true", help="只重试上次失败的学校")
    parser.add_argument("--export-csv", action="store_true", help="额外导出 CSV")
    args = parser.parse_args()

    log.info("=" * 50)
    log.info("开始爬取")

    # 读上次失败清单
    failed_path = os.path.join(BASE_DIR, "failed.json")
    failed_prev = {}
    if os.path.exists(failed_path):
        try:
            with open(failed_path, encoding="utf-8") as f:
                failed_prev = json.load(f)
        except Exception:
            failed_prev = {}

    if args.retry_failed and failed_prev:
        targets = [s for s in SCHOOLS if s["name"] in failed_prev]
        log.info(f"重试 {len(targets)} 所上次失败的学校")
    else:
        targets = SCHOOLS

    # 多进程并发爬取
    n_workers = min(CONCURRENCY, len(targets), cpu_count())
    log.info(f"并发数: {n_workers}")

    all_rows = []
    failed_now = {}

    if n_workers <= 1:
        for school in targets:
            rows, err = crawl_school(school)
            all_rows.extend(rows)
            if err:
                failed_now[school["name"]] = err
    else:
        with Pool(n_workers) as pool:
            results = pool.map(crawl_school, targets)
        for school, (rows, err) in zip(targets, results):
            all_rows.extend(rows)
            if err:
                failed_now[school["name"]] = err

    # 条数过少自动重爬一次（主进程内串行重爬）
    retry_targets = [s for s in targets if s["name"] not in failed_now]
    for school in retry_targets:
        cnt = sum(1 for r in all_rows if r["source"] == school["name"])
        if cnt < RETRY_IF_LESS_THAN:
            log.info(f"{school['name']} 仅 {cnt} 条，重爬一次...")
            rows2, err2 = crawl_school(school)
            if not err2 and len(rows2) > cnt:
                old_names = {(r["name"], r["date"]) for r in all_rows if r["source"] == school["name"]}
                for r in rows2:
                    if (r["name"], r["date"]) not in old_names:
                        all_rows.append(r)

    # 排序
    all_rows.sort(key=lambda r: (r["date"], r["time"]))

    # 写失败清单
    with open(failed_path, "w", encoding="utf-8") as f:
        json.dump(failed_now, f, ensure_ascii=False, indent=2)

    # 写 data.json
    data_path = os.path.join(BASE_DIR, "data.json")
    with open(data_path, "w", encoding="utf-8") as f:
        json.dump({"updated_at": datetime.now().isoformat(), "count": len(all_rows), "data": all_rows},
                  f, ensure_ascii=False, indent=2)

    # 导出 CSV
    if args.export_csv:
        csv_path = os.path.join(BASE_DIR, "宣讲会汇总.csv")
        with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["date", "time", "name", "loc", "kind", "source", "url"])
            w.writeheader()
            for r in all_rows:
                w.writerow({k: r.get(k, "") for k in w.fieldnames})
        log.info(f"CSV 已导出: {csv_path}")

    # 生成 HTML
    html = gen_html(all_rows)
    out_path = os.path.join(BASE_DIR, "index.html")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)

    log.info(f"共 {len(all_rows)} 条")
    if failed_now:
        log.warning(f"失败学校 {len(failed_now)} 所: {', '.join(failed_now.keys())}")
        log.warning(f"可用 `python crawler.py --retry-failed` 重试")
    log.info(f"已生成: {out_path}")
    log.info("=" * 50)


if __name__ == "__main__":
    main()
