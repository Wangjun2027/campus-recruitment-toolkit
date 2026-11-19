# -*- coding: utf-8 -*-
r"""湖南高校校内岗位配置。

学校清单已收敛到 ``<仓库根目录>\jobkit\schools.py``，本文件只保留省份参数。
只列“岗位接口可直接匿名读取”的学校；本文件与宣讲会/双选会爬虫无关，
不读取 data.json、jobs_history.json，也不依赖任何场次时间地点。
"""
import os
import sys

PROVINCE = "湖南"
TITLE = "湖南高校校内岗位"
SUBTITLE = "学校就业网岗位接口独立抓取，不依赖宣讲会/双选会爬虫"

# 每校最多翻多少页；bysjy 每页 100 条，CSU 每页 20 条。
MAX_PAGES = 8
CSU_PAGES = 5
WHU_PAGES = 0
PAGE_SIZE = 100
DAYS = 365
REQUEST_DELAY = 0.35

# 详情抓取：每个域名最多 2 条并发，请求起始间隔 0.2s（批次二 2.6）
DETAIL_WORKERS = 2
DETAIL_DELAY = 0.2

# 校际并发：10 所云就业学校各是独立域名；2 所并行，优先稳住平台响应
SCHOOL_WORKERS = 2
# 单请求超时：中南正常 0.3–0.6s，15s 足够；站点抽风时最多等 2×15s 就放弃
REQUEST_TIMEOUT = 15
# 详情复用：1 天内、且列表字段（标题/公司/城市/发布日期）未变才复用
DETAIL_TTL_DAYS = 1
DETAIL_FRESH_DAYS = 0
DETAIL_CACHE = "detail_cache.json"

# 默认验证 TLS 证书；只有确认证书异常且必须抓取的域名才加到这里（批次二 2.5）
TLS_INSECURE_HOSTS = ()

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from jobkit.schools import schools_for  # noqa: E402

SCHOOLS = schools_for(PROVINCE)
