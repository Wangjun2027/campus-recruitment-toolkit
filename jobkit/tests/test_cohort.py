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
    cohort_of, cohort_window, cutoff_of, in_cohort, parse_date, recruit_cohort_of,
    window_days,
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


class TestRecruitCohort(unittest.TestCase):
    """招聘届别：标题/正文/岗位写明优先，未写按发布日期兜底。"""

    def check(self, title="", body="", extra="", label="", basis="", conflict=False,
              published=""):
        got = recruit_cohort_of(title, body, extra, current="2027届", published=published)
        self.assertEqual(got["recruit_cohort"], label, (title, body))
        self.assertEqual(got["cohort_basis"], basis, (title, body))
        self.assertEqual(got["cohort_conflict"], conflict, (title, body))

    def test_title_current(self):
        self.check(title="某某公司2027届校园招聘", label="2027届", basis="标题")

    def test_short_year(self):
        self.check(title="27届管培生", label="2027届", basis="标题")

    def test_body_only(self):
        self.check(title="某某公司", body="面向2027届毕业生", label="2027届", basis="正文")

    def test_other_year(self):
        self.check(title="某某公司2026届补录", label="2026届", basis="标题")
        self.check(title="某某公司2025届校园招聘", label="2025届", basis="标题")

    def test_social(self):
        self.check(title="某某公司社会招聘", label="社招/不限", basis="标题")
        self.check(title="某某公司", body="应往届不限", label="社招/不限", basis="正文")

    def test_unknown_uses_publish_date(self):
        self.check(title="某某公司", body="2026年11月发布",
                   label="2026届", basis="发布日期", published="2026-05-31")
        self.check(title="某某公司", body="2026年11月发布",
                   label="2027届", basis="发布日期", published="2026-11-18")

    def test_unknown_without_date_uses_current(self):
        self.check(title="某某公司", body="2026年11月发布",
                   label="2027届", basis="当前届别")

    def test_conflict_in_title_and_body(self):
        self.check(title="2027届校园招聘", body="也欢迎2026届投递",
                   label="2027届", basis="标题", conflict=True)

    def test_current_plus_other_in_body_is_conflict(self):
        self.check(title="某某公司", body="2027届，同时补录2026届",
                   label="2027届", basis="正文", conflict=True)

    def test_jobs_text(self):
        self.check(title="某某公司", extra="2027届研发工程师", label="2027届", basis="岗位")


if __name__ == "__main__":
    unittest.main(verbosity=2)
