# -*- coding: utf-8 -*-
"""国企招聘入口接口。"""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException

from .. import db, portals

router = APIRouter()

@router.get("/api/portals")
def portals_list(q: str = "", status: str = "", limit: int = 80, offset: int = 0,
                 resume_id: str = "") -> dict:
    """国有企业招聘入口：企业为一级条目，链接指向企业自有招聘页，不进学校招聘信息页。

    `status` 取 `linked`（已配招聘链接）/ `missing`（待补充），留空为全部。
    条目由「岗位库里性质为国有」与「配置文件登记的集团」两路合并，前者保证不漏，
    后者能把平台没填性质的子公司按集团归并。
    带 `resume_id` 时每条附该公司最高匹配岗与分数，并按分数排序。
    """
    data = None
    if resume_id:
        item = db.get_resume(resume_id)
        if not item:
            raise HTTPException(status_code=404, detail="简历不存在")
        data = item["data"]
    return portals.listing(keyword=q, status=status,
                           limit=max(1, min(limit, 300)), offset=max(0, offset),
                           data=data)


@router.post("/api/portals/link")
def portals_set_link(payload: dict = Body(...)) -> dict:
    """登记 / 更新企业招聘链接：只接受 http(s) 地址，写回 config/soe-portals.json。"""
    try:
        cfg = portals.set_link(
            name=str(payload.get("name") or ""),
            url=str(payload.get("url") or ""),
            note=str(payload.get("note") or ""),
            entry_id_text=str(payload.get("id") or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "config": cfg["path"], "entries": len(cfg["entries"])}


@router.delete("/api/portals/{pid}/link")
def portals_clear_link(pid: str) -> dict:
    try:
        cfg = portals.clear_link(pid)
    except KeyError:
        raise HTTPException(status_code=404, detail="招聘入口不存在") from None
    return {"ok": True, "config": cfg["path"], "entries": len(cfg["entries"])}
