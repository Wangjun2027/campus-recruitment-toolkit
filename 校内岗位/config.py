# -*- coding: utf-8 -*-
"""湖南高校校内岗位配置。

只列“岗位接口可直接匿名读取”的学校；本文件与宣讲会/双选会爬虫无关，
不读取 data.json、jobs_history.json，也不依赖任何场次时间地点。
"""

PROVINCE = "湖南"
TITLE = "湖南高校校内岗位"
SUBTITLE = "学校就业网岗位接口独立抓取，不依赖宣讲会/双选会爬虫"

# 每校最多翻多少页；bysjy 每页 100 条，CSU 每页 20 条。
MAX_PAGES = 8
CSU_PAGES = 5
PAGE_SIZE = 100
DAYS = 365
REQUEST_DELAY = 0.35

SCHOOLS = [
    # ---------- 云就业平台（/module/getjobs 匿名 JSON） ----------
    {"name": "长沙理工大学", "base": "https://csust.bysjy.com.cn", "provider": "bysjy"},
    {"name": "湘潭大学", "base": "https://xtdxjy.bysjy.com.cn", "provider": "bysjy"},
    {"name": "湖南农业大学", "base": "https://jy.hunau.edu.cn", "provider": "bysjy"},
    {"name": "中南林业科技大学", "base": "https://jy.csuft.edu.cn", "provider": "bysjy"},
    {"name": "湖南大学", "base": "https://scc.hnu.edu.cn", "provider": "bysjy"},
    {"name": "湖南科技大学", "base": "https://jy.hnust.edu.cn", "provider": "bysjy"},
    {"name": "湖南师范大学", "base": "https://hnsf.bysjy.com.cn", "provider": "bysjy"},
    {"name": "湖南工业大学", "base": "https://hngydx.bysjy.com.cn", "provider": "bysjy"},
    {"name": "湖南第一师范学院", "base": "https://hndysf.bibibi.net", "provider": "bysjy"},
    {"name": "湖南中医药大学", "base": "https://jiuye.hnucm.edu.cn", "provider": "bysjy"},

    # ---------- 中南大学独立站 /job/search ----------
    {"name": "中南大学", "base": "https://career.csu.edu.cn", "provider": "csu"},
]
