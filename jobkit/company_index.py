# -*- coding: utf-8 -*-
"""公司—岗位两级索引构建。

把四种来源的扁平行，聚合成「公司 → 岗位」两级结构，同时完成：
1. 有效性过滤（剔除空岗位名、页面通用词、整段公告当标题的记录）
2. 全局去重（同一 publish_id 在多个学校/省份重复投放的合并为一条，保留全部投放学校）
3. 公司身份归一（优先用平台的 company_id；没有 id 的按企业名匹配键回填）
4. 字段补全（重复记录之间用非空字段互相补齐，文本取更完整的一份）

去重键的选择有实测依据：同一 publish_id 在湖南 4786 个唯一值里从未对应两个不同企业名，
跨省交集的 373 个 publish_id 企业名也完全一致，因此 publish_id 是可靠的全局岗位身份。
"""
from __future__ import annotations

import hashlib
from collections import Counter, OrderedDict
from datetime import datetime

from .normalize import (
    clean_company, clean_text, is_valid_job, job_signature, match_key, short_name,
)

SCHEMA_VERSION = 3

# 合并重复岗位时，文本字段取「更长的那一份」，其余取第一个非空值
_PREFER_LONGEST = ("descript", "require", "keywords", "welfare")
_MERGE_LIST = ("schools", "kinds", "provinces", "sources")

_JOB_FIELDS = (
    "publish_id", "title", "salary", "degree", "city", "headcount", "descript",
    "require", "keywords", "welfare", "category", "publish_date", "end_date",
)


def _stable_id(prefix: str, value: str) -> str:
    return prefix + hashlib.sha1(value.encode("utf-8")).hexdigest()[:10]


def _company_key(record: dict, name_to_cid: dict[str, str]) -> str:
    cid = clean_text(record.get("company_id"))
    if cid:
        return f"cid:{cid}"
    key = match_key(record.get("company_raw"))
    if key and key in name_to_cid:
        return f"cid:{name_to_cid[key]}"
    if key:
        return f"name:{key}"
    return "unknown"


def _job_key(record: dict, company_key: str) -> str:
    pid = clean_text(record.get("publish_id"))
    if pid:
        return f"pid:{pid}"
    return "sig:" + job_signature(
        company_key, record.get("title", ""), record.get("city", ""), record.get("salary", "")
    )


def _merge_job(base: dict, incoming: dict) -> None:
    """把重复岗位并入 base：列表取并集，文本取更完整的一份，其余补空。"""
    for field in _MERGE_LIST:
        items = list(base.get(field) or [])
        for value in incoming.get(field) or []:
            if value and value not in items:
                items.append(value)
        base[field] = items

    for field in _JOB_FIELDS:
        if not base.get(field) and incoming.get(field):
            base[field] = incoming[field]
    if not base.get("majors") and incoming.get("majors"):
        base["majors"] = list(incoming["majors"])

    for field in _PREFER_LONGEST:
        if len(clean_text(incoming.get(field))) > len(clean_text(base.get(field))):
            base[field] = incoming[field]

    for field, pick in (("salary_min", min), ("salary_max", max)):
        current, candidate = base.get(field), incoming.get(field)
        if current and candidate:
            base[field] = pick(current, candidate)
        elif candidate:
            base[field] = candidate


def _pick(values: list[str]) -> str:
    """取出现次数最多的非空值；并列时取更长的（信息量更大）。"""
    counter = Counter(v for v in values if v)
    if not counter:
        return ""
    return sorted(counter.items(), key=lambda kv: (-kv[1], -len(kv[0])))[0][0]


def _ordered_unique(values) -> list[str]:
    return list(OrderedDict.fromkeys(v for v in values if v))


