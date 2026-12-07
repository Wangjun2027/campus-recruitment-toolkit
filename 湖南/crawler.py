# -*- coding: utf-8 -*-
"""
高校校招宣讲会 / 双选会聚合爬虫
架构：配置驱动 + 引擎插件 + 多进程并发
加新学校：跑 `python detector.py <URL>` 探测，然后在 config.py 加一行（宣讲会 + 双选会各一行）
"""

import os
import re
import sys
import csv
import html
import json
import time
import shutil
import random
import atexit
import logging
import argparse
import traceback
from datetime import datetime, timedelta
from urllib.parse import urljoin
from concurrent.futures import ProcessPoolExecutor, as_completed
from multiprocessing import cpu_count

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # 纯逻辑回归测试不需要浏览器内核，缺依赖时不要让 import 就失败
    sync_playwright = None

from config import (SCHOOLS, MAX_PAGES, MAX_DAYS_FUTURE, RETRY_ON_ERROR,
                    CONCURRENCY, REQUEST_DELAY, DEBUG_DUMP, HEADLESS,
                    PAGE_WAIT_MS, ITEMS_PER_PAGE, SITE_URL)
from engines import ENGINES

# ---------------- 路径（跨平台，不写死盘符） ----------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEBUG_DIR = os.path.join(BASE_DIR, "debug")
if DEBUG_DUMP:
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
    except OSError:
        # debug/ 被同名文件占用时不让整个程序在导入阶段崩掉
        pass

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
# Windows 多进程用 spawn，子进程会重新 import 本模块。“清空旧日志”和绑定文件处理器
# 只在主进程 main() 里做一次；worker 子进程只追加、不清空。
log = logging.getLogger("crawler")
_LOG_FMT = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
_LOG_PATH = os.path.join(BASE_DIR, "run.log")


def _attach_file_handler():
    if not any(isinstance(h, logging.FileHandler) for h in log.handlers):
        fh = logging.FileHandler(_LOG_PATH, encoding="utf-8")
        fh.setFormatter(_LOG_FMT)
        log.addHandler(fh)
    log.setLevel(logging.INFO)


def _attach_console_handler():
    # Windows 用 spawn 启动子进程，子进程会重新 import 本模块，父进程的控制台处理器不会被继承；
    # 只在 worker 里加文件处理器会导致整场爬取在控制台一片空白。这里统一补上。
    if not any(isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
               for h in log.handlers):
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(_LOG_FMT)
        log.addHandler(sh)
    log.setLevel(logging.INFO)


def setup_logging(reset=False):
    # 保留上一次运行日志：长期使用时排查“上一次为什么失败”往往比本次日志更有用。
    if reset and os.path.exists(_LOG_PATH) and os.path.getsize(_LOG_PATH) > 0:
        try:
            shutil.copy2(_LOG_PATH, _LOG_PATH + ".1")
        except OSError:
            pass
    if reset:
        with open(_LOG_PATH, "w", encoding="utf-8"):
            pass
    _attach_file_handler()
    _attach_console_handler()


# ---------------- 单实例锁 ----------------
# 同一目录同时跑两个爬虫会互相覆盖 data.json / index.html / dist，甚至把 run.log 清空。
# 用操作系统文件锁保证同一时间只有一个实例；进程退出（含崩溃）时锁由系统自动释放。
_LOCK_FILE = os.path.join(BASE_DIR, ".crawler.lock")
_LOCK_HANDLE = None


def _acquire_lock():
    global _LOCK_HANDLE
    try:
        f = open(_LOCK_FILE, "a+b")
        # a+b 模式下 tell() 初始值不可靠，用 SEEK_END 判断文件是否为空
        f.seek(0, os.SEEK_END)
        if f.tell() == 0:
            f.write(b"0")
            f.flush()
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                f.close()
                return False
        _LOCK_HANDLE = f
        return True
    except OSError:
        # 锁文件所在目录不可写等极端情况：不阻断正常爬取
        return True


def _release_lock():
    global _LOCK_HANDLE
    f, _LOCK_HANDLE = _LOCK_HANDLE, None
    if not f:
        return
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    try:
        f.close()
    except OSError:
        pass


atexit.register(_release_lock)


