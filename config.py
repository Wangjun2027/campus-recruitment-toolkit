# -*- coding: utf-8 -*-
"""江西高校校内岗位配置。

只列“岗位接口可匿名读取”的学校；不读取宣讲会/双选会 data.json。
才立方省平台子站（华东交通/南昌航空/景德镇陶瓷）的 /job/search 目前要求登录，
未纳入匿名抓取。
"""

PROVINCE = "江西"
TITLE = "江西高校校内岗位"
SUBTITLE = "学校就业网岗位接口独立抓取，不依赖宣讲会/双选会爬虫"

MAX_PAGES = 6
CSU_PAGES = 0
PAGE_SIZE = 100
DAYS = 365
REQUEST_DELAY = 0.35

SCHOOLS = [
    {"name": "南昌大学", "base": "https://ncdx.bysjy.com.cn", "provider": "bysjy"},
    {"name": "江西农业大学", "base": "https://jxau.bysjy.com.cn", "provider": "bysjy"},
    {"name": "江西中医药大学", "base": "http://zsjyc.jxutcm.edu.cn", "provider": "bysjy"},
    {"name": "江西师范大学", "base": "https://jxsf.bysjy.com.cn", "provider": "bysjy"},
    {"name": "江西财经大学", "base": "http://career.jxufe.edu.cn", "provider": "bysjy"},
    {"name": "东华理工大学", "base": "https://ecut.bysjy.com.cn", "provider": "bysjy"},
]
