# -*- coding: utf-8 -*-
"""岗位库共享库：字段归一、公司—岗位两级索引、静态页渲染。

被三个省的校内岗位爬虫共用，也供简历工作台读取。改这里，三边同时生效。
"""
from .company_index import build, SCHEMA_VERSION
from .normalize import clean_company, clean_text, parse_salary, short_name
from .sources import PROVINCES, SOURCES, load_all

__all__ = [
    "build", "SCHEMA_VERSION", "load_all", "PROVINCES", "SOURCES",
    "clean_company", "clean_text", "parse_salary", "short_name",
]