def build_lite(index: dict) -> dict:
    """轻量投影：只留公司画像 + publish_id 映射，给简历工作台读。

    全量 companies.json 把每条岗位的职责/要求正文都塞进去了（当前 40MB）；
    工作台只用公司元数据和 publish_id → company 的映射，读 40MB 只为建两张表太浪费。
    页面仍读全量文件，这里只做一份瘦身副本，字段与全量保持一致。
    """
    companies: list[dict] = []
    for c in index.get("companies") or []:
        companies.append({
            "id": c.get("id"),
            "company_id": c.get("company_id", ""),
            "name": c.get("name", ""),
            "short": c.get("short", ""),
            "property": c.get("property", ""),
            "industry": c.get("industry", ""),
            "industries": c.get("industries", []),
            "scale": c.get("scale", ""),
            "logo": c.get("logo", ""),
            "cities": c.get("cities", []),
            "schools": c.get("schools", []),
            "provinces": c.get("provinces", []),
            "kinds": c.get("kinds", []),
            "job_count": c.get("job_count", 0),
            "job_titles": c.get("job_titles", []),
            "first_publish": c.get("first_publish", ""),
            "last_publish": c.get("last_publish", ""),
            "salary_min": c.get("salary_min"),
            "salary_max": c.get("salary_max"),
            "search": c.get("search", ""),
            "publish_ids": [j.get("publish_id") for j in c.get("jobs") or [] if j.get("publish_id")],
        })
    return {
        "schema_version": index.get("schema_version", SCHEMA_VERSION),
        "generated_at": index.get("generated_at", ""),
        "lite": True,
        "stats": index.get("stats", {}),
        "companies": companies,
    }