# ---------------- 原子写入 ----------------
# 直接 open(path, "w") 时若进程被杀（关机、任务管理器、断电），data.json / index.html
# 会留下半截内容，页面直接白屏。先写 .tmp 再 os.replace，保证读到的永远是完整文件。
def _write_text(path, text):
    tmp = path + ".tmp"
    for attempt in range(3):
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            os.replace(tmp, path)
            return
        except OSError:
            if attempt < 2:
                time.sleep(0.2)
    # 目标文件被其它程序占用（Windows 不允许替换）时退回直接覆盖，至少有内容
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    try:
        os.remove(tmp)
    except OSError:
        pass


def _write_json(path, obj):
    _write_text(path, json.dumps(obj, ensure_ascii=False, indent=2))


# ---------------- 工具函数 ----------------
# 只剥离“事件类型”尾词，不再剥「校园招聘 / 招聘 / 秋招 / 春招」这类内容词。
# 原因：剥离“校园招聘”会得到半截标题（剧星传媒2026年校园招聘 → 剧星传媒2026年）。
SUFFIX_WORDS = [
    "空中双选会", "线下双选会", "线上双选会", "校园双选会", "供需见面会",
    "专场宣讲会", "空中宣讲会", "校园宣讲会", "线上宣讲会", "云宣讲会",
    "专场招聘会", "校园招聘会", "双选会", "宣讲会", "招聘会",
]
BRACKET_TAGS = ("线上", "专场", "研究生", "硕士", "博士", "校外", "空中")
# 页面表单的占位文字，不该当成地点写进数据（例：华科列表里的“请选择”）
PLACEHOLDER_LOC = {"请选择", "暂无", "无", "-", "—"}
# 卡片上的通用 UI 词，不是企业名
JUNK_NAMES = {"招聘", "宣讲", "双选", "详情", "更多", "查看", "报名", "职位", "首页", "登录",
              "周一", "周二", "周三", "周四", "周五", "周六", "周日",
              "星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"}


def _norm_time(raw):
    """把 9:5 / 09:30 / 14:00-16:00 归一成 HH:MM；24:00、25:70 这类非法值返回空。"""
    m = re.match(r"^\s*(\d{1,2}):(\d{2})", raw or "")
    if not m:
        return ""
    hh, mi = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mi <= 59):
        return ""
    return f"{hh:02d}:{mi:02d}"


def clean_name(raw):
    """清理企业名：提取【】标签、去日期前缀和尾部冗余词，循环剥离直到稳定。"""
    tags = []
    name = raw
    for m in re.finditer(r"【([^】]+)】", name):
        t = m.group(1).strip()
        if t in BRACKET_TAGS and t not in tags:
            tags.append(t)
    name = re.sub(r"【[^】]*】", "", name).strip()
    name = re.sub(r"^\d{1,2}[月/\-]\d{1,2}[日]?\s*", "", name).strip()
    name = re.sub(r"\d{4}[-年]\d{1,2}[-月]\d{1,2}[日]?\s*", "", name).strip()

    prev = None
    while prev != name:
        prev = name
        for w in SUFFIX_WORDS:
            if name.endswith(w):
                name = name[: -len(w)].strip()
                break
        # 尾部年份 / 届次残留（含“2026年”“2027届”“第3届”），(?<!\d) 防止把 2027 截成 20
        name = re.sub(r"[\s\-_·|（(]*(?<!\d)(?:(?:19|20)\d{2}\s*(?:年|届)?|第?\d{1,2}\s*届)[)）]?\s*$", "", name).strip()
        # 尾部悬空的季节/场次修饰词
        for w in ("年秋季", "年春季", "秋季", "春季", "秋招", "春招", "空宣",
                  "空中", "线上", "线下", "专场", "校园"):
            if name.endswith(w) and len(name) - len(w) >= 3:
                name = name[: -len(w)].strip()
                break
        name = re.sub(r"[\s丨丨|·—\-：:，,、]+$", "", name).strip()
    name = re.sub(r"\s+", " ", name).strip()
    return name, tags


def guess_year(mm, dd):
    """根据月日猜测年份（跨年处理，45 天回看窗口）。"""
    lo = CUTOFF - timedelta(days=45)
    try:
        d = datetime(TODAY.year, mm, dd)
        if d >= lo:
            return TODAY.year
    except ValueError:
        pass
    return TODAY.year + 1


