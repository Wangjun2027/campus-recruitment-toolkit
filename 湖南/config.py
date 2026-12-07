# -*- coding: utf-8 -*-
"""
配置文件：学校列表和全局参数
加新学校：在 SCHOOLS 里加一行，不用改 crawler.py
判断用哪个 engine：跑 `python detector.py <就业网列表页URL>` 自动探测
"""

# ---------------- 全局参数 ----------------
MAX_PAGES = 15                 # 每所学校最多翻多少页
MAX_DAYS_FUTURE = 180           # 只保留未来多少天内的场次
RETRY_ON_ERROR = 2              # 单校遇到异常（网络/浏览器）时的总尝试次数；不再按“条数少”盲目重爬
CONCURRENCY = 3                 # 并发进程数（不要超过 4，避免给学校服务器压力）
REQUEST_DELAY = 1.5             # 每所学校之间的随机延迟秒数（礼貌爬取）
DEBUG_DUMP = False              # True = 把每校第一页 HTML 存到 debug/ 目录（调试用）
HEADLESS = True                 # False = 显示浏览器窗口（调试选择器时用）
PAGE_WAIT_MS = 1500             # 页面网络空闲后再固定等待多少毫秒
ITEMS_PER_PAGE = 30             # 前端每页加载多少张卡片（加载更多）

# 公开部署后填写你的站点域名（带 https://，结尾不要斜杠），用于生成 sitemap.xml；
# 例如 SITE_URL = "https://campus.example.com"。留空时只生成不带 sitemap 的 robots.txt，
# 不写 example.com 占位地址。
SITE_URL = ""

