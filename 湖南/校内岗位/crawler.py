# -*- coding: utf-8 -*-
"""湖南高校校内岗位爬虫入口。

抓取、合并、原子写、单实例锁、备份与页面渲染的实现都在
``<仓库根目录>\\jobkit\\campus.py``，三个省共用一份；本文件只把省份配置传进去。
入口命令保持不变：``python crawler.py --pages 8 --csu-pages 5``。
"""
from __future__ import annotations

import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(BASE_DIR))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from config import (  # noqa: E402
    PROVINCE, TITLE, SUBTITLE, SCHOOLS, MAX_PAGES, CSU_PAGES, WHU_PAGES,
    PAGE_SIZE, DAYS, REQUEST_DELAY, DETAIL_WORKERS, DETAIL_DELAY,
    SCHOOL_WORKERS, REQUEST_TIMEOUT, DETAIL_TTL_DAYS, DETAIL_FRESH_DAYS,
    DETAIL_CACHE, TLS_INSECURE_HOSTS,
)
from jobkit.campus import run_province  # noqa: E402


def main() -> int:
    return run_province(
        base_dir=BASE_DIR,
        province=PROVINCE,
        title=TITLE,
        subtitle=SUBTITLE,
        schools=SCHOOLS,
        max_pages=MAX_PAGES,
        csu_pages=CSU_PAGES,
        whu_pages=WHU_PAGES,
        page_size=PAGE_SIZE,
        days=DAYS,
        request_delay=REQUEST_DELAY,
        detail_workers=DETAIL_WORKERS,
        detail_delay=DETAIL_DELAY,
        school_workers=SCHOOL_WORKERS,
        request_timeout=REQUEST_TIMEOUT,
        detail_ttl_days=DETAIL_TTL_DAYS,
        detail_fresh_days=DETAIL_FRESH_DAYS,
        detail_cache=DETAIL_CACHE,
        insecure_hosts=TLS_INSECURE_HOSTS,
    )


if __name__ == "__main__":
    raise SystemExit(main())