def parse_records(raw_items, school):
    """把原始提取项转成标准记录，做归属、日期、地点过滤。"""
    results = []
    short = school["name"].replace("(双选会)", "").strip()

    for item in raw_items:
        raw_name = html.unescape(item.get("name", "") or "").strip()
        # 原来要求 >=4 字，会把“华为 / 京东 / 小米”这类两字企业整条丢掉。
        if not raw_name or len(raw_name) < 2:
            continue

        name, tags = clean_name(raw_name)
        if len(name) < 2:
            fallback = re.sub(r"【[^】]*】", "", raw_name).strip()
            name, tags = clean_name(fallback)
        if not name or name in JUNK_NAMES or not re.search(r"[\u4e00-\u9fa5A-Za-z]", name):
            continue

        md = (item.get("md", "") or "").strip()
        tm = (item.get("tm", "") or "").strip()
        box = item.get("box", "") or ""
        loc = html.unescape(item.get("loc", "") or "").strip()
        if loc in PLACEHOLDER_LOC:
            loc = ""
        host = html.unescape(item.get("host", "") or "").strip()

        # 引擎直接给出活动类型时（才立方、华科等“宣讲会+双选会”同页的来源），以引擎为准；
        # 没有显式类型时才按来源名判断，避免同一来源里的双选会被误标成宣讲会。
        explicit_kind = (item.get("kind") or "").strip()

        # 双选会归属过滤：
        # 1) 有主办方：本校名出现在主办方，或“云校招”巡回场且标题/地点带本校名；
        # 2) 无主办方（teachin 独立站等）：标题或地点必须含本校名，否则视为外校场次剔除。
        if "双选会" in school["name"] and not explicit_kind:
            if host:
                own = short in host
                if not own and host.strip() == "云校招":
                    own = short in raw_name or short in loc
            else:
                own = short in raw_name or short in loc
            if not own:
                continue

        dt = None
        date_str = ""
        time_str = ""

        # 引擎给出完整 YYYY-MM-DD 时直接使用，不按 MM/DD 猜年份（跨年更稳）
        ymd = (item.get("ymd") or "").strip()
        if ymd:
            m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", ymd)
            if m:
                try:
                    dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                    date_str = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
                except ValueError:
                    dt = None

        if not dt and md:
            parts = md.split("/")
            if len(parts) == 2:
                try:
                    mm, dd = int(parts[0]), int(parts[1])
                    year = guess_year(mm, dd)
                    dt = datetime(year, mm, dd)
                    date_str = f"{year}-{mm:02d}-{dd:02d}"
                except ValueError:
                    pass

        if not dt:
            m = re.search(r"(\d{4})[-年/](\d{1,2})[-月/](\d{1,2})", box)
            if m:
                try:
                    dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                    date_str = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
                except ValueError:
                    pass

        if not dt or dt < CUTOFF or dt > MAX_DATE:
            continue

        if tm and re.match(r"^\d{1,2}:\d{2}", tm):
            time_str = _norm_time(tm)
        if not time_str:
            tm_m = re.search(r"(\d{1,2}:\d{2})", box)
            if tm_m:
                time_str = _norm_time(tm_m.group(1))

        if not loc:
            for line in box.split("\n"):
                line = line.strip()
                if not line or name in line:
                    continue
                if any(k in line for k in ("校区", "厅", "楼", "馆", "教室", "报告厅", "礼堂",
                                            "活动中心", "腾讯会议", "ZOOM", "zoom")):
                    loc = line[:60]
                    break

        # 当天已结束场次剔除：只按日期截断会把“今天上午已开完”的场次继续挂在列表上
        if time_str and dt.date() == datetime.now().date():
            try:
                hh, mi = time_str.split(":")
                start = dt.replace(hour=int(hh), minute=int(mi))
                if start < datetime.now() - timedelta(minutes=30):
                    continue
            except ValueError:
                pass

        # 线上识别：地点或卡片文本含线上/空中宣讲/云宣讲，补线上标签
        online_text = f"{loc} {box}"
        if re.search(r"线上|空中宣讲|云宣讲|空中宣讲会", online_text) and "线上" not in tags:
            tags.append("线上")
        if "专场" in raw_name and "专场" not in tags:
            tags.append("专场")

        href = html.unescape((item.get("href", "") or "").strip())
        if href:
            # 相对链接正确拼到站点根；javascript: / mailto: 这类非网页链接直接丢弃
            href = urljoin(school["base"].rstrip("/") + "/", href)
            if not href.startswith(("http://", "https://")):
                href = ""

        kind = explicit_kind or ("双选会" if "双选会" in school["name"] else "宣讲会")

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


