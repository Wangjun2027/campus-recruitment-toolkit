# -*- coding: utf-8 -*-
"""简历 CRUD、重新解析与版本快照接口。"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Body, File, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from .. import db, jobs, parsing

router = APIRouter()

MAX_UPLOAD = 15 * 1024 * 1024

SEAM_START = "、，,；;：:。）」』"


def _counts(data: dict) -> dict:
    sections = data.get("sections") or []
    entries = [e for s in sections if s.get("type") == "entries" for e in (s.get("entries") or [])]
    return {
        "sections": len(sections),
        "entries": len(entries),
        "bullets": sum(len(e.get("bullets") or []) for e in entries),
        "suspect": sum(
            1 for e in entries for b in (e.get("bullets") or [])
            if str(b or "").strip() and str(b).strip()[0] in SEAM_START
        ),
    }


def _source_file(item: dict) -> Path | None:
    """找这份简历的原始上传文件：先看 file_path，再按上传时的文件名匹配。"""
    file_path = (item.get("file_path") or "").strip()
    if file_path:
        candidate = Path(file_path)
        if candidate.exists():
            return candidate
    source = (item.get("source") or "").strip()
    if not source:
        return None
    hits = [p for p in db.UPLOAD_DIR.glob(f"*_{source}") if p.is_file()]
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        hits.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return hits[0]
    return None


def _section_index(sections: list[dict]) -> dict[tuple[str, int], dict]:
    """按「归一标题 + 同名序号」给章节编号。序号只在同名标题内递增，插别的章节不会串位。

    标题先过 parsing.canonical_section_title：实习经历/实践经历这类别名算同一章节，
    否则旧库的「实习经历」会和新解析的「工作/实习经历」重复保留。
    """
    index: dict[tuple[str, int], dict] = {}
    seq: dict[str, int] = {}
    for section in sections:
        title = parsing.canonical_section_title(section.get("title"))
        order = seq.get(title, 0)
        seq[title] = order + 1
        index[(title, order)] = section
    return index


def _section_size(section: dict) -> tuple[int, int]:
    """(条目数/行数, 要点数)，用于前后对比。"""
    if section.get("type") == "entries":
        entries = section.get("entries") or []
        return len(entries), sum(len(e.get("bullets") or []) for e in entries)
    return len([l for l in (section.get("text") or "").splitlines() if l.strip()]), 0


def _is_blank_section(section: dict) -> bool:
    """章节里一个字都没有。

    旧版解析器会给「奖惩情况」这类识别到标题但抽不出正文的章节留一个
    `entries: [{header: '', bullets: ['']}]` 的空壳；按标题保留用户章节时
    必须把这种空壳排除，否则重解析会把垃圾章节复活，还算进「已保留」误导人。
    """
    if section.get("type") == "entries":
        for entry in section.get("entries") or []:
            if (entry.get("header") or "").strip():
                return False
            if any(str(b).strip() for b in (entry.get("bullets") or [])):
                return False
        return True
    return not (section.get("text") or "").strip()


def _section_diff(old_sections: list[dict], new_sections: list[dict]) -> list[dict]:
    """逐章节差异：新增 / 删除 / 变化 / 保留（源文件里没有、按原样保留的旧章节）。"""
    old_index = _section_index(old_sections)
    new_index = _section_index(new_sections)
    new_titles = {key[0] for key in new_index}
    rows: list[dict] = []
    for key, section in new_index.items():
        title = (section.get("title") or "").strip() or key[0]
        before = old_index.get(key)
        after_entries, after_bullets = _section_size(section)
        if before is None:
            rows.append({"title": title, "action": "新增", "before": [0, 0],
                         "after": [after_entries, after_bullets]})
            continue
        before_entries, before_bullets = _section_size(before)
        action = "不变" if (before_entries, before_bullets) == (after_entries, after_bullets) else "变化"
        rows.append({"title": title, "action": action,
                     "before": [before_entries, before_bullets],
                     "after": [after_entries, after_bullets]})
    for key, section in old_index.items():
        if key in new_index:
            continue
        title = (section.get("title") or "").strip() or key[0]
        before_entries, before_bullets = _section_size(section)
        blank = _is_blank_section(section)
        if title in new_titles:
            action, reason = "删除", "duplicate"   # 旧版解析器的重复章节
        elif blank:
            action, reason = "删除", "blank"       # 空壳章节，保留下来只是垃圾
        else:
            action, reason = "保留", ""
        row = {"title": title, "action": action,
               "before": [before_entries, before_bullets], "after": [0, 0]}
        if reason:
            row["reason"] = reason
        rows.append(row)
    return rows


def _merge_sections(old_sections: list[dict], new_sections: list[dict]) -> tuple[list[dict], int]:
    """用新解析结果替换匹配到的章节，保留其 ID / 隐藏状态；用户自己加的章节原样接在后面。

    不做文本比对猜测：只按「标题 + 同名序号」认章节。同标题多出来的旧章节是旧版解析器
    产生的重复章节，丢弃并在 diff 里标「删除」；空壳章节同样丢弃；标题对不上且有内容的
    旧章节保留，绝不静默删。
    """
    old_index = _section_index(old_sections)
    new_titles = {parsing.canonical_section_title(s.get("title")) for s in new_sections}
    seq: dict[str, int] = {}
    merged: list[dict] = []
    for section in new_sections:
        title = (section.get("title") or "").strip()
        order = seq.get(title, 0)
        seq[title] = order + 1
        old = old_index.get((parsing.canonical_section_title(title), order))
        if old:
            section["id"] = old.get("id") or section.get("id")
            if old.get("hidden"):
                section["hidden"] = True
        merged.append(section)

    kept = 0
    for key, section in old_index.items():
        title = key[0]
        if title in new_titles:
            continue
        if _is_blank_section(section):
            continue
        section["kept"] = True
        merged.append(section)
        kept += 1
    return merged, kept


@router.post("/api/resumes/{rid}/reparse")
def reparse_resume(rid: str, dry: int = 1) -> dict:
    """用原始上传文件重新解析。

    为什么需要它：旧版解析会把 PDF 的换行当成新要点，库里留下「、排列方式…」这类残句；
    而原文里的项目符号在入库时已经剥掉，事后无法用文本规则可靠地区分「换行」和「新条目」
    （实测张涛是换行、张伟是两条，两者长度特征完全一样）。重新解析时符号还在，能判准。

    `dry=1`（默认）只返回逐章节差异，不写库；`dry=0` 才写入，写入前自动备份整份简历。
    写入时只替换「标题 + 同名序号」能对上的章节，章节 ID 与隐藏状态保留；
    源文件里没有的章节（用户自己加的）原样保留，不静默删。
    """
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    path = _source_file(item)
    if not path:
        raise HTTPException(status_code=400, detail="找不到原始上传文件（空白创建或旧版上传的简历没有源文件），只能手工改")
    try:
        raw = path.read_bytes()
        text = parsing.extract_text(path.name, raw)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"读取源文件失败：{exc}") from exc
    if not text.strip():
        raise HTTPException(status_code=400, detail="源文件抽不出文字，无法重新解析")

    parsed = parsing.parse_resume_text(text)
    old = item.get("data") or {}
    parsed["design"] = old.get("design") or "wangsh"
    # 解析读不出来、但用户手工补过的字段保留下来，别把人填的东西冲掉
    merged_basics = dict(parsed.get("basics") or {})
    for key, value in (old.get("basics") or {}).items():
        if value and not merged_basics.get(key):
            merged_basics[key] = value
    parsed["basics"] = merged_basics

    old_sections = old.get("sections") or []
    new_sections = parsed.get("sections") or []
    diff = _section_diff(old_sections, new_sections)
    sections, kept = _merge_sections(old_sections, new_sections)
    parsed["sections"] = sections
    result = {
        "source": path.name,
        "before": _counts(old),
        "after": _counts(parsed),
        "sections": diff,
        "kept": kept,
    }
    if dry:
        return {"ok": True, "dry": True, **result}

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = db.DATA_DIR / "backup" / f"{rid}_before_reparse_{stamp}.json"
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_text(json.dumps(item, ensure_ascii=False, indent=2), encoding="utf-8")
    db.update_resume(rid, data=parsed, raw_text=text)
    return {"ok": True, "dry": False, **result, "backup": str(backup)}


@router.get("/api/resumes")
def list_resumes() -> dict:
    return {"items": db.list_resumes()}


@router.post("/api/resumes/new")
def new_resume(payload: dict = Body(default={})) -> dict:
    name = (payload.get("name") or "未命名简历").strip()
    data = {
        "basics": {"name": "", "headline": "", "phone": "", "email": "", "city": "", "links": []},
        "design": "wangsh",
        "sections": [
            {"id": "edu00001", "title": "教育经历", "type": "entries", "entries": [
                {"header": "", "meta": "", "bullets": []}]},
            {"id": "exp00001", "title": "工作/实习经历", "type": "entries", "entries": [
                {"header": "", "meta": "", "bullets": []}]},
            {"id": "prj00001", "title": "项目经历", "type": "entries", "entries": [
                {"header": "", "meta": "", "bullets": []}]},
            {"id": "skl00001", "title": "技能证书", "type": "text", "text": ""},
        ],
    }
    return db.create_resume(name, "", "空白创建", "", data)


@router.post("/api/resumes/upload")
async def upload_resume(file: UploadFile = File(...)) -> dict:
    filename = file.filename or "resume.docx"
    raw = bytearray()
    try:
        # 分块读取并在超过上限时立即中止，避免先把任意大的上传整体载入内存。
        while chunk := await file.read(1024 * 1024):
            if len(raw) + len(chunk) > MAX_UPLOAD:
                raise HTTPException(status_code=413, detail="文件超过 15MB，请压缩后再传")
            raw.extend(chunk)
    finally:
        await file.close()
    raw = bytes(raw)
    if not raw:
        raise HTTPException(status_code=400, detail="文件内容为空，请选择有效简历")
    if not filename.lower().endswith((".docx", ".pdf", ".txt", ".md")):
        raise HTTPException(status_code=400, detail="只支持 .docx / .pdf / .txt / .md")
    try:
        # OCR 是同步 CPU 任务（首次扫描件还要加载模型），放到线程池里，
        # 避免一个扫描件上传把整个工作台的事件循环卡住。
        text = await run_in_threadpool(parsing.extract_text, filename, raw)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"解析失败：{type(exc).__name__} {exc}") from exc
    if not text.strip():
        raise HTTPException(status_code=400, detail="没读到文字。扫描件 PDF 的 OCR 也没识别出内容，请改传文字版或直接粘贴文本。")

    data = parsing.parse_resume_text(text)
    data.setdefault("design", "wangsh")
    name = (data["basics"].get("name") or Path(filename).stem)[:40]
    save_path = db.UPLOAD_DIR / f"{uuid.uuid4().hex[:8]}_{Path(filename).name}"
    save_path.write_bytes(raw)
    return db.create_resume(name, "", filename, text, data, file_path=str(save_path))


@router.get("/api/resumes/{rid}")
def get_resume(rid: str) -> dict:
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    # 打开简历就顺手预热岗位打分缓存：用户点「找岗位」时不用等全池 3.6 万条
    jobs.warm_async(item["data"])
    return item


@router.put("/api/resumes/{rid}")
def update_resume(rid: str, payload: dict = Body(...)) -> dict:
    if not db.get_resume(rid):
        raise HTTPException(status_code=404, detail="简历不存在")
    revision = payload.get("revision")
    if revision is not None:
        try:
            revision = int(revision)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="revision 必须是整数") from None
    data = payload.get("data")
    if data is not None and not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="data 必须是简历 JSON 对象")
    name = payload.get("name")
    if name is not None and not isinstance(name, str):
        raise HTTPException(status_code=400, detail="name 必须是字符串")
    try:
        updated = db.update_resume(rid, revision=revision,
                                   name=name, target=payload.get("target"),
                                   data=data, raw_text=payload.get("raw_text"))
        if not updated:
            raise HTTPException(status_code=404, detail="简历不存在")
        return updated
    except db.RevisionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.patch("/api/resumes/{rid}")
def rename_resume(rid: str, payload: dict = Body(...)) -> dict:
    """只改简历库里的名称。名称是用户在库里区分各版的标题，不是简历里的姓名。"""
    if not db.get_resume(rid):
        raise HTTPException(status_code=404, detail="简历不存在")
    name = payload.get("name")
    if not isinstance(name, str):
        raise HTTPException(status_code=400, detail="name 必须是字符串")
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="简历名称不能为空")
    if len(name) > 60:
        raise HTTPException(status_code=400, detail="简历名称最多 60 个字")
    item = db.rename_resume(rid, name)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    return item


@router.delete("/api/resumes/{rid}")
def delete_resume(rid: str) -> dict:
    db.delete_resume(rid)
    return {"ok": True}


@router.get("/api/resumes/{rid}/versions")
def versions(rid: str) -> dict:
    return {"items": db.list_versions(rid)}


@router.post("/api/resumes/{rid}/versions")
def create_version(rid: str, payload: dict = Body(default={})) -> dict:
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    label = (payload.get("label") or "").strip()
    if not label:
        label = f"V{len(db.list_versions(rid)) + 1}"
    return db.add_version(rid, label, item["data"])


@router.post("/api/resumes/{rid}/restore/{vid}")
def restore_version(rid: str, vid: str) -> dict:
    version = db.get_version(rid, vid)
    if not version:
        raise HTTPException(status_code=404, detail="版本不存在")
    return db.update_resume(rid, data=version["data"])
