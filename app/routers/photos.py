# -*- coding: utf-8 -*-
"""证件照上传、读取与删除接口。"""
from __future__ import annotations

import re

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .. import db

router = APIRouter()

MAX_PHOTO = 5 * 1024 * 1024

_RESUME_ID_RE = re.compile(r"[0-9a-f]{6,32}")

def _image_kind(raw: bytes) -> str:
    if raw[:3] == b"\xff\xd8\xff":
        return "jpg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    return ""


@router.post("/api/resumes/{rid}/photo")
async def upload_photo(rid: str, file: UploadFile = File(...),
                       revision: int | None = Form(None)) -> dict:
    """上传证件照：先合并未保存的编辑，再只改 basics.photo。

    旧版把读到的整份 data 写回，会把防抖窗口里的编辑、另一标签页的修改一起覆盖；
    现在走 set_photo 的读-改-写 + 乐观锁，revision 不一致直接 409。
    """
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    raw = await file.read()
    if len(raw) > MAX_PHOTO:
        raise HTTPException(status_code=413, detail="照片超过 5MB，请压缩后再传")
    kind = _image_kind(raw)
    if not kind:
        raise HTTPException(status_code=400, detail="只支持 JPG / PNG 的证件照")
    base_revision = item.get("revision", 0)
    if revision is not None and int(revision) != int(base_revision):
        raise HTTPException(status_code=409, detail="简历已在别处被修改，请先保存/刷新再上传照片")
    # 先写临时文件：数据库更新失败时旧照片还在，不会两头空
    tmp = db.PHOTO_DIR / f"{rid}.{kind}.new"
    tmp.write_bytes(raw)
    try:
        updated = db.set_photo(rid, f"{rid}.{kind}", revision=base_revision)
    except db.RevisionConflict as exc:
        tmp.unlink(missing_ok=True)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    tmp.replace(db.PHOTO_DIR / f"{rid}.{kind}")
    for old in db.PHOTO_DIR.glob(f"{rid}.*"):
        if old.name == f"{rid}.{kind}" or old.name.endswith(".new"):
            continue
        try:
            old.unlink()
        except OSError:
            pass
    return updated


@router.get("/api/resumes/{rid}/photo")
def get_photo(rid: str) -> FileResponse:
    """按库里的 basics.photo 返回照片，不再拿 rid 拼 glob。

    旧实现 `PHOTO_DIR.glob(f"{rid}.*")` 会把 rid 当通配符：`/api/resumes/*/photo`
    能命中任意一份简历的照片（实测 200 + 111KB）。这里先校验 id 形态，再以库里的
    文件名为准，顺带解决「同 rid 有多张旧图时按字典序返回错的那张」。
    """
    if not _RESUME_ID_RE.fullmatch(rid):
        raise HTTPException(status_code=404, detail="没有照片")
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="没有照片")
    name = ((item["data"].get("basics") or {}).get("photo") or "").strip()
    path = db.photo_file(name)
    if not path:
        raise HTTPException(status_code=404, detail="没有照片")
    media = "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    return FileResponse(path=path, media_type=media)


@router.delete("/api/resumes/{rid}/photo")
def delete_photo(rid: str, revision: int) -> dict:
    """删照片必须带当前 revision：之前不传就能删，等于绕过了乐观锁。"""
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    base_revision = item.get("revision", 0)
    if int(revision) != int(base_revision):
        raise HTTPException(status_code=409, detail="简历已在别处被修改，请先保存/刷新再删除照片")
    old_name = ((item["data"].get("basics") or {}).get("photo") or "").strip()
    try:
        updated = db.set_photo(rid, "", revision=base_revision)
    except db.RevisionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    # 只删库里记的那一张，不再按 rid 通配删整个前缀
    target = db.photo_file(old_name)
    if target:
        try:
            target.unlink()
        except OSError:
            pass
    return updated
