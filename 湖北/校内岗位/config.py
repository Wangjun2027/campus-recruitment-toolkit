# -*- coding: utf-8 -*-
r"""湖北高校校内岗位配置。

学校清单已收敛到 ``<仓库根目录>\jobkit\schools.py``，本文件只保留省份参数。
武汉大学招聘信息接口可展开到结构化职位（职位名称/学历/专业/人数/薪资/地点/职责）。
华中科技大学只有公告正文，没有结构化职位表，未纳入默认配置，避免把公告当岗位。
"""
import os
import sys

PROVINCE = "湖北"
TITLE = "湖北高校校内岗位"
SUBTITLE = "学校就业网岗位接口独立抓取，不依赖宣讲会/双选会爬虫"

MAX_PAGES = 6
CSU_PAGES = 0
WHU_PAGES = 4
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
