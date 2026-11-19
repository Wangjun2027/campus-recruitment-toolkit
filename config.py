# -*- coding: utf-8 -*-
"""湖北高校校内岗位配置。

只列“岗位接口可匿名读取”的来源；不读取宣讲会/双选会 data.json。
武汉大学招聘信息接口可展开到结构化职位（职位名称/学历/专业/人数/薪资/地点/职责）。
华中科技大学只有公告正文，没有结构化职位表，未纳入默认配置，避免把公告当岗位。
"""

PROVINCE = "湖北"
TITLE = "湖北高校校内岗位"
SUBTITLE = "学校就业网岗位接口独立抓取，不依赖宣讲会/双选会爬虫"

MAX_PAGES = 6
CSU_PAGES = 0
WHU_PAGES = 4
PAGE_SIZE = 100
DAYS = 365
REQUEST_DELAY = 0.35

SCHOOLS = [
    {"name": "武汉大学", "base": "https://xsjy.whu.edu.cn", "provider": "whu"},

    # 云就业岗位模块当前返回空；保留配置，接口有岗位后即可自动接入
    {"name": "中国地质大学(武汉)", "base": "https://cug.bysjy.com.cn", "provider": "bysjy"},
]
