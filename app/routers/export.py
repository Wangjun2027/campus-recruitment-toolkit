# -*- coding: utf-8 -*-
"""DOCX / PDF / 网申表格导出与导入接口。"""
from __future__ import annotations

import uuid
from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Body, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

from .. import db, pdf_export, tata

router = APIRouter()

@router.post("/api/export")
def export(payload: dict = Body(...)) -> FileResponse:
    rid = payload.get("resume_id", "")
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    if not item["data"].get("sections"):
        raise HTTPException(status_code=400, detail="简历还是空的，先上传或填内容")
    photo_name = (item["data"].get("basics") or {}).get("photo") or ""
    # python-docx 只在导出时用到（0.25s），按需导入
    from .. import export_docx
    # 同上：basics.photo 可被改成任意路径，只认 photos 目录里的纯文件名
    photo_path = db.photo_file(photo_name)
    raw, filename = export_docx.build_docx(item["data"], photo_path)
    out_path = db.EXPORT_DIR / f"{uuid.uuid4().hex[:8]}_{filename}"
    out_path.write_bytes(raw)
    return FileResponse(
        path=out_path,
        filename=filename,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


@router.get("/api/resumes/{rid}/pdf")
def export_pdf(rid: str, request: Request, design: str = "") -> Response:
    """打印成 PDF。走的是 /print.html 那一份 DOM，所以和预览逐像素一致。"""
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    if not item["data"].get("sections"):
        raise HTTPException(status_code=400, detail="简历还是空的，先上传或填内容")
    base = str(request.base_url).rstrip("/")
    url = f"{base}/print.html?id={quote(rid)}"
    if design:
        url += f"&design={quote(design)}"
    try:
        raw = pdf_export.render(url)
    except pdf_export.PdfError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    name = ((item["data"].get("basics") or {}).get("name") or item["name"] or "简历").strip()
    name = "".join(ch for ch in name if ch not in '\\/:*?"<>|') or "简历"
    filename = f"{name}_{datetime.now().strftime('%Y%m%d')}.pdf"
    return Response(
        content=raw,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.get("/api/resumes/{rid}/online-export")
def online_export(rid: str) -> StreamingResponse:
    """导出「网申填写」为 xlsx：51 个基础字段 + 15 个模块，空字段也留着。"""
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    schema = tata.schema_summary()
    online = (item.get("data") or {}).get("online") or {}
    # openpyxl 体积大，导出网申模板时才加载
    from .. import online_sheet
    name = ((item.get("data") or {}).get("basics") or {}).get("name") or item.get("name") or "简历"
    name = "".join(ch for ch in str(name) if ch not in '\\/:*?"<>|').strip() or "简历"
    raw = online_sheet.build_workbook(schema, online, {"name": name, "resume_id": rid})
    filename = f"网申填写_{name}_{datetime.now():%Y%m%d}.xlsx"
    return StreamingResponse(
        iter([raw]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=online.xlsx; filename*=UTF-8''{quote(filename)}"},
    )


@router.post("/api/resumes/{rid}/online-import")
async def online_import(
    rid: str,
    file: UploadFile = File(...),
    apply: bool = Form(False),
    mode: str = Form("merge"),
    revision: int | None = Form(None),
) -> dict:
    """导入 xlsx。apply=false 只解析并返回将发生的改动，确认后再传 apply=true 落库。"""
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="文件是空的")
    from .. import online_sheet
    if len(raw) > online_sheet.MAX_BYTES:
        raise HTTPException(status_code=400, detail="文件超过 4 MB，可能选错了文件")

    schema = tata.schema_summary()
    try:
        parsed = online_sheet.parse_workbook(raw, schema)
    except online_sheet.SheetError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    result = {
        "ok": parsed["ok"],
        "apply": bool(apply),
        "mode": mode,
        "filename": file.filename or "",
        "template": parsed["template"],
        "errors": parsed["errors"],
        "error_count": parsed["error_count"],
        "warnings": parsed["warnings"],
        "stats": parsed["stats"],
        "version": parsed["template"]["version"],
        "missing_required": parsed["missing_required"],
    }
    # 结构或数据有错：预览照常返回清单，真正写入一律拒绝，避免带错落库
    if not parsed["ok"]:
        if apply:
            raise HTTPException(
                status_code=400,
                detail=f"文件有 {parsed['error_count']} 处错误，未写入。请按导入核对里的提示修改后重试",
            )
        return result
    if apply and mode == "replace" and parsed["missing_required"]:
        raise HTTPException(
            status_code=400,
            detail="替换模式会清空文件里空着的字段，但必填项没有值：" + "、".join(parsed["missing_required"]),
        )
    # 替换模式是「以这份文件为准」：缺模块表就等于清空该模块，必须先拦住
    if apply and mode == "replace" and parsed.get("missing_module_sheets"):
        raise HTTPException(
            status_code=400,
            detail="替换模式下这些模块的工作表不存在，导入会清空对应数据："
                   + "、".join(parsed["missing_module_sheets"]) + "；请恢复工作表或改用合并模式",
        )

    merged, diff = online_sheet.apply_to_online(
        (item.get("data") or {}).get("online") or {}, parsed, mode,
    )
    result["diff"] = diff
    if not apply:
        return result

    data = dict(item.get("data") or {})
    data["online"] = merged
    try:
        updated = db.update_resume(rid, revision=revision, data=data)
    except db.RevisionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    result["revision"] = (updated or {}).get("revision")
    return result