# ---------------- worker 内的浏览器（每个进程只启动一次） ----------------
_WORKER_STATE = {"pw": None, "browser": None, "launch_error": ""}


def _launch_browser(pw):
    """按 msedge → chrome → 自带 chromium 顺序启动，全部失败才抛异常。"""
    last = None
    for channel in ("msedge", "chrome", None):
        try:
            if channel:
                return pw.chromium.launch(headless=HEADLESS, channel=channel)
            return pw.chromium.launch(headless=HEADLESS)
        except Exception as e:  # 装没装 Edge/Chrome 是环境差异，不是业务错误
            last = e
    raise RuntimeError(f"无法启动浏览器（msedge / chrome / chromium 均失败）: {last}")


def _ensure_browser():
    """复用同一进程里的 Playwright 与浏览器，避免每所学校都冷启动一次。"""
    if _WORKER_STATE["launch_error"]:
        raise RuntimeError(_WORKER_STATE["launch_error"])
    if sync_playwright is None:
        raise RuntimeError("未安装 playwright，无法抓取：pip install playwright && playwright install chromium")
    browser = _WORKER_STATE["browser"]
    if browser and browser.is_connected():
        return browser
    if _WORKER_STATE["pw"] is None:
        _WORKER_STATE["pw"] = sync_playwright().start()
    try:
        _WORKER_STATE["browser"] = _launch_browser(_WORKER_STATE["pw"])
    except Exception as e:
        _WORKER_STATE["launch_error"] = str(e)
        raise
    return _WORKER_STATE["browser"]


def _close_worker():
    browser, pw = _WORKER_STATE.get("browser"), _WORKER_STATE.get("pw")
    _WORKER_STATE["browser"] = _WORKER_STATE["pw"] = None
    try:
        if browser:
            browser.close()
    except Exception:
        pass
    try:
        if pw:
            pw.stop()
    except Exception:
        pass


atexit.register(_close_worker)


def _init_worker():
    """进程池初始化：补上子进程的日志处理器（父进程的 handler 不会被 spawn 继承）。"""
    _attach_file_handler()
    _attach_console_handler()


# ---------------- 单校爬取（worker 进程内调用） ----------------
def _result_error(msg):
    return {"rows": [], "status": "error", "error": msg,
            "raw_total": 0, "pages": 0, "empty_reason": ""}


def _crawl_once(school, engine, url):
    """跑一遍完整分页。返回 (记录列表, 原始条目数, 翻到第几页)。"""
    browser = _ensure_browser()
    ua = random.choice(UA_POOL)
    ctx = browser.new_context(user_agent=ua, viewport={"width": 1366, "height": 900})
    rows, raw_total, pages = [], 0, 0
    try:
        page = ctx.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=20000)
        try:
            page.wait_for_load_state("networkidle", timeout=6000)
        except Exception:
            pass
        page.wait_for_timeout(PAGE_WAIT_MS)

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
            raw_total += len(raw_items)
            pages = pg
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
    finally:
        try:
            ctx.close()
        except Exception:
            pass
    return rows, raw_total, pages


