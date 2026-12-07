# -*- coding: utf-8 -*-
"""
新学校探测脚本：给一个就业网列表页 URL，自动判断用哪个 engine。
用法：python detector.py https://xxx.bysjy.com.cn/module/careers
"""

import sys
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright
from engines import ENGINES

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"


def detect(url):
    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"

    print(f"目标: {url}")
    print(f"base: {base}")
    print()

    with sync_playwright() as p:
        browser = None
        for channel in ("msedge", "chrome", None):
            try:
                browser = p.chromium.launch(headless=True, channel=channel) if channel \
                    else p.chromium.launch(headless=True)
                break
            except Exception:
                continue
        if not browser:
            print("无法启动浏览器，请先跑: playwright install chromium")
            return

        ctx = browser.new_context(user_agent=UA, viewport={"width": 1366, "height": 900})
        page = ctx.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=20000)
        try:
            page.wait_for_load_state("networkidle", timeout=6000)
        except Exception:
            pass
        page.wait_for_timeout(3000)

        # 先猜域名类型
        host = parsed.netloc
        guess = []
        if "bysjy.com.cn" in host or "bibibi.net" in host:
            guess += ["bysjy", "bysjy_jobfair", "bysjy_table", "bysjy_table_jobfair"]
        if "csu.edu.cn" in host or "usc.edu.cn" in host:
            guess += ["teachin", "teachin_jobfair"]
        # 湖北项目只注册实际用到的引擎；猜到的键不存在时不能直接 ENGINES[key]。
        guess = [k for k in guess if k in ENGINES]

        # 按猜测顺序试，再试全部
        order = guess + [k for k in ENGINES if k not in guess]

        best = None
        best_count = 0
        for key in order:
            engine = ENGINES[key]
            try:
                items = engine["extract"](page)
                n = len(items)
                sample = items[0]["name"][:30] if items else "(空)"
                print(f"  [{key:15s}] 抓到 {n:3d} 条  样例: {sample}")
                if n > best_count:
                    best_count = n
                    best = key
            except Exception as e:
                print(f"  [{key:15s}] 出错: {e}")

        browser.close()

    print()
    if best and best_count >= 2:
        list_path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        print(f"推荐 engine: {best}")
        print()
        print("在 config.py 的 SCHOOLS 里加一行：")
        print(f'    {{"name": "你的大学", "base": "{base}",')
        print(f'     "list_path": "{list_path}", "engine": "{best}"}},')
    else:
        print("没探测到合适的引擎，可能原因：")
        print("  1. 页面需要登录")
        print("  2. 是一种新的布局，需要在 crawler_engines/ 里新加一个引擎")
        print("  3. 页面加载太慢，把 wait_for_timeout 调大再试")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python detector.py <就业网列表页URL>")
        print("示例: python detector.py https://csust.bysjy.com.cn/module/careers")
        sys.exit(1)
    detect(sys.argv[1])
