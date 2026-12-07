# -*- coding: utf-8 -*-
"""原子写 / 单实例锁 / 备份保留的回归测试（临时目录，不碰生产数据）。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from jobkit.fsutil import (  # noqa: E402
    FileLock, atomic_write_json, backup_json, prune_backups,
)


class TestAtomicWrite(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="jobkit-fs-")
        self.path = os.path.join(self.dir, "jobs.json")

    def test_write_and_no_tmp_left(self):
        atomic_write_json(self.path, {"data": [{"title": "岗位"}]})
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["data"][0]["title"], "岗位")
        self.assertFalse(os.path.exists(self.path + ".tmp"))

    def test_rewrite_keeps_valid_json(self):
        atomic_write_json(self.path, {"n": 1})
        atomic_write_json(self.path, {"n": 2})
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["n"], 2)


class TestFileLock(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="jobkit-lock-")
        self.path = os.path.join(self.dir, ".crawler.lock")

    def test_second_instance_is_rejected(self):
        first = FileLock(self.path)
        second = FileLock(self.path)
        self.assertTrue(first.acquire())
        self.assertFalse(second.acquire())
        first.release()
        self.assertTrue(second.acquire())
        second.release()

    def test_context_manager(self):
        with FileLock(self.path):
            other = FileLock(self.path)
            self.assertFalse(other.acquire())
        other = FileLock(self.path)
        self.assertTrue(other.acquire())
        other.release()


class TestBackupRetention(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="jobkit-backup-")
        self.path = os.path.join(self.dir, "jobs.json")
        atomic_write_json(self.path, {"data": []})

    def test_keep_recent_and_daily(self):
        start = datetime(2026, 11, 10, 8, 0, 0)
        names = []
        for i in range(8):
            names.append(backup_json(
                self.path, keep_recent=2, keep_daily=2, when=start + timedelta(days=i), quiet=True,
            ))
        backups = [n for n in os.listdir(self.dir) if ".备份-" in n]
        self.assertLessEqual(len(backups), 4)
        self.assertIn(os.path.basename(names[-1]), backups)   # 最新一份必须在
        self.assertIn(os.path.basename(names[-2]), backups)   # 最近两份都在

    def test_same_day_keeps_only_newest(self):
        """同一天跑多次时，只保留该日最新一份，不能整组留下。"""
        start = datetime(2026, 11, 18, 8, 0, 0)
        for minute in (0, 10, 20, 30, 40):
            backup_json(self.path, keep_recent=1, keep_daily=1,
                        when=start + timedelta(minutes=minute), quiet=True)
        backups = [n for n in os.listdir(self.dir) if ".备份-" in n]
        self.assertEqual(backups, ["jobs.备份-20261118-084000.json"])

    def test_same_second_not_overwritten(self):
        first = backup_json(self.path, when=datetime(2026, 11, 18, 12, 0, 0), quiet=True)
        # 同一秒重跑会覆盖同名备份，这是预期；不同秒必须共存
        second = backup_json(self.path, when=datetime(2026, 11, 18, 12, 0, 1), quiet=True)
        self.assertNotEqual(first, second)
        self.assertTrue(os.path.exists(first))
        self.assertTrue(os.path.exists(second))

    def test_manual_backup_never_pruned(self):
        manual = os.path.join(self.dir, "jobs.备份-20260101-1200-企业名清洗前.json")
        with open(manual, "w", encoding="utf-8") as fh:
            fh.write("{}")
        start = datetime(2026, 11, 10, 8, 0, 0)
        for i in range(6):
            backup_json(self.path, keep_recent=1, keep_daily=1,
                        when=start + timedelta(days=i), quiet=True)
        prune_backups(self.path, keep_recent=1, keep_daily=1)
        self.assertTrue(os.path.exists(manual), "手工命名的备份不应被自动清理")


if __name__ == "__main__":
    unittest.main(verbosity=2)
