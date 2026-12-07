# -*- coding: utf-8 -*-
"""截止日期过滤回归测试：固定日期，不依赖当天。"""
from __future__ import annotations

import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from jobkit.expiry import drop_expired, is_expired, parse_deadline  # noqa: E402


class TestParseDeadline(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_deadline("2026-11-10"), date(2026, 11, 10))
        self.assertEqual(parse_deadline("2026/11/10"), date(2026, 11, 10))
        self.assertEqual(parse_deadline("2026年11月10日"), date(2026, 11, 10))
        self.assertEqual(parse_deadline("2027.01.19 23:59"), date(2027, 1, 19))

    def test_empty_or_bad(self):
        for value in ("", None, "长期有效", "截止日期见正文", "2026-02-30", "2026-13-01"):
            self.assertIsNone(parse_deadline(value), value)


class TestIsExpired(unittest.TestCase):
    def test_past_is_expired(self):
        self.assertTrue(is_expired({"expired": "2026-11-10"}, date(2026, 11, 19)))

    def test_today_and_future_are_kept(self):
        self.assertFalse(is_expired({"expired": "2026-11-19"}, date(2026, 11, 19)))
        self.assertFalse(is_expired({"expired": "2026-11-20"}, date(2026, 11, 19)))
        self.assertFalse(is_expired({"expired": "2027-11-10"}, date(2026, 11, 19)))

    def test_missing_or_bad_is_kept(self):
        for value in ("", None, "长期有效", "2026-02-30"):
            self.assertFalse(is_expired({"expired": value}, date(2026, 11, 19)), value)


class TestDropExpired(unittest.TestCase):
    def test_drop_only_explicit_past(self):
        rows = [
            {"title": "已过期", "expired": "2026-11-10"},
            {"title": "今天截止", "expired": "2026-11-19"},
            {"title": "未写截止"},
            {"title": "未来截止", "expired": "2027-01-19"},
            {"title": "写错日期", "expired": "2026-02-30"},
        ]
        kept, dropped = drop_expired(rows, date(2026, 11, 19))
        self.assertEqual(dropped, 1)
        self.assertEqual([r["title"] for r in kept],
                         ["今天截止", "未写截止", "未来截止", "写错日期"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
