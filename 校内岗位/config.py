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

# 默认验证 TLS 证书；只有确认证书异常且必须抓取的域名才加到这里（批次二 2.5）
TLS_INSECURE_HOSTS = ()

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from jobkit.schools import schools_for  # noqa: E402

SCHOOLS = schools_for(PROVINCE)
