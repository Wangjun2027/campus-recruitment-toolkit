# -*- coding: utf-8 -*-
"""
江西高校校招宣讲会 / 双选会聚合爬虫（纯标准库，不需要 Playwright）

架构与湖北版一致：配置驱动 + 引擎插件 + 并发抓取，只是把“浏览器抓页面”换成“调平台接口”。
江西在册的 6 所高校全部是云就业（bysjy）系，取数接口匿名可读，因此没有浏览器依赖，
`一键刷新.bat` 在没装过 Playwright 的机器上也能直接跑。

用法：
  python crawler.py                  # 全量
  python crawler.py --only 南昌大学    # 只跑一所
  python crawler.py --retry-failed    # 只重试上次失败的学校
  python crawler.py --export-csv      # 额外导出 CSV
退出码：0 正常 / 1 全部目标无有效结果 / 2 配置错误 / 3 已有实例
"""

import argparse
import atexit
import csv
import json
import logging
import os
import random
import re
import shutil
import sys
import time
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from config import (SCHOOLS, PENDING_SCHOOLS, MAX_PAGES, MAX_DAYS_FUTURE, RETRY_ON_ERROR,
                    CONCURRENCY, REQUEST_DELAY, DEBUG_DUMP, ITEMS_PER_PAGE, SITE_URL)
from engines import ENGINES
from crawler_core.merge import merge_failed, merge_rows
from crawler_core.records import _norm_time, clean_name, guess_year, parse_records
from crawler_core.render import build_dist as _build_dist
from crawler_core.render import gen_html as _gen_html
from crawler_core.storage import _load_json, _write_json, _write_text

# ---------------- 路径 ----------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEBUG_DIR = os.path.join(BASE_DIR, "debug")

# ---------------- 日志 ----------------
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
    if not any(isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
               for h in log.handlers):
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(_LOG_FMT)
        log.addHandler(sh)
    log.setLevel(logging.INFO)


def setup_logging(reset=False):
    # 保留上一次运行日志：排查“上一次为什么失败”往往比本次日志更有用。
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
_LOCK_FILE = os.path.join(BASE_DIR, ".crawler.lock")
_LOCK_HANDLE = None


def _acquire_lock():
    global _LOCK_HANDLE
    try:
        f = open(_LOCK_FILE, "a+b")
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


# ---------------- 单校抓取 ----------------
def _result_error(msg):
    return {"rows": [], "status": "error", "error": msg,
            "raw_total": 0, "pages": 0, "empty_reason": ""}


