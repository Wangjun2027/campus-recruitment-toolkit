# -*- coding: utf-8 -*-
"""引擎注册表与配置的契约测试。

目的：新增/删除引擎时，不会出现 config 指向不存在的引擎，或引擎字典缺 extract/next。
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import SCHOOLS
from crawler_engines import ENGINES


class TestEngineRegistry(unittest.TestCase):
    # 湖北项目只注册实际使用的引擎；删掉湖南专属引擎后，这个集合应保持稳定。
    EXPECTED = {
        "bysjy", "bysjy_jobfair", "cailifang", "whu", "whu_jobfair",
        "hust", "whut", "zuel",
    }

    def test_registry_is_exactly_hubei_engines(self):
        self.assertEqual(set(ENGINES), self.EXPECTED)

    def test_every_config_source_has_engine(self):
        for school in SCHOOLS:
            self.assertIn(school["engine"], ENGINES, school["name"])

    def test_every_engine_has_extract_and_next(self):
        for name, engine in ENGINES.items():
            self.assertTrue(callable(engine.get("extract")), name)
            self.assertTrue(callable(engine.get("next")), name)


if __name__ == "__main__":
    unittest.main()