def crawl_school(school):
    """爬一所学校。返回 dict，不向外抛异常，保证单校失败不影响整批。

    status: ok（有数据）/ empty（抽到条目但都不在未来窗口）/ suspect（一条都没抽到）/ error（异常）
    """
    _attach_file_handler()
    _attach_console_handler()
    t0 = time.time()

    try:
        name = school["name"]
        engine_key = school["engine"]
        base = school["base"]
        list_path = school["list_path"]
    except KeyError as e:
        return _result_error(f"配置缺少字段: {e}")

    engine = ENGINES.get(engine_key)
    if not engine:
        return _result_error(f"未知引擎: {engine_key}")

    url = base.rstrip("/") + list_path
    # 礼貌延迟放在请求之前：同一 worker 里相邻两所学校的请求才会有间隔。
    # 原来放在函数末尾，请求早已结束，对降低请求频率没有任何作用。
    time.sleep(random.uniform(0.5, REQUEST_DELAY))
    log.info(f"爬 {name} ...")

    last_err = None
    tb = ""
    for attempt in range(1, RETRY_ON_ERROR + 1):
        try:
            rows, raw_total, pages = _crawl_once(school, engine, url)
        except Exception as e:
            last_err = e
            tb = traceback.format_exc()
            log.warning(f"  {name} 第 {attempt}/{RETRY_ON_ERROR} 次失败: {type(e).__name__}: {e}")
            if attempt < RETRY_ON_ERROR:
                time.sleep(2 * attempt)
            continue

        elapsed = time.time() - t0
        if rows:
            status, reason = "ok", ""
        elif raw_total == 0:
            status = "suspect"
            reason = "一条都没抽取到（可能是空列表，也可能页面改版/选择器失效/需要登录）"
        else:
            status = "empty"
            reason = f"抽取 {raw_total} 条，0 条落在未来 {MAX_DAYS_FUTURE} 天窗口内"
        log.info(f"  {name} 完成: {len(rows)} 条 / 原始 {raw_total} 条 / {pages} 页, {elapsed:.1f}s")
        return {"rows": rows, "status": status, "error": "",
                "raw_total": raw_total, "pages": pages, "empty_reason": reason}

    log.error(f"  {name} 失败: {type(last_err).__name__}: {last_err}\n{tb}")
    return {"rows": [], "status": "error", "error": f"{type(last_err).__name__}: {last_err}",
            "raw_total": 0, "pages": 0, "empty_reason": ""}


# ---------------- HTML 输出 ----------------
TEMPLATE_PATH = os.path.join(BASE_DIR, "templates", "index.html")


def _load_template():
    try:
        with open(TEMPLATE_PATH, encoding="utf-8") as f:
            return f.read()
    except OSError as e:
        raise RuntimeError(f"缺少页面模板 {TEMPLATE_PATH}: {e}") from e


HTML_TEMPLATE = _load_template()


def gen_html(rows, updated_at):
    data_js = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    # 企业名里若出现 </script>（大小写都算）会提前闭合脚本块，把后面的 JSON 当 HTML 解析。
    # JSON 允许 \/ 转义，替换成 <\/script 既能保留原字符又不会终止 <script>。
    data_js = re.sub(r"</(script)", r"<\\/\1", data_js, flags=re.I)
    # U+2028 / U+2029 在旧浏览器里是字符串字面量的换行，转义后才安全
    data_js = data_js.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    # 先替换其它占位符、最后注入数据：否则抓来的标题里若恰好含 "__TODAY__"
    # 之类的字样，会被后续 replace 二次替换成日期。
    return (HTML_TEMPLATE
            .replace("__UPDATED_AT__", updated_at)
            .replace("__PER_PAGE__", str(ITEMS_PER_PAGE))
            .replace("__DATA__", data_js))


# ---------------- 公开静态部署产物（dist/） ----------------
DIST_DIR = os.path.join(BASE_DIR, "dist")


def _ensure_dir(path):
    """创建目录；被同名文件占用时只告警，不让整个发布流程崩掉。"""
    try:
        os.makedirs(path, exist_ok=True)
        return True
    except OSError as e:
        log.warning(f"无法创建目录 {path}: {e}")
        return False