def _crawl_once(school, engine, max_pages):
    """跑一遍该校的两个列表。返回 (标准记录, 原始条目数)。"""
    raw = engine["fetch"](school, max_pages)
    if DEBUG_DUMP:
        try:
            os.makedirs(DEBUG_DIR, exist_ok=True)
            safe = re.sub(r"[\\/:*?\"<>|]", "_", school["name"])
            with open(os.path.join(DEBUG_DIR, f"{safe}.json"), "w", encoding="utf-8") as f:
                json.dump(raw, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
    return parse_records(raw, school), len(raw)


def _classify_result(school, rows, raw_total):
    """把单校结果归类。抽到 0 条时，只有显式 allow_empty 的来源才视为正常空列表。"""
    if rows:
        return "ok", ""
    if raw_total == 0:
        if school.get("allow_empty"):
            return "empty", "该来源当前没有记录（allow_empty）"
        return "suspect", "一条都没抽取到（可能是空列表，也可能接口改版/参数失效）"
    return "empty", f"抽取 {raw_total} 条，0 条落在未来 {MAX_DAYS_FUTURE} 天窗口内"


def crawl_school(school):
    """抓一所学校。返回 dict，不向外抛异常，保证单校失败不影响整批。"""
    t0 = time.time()
    name = school.get("name", "?")
    engine = ENGINES.get(school.get("engine", ""))
    if not engine or not callable(engine.get("fetch")):
        return _result_error(f"未知引擎: {school.get('engine')}")

    # 礼貌延迟放在请求之前：同一批里相邻两所学校的请求才会有间隔。
    time.sleep(random.uniform(0.2, REQUEST_DELAY))
    log.info(f"爬 {name} ...")

    last_err, tb = None, ""
    for attempt in range(1, RETRY_ON_ERROR + 1):
        try:
            rows, raw_total = _crawl_once(school, engine, MAX_PAGES)
        except Exception as e:  # noqa: BLE001
            last_err, tb = e, traceback.format_exc()
            log.warning(f"  {name} 第 {attempt}/{RETRY_ON_ERROR} 次失败: {type(e).__name__}: {e}")
            if attempt < RETRY_ON_ERROR:
                time.sleep(2 * attempt)
            continue

        status, reason = _classify_result(school, rows, raw_total)
        log.info(f"  {name} 完成: {len(rows)} 条 / 原始 {raw_total} 条, {time.time() - t0:.1f}s")
        return {"rows": rows, "status": status, "error": "",
                "raw_total": raw_total, "pages": 1, "empty_reason": reason}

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


def _coverage(rows):
    """页面顶部的数据源清单：已接入学校的场次数（含 0 场）+ 未接入的学校。

    只靠 data.json 画界面时，0 场次的学校会整个消失，看起来像「只加了三所」，
    所以把 config 里的 SCHOOLS / PENDING_SCHOOLS 一并带进页面。
    """
    counts = Counter((r.get("source") or "").strip() for r in rows)
    items = [{"name": s["name"], "count": counts.get(s["name"], 0), "state": "ok"}
             for s in SCHOOLS]
    items += [{"name": p["name"], "count": None, "state": "pending", "note": p.get("reason", "")}
              for p in PENDING_SCHOOLS]
    return items


def gen_html(rows, updated_at):
    return _gen_html(rows, updated_at, HTML_TEMPLATE, ITEMS_PER_PAGE, _coverage(rows))


# ---------------- 公开静态部署产物（dist/） ----------------
DIST_DIR = os.path.join(BASE_DIR, "dist")


def build_dist(html, rows, updated_iso):
    return _build_dist(html, rows, updated_iso, DIST_DIR, SITE_URL, BASE_DIR)


# ---------------- 配置校验 ----------------
def validate_settings():
    problems = []
    for name, value, minimum in (
            ("MAX_PAGES", MAX_PAGES, 1), ("RETRY_ON_ERROR", RETRY_ON_ERROR, 1),
            ("CONCURRENCY", CONCURRENCY, 1), ("ITEMS_PER_PAGE", ITEMS_PER_PAGE, 1),
            ("MAX_DAYS_FUTURE", MAX_DAYS_FUTURE, 1)):
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            problems.append(f"{name} 必须是 >= {minimum} 的整数（当前 {value!r}）")
    if isinstance(REQUEST_DELAY, bool) or not isinstance(REQUEST_DELAY, (int, float)) \
            or REQUEST_DELAY < 0:
        problems.append(f"REQUEST_DELAY 必须是非负数（当前 {REQUEST_DELAY!r}）")
    return problems


def validate_schools(schools):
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


# ---------------- 主流程 ----------------
def main():
    parser = argparse.ArgumentParser(description="高校校招宣讲会 / 双选会聚合爬虫（江西）")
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
        log.error("全局参数有误，已中止")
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
        log.error("配置有误，已中止")
        return 2

    full_run = not (args.only or args.retry_failed)
    n_workers = max(1, min(CONCURRENCY, len(targets)))
    log.info(f"并发数: {n_workers}")

    results = {}
    if n_workers == 1:
        for school in targets:
            try:
                results[school["name"]] = crawl_school(school)
            except Exception as e:  # noqa: BLE001
                log.exception(f"{school['name']} 单线程异常: {e}")
                results[school["name"]] = _result_error(f"{type(e).__name__}: {e}")
    else:
        with ThreadPoolExecutor(max_workers=n_workers) as pool:
            futures = {pool.submit(crawl_school, s): s for s in targets}
            for fut in as_completed(futures):
                school = futures[fut]
                try:
                    results[school["name"]] = fut.result()
                except Exception as e:  # noqa: BLE001
                    log.exception(f"{school['name']} 线程异常: {e}")
                    results[school["name"]] = _result_error(f"{type(e).__name__}: {e}")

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

    # 合并历史：只有“真失败”和“一条都没抽到”的学校沿用旧记录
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
    except Exception as e:  # noqa: BLE001
        log.warning(f"生成 dist/ 失败（根目录 index.html / data.json 不受影响）: "
                    f"{type(e).__name__}: {e}")

    log.info(f"共 {len(all_rows)} 条")
    if failed_now:
        log.warning(f"抓取失败 {len(failed_now)} 所: {', '.join(failed_now.keys())}")
        log.warning("可用 `python crawler.py --retry-failed` 只重试这些学校")
    if suspect_now:
        log.warning(f"一条都没抽到 {len(suspect_now)} 所（疑似空列表或接口失效，已保留旧数据）: "
                    f"{', '.join(suspect_now.keys())}")
    if empty_now:
        log.info(f"无未来场次 {len(empty_now)} 所: {', '.join(empty_now.keys())}")
    other_failed = set(failed_out) - set(failed_now)
    if other_failed:
        log.info(f"failed.json 里另有 {len(other_failed)} 所历史失败学校本次未重试")
    log.info(f"已生成: {out_path}")
    log.info("=" * 50)

    if not any(r["status"] in ("ok", "empty") for r in results.values()):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
