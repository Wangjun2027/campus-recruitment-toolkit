# -*- coding: utf-8 -*-
"""jobkit 纯逻辑回归测试：不联网、不读生产数据。

运行：python -m unittest discover -s jobkit/tests -v
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from jobkit.company_index import build
from jobkit.normalize import (
    clean_company, is_valid_job, match_key, parse_salary, short_name, split_list,
)


def make_job(**kwargs) -> dict:
    base = {
        "publish_id": "", "title": "工程师", "salary": "8K-12K/月", "degree": "本科",
        "majors": [], "city": "长沙", "headcount": "2", "descript": "", "require": "",
        "keywords": "", "welfare": "", "category": "", "publish_date": "2026-11-01",
        "end_date": "", "job_url": "https://example.com/job/1",
        "company_raw": "示例科技有限公司", "company_id": "", "company_property": "",
        "company_industry": "", "company_scale": "", "company_logo": "",
        "schools": ["长沙理工大学"], "sources": ["云就业 getjobs"], "kinds": ["校内"],
        "province": "湖南", "salary_min": None, "salary_max": None, "announce_title": "",
    }
    base.update(kwargs)
    return base


class TestParseSalary(unittest.TestCase):
    def test_k_range(self):
        self.assertEqual(parse_salary("8K-12K/月"), (8.0, 12.0))

    def test_plain_yuan_range(self):
        self.assertEqual(parse_salary("5000-7000"), (5.0, 7.0))

    def test_wan_per_year(self):
        low, high = parse_salary("20万/年")
        self.assertAlmostEqual(low, 16.7, places=1)
        self.assertAlmostEqual(high, 16.7, places=1)

    def test_negotiable(self):
        self.assertEqual(parse_salary("面议"), (None, None))

    def test_empty(self):
        self.assertEqual(parse_salary(""), (None, None))

    def test_absurd_value_rejected(self):
        # 999 万/月 明显是脏数据，不参与薪资区间统计
        self.assertEqual(parse_salary("999万/月"), (None, None))


class TestCompanyName(unittest.TestCase):
    def test_strip_noise_tag(self):
        self.assertEqual(clean_company("【国企】中建五局有限公司"), "中建五局有限公司")

    def test_keep_real_bracket_content(self):
        # 括号里是登记名的一部分，不能当标签剥掉
        self.assertIn("特殊普通合伙", clean_company("立信会计师事务所（特殊普通合伙）"))

    def test_unify_parens(self):
        self.assertEqual(match_key("立信(特殊普通合伙)"), match_key("立信（特殊普通合伙）"))

    def test_short_name(self):
        self.assertEqual(short_name("袁记食品集团股份有限公司"), "袁记食品")

    def test_short_name_two_char_kept(self):
        self.assertEqual(short_name("华为技术有限公司"), "华为技术")

    def test_short_name_fallback_when_too_short(self):
        self.assertEqual(short_name("XX公司"), "XX")

    def test_match_key_ignores_spaces(self):
        self.assertEqual(match_key("中国 建筑 集团"), match_key("中国建筑集团"))


class TestValidity(unittest.TestCase):
    def test_normal_job_valid(self):
        self.assertTrue(is_valid_job(make_job())[0])

    def test_empty_title_rejected(self):
        ok, reason = is_valid_job(make_job(title=""))
        self.assertFalse(ok)
        self.assertEqual(reason, "缺岗位名")

    def test_ui_word_rejected(self):
        self.assertFalse(is_valid_job(make_job(title="更多"))[0])

    def test_announcement_as_title_rejected(self):
        # 超过 80 字基本是把整段公告当标题写进岗位表
        long_title = "关于举办2027届毕业生秋季校园招聘活动暨校企对接洽谈会的通知与岗位需求说明" * 3
        self.assertFalse(is_valid_job(make_job(title=long_title))[0])


class TestSplitList(unittest.TestCase):
    def test_string_with_separators(self):
        self.assertEqual(split_list("计算机、自动化;机械"), ["计算机", "自动化", "机械"])

    def test_unlimited(self):
        self.assertEqual(split_list("不限"), ["不限专业"])

    def test_empty(self):
        self.assertEqual(split_list(""), [])


class TestBuild(unittest.TestCase):
    def test_dedupe_by_publish_id_keeps_all_schools(self):
        rows = [
            make_job(publish_id="1001", schools=["长沙理工大学"]),
            make_job(publish_id="1001", schools=["湖南大学"], province="湖南"),
        ]
        index = build(rows)
        self.assertEqual(index["stats"]["unique_jobs"], 1)
        self.assertEqual(index["stats"]["duplicates_merged"], 1)
        job = index["companies"][0]["jobs"][0]
        self.assertEqual(set(job["schools"]), {"长沙理工大学", "湖南大学"})

    def test_fill_fields_from_duplicate(self):
        rows = [
            make_job(publish_id="1001", keywords=""),
            make_job(publish_id="1001", keywords="五险一金 双休"),
        ]
        index = build(rows)
        self.assertEqual(index["companies"][0]["jobs"][0]["keywords"], "五险一金 双休")

    def test_company_grouping_without_id(self):
        rows = [
            make_job(publish_id="1", company_raw="甲科技有限公司"),
            make_job(publish_id="2", company_raw="甲科技有限公司"),
            make_job(publish_id="3", company_raw="乙科技有限公司"),
        ]
        index = build(rows)
        self.assertEqual(index["stats"]["companies"], 2)
        self.assertEqual(index["companies"][0]["job_count"], 2)

    def test_name_backfills_company_id(self):
        """带 company_id 的记录应把同名但不带 id 的记录也拉进同一家公司。"""
        rows = [
            make_job(publish_id="1", company_raw="丙科技有限公司", company_id="9527"),
            make_job(publish_id="2", company_raw="丙科技有限公司", company_id=""),
        ]
        index = build(rows)
        self.assertEqual(index["stats"]["companies"], 1)
        self.assertEqual(index["companies"][0]["company_id"], "9527")
        self.assertEqual(index["companies"][0]["job_count"], 2)

    def test_company_meta_aggregated(self):
        rows = [
            make_job(publish_id="1", company_raw="丙科技有限公司", company_id="9527",
                     company_property="国有企业", company_industry="建筑业",
                     company_scale="150-500人"),
            make_job(publish_id="2", company_raw="丙科技有限公司", company_id="9527",
                     company_property="国有企业", company_industry="建筑业", company_scale=""),
        ]
        company = build(rows)["companies"][0]
        self.assertEqual(company["name"], "丙科技有限公司")
        self.assertEqual(company["property"], "国有企业")
        self.assertEqual(company["industry"], "建筑业")
        self.assertEqual(company["scale"], "150-500人")
        self.assertEqual(company["short"], "丙科技")

    def test_signature_dedupe_without_publish_id(self):
        rows = [
            make_job(publish_id="", title="施工员", city="长沙", salary="8K-12K/月"),
            make_job(publish_id="", title="施工员", city="长沙", salary="8K-12K/月",
                     schools=["湖南大学"]),
        ]
        index = build(rows)
        self.assertEqual(index["stats"]["unique_jobs"], 1)

    def test_different_jobs_not_merged(self):
        rows = [
            make_job(publish_id="1", title="施工员"),
            make_job(publish_id="2", title="预算员"),
        ]
        self.assertEqual(build(rows)["stats"]["unique_jobs"], 2)

    def test_invalid_records_dropped(self):
        rows = [make_job(publish_id="1"), make_job(publish_id="2", title="更多")]
        index = build(rows)
        self.assertEqual(index["stats"]["unique_jobs"], 1)
        self.assertEqual(index["stats"]["dropped_total"], 1)

    def test_coverage_stats_present(self):
        stats = build([make_job(publish_id="1")])["stats"]
        self.assertIn("salary", stats["job_coverage"])
        self.assertIn("property", stats["company_coverage"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