def build_dist(html, rows, updated_iso):
    """把页面、外置 data.json、素材和 SEO 文件打包到 dist/，整个目录上传静态托管即可。

    这里不再 shutil.rmtree(dist)：Windows 上只要有一个文件被资源管理器预览 / 静态服务器
    占用，rmtree 就会抛异常，导致已经爬完的数据在最后一步报错；而且整目录删除会带走
    用户在 dist 里放的其它文件（CNAME、验证文件等）。改为按文件覆盖，多余旧文件保留。
    """
    if not _ensure_dir(DIST_DIR) or not _ensure_dir(os.path.join(DIST_DIR, "assets")):
        return

    _write_text(os.path.join(DIST_DIR, "index.html"), html)
    _write_text(os.path.join(DIST_DIR, "data.json"),
                json.dumps({"updated_at": updated_iso, "count": len(rows), "data": rows},
                           ensure_ascii=False, indent=2))

    src_img = os.path.join(BASE_DIR, "assets", "xianyu.jpg")
    if os.path.exists(src_img):
        try:
            shutil.copy2(src_img, os.path.join(DIST_DIR, "assets", "xianyu.jpg"))
        except OSError as e:
            log.warning(f"复制页面素材失败（不影响数据）: {e}")

    site = (SITE_URL or "").strip().rstrip("/")
    if site:
        _write_text(os.path.join(DIST_DIR, "robots.txt"),
                    f"User-agent: *\nAllow: /\nSitemap: {site}/sitemap.xml\n")
        _write_text(os.path.join(DIST_DIR, "sitemap.xml"),
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                    '  <url>\n'
                    f'    <loc>{site}/</loc>\n'
                    f'    <lastmod>{datetime.now().strftime("%Y-%m-%d")}</lastmod>\n'
                    '    <changefreq>daily</changefreq>\n'
                    '    <priority>1.0</priority>\n'
                    '  </url>\n'
                    '</urlset>\n')
    else:
        # 没填域名时不写 example.com 占位，也不留下过期的 sitemap
        _write_text(os.path.join(DIST_DIR, "robots.txt"),
                    "User-agent: *\nAllow: /\n")
        stale_sitemap = os.path.join(DIST_DIR, "sitemap.xml")
        if os.path.exists(stale_sitemap):
            try:
                os.remove(stale_sitemap)
            except OSError as e:
                log.warning(f"删除过期 sitemap.xml 失败: {e}")
    log.info(f"静态部署目录: {DIST_DIR}")


# ---------------- 主流程 ----------------
def _load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            value = json.load(f)
        return value if isinstance(value, type(default)) else default
    except Exception:
        return default


def validate_settings():
    """校验 config.py 里的全局参数，避免 0 页、0 次重试这类配置把整批跑成空结果。"""
    problems = []
    for name, value, minimum in (
            ("MAX_PAGES", MAX_PAGES, 1), ("RETRY_ON_ERROR", RETRY_ON_ERROR, 1),
            ("CONCURRENCY", CONCURRENCY, 1), ("ITEMS_PER_PAGE", ITEMS_PER_PAGE, 1),
            ("PAGE_WAIT_MS", PAGE_WAIT_MS, 0), ("MAX_DAYS_FUTURE", MAX_DAYS_FUTURE, 1)):
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            problems.append(f"{name} 必须是 >= {minimum} 的整数（当前 {value!r}）")
    if isinstance(REQUEST_DELAY, bool) or not isinstance(REQUEST_DELAY, (int, float)) \
            or REQUEST_DELAY < 0:
        problems.append(f"REQUEST_DELAY 必须是非负数（当前 {REQUEST_DELAY!r}）")
    return problems


def validate_schools(schools):
    """在启动浏览器之前校验配置，把 KeyError / 拼错的引擎挡在门外。"""
    problems = []
    seen = set()
    for i, s in enumerate(schools, 1):
        if not isinstance(s, dict):
            problems.append(f"第 {i} 项不是字典: {s!r}")
            continue
        missing = [k for k in ("name", "base", "list_path", "engine")
                   if not isinstance(s.get(k), str) or not s.get(k).strip()]
        if missing:
            problems.append(f"第 {i} 项缺少字段或不是字符串: {', '.join(missing)}")
            continue
        name = s["name"].strip()
        if name in seen:
            problems.append(f"名称重复: {name}")
        seen.add(name)
        if not s["base"].startswith(("http://", "https://")):
            problems.append(f"{name}: base 必须以 http(s):// 开头")
        if not s["list_path"].startswith("/"):
            problems.append(f"{name}: list_path 必须以 / 开头")
        if s["engine"] not in ENGINES:
            problems.append(f"{name}: 未知引擎 {s['engine']}，可选: {sorted(ENGINES)}")
    return problems