def build(records: list[dict], *, generated_at: str = "") -> dict:
    """记录列表 → 公司—岗位两级索引。"""
    raw_total = len(records)
    dropped: Counter[str] = Counter()

    # ---------- 1. 有效性过滤 ----------
    valid: list[dict] = []
    for record in records:
        ok, reason = is_valid_job(record)
        if not ok:
            dropped[reason] += 1
            continue
        record = dict(record)
        record["company_raw"] = clean_company(record.get("company_raw"))
        valid.append(record)

    # ---------- 2. 公司身份映射：用带 company_id 的记录建「企业名 → company_id」 ----------
    name_to_cid: dict[str, str] = {}
    cid_names: dict[str, list[str]] = {}
    for record in valid:
        cid = clean_text(record.get("company_id"))
        if not cid:
            continue
        name = record.get("company_raw") or ""
        cid_names.setdefault(cid, []).append(name)
        key = match_key(name)
        if key and key not in name_to_cid:
            name_to_cid[key] = cid

    # ---------- 3. 岗位去重（同时记住每条合并岗位归属的公司与代表记录） ----------
    jobs: dict[str, dict] = {}
    owner: dict[str, str] = {}       # jkey → company_key
    rep: dict[str, dict] = {}        # jkey → 首个原始记录（用来取公司元数据）

    for record in valid:
        ckey = _company_key(record, name_to_cid)
        jkey = _job_key(record, ckey)
        job = {
            "publish_id": clean_text(record.get("publish_id")),
            "title": clean_text(record.get("title")),
            "salary": clean_text(record.get("salary")),
            "salary_min": record.get("salary_min"),
            "salary_max": record.get("salary_max"),
            "degree": clean_text(record.get("degree")),
            "majors": list(record.get("majors") or []),
            "city": clean_text(record.get("city")),
            "headcount": clean_text(record.get("headcount")),
            "descript": clean_text(record.get("descript")),
            "require": clean_text(record.get("require")),
            "keywords": clean_text(record.get("keywords")),
            "welfare": clean_text(record.get("welfare")),
            "category": clean_text(record.get("category")),
            "publish_date": clean_text(record.get("publish_date")),
            "end_date": clean_text(record.get("end_date")),
            "url": clean_text(record.get("job_url")),
            "schools": list(record.get("schools") or []),
            "sources": list(record.get("sources") or []),
            "kinds": list(record.get("kinds") or []),
            "provinces": [record["province"]] if record.get("province") else [],
        }
        if jkey in jobs:
            _merge_job(jobs[jkey], job)
            continue
        jobs[jkey] = job
        owner[jkey] = ckey
        rep[jkey] = record

    # ---------- 4. 按公司分组 ----------
    grouped: dict[str, list[str]] = {}
    for jkey, ckey in owner.items():
        grouped.setdefault(ckey, []).append(jkey)

    # ---------- 5. 公司聚合 ----------
    companies: list[dict] = []
    for ckey, jkeys in grouped.items():
        cid = ckey.split(":", 1)[1] if ckey.startswith("cid:") else ""
        company_jobs = [jobs[k] for k in jkeys]
        reps = [rep[k] for k in jkeys]

        names = list(cid_names.get(cid, [])) if cid else []
        names += [r.get("company_raw", "") for r in reps]
        name = _pick(names) or "未标注企业"

        property_values = [clean_text(r.get("company_property")) for r in reps]
        industry_values = [clean_text(r.get("company_industry")) for r in reps]
        scale_values = [clean_text(r.get("company_scale")) for r in reps]
        logo_values = [clean_text(r.get("company_logo")) for r in reps]

        company_jobs.sort(key=lambda j: (j.get("publish_date") or "", j.get("title") or ""), reverse=True)
        dates = sorted(j["publish_date"] for j in company_jobs if j.get("publish_date"))
        lows = [j["salary_min"] for j in company_jobs if j.get("salary_min")]
        highs = [j["salary_max"] for j in company_jobs if j.get("salary_max")]

        short = short_name(name)
        industries = _ordered_unique(industry_values)
        cities = _ordered_unique((j.get("city") or "").strip() for j in company_jobs)
        schools = _ordered_unique(s for j in company_jobs for s in j.get("schools") or [])
        provinces = _ordered_unique(p for j in company_jobs for p in j.get("provinces") or [])
        kinds = _ordered_unique(k for j in company_jobs for k in j.get("kinds") or [])

        companies.append({
            "id": ("c" + cid) if cid else _stable_id("n", ckey),
            "company_id": cid,
            "name": name,
            "short": short,
            "property": _pick(property_values),
            "industry": industries[0] if industries else "",
            "industries": industries,
            "scale": _pick(scale_values),
            "logo": _pick(logo_values),
            "cities": cities,
            "schools": schools,
            "provinces": provinces,
            "kinds": kinds,
            "job_count": len(company_jobs),
            "job_titles": [j["title"] for j in company_jobs],
            "first_publish": dates[0] if dates else "",
            "last_publish": dates[-1] if dates else "",
            "salary_min": min(lows) if lows else None,
            "salary_max": max(highs) if highs else None,
            "search": " ".join(filter(None, [
                name, short, " ".join(industries), _pick(property_values), _pick(scale_values),
                " ".join(cities), " ".join(schools), " ".join(j["title"] for j in company_jobs[:60]),
            ])).lower(),
            "jobs": company_jobs,
        })

    # 未标注企业的记录（公告里没带企业名）统一沉底：它不是一个真实公司，
    # 排在首位会让「按公司浏览」的第一屏失去意义
    companies.sort(key=lambda c: (c["name"] == "未标注企业", -c["job_count"], c["name"]))
    all_jobs = [j for c in companies for j in c["jobs"]]
    total_jobs = len(all_jobs)

    # ---------- 6. 质量统计 ----------
    def coverage(items: list[dict], field: str) -> float:
        if not items:
            return 0.0
        filled = sum(1 for item in items if item.get(field) not in ("", None, [], ()))
        return round(filled / len(items) * 100, 1)

    stats = {
        "raw_records": raw_total,
        "valid_records": len(valid),
        "dropped": dict(dropped),
        "dropped_total": sum(dropped.values()),
        "duplicates_merged": len(valid) - total_jobs,
        "unique_jobs": total_jobs,
        "companies": len(companies),
        "companies_with_platform_id": sum(1 for c in companies if c["company_id"]),
        "jobs_without_company": sum(c["job_count"] for c in companies if c["name"] == "未标注企业"),
        "avg_jobs_per_company": round(total_jobs / len(companies), 2) if companies else 0,
        "by_province": dict(Counter(p for j in all_jobs for p in j.get("provinces") or [])),
        "by_kind": dict(Counter(k for j in all_jobs for k in j.get("kinds") or [])),
        "job_coverage": {
            field: coverage(all_jobs, field)
            for field in ("salary", "degree", "city", "majors", "headcount", "keywords",
                          "welfare", "descript", "require", "url", "publish_date")
        },
        "company_coverage": {
            field: coverage(companies, field)
            for field in ("property", "industry", "scale", "logo", "cities", "schools")
        },
    }

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "stats": stats,
        "companies": companies,
    }
