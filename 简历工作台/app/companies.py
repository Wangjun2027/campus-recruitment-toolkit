# -*- coding: utf-8 -*-
"""公司维度的读写：从岗位库索引取公司身份与画像，并做跨校岗位合并。

岗位库索引由 `<仓库根目录>\\jobkit` 构建（`python -m jobkit.build`），产物是
`岗位库/companies.json`；同目录的 `companies-lite.json` 是只含公司画像与
publish_id 的轻量投影，工作台读它（40MB → 10MB 量级）。
这里只读索引，不重复实现去重与归一——两套规则各写一份，迟早会给出两个不同的
「同一家公司」。索引不存在时退回按企业名计算的稳定键，保证页面仍能按公司分组。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path

from .textnorm import clean_company

BASE_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BASE_DIR.parent  # <仓库根目录>

INDEX_PATH = Path(os.environ.get("COMPANY_INDEX", str(ROOT_DIR / "岗位库" / "companies.json")))

_INDEX_LOCK = threading.Lock()
_INDEX_CACHE: dict[str, tuple[str, "CompanyIndex"]] = {}


def _lite_path(target: Path) -> Path:
    """同名轻量投影：companies.json → companies-lite.json。"""
    return target.with_name(f"{target.stem}-lite{target.suffix}")


def _mtime_ns(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def _preferred_path(path: Path | None = None) -> Path:
    """轻量文件存在且不比全量旧时优先用它；旧了就用全量，避免读到过期画像。"""
    target = Path(path or INDEX_PATH)
    lite = _lite_path(target)
    lite_mtime, full_mtime = _mtime_ns(lite), _mtime_ns(target)
    if lite_mtime is not None and (full_mtime is None or lite_mtime >= full_mtime):
        return lite
    return target


def local_key(company_id: str, name: str) -> str:
    """没有索引时的兜底键：优先平台 company_id，其次清洗后的企业名哈希。"""
    cid = (company_id or "").strip()
    if cid:
        return f"c{cid}"
    text = re.sub(r"\s+", "", clean_company(name or ""))
    if not text:
        return ""
    return "n" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


class CompanyIndex:
    """岗位库索引的只读视图。light=True 时只装公司画像，不建 publish_id 映射。"""

    def __init__(self, payload: dict | None = None, light: bool = False):
        self.payload = payload or {}
        self.light = light
        self.by_publish_id: dict[str, str] = {}
        self.by_name: dict[str, str] = {}
        self.meta: dict[str, dict] = {}
        self.generated_at = ""
        self._load()

    def _load(self) -> None:
        for company in self.payload.get("companies") or []:
            cid = company.get("id") or ""
            if not cid:
                continue
            self.meta[cid] = company
            if self.light:
                continue
            for pid in company.get("publish_ids") or []:
                pid = (pid or "").strip()
                if pid:
                    self.by_publish_id[pid] = cid
            for job in company.get("jobs") or []:
                pid = (job.get("publish_id") or "").strip()
                if pid:
                    self.by_publish_id[pid] = cid
            name = re.sub(r"\s+", "", clean_company(company.get("name") or ""))
            if name:
                self.by_name[name] = cid
        self.generated_at = self.payload.get("generated_at") or ""

    @property
    def ok(self) -> bool:
        return bool(self.meta)

    def lookup(self, publish_id: str, company: str, company_id: str = "") -> str:
        """岗位 → 公司键。按 publish_id 命中优先，其次企业名，最后本地兜底。"""
        pid = (publish_id or "").strip()
        if pid and pid in self.by_publish_id:
            return self.by_publish_id[pid]
        name = re.sub(r"\s+", "", clean_company(company or ""))
        if name and name in self.by_name:
            return self.by_name[name]
        return local_key(company_id, company)

    def profile(self, key: str) -> dict:
        company = self.meta.get(key) or {}
        return {
            "company_id": company.get("company_id") or "",
            "property": company.get("property") or "",
            "industry": company.get("industry") or "",
            "scale": company.get("scale") or "",
            "logo": company.get("logo") or "",
        }


def _load_cached(target: Path, light: bool) -> CompanyIndex:
    """按「路径 + mtime + 大小」缓存；索引重算后第一次调用自动换新。"""
    sig = f"{target}|{_mtime_ns(target)}|{target.stat().st_size if target.exists() else 0}|{int(light)}"
    with _INDEX_LOCK:
        hit = _INDEX_CACHE.get(str(target))
        if hit and hit[0] == sig:
            return hit[1]
    payload: dict = {}
    try:
        with open(target, encoding="utf-8") as fh:
            raw = json.load(fh)
        payload = raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        payload = {}
    index = CompanyIndex(payload, light=light)
    with _INDEX_LOCK:
        _INDEX_CACHE[str(target)] = (sig, index)
        while len(_INDEX_CACHE) > 4:
            _INDEX_CACHE.pop(next(iter(_INDEX_CACHE)))
    return index


def load_index(path: Path | None = None) -> CompanyIndex:
    return _load_cached(_preferred_path(path), light=False)


def load_index_meta(path: Path | None = None) -> CompanyIndex:
    """只关心「索引在不在、有多少家公司」时用：跳过 publish_id/企业名映射。"""
    return _load_cached(_preferred_path(path), light=True)


def index_ok(path: Path | None = None) -> bool:
    return load_index_meta(path).ok


def index_signature(path: Path | None = None) -> str:
    target = _preferred_path(path)
    try:
        return f"{target}@{datetime.fromtimestamp(target.stat().st_mtime):%Y-%m-%d %H:%M:%S}"
    except OSError:
        return ""
