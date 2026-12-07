# -*- coding: utf-8 -*-
"""岗位数据源清单与读取。

四种来源的 JSON 形状只有两种：
- flat   ：data[] 直接是岗位记录（校内岗位爬虫产物）
- nested ：data[] 是公告/场次，岗位在每条的 jobs[] 里（非校内公告、宣讲会归档）

统一读成同一种内部记录，后面的去重与公司聚合就不必关心来源差异。
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Iterable

from .normalize import clean_text, clean_company, parse_salary, split_list

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PROVINCES = ("湖南", "湖北", "江西")

MANIFEST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sources.json")

# 来源清单唯一一份：sources.json（工作台 app/jobs.py 也读它）。
# 文件缺失时才退回下面的内置清单，保证单独拷走 jobkit 仍能跑。
_BUILTIN_SOURCES: tuple[tuple[str, str, str, str], ...] = (
    # 校内岗位：学校就业网岗位接口，一条记录就是一个岗位
    ("湖南", "校内", r"湖南\校内岗位\jobs.json", "flat"),
    ("湖北", "校内", r"湖北\校内岗位\jobs.json", "flat"),
    ("江西", "校内", r"江西\校内岗位\jobs.json", "flat"),
    # 宣讲会岗位：已冻结的快照，只读
    ("湖南", "宣讲会", r"宣讲会岗位归档\湖南\jobs.json", "nested"),
    ("湖北", "宣讲会", r"宣讲会岗位归档\湖北\jobs.json", "nested"),
    ("江西", "宣讲会", r"宣讲会岗位归档\江西\jobs.json", "nested"),
    ("江西", "宣讲会", r"宣讲会岗位归档\江西\jobs-platform.json", "nested"),
    ("湖南", "宣讲会", r"宣讲会岗位归档\湖南\jobs_history.json", "nested"),
    ("湖北", "宣讲会", r"宣讲会岗位归档\湖北\jobs_history.json", "nested"),
    ("江西", "宣讲会", r"宣讲会岗位归档\江西\jobs_history.json", "nested"),
    # 非校内招聘公告
    ("湖北", "非校内", r"非校内招聘信息\湖北\jobs.json", "nested"),
    ("湖南", "非校内", r"非校内招聘信息\湖南\jobs.json", "nested"),
    ("江西", "非校内", r"非校内招聘信息\江西\jobs.json", "nested"),
    ("江西", "非校内", r"非校内招聘信息\江西\jobs-online.json", "nested"),
)


def _load_manifest() -> tuple[tuple[str, str, str, str], ...]:
    try:
        with open(MANIFEST, encoding="utf-8") as fh:
            payload = json.load(fh)
        rows = [
            (str(item["province"]), str(item["kind"]), str(item["path"]), str(item["shape"]))
            for item in payload.get("sources") or []
            if isinstance(item, dict) and item.get("path")
        ]
        if rows:
            return tuple(rows)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return _BUILTIN_SOURCES


SOURCES = _load_manifest()

# 企业字段的候选键名，按优先级排列。
# 第一个是爬虫落盘用的键，后面是各平台原始接口里的键名（武汉大学、云就业命名不同）。
_COMPANY_FIELDS = {
    "company_id": ("company_id", "companyId"),
    "company_property": ("company_property", "property", "corporationNatureValue", "nature"),
    "company_industry": ("company_industry", "industry_category", "industry"),
    "company_scale": ("company_scale", "scale", "corporationScaleValue"),
    "company_logo": ("company_logo", "logo_url", "logoUrl", "logo"),
}


def source_path(rel: str) -> str:
    return os.path.join(ROOT, rel)


def _load_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            payload = json.load(fh)
        return payload if isinstance(payload, dict) else {}
    except (OSError, ValueError):
        return {}


def _first(raw: dict, keys: Iterable[str]) -> str:
    for key in keys:
        value = clean_text(raw.get(key))
        if value:
            return value
    return ""


def _company_meta(raw: dict) -> dict:
    return {field: _first(raw, keys) for field, keys in _COMPANY_FIELDS.items()}


def _base_job(raw: dict) -> dict:
    """把任何一种来源里的岗位片段读成内部记录（不含公司与学校）。"""
    salary = clean_text(raw.get("salary"))
    low, high = parse_salary(salary)
    # 接口直接给结构化薪资时以接口为准，比从字符串反解可靠
    try:
        api_low = float(raw.get("salary_min")) if raw.get("salary_min") not in (None, "") else None
        api_high = float(raw.get("salary_max")) if raw.get("salary_max") not in (None, "") else None
    except (TypeError, ValueError):
        api_low = api_high = None
    if api_low and api_high and 0 < api_high <= 200:
        low, high = api_low, api_high

    return {
        "publish_id": clean_text(raw.get("publish_id")),
        "title": clean_text(raw.get("title")),
        "salary": salary,
        "salary_min": low,
        "salary_max": high,
        "degree": clean_text(raw.get("degree")),
        "majors": split_list(raw.get("majors")),
        "city": clean_text(raw.get("city")),
        "headcount": clean_text(raw.get("headcount")),
        "descript": clean_text(raw.get("descript")),
        "require": clean_text(raw.get("require")),
        "keywords": clean_text(raw.get("keywords")),
        "welfare": clean_text(raw.get("welfare")),
        "category": clean_text(raw.get("category")),
        "publish_date": clean_text(raw.get("publish_date")),
        "end_date": clean_text(raw.get("end_date")),
        "job_url": clean_text(raw.get("job_url")),
    }


def load_source(province: str, kind: str, rel: str, shape: str) -> list[dict]:
    """读一个来源文件，返回内部记录列表。文件不存在时返回空列表。"""
    path = source_path(rel)
    payload = _load_json(path)
    rows = payload.get("data")
    if not isinstance(rows, list):
        return []

    out: list[dict] = []
    if shape == "flat":
        for row in rows:
            if not isinstance(row, dict):
                continue
            job = _base_job(row)
            if not job["title"]:
                continue
            job.update(_company_meta(row))
            job["company_raw"] = clean_company(row.get("company"))
            job["schools"] = [s for s in [clean_text(row.get("school"))] if s]
            job["sources"] = [clean_text(row.get("source")) or kind]
            job["kinds"] = [kind]
            job["province"] = province
            job["announce_title"] = ""
            out.append(job)
    else:
        for row in rows:
            if not isinstance(row, dict):
                continue
            company = clean_company(row.get("company"))
            meta = _company_meta(row)
            school = clean_text(row.get("school"))
            schools = split_list(row.get("schools")) or ([school] if school else [])
            announce = clean_text(row.get("title"))
            date = clean_text(row.get("date"))
            url = clean_text(row.get("url"))
            children = row.get("jobs")
            if not isinstance(children, list):
                children = []
            for child in children:
                if not isinstance(child, dict):
                    continue
                job = _base_job(child)
                if not job["title"]:
                    continue
                job.update(meta)
                job["company_raw"] = company
                job["schools"] = list(schools)
                job["sources"] = [kind]
                job["kinds"] = [kind]
                job["province"] = province
                job["announce_title"] = announce
                job["publish_date"] = job["publish_date"] or date
                job["job_url"] = job["job_url"] or url
                job["end_date"] = job["end_date"] or clean_text(row.get("expired"))
                out.append(job)
    return out


def adapt_rows(rows: list[dict], province: str, kind: str = "校内") -> list[dict]:
    """把爬虫刚产出的扁平记录直接转成内部记录（爬虫收尾时调用，不必落盘再读）。"""
    out: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        job = _base_job(row)
        if not job["title"]:
            continue
        job.update(_company_meta(row))
        job["company_raw"] = clean_company(row.get("company"))
        job["schools"] = [s for s in [clean_text(row.get("school"))] if s]
        job["sources"] = [clean_text(row.get("source")) or kind]
        job["kinds"] = [kind]
        job["province"] = province
        job["announce_title"] = ""
        out.append(job)
    return out


def load_all(only_province: str = "", only_kinds: tuple[str, ...] = ()) -> tuple[list[dict], list[dict]]:
    """读取全部来源。返回 (记录列表, 来源状态列表)。"""
    records: list[dict] = []
    status: list[dict] = []
    for province, kind, rel, shape in SOURCES:
        if only_province and province != only_province:
            continue
        if only_kinds and kind not in only_kinds:
            continue
        path = source_path(rel)
        exists = os.path.exists(path)
        rows = load_source(province, kind, rel, shape) if exists else []
        mtime = ""
        if exists:
            mtime = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M")
        status.append({
            "province": province, "kind": kind, "path": rel,
            "exists": exists, "count": len(rows), "mtime": mtime,
        })
        records.extend(rows)
    return records, status
