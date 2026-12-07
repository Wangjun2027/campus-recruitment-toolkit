# -*- coding: utf-8 -*-
"""塔塔网申同步任务接口。"""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException, Response

from .. import db, tata

router = APIRouter()

@router.get("/api/tata/schema")
def tata_schema(refresh: int = 0) -> dict:
    return tata.schema_summary(tata.get_schema(force=bool(refresh)))


@router.get("/api/tata/form")
def tata_form(resume_id: str) -> dict:
    item = db.get_resume(resume_id)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    return tata.form_values(item["data"])


@router.get("/api/tata/preview")
def tata_preview(resume_id: str, target_name: str = "") -> dict:
    item = db.get_resume(resume_id)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    return tata.preview(item["data"], target_name)


@router.post("/api/tata/sync")
def tata_sync(payload: dict = Body(...)) -> dict:
    rid = str(payload.get("resume_id") or "").strip()
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    target = str(payload.get("target_name") or "").strip()
    built = tata.build_payload(item["data"], target)
    written = built["payload"]
    if not any(k != "resume_name" and v for k, v in written.items()):
        raise HTTPException(status_code=400, detail="这份简历还没有可写入塔塔的内容")
    active = db.find_active_tata_job(rid)
    if active:
        return {"job": db.get_tata_job(active["id"]), "summary": tata.summarize(built), "reused": True}
    job = db.create_tata_job(rid, built["resume_name"], written)
    return {
        "job": db.get_tata_job(job["id"]),
        "summary": tata.summarize(built),
        "reused": False,
    }


@router.get("/api/tata/jobs")
def tata_jobs(limit: int = 20) -> dict:
    return {"jobs": db.list_tata_jobs(min(max(limit, 1), 100))}


@router.get("/api/tata/jobs/next")
def tata_job_next():
    job = db.claim_tata_job()
    if not job:
        return Response(status_code=204)
    return job


@router.get("/api/tata/jobs/{job_id}")
def tata_job_detail(job_id: str) -> dict:
    job = db.get_tata_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="同步任务不存在")
    return job


@router.post("/api/tata/jobs/{job_id}/result")
def tata_job_result(job_id: str, payload: dict = Body(...)) -> dict:
    job = db.finish_tata_job(
        job_id,
        bool(payload.get("ok")),
        str(payload.get("message") or ""),
        str(payload.get("tata_resume_id") or ""),
    )
    if not job:
        raise HTTPException(status_code=404, detail="同步任务不存在")
    return job


@router.post("/api/tata/jobs/{job_id}/retry")
def tata_job_retry(job_id: str) -> dict:
    job = db.retry_tata_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="同步任务不存在")
    return job
