# -*- coding: utf-8 -*-
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from jobkit.bysjy_detail import (  # noqa: E402
    load_job_detail, parse_job_detail, parse_legacy_job_payload,
)


class BysjyDetailTest(unittest.TestCase):
    def test_page_data_job_fields(self):
        payload = {
            "params": {"ignored": True},
            "job": {
                "job_descript": "<p>负责交通运输组织；</p><p>完成数据分析。</p>",
                "job_require": "<p>本科及以上，熟悉&nbsp;Python。</p>",
                "intro_apply": "<p>官网投递</p>",
                "job_other": "<p>五险一金</p>",
                "about_major": "交通运输，物流工程",
                "category": "其他",
                "welfare": "五险一金",
                "keywords": "弹性工作",
            },
        }
        html = "window.PAGE_DATA = " + json.dumps(payload, ensure_ascii=False) + ";\nwindow.PAGE_THEME={};"
        detail = parse_job_detail(html)
        self.assertEqual(detail["descript"], "负责交通运输组织；\n完成数据分析。")
        self.assertEqual(detail["require"], "本科及以上，熟悉 Python。")
        self.assertIn("投递说明：\n官网投递", detail["body"])
        self.assertIn("其他描述：\n五险一金", detail["body"])
        self.assertEqual(detail["about_major"], "交通运输，物流工程")

    def test_missing_page_data_is_explicit_error(self):
        with self.assertRaisesRegex(ValueError, "PAGE_DATA"):
            parse_job_detail("<html>页面已失效</html>")

    def test_maintenance_page_has_explicit_error(self):
        with self.assertRaisesRegex(ValueError, "停机维护"):
            parse_job_detail("<title>网站出错啦...</title><script>var tip = '停机维护中';</script>")

    def test_missing_job_is_explicit_error(self):
        with self.assertRaisesRegex(ValueError, "PAGE_DATA.job"):
            parse_job_detail("window.PAGE_DATA = {};")

    def test_legacy_json_fields(self):
        detail = parse_legacy_job_payload({"code": 1, "data": {
            "job_descript": "<p>组织教学</p>",
            "job_require": "<p>本科及以上</p>",
            "about_major": "教育学",
        }})
        self.assertEqual(detail["descript"], "组织教学")
        self.assertEqual(detail["require"], "本科及以上")
        self.assertEqual(detail["about_major"], "教育学")
        with self.assertRaisesRegex(ValueError, "code=0"):
            parse_legacy_job_payload({"code": 0, "data": None})

    def test_legacy_template_fallback_is_cached_per_host(self):
        html_calls, json_calls = [], []
        template = '<script>var G_MODULES = [[\'jsDir/detail\', \'job\']];</script>' \
                   '<script type="text/template" id="tmpl_details"></script>'

        def fetch_html(url):
            html_calls.append(url)
            return template

        def fetch_json(url):
            json_calls.append(url)
            return {"code": 1, "data": {
                "job_descript": "职责", "job_require": "要求",
            }}

        legacy_hosts = set()
        first = load_job_detail("https://hnsf.example/detail/job?id=101",
                                fetch_html, fetch_json, legacy_hosts)
        second = load_job_detail("https://hnsf.example/detail/job?id=102",
                                 fetch_html, fetch_json, legacy_hosts)
        self.assertEqual(first["body"], second["body"])
        self.assertEqual(len(html_calls), 1, "确认旧站后不应重复请求详情 HTML")
        self.assertEqual(len(json_calls), 2)
        self.assertIn("publish_id=101", json_calls[0])
        self.assertIn("publish_id=102", json_calls[1])

    def test_nonlegacy_missing_data_does_not_call_fallback(self):
        json_calls = []
        with self.assertRaisesRegex(ValueError, "PAGE_DATA"):
            load_job_detail("https://hnsf.example/detail/job?id=101",
                            lambda url: "<html>无数据</html>",
                            lambda url: json_calls.append(url), set())
        self.assertEqual(json_calls, [])


if __name__ == "__main__":
    unittest.main()
