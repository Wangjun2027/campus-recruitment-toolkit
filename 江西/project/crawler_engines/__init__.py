# -*- coding: utf-8 -*-
"""江西项目实际使用的引擎注册表。

加新平台：在 crawler_engines/ 下新建模块，实现 fetch(school, max_pages) -> list[dict]，
然后在 ENGINES 里注册。引擎只依赖 config 里的一条 dict，不依赖 crawler.py 的其它状态，
便于单独替换和按平台排查。

条目字段（parse_records 认的键）：
  name  企业名/活动名（必填）      ymd   YYYY-MM-DD（推荐，跨年不会错）
  md/tm MM/DD 与 HH:MM（没有 ymd 时用）      loc   地点
  host  主办方（双选会归属用）      box   卡片原文（补时间/地点的兜底）
  href  详情链接（相对或绝对）      kind  「宣讲会」/「双选会」
"""

from .bysjy import fetch_events as fetch_bysjy
from .cailifang import fetch_events as fetch_cailifang
from .jxust import fetch_events as fetch_jxust

ENGINES = {
    "bysjy": {"fetch": fetch_bysjy},
    "cailifang": {"fetch": fetch_cailifang},
    "jxust": {"fetch": fetch_jxust},
}
