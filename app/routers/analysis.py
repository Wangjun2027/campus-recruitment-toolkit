# -*- coding: utf-8 -*-
"""JD 分析、定制改写、简历专家与单条重写接口。"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Body, HTTPException

from .. import analysis, db, expert, tailor

router = APIRouter()


def _apply_selected(rid: str, item: dict, revision, edits, label_prefix: str,
                    conflict_detail: str) -> dict:
    """用户确认后应用选中的 diff；先落快照，再按 revision 乐观锁写回。"""
    if revision is None:
        raise HTTPException(status_code=400, detail="缺少简历版本号，请刷新后重试")
    try:
        revision = int(revision)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="简历版本号不合法") from None
    if int(item.get("revision") or 0) != revision:
        raise HTTPException(status_code=409, detail=conflict_detail)
    try:
        new_data, applied = tailor.apply_edits(item["data"], edits)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    snapshot_label = f"{label_prefix} {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    db.add_version(rid, snapshot_label, item["data"])
    try:
        updated = db.update_resume(rid, revision=revision, data=new_data)
    except db.RevisionConflict:
        raise HTTPException(status_code=409, detail="简历已在别处被修改，请刷新后重试") from None
    return {"ok": True, "applied": applied, "snapshot_label": snapshot_label, "resume": updated}


@router.post("/api/analyze")
async def analyze(payload: dict = Body(...)) -> dict:
    rid = payload.get("resume_id", "")
    jd = (payload.get("jd") or "").strip()
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    if not jd:
        raise HTTPException(status_code=400, detail="请先粘贴岗位 JD")
    return await analysis.analyze(item["data"], jd)


@router.post("/api/tailor")
async def tailor_generate(payload: dict = Body(...)) -> dict:
    """按 JD 生成逐条改写建议，只返回 diff，不写库。"""
    rid = payload.get("resume_id", "")
    jd = (payload.get("jd") or "").strip()
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    if not jd:
        raise HTTPException(status_code=400, detail="请先粘贴岗位 JD")
    try:
        max_edits = int(payload.get("max_edits") or 12)
    except (TypeError, ValueError):
        max_edits = 12
    try:
        result = await tailor.generate(item["data"], jd, max_edits=max(1, min(20, max_edits)))
    except tailor.TailorError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    result["resume_revision"] = item.get("revision")
    return result


@router.post("/api/tailor/apply")
def tailor_apply(payload: dict = Body(...)) -> dict:
    """用户确认后应用选中的 diff；先落快照，再按 revision 乐观锁写回。"""
    rid = payload.get("resume_id", "")
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    return _apply_selected(
        rid, item, payload.get("revision"), payload.get("edits"),
        "AI定制前", "简历已在别处被修改，请刷新后重新生成定制方案",
    )


@router.post("/api/expert")
async def expert_generate(payload: dict = Body(...)) -> dict:
    """整份简历诊断；JD 可选。只返回分析和 diff，不写库。"""
    rid = payload.get("resume_id", "")
    jd = (payload.get("jd") or "").strip()
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    try:
        max_edits = int(payload.get("max_edits") or 10)
    except (TypeError, ValueError):
        max_edits = 10
    try:
        result = await expert.generate(item["data"], jd, max_edits=max(1, min(20, max_edits)))
    except expert.ExpertError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    result["resume_revision"] = item.get("revision")
    return result


@router.post("/api/expert/apply")
def expert_apply(payload: dict = Body(...)) -> dict:
    """应用专家给出的替换句；同样先落快照，再按 revision 写回。"""
    rid = payload.get("resume_id", "")
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    return _apply_selected(
        rid, item, payload.get("revision"), payload.get("edits"),
        "简历专家修改前", "简历已在别处被修改，请刷新后重新诊断",
    )


@router.post("/api/rewrite")
async def rewrite(payload: dict = Body(...)) -> dict:
    rid = payload.get("resume_id", "")
    jd = (payload.get("jd") or "").strip()
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    return await analysis.rewrite(
        item["data"], jd,
        payload.get("section_id", ""),
        int(payload.get("entry_index", 0)),
        payload.get("bullet_index"),
    )
