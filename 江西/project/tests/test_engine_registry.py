# -*- coding: utf-8 -*-
"""引擎注册表与配置的契约测试。

目的：新增/删除引擎时，不会出现 config 指向不存在的引擎，或引擎字典缺 fetch。
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import SCHOOLS
from crawler_engines import ENGINES


class TestEngineRegistry(unittest.TestCase):
    # 江西项目当前用到三个引擎：云就业（bysjy）+ 江西理工自建站（jxust）+ 省平台子站（cailifang）；新增平台时同步改这里。
    EXPECTED = {"bysjy", "jxust", "cailifang"}

    def test_registry_is_exactly_jiangxi_engines(self):
        self.assertEqual(set(ENGINES), self.EXPECTED)

    def test_every_config_source_has_engine(self):
        for school in SCHOOLS:
            self.assertIn(school["engine"], ENGINES, school["name"])

    def test_every_engine_has_fetch(self):
        for name, engine in ENGINES.items():
            self.assertTrue(callable(engine.get("fetch")), name)


if __name__ == "__main__":
    unittest.main()
