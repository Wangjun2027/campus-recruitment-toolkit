# -*- coding: utf-8 -*-
"""历史数据合并：按本次运行范围保留/丢弃旧行，再统一做过期过滤、去重和排序。"""

from datetime import datetime

from .records import CUTOFF, MAX_DATE


def merge_rows(prev_rows, fresh_rows, target_names, keep_old_for, full_run):
    """合并历史数据，做全局过期过滤、去重与排序。

    - 本次跑过且成功的学校：旧记录全部丢弃，以新结果为准
    - 本次跑过但失败 / 一条没抽到的学校：沿用旧记录（keep_old_for）
    - 没跑到的学校（--only / --retry-failed 场景）：沿用旧记录
    - 全量运行时，已从 SCHOOLS 删除的学校，其旧记录一并清掉
    """
    merged = []
    for r in prev_rows:
        if not isinstance(r, dict):
            continue
        src = r.get("source")
        if full_run:
            if src not in target_names or src not in keep_old_for:
                continue
        elif src in target_names and src not in keep_old_for:
            continue
        merged.append(r)
    merged.extend(fresh_rows)

    seen = set()
    out = []
    for r in merged:
        if not r.get("source") or not r.get("name"):
            continue
        try:
            d = datetime.strptime(str(r.get("date", "")), "%Y-%m-%d")
        except (ValueError, TypeError):
            continue
        if d < CUTOFF or d > MAX_DATE:
            continue
        key = (r.get("source"), r.get("name"), r.get("date"), r.get("time"))
        if key in seen:
            continue
        seen.add(key)
        if not isinstance(r.get("tags"), list):
            r["tags"] = []
        out.append(r)
    out.sort(key=lambda r: (r.get("date", ""), r.get("time") or ""))
    return out


def merge_failed(prev_failed, failed_now, target_names, active_names):
    """failed.json 合并：本次跑过的学校以本次结果为准，没跑到的保留，已删配置的丢弃。"""
    out = {}
    for name, reason in prev_failed.items():
        if name in active_names and name not in target_names:
            out[name] = reason
    out.update(failed_now)
    return out
