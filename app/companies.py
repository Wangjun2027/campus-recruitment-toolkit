# -*- coding: utf-8 -*-
"""公司维度的读写：从岗位库索引取公司身份与画像，并做跨校岗位合并。

岗位库索引由 `<仓库根目录>\\jobkit` 构建（`python -m jobkit.build`），产物是
`<仓库根目录>\\岗位库\\companies.json`。这里只读它，不重复实现去重与归一——
两套规则各写一份，迟早会给出两个不同的「同一家公司」。
索引不存在时退回按企业名计算的稳定键，保证页面仍能按公司分组。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path

from .textnorm import clean_company

INDEX_PATH = Path(os.environ.get("COMPANY_INDEX", r"<仓库根目录>\岗位库\companies.json"))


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
    """岗位库索引的只读视图。"""

    def __init__(self, payload: dict | None = None):
        self.payload = payload or {}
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


def load_index(path: Path | None = None) -> CompanyIndex:
    target = path or INDEX_PATH
    try:
        with open(target, encoding="utf-8") as fh:
            payload = json.load(fh)
    except (OSError, ValueError):
        return CompanyIndex({})
    return CompanyIndex(payload if isinstance(payload, dict) else {})


def index_signature(path: Path | None = None) -> str:
    target = path or INDEX_PATH
    try:
        return f"{target}@{datetime.fromtimestamp(target.stat().st_mtime):%Y-%m-%d %H:%M:%S}"
    except OSError:
        return ""
