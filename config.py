# -*- coding: utf-8 -*-
"""
配置文件：学校列表和全局参数
加新学校：在 SCHOOLS 里加一行，不用改 crawler.py
判断用哪个 engine：跑 `python detector.py <就业网列表页URL>` 自动探测
"""

# ---------------- 全局参数 ----------------
MAX_PAGES = 15                 # 每所学校最多翻多少页
MAX_DAYS_FUTURE = 180           # 只保留未来多少天内的宣讲会
RETRY_IF_LESS_THAN = 3          # 少于多少条自动重爬一次
CONCURRENCY = 3                 # 并发进程数（不要超过 4，避免给学校服务器压力）
REQUEST_DELAY = 1.5             # 每所学校之间的随机延迟秒数（礼貌爬取）
DEBUG_DUMP = False              # True = 把每校第一页 HTML 存到 debug/ 目录（调试用）
HEADLESS = True                 # False = 显示浏览器窗口（调试选择器时用）

# ---------------- 学校列表 ----------------
# engine 可选：
#   bysjy          - 云就业平台宣讲会（*.bysjy.com.cn，li.career-card 卡片布局）
#   bysjy_jobfair  - 云就业平台双选会（*.bysjy.com.cn，li.jobfair-card 卡片布局）
#   teachin        - 中南大学/南华大学同款独立站（/teachin 路径，URL 驱动翻页）
#
# 怎么找自己学校的配置：
# 1. 打开学校就业网宣讲会列表页
# 2. 跑 `python detector.py <那个URL>`，它会自动告诉你用哪个 engine
# 3. 在下面 SCHOOLS 里加一行
SCHOOLS = [
    # --- 云就业 bysjy 平台 ---
    {"name": "长沙理工大学", "base": "https://csust.bysjy.com.cn",
     "list_path": "/module/careers?menu_id=56&self_id=43428", "engine": "bysjy"},
    {"name": "湘潭大学", "base": "https://xtdxjy.bysjy.com.cn",
     "list_path": "/module/careers", "engine": "bysjy"},
    {"name": "湖南农业大学", "base": "https://jy.hunau.edu.cn",
     "list_path": "/module/careers", "engine": "bysjy"},
    {"name": "中南林业科技大学", "base": "https://jy.csuft.edu.cn",
     "list_path": "/module/careers", "engine": "bysjy"},
    {"name": "湖南大学", "base": "https://scc.hnu.edu.cn",
     "list_path": "/module/careers", "engine": "bysjy"},
    {"name": "湖南科技大学", "base": "https://jy.hnust.edu.cn",
     "list_path": "/module/careers", "engine": "bysjy"},
    {"name": "湖南师范大学", "base": "https://hnsf.bysjy.com.cn",
     "list_path": "/module/careers?menu_id=8", "engine": "bysjy_table"},

    # --- 中南大学/南华大学同款 teachin 系统 ---
    {"name": "中南大学", "base": "https://career.csu.edu.cn",
     "list_path": "/teachin", "engine": "teachin"},
    {"name": "南华大学", "base": "https://jiuye.usc.edu.cn",
     "list_path": "/teachin", "engine": "teachin"},

    # --- 云就业双选会（大型招聘会，不是单企业宣讲会）---
    {"name": "湖南中医药大学(双选会)", "base": "https://jiuye.hnucm.edu.cn",
     "list_path": "/module/jobfairs?type=1", "engine": "bysjy_jobfair"},
]
