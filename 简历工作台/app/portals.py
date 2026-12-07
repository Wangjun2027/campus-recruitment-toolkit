# -*- coding: utf-8 -*-
"""国有企业招聘入口：把国企从「学校招聘信息」里摘出来，点击直达企业自有招聘页。

为什么不复用 `jobs.company_rows`：公司视图的语义是「这家公司在各校投了什么岗位」，
点开是学校侧岗位明细；国企入口要的是「这家企业的招聘官网在哪」，两者数据源不同——
前者来自爬虫的岗位库，后者来自人工维护的 `config/soe-portals.json`。

分类口径两路合并：
1. 岗位库里 `company_property` 含「国有企业 / 国有 / 央企」的企业，自动进分类；
2. 配置文件显式登记的集团（含其分公司、子公司，按 `match` 子串归并），即使平台没给
   性质字段也进分类——平台上大量子公司性质留空，只靠字段会漏掉半个集团。

归并只做「最长关键词命中」这一条确定性规则，不做拼音、别名推断：
宁可让某家单位落到「未配置」，也不要把它错挂到别的集团招聘页上。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from . import db, jobs

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = Path(os.environ.get("SOE_PORTALS", str(BASE_DIR / "config" / "soe-portals.json")))

SOE_PROPERTY = "国有企业"
# 平台给的性质写法不统一：国有企业 / 国有独资 / 国有控股 / 央企 / 国企
_SOE_WORDS = ("国有企业", "国有独资", "国有控股", "国有", "中央企业", "央企", "国企")

_CACHE: dict = {"key": "", "rows": None}


# ------------------------------------------------------------------ 配置读写


def config_path() -> Path:
    return CONFIG_PATH


def normalize(text: str) -> str:
    """企业名归一：全角转半角、去空白、去首尾括号与连接符。只做确定性变换。"""
    value = unicodedata.normalize("NFKC", str(text or ""))
    value = re.sub(r"\s+", "", value)
    return value.strip("（）()【】[]·-—_：:")


def entry_id(name: str) -> str:
    return "s" + hashlib.sha1(normalize(name).encode("utf-8")).hexdigest()[:8]


def _read_raw(path: Path | None = None) -> dict:
    target = Path(path) if path else config_path()
    try:
        payload = json.loads(target.read_text("utf-8"))
    except (OSError, ValueError):
        return {"version": 1, "updated_at": "", "entries": []}
    if not isinstance(payload, dict):
        return {"version": 1, "updated_at": "", "entries": []}
    payload.setdefault("version", 1)
    payload.setdefault("entries", [])
    if not isinstance(payload["entries"], list):
        payload["entries"] = []
    return payload


def load_config(path: Path | None = None) -> dict:
    """读配置并补默认值。缺字段、坏条目都跳过，不让一条脏数据拖垮整个入口。"""
    target = Path(path) if path else config_path()
    payload = _read_raw(target)
    entries: list[dict] = []
    for raw in payload.get("entries") or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        if not name:
            continue
        entries.append({
            "id": str(raw.get("id") or entry_id(name)).strip(),
            "name": name,
            "url": str(raw.get("url") or "").strip(),
            "note": str(raw.get("note") or "").strip(),
            "industry": str(raw.get("industry") or "").strip(),
            "aliases": [str(x).strip() for x in (raw.get("aliases") or []) if str(x).strip()],
            "match": [str(x).strip() for x in (raw.get("match") or []) if str(x).strip()],
            "exclude": [str(x).strip() for x in (raw.get("exclude") or []) if str(x).strip()],
        })
    return {
        "version": payload.get("version") or 1,
        "updated_at": str(payload.get("updated_at") or ""),
        "entries": entries,
        "path": str(target),
    }


def _save_raw(payload: dict, path: Path | None = None) -> None:
    """写回配置：先备份到 data/backup，再原子替换，避免写一半把配置写坏。"""
    target = Path(path) if path else config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = db.DATA_DIR / "backup" / f"{target.stem}-{stamp}.json"
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_text(target.read_text("utf-8"), encoding="utf-8")
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target)


def _clean_url(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        raise ValueError("请填写企业招聘页地址")
    if not re.match(r"^https?://", text, re.I):
        raise ValueError("只接受 http:// 或 https:// 开头的网址")
    if len(text) > 500:
        raise ValueError("网址超过 500 个字符，请填招聘页而不是搜索结果页")
    parsed = urlparse(text)
    if not parsed.netloc or "." not in parsed.netloc:
        raise ValueError("网址缺少有效域名")
    return text


# ------------------------------------------------------------------ 分类与匹配


def is_soe(property_text: str) -> bool:
    text = str(property_text or "")
    return any(word in text for word in _SOE_WORDS)


def match_entry(company: str, entries: list[dict]) -> dict | None:
    """企业名 → 配置条目。先全名/别名精确命中，再按最长匹配词命中。

    两字匹配词（中建、国网、南网、中车…）只认开头：企业名里出现「中建」不代表是中建系，
    「基准方中建筑设计股份有限公司」就栽在这个词上；三字以上才允许出现在中间。
    `exclude` 用来挡住同名前缀但不同集团的单位，例如中国建筑科学研究院不属中国建筑集团。
    """
    name = normalize(company)
    if not name:
        return None

    def blocked(entry: dict) -> bool:
        return any(normalize(word) in name for word in entry.get("exclude") or [])

    for entry in entries:
        if blocked(entry):
            continue
        if normalize(entry["name"]) == name:
            return entry
        if any(normalize(alias) == name for alias in entry["aliases"]):
            return entry
    best, best_len = None, 0
    for entry in entries:
        if blocked(entry):
            continue
        for keyword in entry["match"]:
            word = normalize(keyword)
            if len(word) < 2:
                continue
            if len(word) == 2:
                if not name.startswith(word):
                    continue
            elif word not in name:
                continue
            if len(word) > best_len:
                best, best_len = entry, len(word)
    return best


def _pool_key() -> str:
    with sqlite3.connect(db.DB_PATH) as conn:
        row = conn.execute("SELECT COUNT(*) c, COALESCE(MAX(id), 0) m FROM jobs").fetchone()
    try:
        stamp = config_path().stat().st_mtime
    except OSError:
        stamp = 0
    return f"{row[0]}-{row[1]}-{stamp}"


def _company_groups() -> dict[str, dict]:
    """按 company_key 聚合岗位库：企业名取出现次数最多的写法，保留覆盖学校与最近发布日期。"""
    groups: dict[str, dict] = {}
    with sqlite3.connect(db.DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT company_key, company, company_property, company_industry, "
            "schools, school, date FROM jobs"
        ).fetchall()
    for row in rows:
        company = (row["company"] or "").strip()
        key = (row["company_key"] or "").strip() or f"n:{normalize(company)}"
        item = groups.get(key)
        if item is None:
            item = groups[key] = {
                "key": key, "names": {}, "name": company,
                "property": "", "industry": "", "jobs": 0,
                "schools": set(), "last_date": "",
            }
        item["jobs"] += 1
        if company:
            item["names"][company] = item["names"].get(company, 0) + 1
        if not item["property"] and row["company_property"]:
            item["property"] = row["company_property"]
        if not item["industry"] and row["company_industry"]:
            item["industry"] = row["company_industry"]
        for school in (row["schools"] or row["school"] or "").split("、"):
            if school:
                item["schools"].add(school)
        if (row["date"] or "") > item["last_date"]:
            item["last_date"] = row["date"]
    for item in groups.values():
        if item["names"]:
            item["name"] = max(item["names"].items(), key=lambda kv: kv[1])[0]
    return groups


def _build() -> list[dict]:
    """岗位库 + 配置 → 国企入口条目。同一集团的多家分公司并成一行。"""
    entries = load_config()["entries"]
    buckets: dict[str, dict] = {}
    for group in _company_groups().values():
        entry = match_entry(group["name"], entries)
        if entry is None and not is_soe(group["property"]):
            continue
        bucket_id = f"e:{entry['id']}" if entry else f"k:{group['key']}"
        row = buckets.get(bucket_id)
        if row is None:
            row = buckets[bucket_id] = {
                "id": entry["id"] if entry else "",
                "name": entry["name"] if entry else group["name"],
                "url": entry["url"] if entry else "",
                "note": entry["note"] if entry else "",
                "industry": (entry or {}).get("industry", "") or group["industry"],
                "property": SOE_PROPERTY if entry else (group["property"] or SOE_PROPERTY),
                "source": "config" if entry else "property",
                "in_pool": True,
                "job_count": 0,
                "last_date": "",
                "schools": set(),
                "companies": [],
                "pool_keys": [],
            }
        row["job_count"] += group["jobs"]
        row["schools"] |= group["schools"]
        row["last_date"] = max(row["last_date"], group["last_date"])
        row["pool_keys"].append(group["key"])
        if group["name"] and group["name"] not in row["companies"]:
            row["companies"].append(group["name"])
        if not row["industry"] and group["industry"]:
            row["industry"] = group["industry"]

    # 配置里有、岗位库还没有的集团也列出来：链接本身可用，只是暂时没有校招岗位
    seen = {row["id"] for row in buckets.values() if row["id"]}
    for entry in entries:
        if entry["id"] in seen:
            continue
        buckets[f"e:{entry['id']}"] = {
            "id": entry["id"],
            "name": entry["name"],
            "url": entry["url"],
            "note": entry["note"],
            "industry": entry.get("industry", ""),
            "property": SOE_PROPERTY,
            "source": "config",
            "in_pool": False,
            "job_count": 0,
            "last_date": "",
            "schools": set(),
            "companies": [],
            "pool_keys": [],
        }

    rows = []
    for row in buckets.values():
        row["schools"] = sorted(row["schools"])
        row["companies"].sort(key=lambda name: (-len(name), name))
        row["has_url"] = bool(row["url"])
        row["company_count"] = max(1, len(row["companies"]))
        rows.append(row)
    return rows


def _snapshot() -> list[dict]:
    key = _pool_key()
    if _CACHE["key"] != key or _CACHE["rows"] is None:
        _CACHE.update(key=key, rows=_build())
    return _CACHE["rows"]


_SCORE_CACHE: dict = {"key": "", "best": {}}


def _apply_scores(rows: list[dict], data: dict) -> bool:
    """给每行挂上「本企业最高匹配岗位」。返回是否真的评了分。

    只看这些国企下面的岗位，不为了一个入口把全池 2 万条都打一遍；取分走
    `jobs._cached_score`，和「按岗位 / 按公司」共用同一份缓存，先开过岗位列表
    再进国企入口不会二次计算。
    """
    keys = [key for row in rows for key in row.get("pool_keys") or []]
    if not keys:
        return False
    ctx = jobs.resume_context(data)
    cache_key = f"{jobs._pool_key()}|{jobs._resume_key(ctx)}"
    if _SCORE_CACHE["key"] != cache_key:
        _SCORE_CACHE.update(key=cache_key, best=jobs.best_by_company(data, keys))
    best = _SCORE_CACHE["best"]
    for row in rows:
        found = None
        for key in row.get("pool_keys") or []:
            item = best.get(key)
            if item and (found is None or item["score"] > found["score"]):
                found = item
        row["match"] = found
    return True


# ------------------------------------------------------------------ 查询与维护


def listing(keyword: str = "", status: str = "", limit: int = 80, offset: int = 0,
            data: dict | None = None) -> dict:
    """入口列表。status：linked 只看已配链接，missing 只看待补充，留空为全部。

    带 `data`（当前简历）时给每行附 `match`（该公司最高分岗位与结论），并按分数
    从高到低排——国企有三百多家，不排序等于让人自己猜投哪家。
    """
    # 必须是副本：_snapshot() 的行对象是跨请求复用的缓存，直接在上面挂 match 或排序，
    # 会把「带简历」的分数与顺序漏给下一次「不带简历」的请求，换份简历还会读到旧分数。
    rows = [dict(row) for row in _snapshot()]
    scored = _apply_scores(rows, data) if data else False
    text = (keyword or "").strip()
    if text:
        def hit(row: dict) -> bool:
            haystack = " ".join([row["name"], row.get("industry", ""), row.get("note", "")]
                                + row.get("companies", []))
            return text in haystack
        rows = [row for row in rows if hit(row)]
    if status == "linked":
        rows = [row for row in rows if row["has_url"]]
    elif status == "missing":
        rows = [row for row in rows if not row["has_url"]]
    if scored:
        # 有匹配分的排前面；同分时已配招聘链接的优先，再按岗位量
        rows.sort(key=lambda row: (
            (row.get("match") or {}).get("score") is None,
            -int((row.get("match") or {}).get("score") or 0),
            not row["has_url"],
            -row["job_count"],
            row["name"],
        ))
    else:
        # 没开简历时没有分数可排：已配链接的排前面，那是可以直接投的入口
        rows.sort(key=lambda row: (not row["has_url"], -row["job_count"], row["name"]))
    configured = sum(1 for row in rows if row["has_url"])
    return {
        "items": rows[offset:offset + limit],
        "total": len(rows),
        "configured": configured,
        "missing": len(rows) - configured,
        "jobs": sum(row["job_count"] for row in rows),
        "scored": scored,
        "config_path": str(config_path()),
        "config_exists": config_path().exists(),
        "updated_at": load_config()["updated_at"],
    }


def set_link(name: str, url: str, note: str = "", entry_id_text: str = "") -> dict:
    """给某家企业登记招聘链接。已有配置就更新，没有就新建一条（match 取企业全名）。"""
    target = _clean_url(url)
    display = (name or "").strip()
    payload = _read_raw()
    raw_entries = [item for item in payload.get("entries") or [] if isinstance(item, dict)]
    hit = None
    if entry_id_text:
        hit = next((item for item in raw_entries if str(item.get("id") or "") == entry_id_text), None)
    if hit is None and display:
        key = normalize(display)
        hit = next((item for item in raw_entries
                    if normalize(str(item.get("name") or "")) == key
                    or any(normalize(str(alias)) == key for alias in item.get("aliases") or [])), None)
    if hit is None:
        if not display:
            raise ValueError("缺少企业名，无法新增招聘入口")
        hit = {"id": entry_id_text or entry_id(display), "name": display,
               "url": "", "note": "", "match": [display]}
        raw_entries.append(hit)
    hit["url"] = target
    if note.strip():
        hit["note"] = note.strip()
    payload["entries"] = raw_entries
    payload["updated_at"] = datetime.now().strftime("%Y-%m-%d")
    payload.setdefault("version", 1)
    _save_raw(payload)
    return load_config()


def clear_link(entry_id_text: str) -> dict:
    """清空某条配置的链接（条目保留，页面重新回到「待补充」）。"""
    payload = _read_raw()
    raw_entries = [item for item in payload.get("entries") or [] if isinstance(item, dict)]
    hit = next((item for item in raw_entries if str(item.get("id") or "") == entry_id_text), None)
    if hit is None:
        raise KeyError(entry_id_text)
    hit["url"] = ""
    payload["entries"] = raw_entries
    payload["updated_at"] = datetime.now().strftime("%Y-%m-%d")
    _save_raw(payload)
    return load_config()


def stats() -> dict:
    rows = _snapshot()
    configured = sum(1 for row in rows if row["has_url"])
    return {
        "total": len(rows),
        "configured": configured,
        "missing": len(rows) - configured,
        "jobs": sum(row["job_count"] for row in rows),
        "config_path": str(config_path()),
    }
