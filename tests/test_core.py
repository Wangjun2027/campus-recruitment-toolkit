# -*- coding: utf-8 -*-
"""不联网的核心逻辑回归测试。

运行：python -m unittest discover -s tests -v
（江西版 crawler.py 只用标准库，测试不需要浏览器/Playwright）
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import crawler as C


def future_md(days=3):
    d = datetime.now() + timedelta(days=days)
    return f"{d.month}/{d.day}", d.strftime("%Y-%m-%d")


class TestTemplate(unittest.TestCase):
    def test_template_is_external_file(self):
        self.assertTrue(os.path.isfile(C.TEMPLATE_PATH), C.TEMPLATE_PATH)
        self.assertIn("__DATA__", C.HTML_TEMPLATE)
        self.assertIn("__UPDATED_AT__", C.HTML_TEMPLATE)
        self.assertIn("__PER_PAGE__", C.HTML_TEMPLATE)


class TestCleanName(unittest.TestCase):
    def test_keep_content_words(self):
        self.assertEqual(C.clean_name("剧星传媒2026年校园招聘")[0], "剧星传媒2026年校园招聘")

    def test_strip_edition(self):
        self.assertEqual(C.clean_name("某某股份有限公司2027届")[0], "某某股份有限公司")

    def test_short_company(self):
        self.assertEqual(C.clean_name("华为2027届宣讲会")[0], "华为")


class TestParseRecords(unittest.TestCase):
    school = {"name": "测试大学", "base": "https://x.bysjy.com.cn",
              "list_path": "/m", "engine": "bysjy"}

    def _one(self, **kw):
        md, _ = future_md()
        item = {"name": "测试科技有限公司", "loc": "", "md": md, "tm": "09:30",
                "box": "", "href": ""}
        item.update(kw)
        return C.parse_records([item], self.school)

    def test_ymd_and_explicit_kind(self):
        d = (datetime.now() + timedelta(days=20)).strftime("%Y-%m-%d")
        rows = self._one(name="测试双选会", ymd=d, kind="双选会", md="")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["date"], d)
        self.assertEqual(rows[0]["kind"], "双选会")

    def test_explicit_kind_skips_owner_filter(self):
        school = dict(self.school, name="测试大学(双选会)")
        item = {"name": "外校双选会", "ymd": "2026-12-01", "kind": "双选会",
                "tm": "09:00", "box": "", "href": "", "loc": ""}
        rows = C.parse_records([item], school)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["kind"], "双选会")

    def test_basic(self):
        rows = self._one(name="【线上】测试科技有限公司2027届校园招聘", loc="请选择",
                         href="/detail/career?id=1")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["date"], future_md()[1])
        self.assertEqual(row["time"], "09:30")
        self.assertEqual(row["loc"], "")
        self.assertIn("线上", row["tags"])
        self.assertTrue(row["url"].startswith("https://x.bysjy.com.cn/detail/"))

    def test_hash_route_url(self):
        school = {"name": "武汉理工大学", "base": "https://scc.whut.edu.cn",
                  "list_path": "/", "engine": "whut"}
        rows = C.parse_records([{
            "name": "测试科技有限公司2027届校园招聘", "ymd": future_md()[1],
            "tm": "09:30", "loc": "", "href": "/#/preachMeeting/abc/1", "box": "",
        }], school)
        self.assertEqual(rows[0]["url"],
                         "https://scc.whut.edu.cn/#/preachMeeting/abc/1")

    def test_zuel_relative_detail_url(self):
        school = {"name": "中南财经政法大学", "base": "https://jyzx.zuel.edu.cn",
                  "list_path": "/", "engine": "zuel"}
        rows = C.parse_records([{
            "name": "测试科技有限公司2027届校园招聘", "ymd": future_md()[1],
            "tm": "09:30", "loc": "", "href": "/home/career/preachmore?id=6781", "box": "",
        }], school)
        self.assertEqual(rows[0]["url"],
                         "https://jyzx.zuel.edu.cn/home/career/preachmore?id=6781")

    def test_short_company_kept(self):
        rows = self._one(name="华为2027届宣讲会")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "华为")

    def test_junk_name_dropped(self):
        self.assertEqual(self._one(name="招聘会"), [])
        self.assertEqual(self._one(name="周五双选会"), [])

    def test_invalid_time_dropped_to_empty(self):
        rows = self._one(name="测试科技有限公司", tm="25:70", box="测试科技有限公司")
        self.assertEqual(rows[0]["time"], "")

    def test_javascript_href_dropped(self):
        rows = self._one(href="javascript:void(0)")
        self.assertEqual(rows[0]["url"], "")

    def test_entity_unescape(self):
        rows = self._one(name="A&amp;B科技有限公司2027届宣讲会",
                         box="A&amp;B科技有限公司")
        self.assertIn("&", rows[0]["name"])
        self.assertNotIn("&amp;", rows[0]["name"])

    def test_placeholder_loc(self):
        rows = self._one(loc="请选择")
        self.assertEqual(rows[0]["loc"], "")


class TestHtml(unittest.TestCase):
    def test_script_tag_case_insensitive(self):
        _, date = future_md()
        row = {"name": "</SCRIPT><script>alert(1)</script>", "date": date, "time": "",
               "loc": "", "tags": [], "kind": "宣讲会", "source": "S", "url": ""}
        html = C.gen_html([row], "STAMP")
        self.assertNotIn("</SCRIPT>", html)
        self.assertIn("<\\/SCRIPT>", html)

    def test_placeholder_order(self):
        _, date = future_md()
        row = {"name": "__UPDATED_AT__ 公司", "date": date, "time": "", "loc": "",
               "tags": [], "kind": "宣讲会", "source": "S", "url": ""}
        html = C.gen_html([row], "STAMP")
        self.assertIn("__UPDATED_AT__ 公司", html)

    def test_client_today(self):
        html = C.gen_html([], "STAMP")
        self.assertIn("const TODAY_STR = isoDate(new Date());", html)
        self.assertNotIn("__TODAY__", html)
        self.assertNotIn("__DATA__", html)
        self.assertIn('href="${esc(safeUrl)}"', html)

    def test_share_query_preserved(self):
        html = C.gen_html([], "STAMP")
        self.assertIn("location.pathname + location.search", html)


class TestMerge(unittest.TestCase):
    def test_merge_rows(self):
        _, date = future_md()
        prev = [
            {"source": "A", "name": "old", "date": date, "time": "", "tags": []},
            {"source": "GONE", "name": "gone", "date": date, "time": "", "tags": []},
            {"source": "B", "name": "keep", "date": date, "time": ""},
        ]
        fresh = [{"source": "A", "name": "new", "date": date, "time": "10:00", "tags": []}]

        full = C.merge_rows(prev, fresh, {"A", "B"}, set(), True)
        self.assertEqual([r["name"] for r in full], ["new"])

        partial = C.merge_rows(prev, fresh, {"A"}, set(), False)
        self.assertEqual({r["name"] for r in partial}, {"new", "keep", "gone"})

        failed = C.merge_rows(prev, [], {"A"}, {"A"}, True)
        self.assertEqual([r["name"] for r in failed], ["old"])

    def test_merge_rows_skips_bad_rows(self):
        _, date = future_md()
        rows = C.merge_rows([], [
            {"source": "A", "name": "", "date": date},
            {"source": "A", "name": "x", "date": "not-a-date"},
            {"source": "A", "name": "ok", "date": date, "time": None, "tags": "bad"},
        ], {"A"}, set(), True)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "ok")
        self.assertEqual(rows[0]["tags"], [])

    def test_merge_failed(self):
        out = C.merge_failed({"A": "e", "B": "e", "OLD": "e"},
                             {"A": "new"}, {"A"}, {"A", "B"})
        self.assertEqual(out, {"A": "new", "B": "e"})


class TestHelpers(unittest.TestCase):
    def test_norm_time(self):
        self.assertEqual(C._norm_time("9:05"), "09:05")
        self.assertEqual(C._norm_time("14:00-16:00"), "14:00")
        self.assertEqual(C._norm_time("24:00"), "")
        self.assertEqual(C._norm_time(""), "")

    def test_validate_settings(self):
        self.assertEqual(C.validate_settings(), [])

    def test_validate_schools(self):
        problems = C.validate_schools([
            {"name": "A", "base": "ftp://x", "list_path": "module", "engine": "nope"},
            {"name": "B", "base": "https://x", "list_path": "/m", "engine": "bysjy"},
            {"name": "B", "base": "https://x", "list_path": "/m", "engine": "bysjy"},
            {"name": "C"},
            "not-a-dict",
        ])
        self.assertGreaterEqual(len(problems), 5)

    def test_atomic_write(self):
        tmpdir = tempfile.mkdtemp()
        try:
            path = os.path.join(tmpdir, "a.json")
            C._write_json(path, {"x": 1})
            with open(path, encoding="utf-8") as f:
                self.assertEqual(json.load(f), {"x": 1})
            self.assertFalse(os.path.exists(path + ".tmp"))
        finally:
            shutil.rmtree(tmpdir)

    def test_build_dist_is_incremental(self):
        old = C.DIST_DIR
        old_site = C.SITE_URL
        tmpdir = tempfile.mkdtemp()
        marker = os.path.join(tmpdir, "CNAME")
        with open(marker, "w", encoding="utf-8") as f:
            f.write("keep-me")
        try:
            C.DIST_DIR = tmpdir
            C.SITE_URL = "https://example.org"
            C.build_dist(C.gen_html([], "STAMP"), [], "2026-01-01T00:00:00")
            self.assertTrue(os.path.exists(marker))
            for name in ("index.html", "data.json", "robots.txt", "sitemap.xml"):
                self.assertTrue(os.path.exists(os.path.join(tmpdir, name)), name)
            with open(os.path.join(tmpdir, "sitemap.xml"), encoding="utf-8") as f:
                self.assertIn("https://example.org/", f.read())
        finally:
            C.DIST_DIR = old
            C.SITE_URL = old_site
            shutil.rmtree(tmpdir)

    def test_build_dist_without_site_url_removes_stale_sitemap(self):
        old = C.DIST_DIR
        old_site = C.SITE_URL
        tmpdir = tempfile.mkdtemp()
        marker = os.path.join(tmpdir, "CNAME")
        with open(marker, "w", encoding="utf-8") as f:
            f.write("keep-me")
        try:
            C.DIST_DIR = tmpdir
            C.SITE_URL = ""
            for name in ("robots.txt", "sitemap.xml"):
                with open(os.path.join(tmpdir, name), "w", encoding="utf-8") as f:
                    f.write("https://example.com\n")
            C.build_dist(C.gen_html([], "STAMP"), [], "2026-01-01T00:00:00")
            self.assertTrue(os.path.exists(marker))
            self.assertFalse(os.path.exists(os.path.join(tmpdir, "sitemap.xml")))
            with open(os.path.join(tmpdir, "robots.txt"), encoding="utf-8") as f:
                robots = f.read()
            self.assertNotIn("example.com", robots)
            self.assertIn("Allow: /", robots)
        finally:
            C.DIST_DIR = old
            C.SITE_URL = old_site
            shutil.rmtree(tmpdir)


class TestResultStatus(unittest.TestCase):
    def test_allow_empty_source_is_empty(self):
        status, reason = C._classify_result({"name": "空列表来源", "allow_empty": True}, [], 0)
        self.assertEqual(status, "empty")
        self.assertIn("allow_empty", reason)

    def test_unknown_empty_source_is_suspect(self):
        status, _ = C._classify_result({"name": "普通来源"}, [], 0)
        self.assertEqual(status, "suspect")

    def test_nonzero_raw_without_future_is_empty(self):
        status, reason = C._classify_result({"name": "普通来源"}, [], 12)
        self.assertEqual(status, "empty")
        self.assertIn("12", reason)


if __name__ == "__main__":
    unittest.main()
