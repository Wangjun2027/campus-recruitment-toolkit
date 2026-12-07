# -*- coding: utf-8 -*-
"""湖北项目实际使用的引擎注册表。

加新平台：在 crawler_engines/ 下新建模块，实现 extract(page) / next(page)，
然后在 ENGINES 里注册。引擎只依赖 Playwright Page，不依赖本项目其它模块，
便于单独替换和按平台排查。
"""

from .bysjy import make_bysjy_engine
from .cailifang import engine_cailifang_extract, engine_cailifang_next
from .hust import engine_hust_extract, engine_hust_next
from .whu import make_whu_engine
from .whut import engine_whut_extract
from .zuel import engine_zuel_extract

ENGINES = {
    "bysjy": make_bysjy_engine("career"),
    "bysjy_jobfair": make_bysjy_engine("jobfair"),
    "cailifang": {"extract": engine_cailifang_extract, "next": engine_cailifang_next},
    "whu": make_whu_engine("recruitmentFair/ajax_frontRecruitfair"),
    "whu_jobfair": make_whu_engine("bilateralchosefair/ajax_frontBilateralchosefair"),
    "hust": {"extract": engine_hust_extract, "next": engine_hust_next},
    "whut": {"extract": engine_whut_extract, "next": lambda page: False},
    "zuel": {"extract": engine_zuel_extract, "next": lambda page: False},
}
