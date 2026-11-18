# -*- coding: utf-8 -*-
"""届别规则回归测试：固定日期，不依赖当天日期。

运行：python -m unittest discover -s jobkit/tests -v
"""
from __future__ import annotations

import os
import sys
import unittest
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from jobkit.cohort import (  # noqa: E402
    cohort_of, cohort_window, cutoff_of, in_cohort, parse_date, window_days,
)


class TestCohortWindow(unittest.TestCase):
    def test_fixed_dates(self):
        """任务清单 1.10 验收里列出的五个日期，全部要对上。"""
        cases = {
            "2026-05-31": ("2026届", "2025-06-01", "2026-06-01"),
            "2026-06-01": ("2027届", "2026-06-01", "2027-06-01"),
            "2026-11-18": ("2027届", "2026-06-01", "2027-06-01"),
            "2027-07-01": ("2028届", "2027-06-01", "2028-06-01"),
            "2028-01-15": ("2028届", "2027-06-01", "2028-06-01"),
        }
        for text, (cohort, start, end) in cases.items():
            begin, finish, name = cohort_window(text)
            self.assertEqual((name, begin.isoformat(), finish.isoformat()),
                             (cohort, start, end), text)
            self.assertEqual(cohort_of(text), cohort, text)
            self.assertEqual(cutoff_of(text), start, text)

    def test_accepts_date_and_datetime(self):
        self.assertEqual(cohort_window(date(2026, 5, 31))[2], "2026届")
        self.assertEqual(cohort_window(datetime(2026, 6, 1, 8, 30))[2], "2027届")

    def test_window_days(self):
        self.assertEqual(window_days("2026-11-18"), 365)   # 2026-06-01 ~ 2027-06-01
        self.assertEqual(window_days("2028-01-15"), 366)   # 含 2028-02-29

    def test_slashed_and_chinese_dates(self):
        self.assertEqual(cohort_of("2026/05/31"), "2026届")
        self.assertEqual(cohort_of("2026年6月1日"), "2027届")
        self.assertEqual(cohort_of("2026-11-18 10:22:33"), "2027届")

    def test_invalid_input_is_empty(self):
        for value in ("", None, "不是日期", "2026-02-30", "2026-13-01"):
            self.assertEqual(cohort_of(value), "", value)
            self.assertIsNone(parse_date(value), value)

    def test_in_cohort_boundaries(self):
        self.assertTrue(in_cohort("2026-06-01", "2026-11-18"))
        self.assertTrue(in_cohort("2027-05-31", "2026-11-18"))
        self.assertFalse(in_cohort("2026-05-31", "2026-11-18"))
        self.assertFalse(in_cohort("2027-06-01", "2026-11-18"))
        self.assertFalse(in_cohort("", "2026-11-18"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
