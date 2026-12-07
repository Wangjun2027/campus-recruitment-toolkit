# -*- coding: utf-8 -*-
"""非校内爬虫的纯逻辑回归测试：不联网、不读生产数据。

这个目录原先没有任何测试（1947 非空行、68 个顶层函数全靠人工回归），
本文件先覆盖两块最容易被改坏、且改坏后最不容易被发现的规则：

1. 企业名清洗 / 主体推断（``company.py``，规则与 ``简历工作台/app/textnorm.py`` 同源）；
2. 公告与岗位去重、届别标注、旧数据读取的失败语义（``crawl.py``）。
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CRAWLER_DIR = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(CRAWLER_DIR))
for path in (CRAWLER_DIR, ROOT):
    if path not in sys.path:
        sys.path.insert(0, path)

import company  # noqa: E402
import crawl  # noqa: E402


class TestCleanCompany(unittest.TestCase):
    def test_strips_quoted_slogan(self):
        self.assertEqual(
            company.clean_company("“青春有诺，磷动未来”昆明川金诺化工股份有限公司"),
            "昆明川金诺化工股份有限公司")

    def test_strips_recruit_tail(self):
        self.assertEqual(
            company.clean_company("东风康明斯发动机有限公司2027届校园招聘"),
            "东风康明斯发动机有限公司")

    def test_strips_tag_and_label(self):
        self.assertEqual(
            company.clean_company("【国企】中国建筑第八工程局有限公司2027届校园招聘"),
            "中国建筑第八工程局有限公司")
        self.assertEqual(
            company.clean_company("（上市）宁德时代新能源科技股份有限公司 秋招"),
            "宁德时代新能源科技股份有限公司")

    def test_drops_school_side_of_ampersand(self):
        self.assertEqual(
            company.clean_company("东风汽车集团股份有限公司&武汉理工大学",
                                  school="武汉理工大学"),
            "东风汽车集团股份有限公司")

    def test_keeps_short_name_untouched(self):
        self.assertEqual(company.clean_company("腾讯"), "腾讯")

    def test_empty_input_returns_empty(self):
        self.assertEqual(company.clean_company(""), "")
        self.assertEqual(company.clean_company(None), "")

    def test_never_returns_blank_for_non_blank_input(self):
        # 兜底契约：清洗失败也要给回原文，调用方不会拿到空公司名
        raw = "……"
        self.assertEqual(company.clean_company(raw), raw)


class TestInferCompanyFromTitle(unittest.TestCase):
    def test_company_with_legal_suffix(self):
        self.assertEqual(
            company.infer_company_from_title("东风康明斯发动机有限公司2027届校园招聘"),
            "东风康明斯发动机有限公司")

    def test_fair_notice_returns_empty(self):
        self.assertEqual(company.infer_company_from_title("2027届秋季双选会"), "")

    def test_bare_recruit_title_returns_empty(self):
        self.assertEqual(company.infer_company_from_title("2027届校园招聘"), "")

    def test_empty_title_returns_empty(self):
        self.assertEqual(company.infer_company_from_title(""), "")


class TestFairNotice(unittest.TestCase):
    def test_activity_titles_detected(self):
        for title in ("2027届毕业生秋季供需见面会邀请函",
                      "千企百校行 武汉站",
                      "2027届“百万英才”专场招聘会--武汉大学站"):
            self.assertTrue(company.is_fair_notice({"title": title}), title)

    def test_job_title_also_scanned(self):
        ev = {"title": "某单位招聘", "jobs": [{"title": "云端招聘会（湖北站）"}]}
        self.assertTrue(company.is_fair_notice(ev))

    def test_normal_notice_not_flagged(self):
        ev = {"title": "中国银行湖北省分行2027年校园招聘",
              "jobs": [{"title": "柜员"}]}
        self.assertFalse(company.is_fair_notice(ev))

    def test_none_safe(self):
        self.assertFalse(company.is_fair_notice(None))


class TestTextnormContract(unittest.TestCase):
    """爬虫与工作台两份企业名清洗必须给出相同结果（同源规则，防止单侧漂移）。"""

    TITLES = (
        "昆明川金诺化工股份有限公司",
        "“青春有诺，磷动未来”昆明川金诺化工股份有限公司",
        "【国企】中国建筑第八工程局有限公司2027届校园招聘",
        "（上市）宁德时代新能源科技股份有限公司 秋招",
        "宣讲会·三一集团有限公司",
        "2027届 比亚迪股份有限公司 校园招聘",
        "华为技术有限公司|2027届校招",
        "中国移动通信集团湖北有限公司—2027校园招聘",
        "腾讯",
        "2027届校园招聘",
        "中国银行湖北省分行2027年校园招聘",
        "武汉市第一医院2027届招聘公告",
        "中铁十一局集团有限公司（武汉）",
        "三峡集团 2027 校园招聘 武汉专场",
        "国家电网有限公司华中分部",
        "湖北工业大学",
    )

    def test_same_result_as_workbench(self):
        path = os.path.join(ROOT, "简历工作台", "app", "textnorm.py")
        if not os.path.exists(path):
            self.skipTest("简历工作台不在同一工作区，跳过跨项目契约检查")
        spec = importlib.util.spec_from_file_location("_wb_textnorm_contract", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for title in self.TITLES:
            self.assertEqual(mod.clean_company(title), company.clean_company(title), title)


def _event(**kw):
    ev = {"school": "华中科技大学", "company": "某股份有限公司",
          "title": "某公司2027届校园招聘",
          "date": "2026-11-19", "body": "", "jobs": []}
    ev.update(kw)
    return ev


def _job(**kw):
    job = {"title": "工艺工程师", "company": "某股份有限公司", "salary": "10k",
           "city": "武汉", "descript": "", "require": "", "majors": [],
           "headcount": "", "degree": ""}
    job.update(kw)
    return job


class TestSplitMajors(unittest.TestCase):
    def test_splits_and_dedupes(self):
        self.assertEqual(crawl.split_majors("计算机、软件，电子/通信|数学;计算机"),
                         ["计算机", "软件", "电子", "通信", "数学"])

    def test_empty(self):
        self.assertEqual(crawl.split_majors(""), [])
        self.assertEqual(crawl.split_majors(None), [])


class TestJobKey(unittest.TestCase):
    def test_normalises_whitespace_and_case(self):
        a = crawl._job_key(_event(company="某 股份 有限公司"), _job(title="工艺 工程师"))
        b = crawl._job_key(_event(company="某股份有限公司"), _job(title="工艺工程师"))
        self.assertEqual(a, b)

    def test_none_when_company_missing(self):
        self.assertIsNone(crawl._job_key(_event(company=""), _job()))

    def test_inferred_company_treated_as_missing(self):
        ev = _event(company="某股份有限公司", company_inferred=True)
        self.assertIsNone(crawl._job_key(ev, _job()))


class TestDedupeRows(unittest.TestCase):
    def test_same_title_and_date_merged_across_schools(self):
        rows = [
            _event(school="华中科技大学", jobs=[_job()]),
            _event(school="武汉大学", jobs=[_job()]),
        ]
        merged = crawl.dedupe_rows(rows)
        self.assertEqual(len(merged), 1)
        self.assertEqual(sorted(merged[0]["schools"]), ["华中科技大学", "武汉大学"])
        # 字段完全相同的岗位副本只留一份
        self.assertEqual(len(merged[0]["jobs"]), 1)

    def test_union_keeps_diff_detail_copies(self):
        # 设计如此：详情不同的两份都保留，交给 dedupe_jobs 再按岗位键择优
        rows = [
            _event(school="华中科技大学", jobs=[_job()]),
            _event(school="武汉大学", jobs=[_job(descript="岗位职责：做A")]),
        ]
        merged = crawl.dedupe_rows(rows)
        self.assertEqual(len(merged), 1)
        self.assertEqual(len(merged[0]["jobs"]), 2)

    def test_untitled_rows_kept(self):
        rows = [_event(title=""), _event(title="", school="武汉大学")]
        merged = crawl.dedupe_rows(rows)
        self.assertEqual(len(merged), 2)


class TestDedupeJobs(unittest.TestCase):
    def test_keeps_richest_copy_and_merges_schools(self):
        poor = _event(school="华中科技大学", jobs=[_job(descript="")])
        rich = _event(school="武汉大学", jobs=[_job(descript="岗位职责：很长的正文")])
        out = crawl.dedupe_jobs([poor, rich])
        self.assertEqual(len(out), 1)
        self.assertIn("岗位职责：很长的正文", out[0]["jobs"][0]["descript"])
        self.assertEqual(sorted(out[0]["schools"]), ["华中科技大学", "武汉大学"])

    def test_event_without_company_is_not_merged(self):
        a = _event(school="华中科技大学", company="",
                   jobs=[_job(company="", title="岗位A")])
        b = _event(school="武汉大学", company="",
                   jobs=[_job(company="", title="岗位A")])
        out = crawl.dedupe_jobs([a, b])
        self.assertEqual(len(out), 2)


class TestCohortAnnotation(unittest.TestCase):
    def test_title_year_wins(self):
        rows = crawl.annotate_recruit_cohort(
            [_event(title="某公司2027届校园招聘", date="2026-11-19")], current="2027届")
        self.assertEqual(rows[0]["recruit_cohort"], "2027届")
        self.assertEqual(rows[0]["cohort_basis"], "标题")

    def test_falls_back_to_publish_date(self):
        rows = crawl.annotate_recruit_cohort(
            [_event(title="某公司招聘公告", body="", date="2026-11-19")], current="2027届")
        self.assertIn("recruit_cohort", rows[0])
        self.assertEqual(rows[0]["cohort_basis"], "发布日期")


class TestLoadPayload(unittest.TestCase):
    def test_missing_file_returns_empty_dict(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(crawl.load_payload(os.path.join(d, "jobs.json")), {})

    def test_corrupt_file_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "jobs.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("{半截")
            with self.assertRaises(crawl.CrawlError):
                crawl.load_payload(path)

    def test_non_dict_payload_returns_empty_dict(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "jobs.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump([1, 2, 3], fh)
            self.assertEqual(crawl.load_payload(path), {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
