# -*- coding: utf-8 -*-
"""校内岗位共享实现（批次二）的纯逻辑回归测试：不联网、不读生产数据。"""
from __future__ import annotations

import contextlib
import io
import json
import os
import ssl
import sys
import tempfile
import time
import unittest
import urllib.error
from datetime import datetime, timedelta
from unittest import mock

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


class TestDetailCache(unittest.TestCase):
    def _entry(self, days_ago=0, descript="岗位职责"):
        return {
            "fetched_at": (datetime.now() - timedelta(days=days_ago)).isoformat(
                timespec="seconds"),
            "detail": {"salary": "10k", "descript": descript},
        }

    def test_fresh_is_reused(self):
        cache = {"u": self._entry()}
        self.assertIsNotNone(campus._cache_lookup(cache, "u", 3))

    def test_stale_is_not_reused(self):
        cache = {"u": self._entry(days_ago=10)}
        self.assertIsNone(campus._cache_lookup(cache, "u", 3))

    def test_ttl_zero_disables_reuse(self):
        cache = {"u": self._entry()}
        self.assertIsNone(campus._cache_lookup(cache, "u", 0))

    def test_empty_descript_is_not_reused(self):
        cache = {"u": self._entry(descript="")}
        self.assertIsNone(campus._cache_lookup(cache, "u", 3))

    def test_bad_timestamp_is_not_reused(self):
        cache = {"u": {"fetched_at": "坏时间", "detail": {"descript": "x"}}}
        self.assertIsNone(campus._cache_lookup(cache, "u", 3))

    def test_store_sets_timestamp(self):
        cache = {}
        campus._cache_store(cache, "u", {"descript": "x"})
        self.assertIn("fetched_at", cache["u"])
        self.assertEqual(campus._cache_lookup(cache, "u", 3)["descript"], "x")

    def test_card_change_not_reused(self):
        cache = {}
        card = {"title": "岗位A", "company": "公司A", "city": "长沙",
                "publish_date": "2026-11-19"}
        campus._cache_store(cache, "u", {"descript": "x"}, card)
        changed = dict(card, title="岗位B")
        self.assertIsNone(campus._cache_lookup(cache, "u", 3, changed))
        self.assertIsNotNone(campus._cache_lookup(cache, "u", 3, card))

    def test_old_cache_without_card_snapshot_not_reused(self):
        cache = {"u": self._entry()}
        card = {"title": "岗位A", "company": "公司A", "city": "长沙",
                "publish_date": "2026-11-19"}
        self.assertIsNone(campus._cache_lookup(cache, "u", 3, card))


class TestParallelMap(unittest.TestCase):
    def test_preserves_order_with_multiple_workers(self):
        items = list(range(12))
        result = campus._parallel_map(
            items, lambda x: (time.sleep(0.01), x * 2)[1], 5)
        self.assertEqual(result, [x * 2 for x in items])


class TestDetailQuality(unittest.TestCase):
    def test_rate_limit_text_is_invalid(self):
        self.assertFalse(campus._valid_descript("访问过于频繁，请稍后再试（1）"))
        self.assertFalse(campus._valid_descript(""))
        self.assertTrue(campus._valid_descript("岗位职责：负责产品设计"))

    def test_csu_description_strips_nav_and_footer(self):
        html = ("<div>中南大学就业信息网 登录 注册</div>"
                "<div>职位说明：</div><div>单位简介</div><div>联系方式</div>"
                "<div>岗位职责：负责产品设计</div><div>中南大学官方微信</div>")
        detail = campus._parse_csu_detail(html)
        self.assertIn("岗位职责：负责产品设计", detail["descript"])
        self.assertNotIn("登录", detail["descript"])
        self.assertNotIn("单位简介", detail["descript"])
        self.assertNotIn("官方微信", detail["descript"])

    def test_merge_keeps_old_detail_when_new_is_rate_limited(self):
        old = {"data": [{"school": "中南大学", "company": "公司", "title": "岗位",
                         "job_url": "u", "publish_date": "2026-11-18",
                         "salary": "10k", "descript": "岗位职责：做A"}]}
        new = [{"school": "中南大学", "company": "公司", "title": "岗位",
                "job_url": "u", "publish_date": "2026-11-19",
                "salary": "", "descript": "访问过于频繁，请稍后再试（1）"}]
        with tempfile.TemporaryDirectory() as d:
            merged = campus.merge_previous(os.path.join(d, "jobs.json"), new,
                                           old_payload=old)
        self.assertEqual(merged[0]["title"], "岗位")
        self.assertEqual(merged[0]["descript"], "岗位职责：做A")
        self.assertEqual(merged[0]["salary"], "10k")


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


class TestWhuTokenFallback(unittest.TestCase):
    """武大 token 兜底不得静默：取不到时必须留日志，且仍返回历史兜底值。"""

    BASE = "https://gs.whu.edu.cn"

    def test_returns_token_when_present(self):
        with mock.patch.object(campus, "fetch_json", return_value={"data": "tk-1"}):
            self.assertEqual(campus._whu_token(self.BASE, ()), "tk-1")

    def test_empty_data_logs_warning(self):
        buf = io.StringIO()
        with mock.patch.object(campus, "fetch_json", return_value={}), \
                contextlib.redirect_stdout(buf):
            token = campus._whu_token(self.BASE, ())
        out = buf.getvalue()
        self.assertEqual(token, campus.WHU_TOKEN_FALLBACK)
        self.assertIn("[warn]", out)
        self.assertIn("gs.whu.edu.cn", out)

    def test_exception_logs_warning(self):
        buf = io.StringIO()
        with mock.patch.object(campus, "fetch_json", side_effect=TimeoutError("t")), \
                contextlib.redirect_stdout(buf):
            token = campus._whu_token(self.BASE, ())
        out = buf.getvalue()
        self.assertEqual(token, campus.WHU_TOKEN_FALLBACK)
        self.assertIn("[warn]", out)
        self.assertIn("TimeoutError", out)


class TestZeroRegressionNote(unittest.TestCase):
    """单校「上次有、这次 0」必须给出可检索的告警，其余情况不打扰。"""

    def test_zero_after_previous_logs(self):
        note = campus.zero_regression_note("武汉大学", 0, 195)
        self.assertIn("[warn]", note)
        self.assertIn("武汉大学", note)
        self.assertIn("195", note)

    def test_normal_count_silent(self):
        self.assertEqual(campus.zero_regression_note("武汉大学", 12, 195), "")

    def test_zero_without_history_silent(self):
        self.assertEqual(campus.zero_regression_note("东华理工大学", 0, 0), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
