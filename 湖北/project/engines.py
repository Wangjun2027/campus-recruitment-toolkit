# -*- coding: utf-8 -*-
"""兼容入口：湖北引擎已拆分到 crawler_engines/。

保留本文件是为了让 crawler.py / detector.py 继续使用 `from engines import ENGINES`，
同时把平台实现从单文件里拆开，新增平台不再改这个文件。
"""

from crawler_engines import ENGINES

__all__ = ["ENGINES"]
