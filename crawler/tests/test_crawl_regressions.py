# -*- coding: utf-8 -*-
"""联网复现确认的抓取缺陷回归：404 重试、列表失败记账、详情失败保留公告。"""
import json
import os
import sys
import unittest
import urllib.error
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import crawl  # noqa: E402


LIST_HTML = (
    '<ul class="infoList"><li>'
    '<a href="/campus/view/id/123">测试公司招聘公告</a>'
    '<span>2026-11-20</span></li></ul>'
)


def http_404(url):
    return urllib.error.HTTPError(url, 404, "Not Found", {}, None)


class _Response:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return b"ok"


class CrawlRegressionTest(unittest.TestCase):
    def setUp(self):
        self.src = {"school": "测试大学", "kind": "cailifang", "base": "https://test.example"}

    def test_transient_404_uses_available_third_attempt(self):
        with patch("crawl._gate", lambda url: None), \
                patch("crawl._cool", lambda host, seconds: None), \
                patch("crawl.time.sleep", lambda seconds: None), \
                patch("crawl.urllib.request.urlopen") as urlopen:
            urlopen.side_effect = [
                http_404("https://test.example/detail"),
                http_404("https://test.example/detail"),
                _Response(),
            ]
            self.assertEqual(
                crawl.fetch("https://test.example/detail", retry_404=True, quick_404=True),
                "ok",
            )
            self.assertEqual(urlopen.call_count, 3)

    def test_later_list_page_failure_is_recorded(self):
        def fake_fetch(url, **kwargs):
            if url.endswith("/campus"):
                return LIST_HTML
            if url.endswith("/campus?page=2"):
                raise http_404(url)
            return "<html><body>正文</body></html>"

        failed = []
        with patch("crawl.fetch", side_effect=fake_fetch):
            rows = crawl.crawl_school(self.src, "2026-11-01", 2, failed)
        self.assertEqual(len(rows), 1)
        self.assertTrue(any(
            f["stage"] == "列表" and f["target"].endswith("/campus?page=2")
            for f in failed
        ), failed)

    def test_detail_failure_keeps_new_listing_record(self):
        def fake_fetch(url, **kwargs):
            if url.endswith("/campus"):
                return LIST_HTML
            raise http_404(url)

        failed = []
        with patch("crawl.fetch", side_effect=fake_fetch):
            rows = crawl.crawl_school(self.src, "2026-11-01", 1, failed)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "测试公司招聘公告")
        self.assertEqual(rows[0]["date"], "2026-11-20")
        self.assertEqual(rows[0]["url"], "https://test.example/campus/view/id/123")
        self.assertEqual(rows[0]["jobs"], [])
        self.assertEqual(rows[0]["body"], "")
        self.assertTrue(any(f["stage"] == "详情" for f in failed), failed)
    def test_cailifang_absolute_subsite_job_link_is_parsed(self):
        href = ("https://jxdxsjy.jx.edu.cn/jci/job/view/id/232173/"
                "from_type/4/from_id/987270")
        html = '''<h5>职位列表</h5><table><tbody><tr>
            <td>01</td><td><div class="info-text">
              <a target="_blank" class="text-primary" title="校园大使" href="''' + href + '''">校园大使</a>
              <ul><li class="text-warning"><b>4000-6000</b></li>
              <li>江西省南昌市市辖区</li><li>实习</li><li>本科</li></ul>
            </div></td><td><div title="教育学类"><span>教育学类</span></div></td>
            <td><a href="javascript:;">投递简历</a></td></tr></tbody></table>'''
        jobs = crawl.parse_cailifang_jobs(
            html, "https://jxdxsjy.jx.edu.cn/jci/campus/view/id/987270")
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["title"], "校园大使")
        self.assertEqual(jobs[0]["salary"], "4000-6000")
        self.assertEqual(jobs[0]["degree"], "本科")
        self.assertEqual(jobs[0]["majors"], ["教育学类"])
        self.assertEqual(jobs[0]["job_url"], href)

    def test_bysjy_platform_empty_page_is_not_treated_as_complete(self):
        row = {
            "publish_id": 123, "publish_time": "2026-11-20",
            "job_name": "运输组织岗", "company_name": "测试公司",
        }

        def fake_get_json(url, **kwargs):
            if "start=11&" in url:
                return []
            return [dict(row) for _ in range(50)]

        failed = []
        with patch("crawl.get_json", side_effect=fake_get_json):
            rows = crawl.crawl_bysjy(self.src, "2026-11-01", 20, failed)
        self.assertEqual(len(rows), 500)
        self.assertTrue(any(
            f["stage"] == "列表" and "匿名分页" in f["error"]
            for f in failed
        ), failed)

    def test_bysjy_detail_enriches_existing_list_record(self):
        row = crawl.bysjy_record("https://test.example", {
            "publish_id": 123,
            "publish_time": "2026-11-20",
            "job_name": "运输组织岗",
            "company_name": "测试公司",
        })
        payload = {"job": {
            "job_descript": "<p>负责运输组织。</p>",
            "job_require": "<p>本科及以上。</p>",
            "about_major": "交通运输",
        }}
        with patch("crawl.fetch", return_value="window.PAGE_DATA = " + json.dumps(payload, ensure_ascii=False) + ";"):
            rows = crawl.enrich_bysjy_details(self.src, [row], [])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["company"], "测试公司")
        self.assertEqual(rows[0]["jobs"][0]["descript"], "负责运输组织。")
        self.assertEqual(rows[0]["jobs"][0]["require"], "本科及以上。")
        self.assertEqual(rows[0]["jobs"][0]["majors"], ["交通运输"])
        self.assertIn("岗位职责", rows[0]["body"])


if __name__ == "__main__":
    unittest.main()
