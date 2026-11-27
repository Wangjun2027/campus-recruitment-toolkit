# -*- coding: utf-8 -*-
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import crawl_online_jx as online  # noqa: E402


CARD_HTML = (
    '<a href="https://example.com/company/view/id/1">测试公司</a>'
    '<div class="name"><a href="https://example.com/job/view/id/2" title="测试岗位">测试岗位</a>'
    '<span>2026-11-20</span></div>'
    '<div class="salary"><p>7000-8000</p><ul><li>长沙市</li><li>全职</li><li>本科</li></ul></div>'
)


class OnlineRegressionTest(unittest.TestCase):
    def test_page_limit_is_recorded_as_partial_failure(self):
        failed = []
        with patch.object(online, "MAX_PAGES", 1), \
                patch.object(online, "fetch", return_value="compressed"), \
                patch.object(online, "decode", return_value=CARD_HTML):
            rows, pages = online.school_jobs("测试大学", "test", "2026-11-01", failed)
        self.assertEqual(pages, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["jobs"][0]["title"], "测试岗位")
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["stage"], "列表")
        self.assertIn("可能未抓全", failed[0]["error"])


if __name__ == "__main__":
    unittest.main()
