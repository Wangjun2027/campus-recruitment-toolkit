# -*- coding: utf-8 -*-
"""岗位池、公司视图与投递记录接口。"""
from __future__ import annotations

from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import StreamingResponse

from .. import db, jobs

router = APIRouter()

@router.get("/api/jobs/meta")
def jobs_meta() -> dict:
    return jobs.stats()


@router.post("/api/jobs/sync")
def jobs_sync() -> dict:
    result = jobs.sync()
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("reason", "导入失败"))
    return result


@router.get("/api/jobs")
def jobs_list(school: str = "", q: str = "", limit: int = 120, offset: int = 0,
              resume_id: str = "", kind: str = "", status: str = "",
              sort: str = "fresh") -> dict:
    data = None
    if resume_id:
        item = db.get_resume(resume_id)
        if not item:
            raise HTTPException(status_code=404, detail="简历不存在")
        data = item["data"]
    limit = max(1, min(limit, 500))
    return jobs.query(school=school, keyword=q, limit=limit, offset=offset, data=data,
                      kind=kind, status=status, sort=sort)


@router.get("/api/companies")
def companies_list(school: str = "", q: str = "", kind: str = "", limit: int = 30,
                   offset: int = 0, resume_id: str = "", min_jobs: int = 1,
                   keys: str = "") -> dict:
    """按公司分组浏览岗位：公司为一级入口，点进去再取其全部岗位。

    `keys` 用逗号分隔 company_key，把范围限定到某家集团的下属公司——国企入口点
    「校招岗位 N」时用它落到子公司，普通浏览不传。
    """
    data = None
    if resume_id:
        item = db.get_resume(resume_id)
        if not item:
            raise HTTPException(status_code=404, detail="简历不存在")
        data = item["data"]
    scope = [k.strip() for k in keys.split(",") if k.strip()][:200]
    return jobs.company_rows(
        school=school, keyword=q, kind=kind,
        limit=max(1, min(limit, 60)), offset=max(0, offset),
        data=data, min_jobs=max(1, min(min_jobs, 50)),
        keys=scope or None,
    )


@router.get("/api/companies/{key}")
def companies_detail(key: str, kind: str = "", limit: int = 60, offset: int = 0,
                     resume_id: str = "") -> dict:
    data = None
    if resume_id:
        item = db.get_resume(resume_id)
        if not item:
            raise HTTPException(status_code=404, detail="简历不存在")
        data = item["data"]
    return jobs.company_jobs(key, kind=kind, limit=max(1, min(limit, 300)),
                             offset=max(0, offset), data=data)


@router.post("/api/jobs/jd")
def jobs_jd(payload: dict = Body(...)) -> dict:
    jid = payload.get("id")
    if jid is None:
        raise HTTPException(status_code=400, detail="缺少岗位 id")
    job = jobs.get(int(jid))
    if not job:
        raise HTTPException(status_code=404, detail="岗位不存在")
    return {
        "jd": jobs.jd_text(job),
        "id": job["id"],
        "title": job["title"],
        "company": job["company"],
        "kind": job.get("kind", ""),
        "school": job.get("school", ""),
        "date": job.get("date", ""),
        "time": job.get("time", ""),
        "loc": job.get("loc", ""),
        "event_url": job.get("event_url", ""),
        "job_url": job.get("job_url", ""),
    }


@router.get("/api/applications")
def applications_list() -> dict:
    return {"items": db.list_applications()}


@router.post("/api/applications")
def applications_add(payload: dict = Body(...)) -> dict:
    jid = payload.get("job_id")
    if jid is None:
        raise HTTPException(status_code=400, detail="缺少岗位 id")
    job = jobs.get(int(jid))
    if not job:
        raise HTTPException(status_code=404, detail="岗位不存在")
    item = db.add_application(job, str(payload.get("resume_id") or ""),
                              str(payload.get("status") or "已投递"),
                              job_key=jobs.job_key_str(job))
    return {"item": item}


@router.get("/api/applications/export")
def applications_export() -> StreamingResponse:
    items = db.list_applications()
    if not items:
        raise HTTPException(status_code=400, detail="投递库还是空的，先加一条再导出")
    # openpyxl 导入实测 0.8s，只在导出时才需要，别让启动为它等
    from .. import report

    raw = report.applications_workbook(items)
    name = f"投递库-{datetime.now():%Y%m%d-%H%M}.xlsx"
    return StreamingResponse(
        raw,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=applications.xlsx; filename*=UTF-8''{quote(name)}"},
    )


@router.patch("/api/applications/{app_id}")
def applications_update(app_id: int, payload: dict = Body(...)) -> dict:
    item = db.update_application(
        app_id,
        status=payload.get("status"),
        note=payload.get("note"),
    )
    if not item:
        raise HTTPException(status_code=404, detail="投递记录不存在")
    return {"item": item}


@router.delete("/api/applications/{app_id}")
def applications_delete(app_id: int) -> dict:
    db.delete_application(app_id)
    return {"ok": True}