def merge_rows(prev_rows, fresh_rows, target_names, keep_old_for, full_run):
    """合并历史数据，做全局过期过滤、去重与排序。

    - 本次跑过且成功的学校：旧记录全部丢弃，以新结果为准
    - 本次跑过但失败 / 一条没抽到的学校：沿用旧记录（keep_old_for）
    - 没跑到的学校（--only / --retry-failed 场景）：沿用旧记录
    - 全量运行时，已从 SCHOOLS 删除的学校，其旧记录一并清掉
    """
    merged = []
    for r in prev_rows:
        if not isinstance(r, dict):
            continue
        src = r.get("source")
        if full_run:
            if src not in target_names or src not in keep_old_for:
                continue
        elif src in target_names and src not in keep_old_for:
            continue
        merged.append(r)
    merged.extend(fresh_rows)

    seen = set()
    out = []
    for r in merged:
        if not r.get("source") or not r.get("name"):
            continue
        try:
            d = datetime.strptime(str(r.get("date", "")), "%Y-%m-%d")
        except (ValueError, TypeError):
            continue
        if d < CUTOFF or d > MAX_DATE:
            continue
        key = (r.get("source"), r.get("name"), r.get("date"), r.get("time"))
        if key in seen:
            continue
        seen.add(key)
        if not isinstance(r.get("tags"), list):
            r["tags"] = []
        out.append(r)
    out.sort(key=lambda r: (r.get("date", ""), r.get("time") or ""))
    return out


def merge_failed(prev_failed, failed_now, target_names, active_names):
    """failed.json 合并：本次跑过的学校以本次结果为准，没跑到的保留，已删配置的丢弃。"""
    out = {}
    for name, reason in prev_failed.items():
        if name in active_names and name not in target_names:
            out[name] = reason
    out.update(failed_now)
    return out


