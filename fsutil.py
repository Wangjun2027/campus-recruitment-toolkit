# -*- coding: utf-8 -*-
"""文件工具：原子写、单实例锁、备份保留。

三省校内/非校内爬虫共用（批次二 2.1 也用它），避免每份代码各写一套。

- `atomic_write_json/text`：同目录写 `.tmp` → flush + fsync → `os.replace`。
  进程被杀、断电、磁盘满时，目标文件要么是完整旧版、要么是完整新版，
  不会再出现半截 JSON。
- `FileLock`：Windows 走 `msvcrt.locking`，其它平台走 `fcntl.flock`。
  进程退出（含崩溃）时锁由操作系统释放；锁文件不可写时不阻断运行。
- `backup_json`：按 `jobs.备份-YYYYMMDD-HHMMSS.json` 备份，并执行
  “最近 N 份 + 最近 D 个日期各 1 份”的保留策略，超出的删除前先打印清单。
  手工命名的备份（如 `jobs.备份-20261115-1333-企业名清洗前.json`）不参与自动清理。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from datetime import datetime

BACKUP_KEEP_RECENT = 3   # 最近 N 份无条件保留
BACKUP_KEEP_DAILY = 3    # 另外保留最近 D 个日期各 1 份
BACKUP_TAG = "备份"


# ------------------------------------------------------------------ 原子写
def atomic_write_text(path: str, text: str) -> None:
    """先写 `path + ".tmp"` 再替换；失败时删除 tmp 并把异常抛给调用方。"""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(3):
            try:
                os.replace(tmp, path)
                return
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(0.25)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def atomic_write_json(path: str, payload, indent: int = 2) -> None:
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=indent))


# ------------------------------------------------------------------ 单实例锁
class FileLock:
    """同一目录只允许一个实例；`acquire()` 返回 False 表示已有实例在跑。"""

    def __init__(self, path: str):
        self.path = path
        self._handle = None

    def acquire(self) -> bool:
        if self._handle is not None:
            return True
        try:
            handle = open(self.path, "a+b")
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    handle.close()
                    return False
            else:
                import fcntl
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    handle.close()
                    return False
        except OSError:
            # 锁文件所在目录不可写等极端情况：不阻断正常抓取
            return True
        self._handle = handle
        return True

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                handle.seek(0)
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            handle.close()
        except OSError:
            pass

    def __enter__(self) -> "FileLock":
        if not self.acquire():
            raise RuntimeError(f"已有实例在跑（锁文件 {self.path}）")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


# ------------------------------------------------------------------ 备份与保留
def backup_json(path: str, keep_recent: int = BACKUP_KEEP_RECENT,
                keep_daily: int = BACKUP_KEEP_DAILY, when: datetime | None = None,
                quiet: bool = False) -> str:
    """把 `path` 复制成 `xxx.备份-YYYYMMDD-HHMMSS.json`，再按策略清理旧备份。

    调用方负责判断“内容是否变化”；本函数只负责备份与保留，返回备份路径。
    """
    folder = os.path.dirname(os.path.abspath(path))
    name = os.path.basename(path)
    stem, ext = os.path.splitext(name)
    stamp = (when or datetime.now()).strftime("%Y%m%d-%H%M%S")
    target = os.path.join(folder, f"{stem}.{BACKUP_TAG}-{stamp}{ext}")

    shutil.copyfile(path, target)
    # 备份文件的时间戳记成“备份时刻”，保留策略按它排序；不能沿用源文件的旧 mtime
    stamp_ts = (when or datetime.now()).timestamp()
    os.utime(target, (stamp_ts, stamp_ts))
    if not quiet:
        print(f"  备份 → {os.path.basename(target)}（{os.path.getsize(target) / 1048576:.1f} MB）")
    prune_backups(path, keep_recent=keep_recent, keep_daily=keep_daily)
    return target


def _auto_backup_pattern(path: str):
    stem, ext = os.path.splitext(os.path.basename(path))
    # 只认自动生成的四位/六位时间；带手工后缀（如“-企业名清洗前”）的不动
    return re.compile(
        re.escape(stem) + r"\." + BACKUP_TAG + r"-(\d{8})-(\d{4,6})" + re.escape(ext) + r"$"
    )


def prune_backups(path: str, keep_recent: int = BACKUP_KEEP_RECENT,
                  keep_daily: int = BACKUP_KEEP_DAILY) -> list[str]:
    """删除超额备份，返回被删除的文件名列表（删除前先打印清单）。"""
    folder = os.path.dirname(os.path.abspath(path))
    pattern = _auto_backup_pattern(path)
    found = []
    try:
        for name in os.listdir(folder):
            match = pattern.match(name)
            if not match:
                continue
            full = os.path.join(folder, name)
            if not os.path.isfile(full):
                continue
            found.append((os.path.getmtime(full), match.group(1), full))
    except OSError:
        return []

    found.sort(reverse=True)  # 最新在前
    keep = {full for _, _, full in found[:max(keep_recent, 0)]}
    keep_dates = {date for _, date, full in found[:max(keep_recent, 0)]}
    daily_dates = sorted({date for _, date, _ in found}, reverse=True)[:max(keep_daily, 0)]
    for _, date, full in found:
        # 每个日期只补留最新一份；已在“最近 N 份”里的日期不再重复留
        if full in keep or date in keep_dates:
            continue
        if date in daily_dates:
            keep.add(full)
            keep_dates.add(date)

    removed = []
    for _, _, full in found:
        if full in keep:
            continue
        try:
            size = os.path.getsize(full)
            os.remove(full)
            removed.append(os.path.basename(full))
            print(f"  清理旧备份（{size / 1048576:.1f} MB）：{os.path.basename(full)}")
        except OSError:
            continue
    return removed
