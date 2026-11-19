# -*- coding: utf-8 -*-
"""校内岗位共享实现（批次二）的纯逻辑回归测试：不联网、不读生产数据。"""
from __future__ import annotations

import json
import os
import ssl
import sys
import tempfile
import unittest
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from jobkit import campus  # noqa: E402
from jobkit.schools import schools_for  # noqa: E402


class TestRetryClassify(unittest.TestCase):
    def test_4xx_not_retry(self):
        self.assertFalse(campus._should_retry(urllib.error.HTTPError("u", 404, "nf", {}, None)))
        self.assertFalse(campus._should_retry(urllib.error.HTTPError("u", 403, "deny", {}, None)))

    def test_5xx_retry(self):
        self.assertTrue(campus._should_retry(urllib.error.HTTPError("u", 500, "err", {}, None)))
        self.assertTrue(campus._should_retry(urllib.error.HTTPError("u", 503, "busy", {}, None)))

    def test_timeout_and_connection_retry(self):
        self.assertTrue(campus._should_retry(TimeoutError("t")))
        self.assertTrue(campus._should_retry(urllib.error.URLError(ConnectionResetError("reset"))))

    def test_parse_error_not_retry(self):
        self.assertFalse(campus._should_retry(ValueError("bad json")))
        self.assertFalse(campus._should_retry(urllib.error.URLError(ValueError("bad json"))))

    def test_ssl_error_not_retry(self):
        cert = ssl.SSLCertVerificationError("cert")
        self.assertFalse(campus._should_retry(urllib.error.URLError(cert)))


class TestLoadPayload(unittest.TestCase):
    def test_missing_returns_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(campus.load_payload(os.path.join(d, "none.json")), {})

    def test_corrupt_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "jobs.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write('{"data": [')
            with self.assertRaises(campus.CrawlError):
                campus.load_payload(path)

    def test_non_dict_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "jobs.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump([], fh)
            with self.assertRaises(campus.CrawlError):
                campus.load_payload(path)


class TestMergeAndCompare(unittest.TestCase):
    def test_merge_keeps_old_and_new_wins(self):
        old = {"data": [{"school": "s", "company": "c", "title": "t",
                         "job_url": "u", "publish_date": "2026-01-01"}]}
        new = [{"school": "s", "company": "c", "title": "t",
                "job_url": "u", "publish_date": "2026-02-02"}]
        with tempfile.TemporaryDirectory() as d:
            merged = campus.merge_previous(os.path.join(d, "jobs.json"), new, old_payload=old)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["publish_date"], "2026-02-02")

    def test_same_content_ignores_timestamps(self):
        old = {"updated_at": "2026-11-19 10:00:00", "scope": "x", "data": [{"title": "a"}]}
        new = {"updated_at": "2026-11-19 16:00:00", "scope": "y", "data": [{"title": "a"}]}
        changed = {"updated_at": "2026-11-19 16:00:00", "data": [{"title": "a"}, {"title": "b"}]}
        self.assertTrue(campus.same_content(old, new))
        self.assertFalse(campus.same_content(old, changed))


class TestTls(unittest.TestCase):
    def test_default_verifies(self):
        ctx = campus._context_for("csust.bysjy.com.cn", ())
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)

    def test_whitelist_downgrades(self):
        ctx = campus._context_for("csust.bysjy.com.cn", ("csust.bysjy.com.cn",))
        self.assertEqual(ctx.verify_mode, ssl.CERT_NONE)


class TestSchoolsSingleSource(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(len(schools_for("湖南")), 11)
        self.assertEqual(len(schools_for("湖北")), 2)
        self.assertEqual(len(schools_for("江西")), 6)

    def test_copy_is_independent(self):
        first = schools_for("湖南")
        first[0]["name"] = "被改坏"
        self.assertEqual(schools_for("湖南")[0]["name"], "长沙理工大学")

    def test_unknown_province(self):
        with self.assertRaises(KeyError):
            schools_for("广东")


if __name__ == "__main__":
    unittest.main(verbosity=2)