# ---------------- 学校列表 ----------------
# engine 可选：
#   bysjy                - 云就业平台宣讲会（*.bysjy.com.cn，li.career-card 卡片布局）
#   bysjy_jobfair       - 云就业平台双选会（*.bysjy.com.cn，li.jobfair-card 卡片布局，路径 /module/jobfairs）
#   bysjy_table          - 云就业旧版表格宣讲会（湖南师范大学 careers 表格）
#   bysjy_table_jobfair  - 云就业旧版表格双选会（湖南师范大学 jobfairs 表格）
#   teachin              - 中南大学/南华大学同款独立站宣讲会（/teachin 路径，URL 驱动翻页）
#   teachin_jobfair      - 中南大学/南华大学同款独立站双选会（/jobfair 路径）
#
# 双选会来源名必须带“(双选会)”，程序据此把标签标成双选会；路径一般是宣讲会路径里
# 的 careers → jobfairs（bysjy）或 teachin → jobfair（teachin 独立站）。
#
# 怎么找自己学校的配置：
# 1. 打开学校就业网宣讲会列表页
# 2. 跑 `python detector.py <那个URL>`，它会自动告诉你用哪个 engine
# 3. 在下面 SCHOOLS 里加一行
SCHOOLS = [
    # ---------- 长沙理工大学 ----------
    {"name": "长沙理工大学", "base": "https://csust.bysjy.com.cn",
     "list_path": "/module/careers?menu_id=56&self_id=43428", "engine": "bysjy"},
    {"name": "长沙理工大学(双选会)", "base": "https://csust.bysjy.com.cn",
     "list_path": "/module/jobfairs", "engine": "bysjy_jobfair"},

    # ---------- 湘潭大学 ----------
    {"name": "湘潭大学", "base": "https://xtdxjy.bysjy.com.cn",
     "list_path": "/module/careers", "engine": "bysjy"},
    {"name": "湘潭大学(双选会)", "base": "https://xtdxjy.bysjy.com.cn",
     "list_path": "/module/jobfairs", "engine": "bysjy_jobfair"},

    # ---------- 湖南农业大学 ----------
    {"name": "湖南农业大学", "base": "https://jy.hunau.edu.cn",
     "list_path": "/module/careers", "engine": "bysjy"},
    {"name": "湖南农业大学(双选会)", "base": "https://jy.hunau.edu.cn",
     "list_path": "/module/jobfairs", "engine": "bysjy_jobfair"},

    # ---------- 中南林业科技大学 ----------
    {"name": "中南林业科技大学", "base": "https://jy.csuft.edu.cn",
     "list_path": "/module/careers", "engine": "bysjy"},
    {"name": "中南林业科技大学(双选会)", "base": "https://jy.csuft.edu.cn",
     "list_path": "/module/jobfairs", "engine": "bysjy_jobfair"},

    # ---------- 湖南大学 ----------
    {"name": "湖南大学", "base": "https://scc.hnu.edu.cn",
     "list_path": "/module/careers", "engine": "bysjy"},
    {"name": "湖南大学(双选会)", "base": "https://scc.hnu.edu.cn",
     "list_path": "/module/jobfairs", "engine": "bysjy_jobfair"},

    # ---------- 湖南科技大学 ----------
    {"name": "湖南科技大学", "base": "https://jy.hnust.edu.cn",
     "list_path": "/module/careers", "engine": "bysjy"},
    {"name": "湖南科技大学(双选会)", "base": "https://jy.hnust.edu.cn",
     "list_path": "/module/jobfairs", "engine": "bysjy_jobfair"},

    # ---------- 湖南师范大学（表格布局） ----------
    {"name": "湖南师范大学", "base": "https://hnsf.bysjy.com.cn",
     "list_path": "/module/careers?menu_id=8", "engine": "bysjy_table"},
    {"name": "湖南师范大学(双选会)", "base": "https://hnsf.bysjy.com.cn",
     "list_path": "/module/jobfairs", "engine": "bysjy_table_jobfair"},

    # ---------- 湖南工业大学 ----------
    {"name": "湖南工业大学", "base": "https://hngydx.bysjy.com.cn",
     "list_path": "/module/careers", "engine": "bysjy"},
    {"name": "湖南工业大学(双选会)", "base": "https://hngydx.bysjy.com.cn",
     "list_path": "/module/jobfairs", "engine": "bysjy_jobfair"},

    # ---------- 湖南第一师范学院 ----------
    {"name": "湖南第一师范学院", "base": "https://hndysf.bibibi.net",
     "list_path": "/module/careers", "engine": "bysjy"},
    {"name": "湖南第一师范学院(双选会)", "base": "https://hndysf.bibibi.net",
     "list_path": "/module/jobfairs", "engine": "bysjy_jobfair"},

    # ---------- 中南大学（teachin 独立站） ----------
    {"name": "中南大学", "base": "https://career.csu.edu.cn",
     "list_path": "/teachin", "engine": "teachin"},
    {"name": "中南大学(双选会)", "base": "https://career.csu.edu.cn",
     "list_path": "/jobfair", "engine": "teachin_jobfair"},

    # ---------- 南华大学（teachin 独立站） ----------
    {"name": "南华大学", "base": "https://jiuye.usc.edu.cn",
     "list_path": "/teachin", "engine": "teachin"},
    {"name": "南华大学(双选会)", "base": "https://jiuye.usc.edu.cn",
     "list_path": "/jobfair", "engine": "teachin_jobfair"},

    # ---------- 湖南中医药大学 ----------
    # /module/careers 就是“校内宣讲会”当前菜单，页面里的 15 条是 2023-2024 年录播云宣讲；
    # 该校近期校内活动主要走双选会发布，所以宣讲会 0 条属正常，不是缺 menu_id。
    # 双选会 type=1 是本校双选会；type=2 是全省/外校场次，不要混用。
    {"name": "湖南中医药大学", "base": "https://jiuye.hnucm.edu.cn",
     "list_path": "/module/careers", "engine": "bysjy"},
    {"name": "湖南中医药大学(双选会)", "base": "https://jiuye.hnucm.edu.cn",
     "list_path": "/module/jobfairs?type=1", "engine": "bysjy_jobfair"},
]
