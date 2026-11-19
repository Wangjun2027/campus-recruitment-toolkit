# -*- coding: utf-8 -*-
"""
配置：江西版（只收「有推免资格」高校，名单与实测状态见 ../待爬高校清单.md）

江西这 10 所推免高校的就业网分布（2026-11-15 实测，逐条 curl/urllib 探过）：
  bysjy      - 云就业平台，页面是 Vue，但取数接口匿名可读：
               宣讲会 /module/getcareers?type=inner、双选会 /module/getjobfairs?type=1
               本项目的引擎直接打这两个接口，不启动浏览器
  jxust      - 江西理工自建 Vite SPA，接口 /api/portal/zp/lectureList、/api/portal/zp/zpList
  cailifang  - 江西省大学生就业服务平台给各校开的子站（才立方 91wllm 模板），
               行数据压在 unzip(Base64.decode(...)) 里，纯 HTTP 解压即可还原，
               见 crawler_engines/cailifang.py。华东交通 / 南昌航空 / 景德镇陶瓷走这条。
"""

# ---------------- 全局参数 ----------------
MAX_PAGES = 6                  # 云就业每页 100 条；接口自带 total，实际翻页数按 total 算，这里只是上限
MAX_DAYS_FUTURE = 180          # 只保留未来多少天内的场次
RETRY_ON_ERROR = 3             # 单校遇到网络/接口异常时的总尝试次数
CONCURRENCY = 4                # 并发学校数（同一域名内的请求另由引擎串行，不会把单站打爆）
REQUEST_DELAY = 1.0            # 每所学校之间的随机延迟秒数
DEBUG_DUMP = False             # True = 把每校接口返回的原始 JSON 存到 debug/
ITEMS_PER_PAGE = 30            # 前端每页卡片数
# 公开部署后填写站点域名（带 https://，结尾不要斜杠），用于生成 sitemap.xml；
# 留空时只生成不带 sitemap 的 robots.txt，不写 example.com 占位。
SITE_URL = ""                  # 先不上线，留空

# ---------------- 学校列表 ----------------
# 顺序与 待爬高校清单.md 一致：先 985/211，再省属。
SCHOOLS = [
    # 1 南昌大学（211 / 双一流）
    {"name": "南昌大学", "base": "https://ncdx.bysjy.com.cn",
     "list_path": "/module/careers", "engine": "bysjy"},

    # 3 东华理工大学：站点可访问，但校内宣讲会最新只到 2023-11、双选会到 2024，
    #   接口真实返回如此，按「无未来场次」记录（allow_empty 避免每年都被判成选择器失效）
    {"name": "东华理工大学", "base": "https://ecut.bysjy.com.cn",
     "list_path": "/module/careers", "engine": "bysjy", "allow_empty": True},

    # 7 江西农业大学
    {"name": "江西农业大学", "base": "https://jxau.bysjy.com.cn",
     "list_path": "/module/careers", "engine": "bysjy"},

    # 8 江西中医药大学（自建域名，TLS 证书签的不是本站，http 直连正常）
    {"name": "江西中医药大学", "base": "http://zsjyc.jxutcm.edu.cn",
     "list_path": "/module/careers", "engine": "bysjy", "allow_empty": True},

    # 9 江西师范大学
    {"name": "江西师范大学", "base": "https://jxsf.bysjy.com.cn",
     "list_path": "/module/careers", "engine": "bysjy", "allow_empty": True},

    # 10 江西财经大学（同上，http 直连）
    {"name": "江西财经大学", "base": "http://career.jxufe.edu.cn",
     "list_path": "/module/careers", "engine": "bysjy"},

    # 5 江西理工大学：自建 Vue SPA，列表走自建接口（见 crawler_engines/jxust.py）
    {"name": "江西理工大学", "base": "https://jy.jxust.edu.cn",
     "list_path": "/api/portal/zp/lectureList", "engine": "jxust"},

    # 2 华东交通大学：省平台子站，行数据在 unzip 压缩块里（见 crawler_engines/cailifang.py）
    {"name": "华东交通大学", "base": "https://jxdxsjy.jx.edu.cn/ecjtu",
     "list_path": "/teachin/index", "engine": "cailifang"},

    # 4 南昌航空大学：同上。自身 nchu.bysjy.com.cn 整站 /maintenance，
    #   但省平台子站 /nchu/ 是活的，宣讲会与招聘会都有未来场次
    {"name": "南昌航空大学", "base": "https://jxdxsjy.jx.edu.cn/nchu",
     "list_path": "/teachin/index", "engine": "cailifang"},

    # 6 景德镇陶瓷大学：同上，省平台子站 /jci/
    {"name": "景德镇陶瓷大学", "base": "https://jxdxsjy.jx.edu.cn/jci",
     "list_path": "/teachin/index", "engine": "cailifang"},
]

# ---------------- 未接入的 0 所 ----------------
# 2026-11-15：10 所推免高校全部有了取数口径，PENDING_SCHOOLS 清空（保留变量，
# 页面与 crawler.py 的 _coverage 仍按它统计「待接入」）。
PENDING_SCHOOLS = []
