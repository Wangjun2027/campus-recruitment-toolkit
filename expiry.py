# -*- coding: utf-8 -*-
"""截止日期过滤：只认写明且能解析的日期，早于今天才剔除。

招聘公告里 `expired` 可能是空、`2027-11-10`、`2026/11/19`、`2026年11月19日`
或带时间戳的写法；没有写明或解析失败的记录一律保留，避免把“没标截止日期”的岗位误删。
"""
from __future__ import annotations

import re
from datetime import date

_DATE_RE = re.compile(
    r"(?<!\d)(20\d\d)\s*[-/.年]\s*([0-9]{1,2})\s*[-/.月]\s*([0-9]{1,2})(?!\d)")


def parse_deadline(value) -> date | None:
    """把 `expired` 解析成日期；空值/无法解析返回 None。"""
    text = str(value or "").strip()
    if not text:
        return None
    match = _DATE_RE.search(text)
    if not match:
        return None
    try:
        return date(*map(int, match.groups()))
    except ValueError:
        return None


def is_expired(record: dict, today: date | None = None) -> bool:
    """记录写明的截止日期早于今天才算过期；今天当天仍保留。"""
    deadline = parse_deadline(record.get("expired"))
    if deadline is None:
        return False
    return deadline < (today or date.today())


def drop_expired(rows, today: date | None = None) -> tuple[list, int]:
    """返回（保留的记录, 剔除数）；不修改输入列表。"""
    kept, dropped = [], 0
    for row in rows or []:
        if is_expired(row, today):
            dropped += 1
        else:
            kept.append(row)
    return kept, dropped
