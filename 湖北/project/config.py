# -*- coding: utf-8 -*-
"""
配置：湖北版（只收「有推免资格」高校，清单见 待爬高校清单.md）

引擎说明（湖北实际测得的平台分布）：
  cailifang  - 才立方平台（*.91wllm.cn）招聘活动日历 /default/calendarList?page=N
               静态 HTML，日期/时间/地点/活动类型齐全，宣讲会与双选会同页，单校一条配置即可
  whu        - 武汉大学就业信息网（xsjy.whu.edu.cn）宣讲会 / 线下双选会列表
  bysjy      - 云就业平台宣讲会（中国地质大学(武汉)）
  bysjy_jobfair - 云就业平台双选会（全省大厅，需按校名过滤外校场次）
"""

# ---------------- 全局参数 ----------------
MAX_PAGES = 16                 # 才立方按“周”翻页，16 页≈向后 16 周
MAX_DAYS_FUTURE = 180          # 只保留未来多少天内的场次
RETRY_ON_ERROR = 2              # 单校遇到异常（网络/浏览器）时的总尝试次数；不再按“条数少”盲目重爬
CONCURRENCY = 3                # 并发进程数（不要超过 4）
REQUEST_DELAY = 1.5            # 每所学校之间的随机延迟秒数
DEBUG_DUMP = False             # True = 把每校第一页 HTML 存到 debug/
HEADLESS = True
PAGE_WAIT_MS = 1200
ITEMS_PER_PAGE = 30            # 前端每页卡片数
# 公开部署后填写站点域名（带 https://，结尾不要斜杠），用于生成 sitemap.xml；
# 留空时只生成不带 sitemap 的 robots.txt，不写 example.com 占位。
SITE_URL = ""                  # 先不上线，留空

# ---------------- 学校列表 ----------------
# 仅列出「湖北省具有推免资格」12 所中的可采集部分，顺序与清单一致。
SCHOOLS = [
    # 1 武汉大学（宣讲会 + 线下双选会，两个公开列表）
    {"name": "武汉大学", "base": "https://xsjy.whu.edu.cn",
     "list_path": "/frontpage/whu/html/recruitmentFairList.html", "engine": "whu"},
    {"name": "武汉大学(双选会)", "base": "https://xsjy.whu.edu.cn",
     "list_path": "/frontpage/whu/html/bilateralchosefairList.html", "engine": "whu_jobfair"},

    # 3 中国地质大学(武汉)（云就业平台）
    {"name": "中国地质大学(武汉)", "base": "https://cug.bysjy.com.cn",
     "list_path": "/module/careers", "engine": "bysjy"},
    {"name": "中国地质大学(武汉)(双选会)", "base": "https://cug.bysjy.com.cn",
     "list_path": "/module/jobfairs", "engine": "bysjy_jobfair"},

    # 5 华中农业大学
    {"name": "华中农业大学", "base": "https://hzau.91wllm.cn",
     "list_path": "/default/calendarList", "engine": "cailifang"},

    # 6 华中师范大学（校历页在 91wllm，宣讲会+双选会同页）
    {"name": "华中师范大学", "base": "https://ccnu.91wllm.cn",
     "list_path": "/default/calendarList", "engine": "cailifang"},

    # 8 湖北大学
    {"name": "湖北大学", "base": "https://hubu.91wllm.cn",
     "list_path": "/default/calendarList", "engine": "cailifang"},

    # 9 武汉科技大学
    {"name": "武汉科技大学", "base": "https://wust.91wllm.cn",
     "list_path": "/default/calendarList", "engine": "cailifang"},

    # 10 中南民族大学
    {"name": "中南民族大学", "base": "https://scuec.91wllm.cn",
     "list_path": "/default/calendarList", "engine": "cailifang"},

    # 11 长江大学
    {"name": "长江大学", "base": "https://yangtzeu.91wllm.cn",
     "list_path": "/default/calendarList", "engine": "cailifang"},

    # 2 华中科技大学：站内分 4 个独立列表，必须全部抓，否则漏医科/空中/基层场次
    #   type=0 招聘会总表 / 1 医科招聘会 / 5 空中宣讲会 / 7 基层就业宣讲会
    {"name": "华中科技大学", "base": "https://job.hust.edu.cn",
     "list_path": "/searchJob.do?type=0&fbsj=0", "engine": "hust"},
    {"name": "华中科技大学(医科)", "base": "https://job.hust.edu.cn",
     "list_path": "/searchJob.do?type=1&fbsj=0", "engine": "hust"},
    {"name": "华中科技大学(空中)", "base": "https://job.hust.edu.cn",
     "list_path": "/searchJob.do?type=5&fbsj=0", "engine": "hust"},
    {"name": "华中科技大学(基层)", "base": "https://job.hust.edu.cn",
     "list_path": "/searchJob.do?type=7&fbsj=0", "engine": "hust",
     "allow_empty": True},

    # 4 武汉理工大学（移动接口，auth 取自 sessionStorage，宣讲会+双选会一次取回）
    {"name": "武汉理工大学", "base": "https://scc.whut.edu.cn",
     "list_path": "/", "engine": "whut"},

    # 7 中南财经政法大学（公开日历 API，按月取，宣讲会+双选会）
    {"name": "中南财经政法大学", "base": "https://jyzx.zuel.edu.cn",
     "list_path": "/", "engine": "zuel"},

    # 12 三峡大学（同为才立方平台，站点入口在学校主页“就业信息”）
    {"name": "三峡大学", "base": "https://ctgu.91wllm.cn",
     "list_path": "/default/calendarList", "engine": "cailifang"},
]

# ---------------- 4 所原“爬不到”高校的实测结论（已全部接入） ----------------
# 2 华中科技大学：列表页 [日期] 是发布日期，举办时间只在详情页；引擎改为逐条抓详情
#    （正则取「举办时间：YYYY-MM-DD HH:MM」「举办地点：…」），单页 8 线程并发。
# 4 武汉理工大学：POST /mobile.php/preach/getlist，需 auth 头，值取自 sessionStorage.api_auth，
#    body 固定含 school_id/login_admin_school_code；宣讲会 1951 页、双选会 72 页。
# 7 中南财经政法大学：GET /api/publicly/calendar/month/list?date=YYYY-MM-01 公开无鉴权，
#    type 1=线下宣讲会、2=空中宣讲会，按月循环取 4 个月。
# 12 三峡大学：官网“就业信息”指向 ctgu.91wllm.cn，与其余 6 校同平台，直接复用 cailifang。