def main():
    parser = argparse.ArgumentParser(description="高校校招宣讲会 / 双选会聚合爬虫")
    parser.add_argument("--retry-failed", action="store_true", help="只重试上次失败的学校")
    parser.add_argument("--only", metavar="关键词", help="只爬名称包含该关键词的学校（调试用）")
    parser.add_argument("--export-csv", action="store_true", help="额外导出 CSV")
    args = parser.parse_args()

    # 先抢锁再清日志：否则第二个实例会把正在运行的那个实例的 run.log 截断
    if not _acquire_lock():
        print("另一个爬虫实例正在运行（.crawler.lock），本次退出，避免两个进程互相覆盖数据。")
        return 3

    setup_logging(reset=True)
    log.info("=" * 50)
    log.info("开始爬取")

    problems = validate_settings()
    if problems:
        for p in problems:
            log.error(f"配置错误: {p}")
        log.error("全局参数有误，已中止（未启动浏览器）")
        return 2

    failed_path = os.path.join(BASE_DIR, "failed.json")
    failed_prev = _load_json(failed_path, {})
    if not isinstance(failed_prev, dict):
        failed_prev = {}

    if args.only:
        targets = [s for s in SCHOOLS if args.only in s["name"]]
        if not targets:
            log.error(f"--only “{args.only}” 没有匹配到任何学校")
            return 2
        log.info(f"只爬 {len(targets)} 所: {', '.join(s['name'] for s in targets)}")
    elif args.retry_failed:
        if not failed_prev:
            log.info("上次运行没有失败的学校，无需重试")
            return 0
        targets = [s for s in SCHOOLS if s["name"] in failed_prev]
        if not targets:
            log.info("failed.json 里的学校已不在 SCHOOLS 配置中，清空后退出")
            _write_json(failed_path, {})
            return 0
        log.info(f"重试 {len(targets)} 所上次失败的学校")
    else:
        targets = SCHOOLS

    if not targets:
        log.info("没有匹配的学校，结束")
        return 0

    problems = validate_schools(targets)
    if problems:
        for p in problems:
            log.error(f"配置错误: {p}")
        log.error("配置有误，已中止（未启动浏览器）")
        return 2

    full_run = not (args.only or args.retry_failed)
    n_workers = min(CONCURRENCY, len(targets), cpu_count())
    log.info(f"并发数: {n_workers}")

    results = {}
    if n_workers <= 1:
        for school in targets:
            try:
                results[school["name"]] = crawl_school(school)
            except Exception as e:
                log.exception(f"{school['name']} 单进程异常: {e}")
                results[school["name"]] = _result_error(
                    f"单进程异常: {type(e).__name__}: {e}")
    else:
        with ProcessPoolExecutor(max_workers=n_workers, initializer=_init_worker) as ex:
            futures = {ex.submit(crawl_school, s): s for s in targets}
            for fut in as_completed(futures):
                school = futures[fut]
                try:
                    results[school["name"]] = fut.result()
                except Exception as e:
                    # worker 整个挂掉时只影响这一所，其它学校已返回的结果不受影响
                    log.exception(f"{school['name']} 子进程异常: {e}")
                    results[school["name"]] = _result_error(
                        f"子进程异常: {type(e).__name__}: {e}")

    all_rows = []
    failed_now, suspect_now, empty_now = {}, {}, {}
    for school in targets:
        r = results.get(school["name"]) or _result_error("未返回结果")
        all_rows.extend(r["rows"])
        if r["status"] == "error":
            failed_now[school["name"]] = r["error"]
        elif r["status"] == "suspect":
            suspect_now[school["name"]] = r["empty_reason"]
        elif r["status"] == "empty":
            empty_now[school["name"]] = r["empty_reason"]

    # 合并历史数据：只有“真失败”和“一条都没抽到”的学校沿用旧记录；
    # 抽到条目、但都不在未来窗口的学校以本次空结果为准，否则旧场次会一直挂着。
    data_path = os.path.join(BASE_DIR, "data.json")
    prev = _load_json(data_path, {})
    prev_rows = prev.get("data", []) if isinstance(prev, dict) else []
    if not isinstance(prev_rows, list):
        prev_rows = []
    target_names = {s["name"] for s in targets}
    keep_old_for = set(failed_now) | set(suspect_now)
    all_rows = merge_rows(prev_rows, all_rows, target_names, keep_old_for, full_run)

    active_names = {s["name"] for s in SCHOOLS}
    failed_out = merge_failed(failed_prev, failed_now, target_names, active_names)
    _write_json(failed_path, failed_out)

    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    updated_iso = datetime.now().isoformat()
    _write_json(data_path, {"updated_at": updated_iso, "count": len(all_rows), "data": all_rows})

    if args.export_csv:
        csv_path = os.path.join(BASE_DIR, "校招场次汇总.csv")
        with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["date", "time", "name", "loc", "kind", "source", "tags", "url"])
            w.writeheader()
            for r in all_rows:
                w.writerow({
                    "date": r.get("date", ""), "time": r.get("time", ""),
                    "name": r.get("name", ""), "loc": r.get("loc", ""),
                    "kind": r.get("kind", ""), "source": r.get("source", ""),
                    "tags": "、".join(r.get("tags") or []), "url": r.get("url", ""),
                })
        log.info(f"CSV 已导出: {csv_path}")

    html = gen_html(all_rows, updated_at)
    out_path = os.path.join(BASE_DIR, "index.html")
    _write_text(out_path, html)

    try:
        build_dist(html, all_rows, updated_iso)
    except Exception as e:
        # 根目录页面已经写好，dist 失败不能把整次运行判成失败
        log.warning(f"生成 dist/ 失败（根目录 index.html / data.json 不受影响）: "
                    f"{type(e).__name__}: {e}")

    log.info(f"共 {len(all_rows)} 条")
    if failed_now:
        log.warning(f"抓取失败 {len(failed_now)} 所: {', '.join(failed_now.keys())}")
        log.warning("可用 `python crawler.py --retry-failed` 只重试这些学校")
    if suspect_now:
        log.warning(f"一条都没抽到 {len(suspect_now)} 所（疑似空列表或选择器失效，已保留旧数据）: "
                    f"{', '.join(suspect_now.keys())}")
    if empty_now:
        log.info(f"抽到条目但无未来场次 {len(empty_now)} 所: {', '.join(empty_now.keys())}")
    other_failed = set(failed_out) - set(failed_now)
    if other_failed:
        log.info(f"failed.json 里另有 {len(other_failed)} 所历史失败学校本次未重试")
    log.info(f"已生成: {out_path}")
    log.info("=" * 50)

    # 全部学校都异常 / 一条都没抽到时用非 0 退出码，方便外部脚本发现问题
    if not any(r["status"] in ("ok", "empty") for r in results.values()):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
