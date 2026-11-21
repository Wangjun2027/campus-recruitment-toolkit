# -*- coding: utf-8 -*-
"""简历工作台后端：上传解析、结构化编辑、版本快照、JD 对齐、导出 DOCX。"""
from __future__ import annotations

import json
import re
import sys
import threading
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import analysis, db, jobs, llm, parsing, pdf_export, portals, tata, tailor

BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"

MAX_PHOTO = 5 * 1024 * 1024
# 简历 id 由后端生成（uuid4 hex 前 12 位），照片接口只接受这个形态，
# 避免把 rid 当通配符带进 glob / 拼路径
_RESUME_ID_RE = re.compile(r"[0-9a-f]{6,32}")

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass


def _startup_sync_jobs() -> None:
    """启动后台任务：爬虫重跑过就同步岗位池。

    这里只同步、不再预热打分。旧版会预热「列表里最近更新的那份简历」，实测预热的是
    7ac9b6962f20（张涛），用户实际打开的是另一份，白跑一遍全池 3.7 万条；预热线程
    还会和首屏请求抢 GIL，/api/health 被拖到 3.6s 才响应。预热改为打开简历时按需触发
    （见 get_resume），并且分片让出 CPU（jobs.warm_resume）。
    """
    try:
        jobs.sync_if_stale()  # 爬虫重跑过就自动换池，不让用户记着手动同步
    except Exception as exc:  # 数据坏了也不能挡住启动
        print(f"[jobs] 自动同步失败：{exc}")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # 建表很快（毫秒级），保留在 import 阶段，测试里直接 import app.main 也能用；
    # 真正耗时的岗位同步放后台，health 先可用。
    threading.Thread(target=_startup_sync_jobs, name="startup-sync", daemon=True).start()
    yield


app = FastAPI(title="简历工作台", version="1.0", lifespan=lifespan)
db.init_db()
jobs.init_db()

MAX_UPLOAD = 15 * 1024 * 1024


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "app": "resume-workbench", "llm": llm.info()}


def _llm_settings_payload(payload: dict) -> dict:
    base_url = str(payload.get("base_url") or "").strip()
    if not re.match(r"^https?://", base_url, re.I):
        raise HTTPException(status_code=400, detail="API 地址必须以 http:// 或 https:// 开头")
    model = str(payload.get("model") or "").strip()
    if not model:
        raise HTTPException(status_code=400, detail="请填写模型名")
    try:
        timeout = float(payload.get("timeout") or llm.DEFAULT_TIMEOUT)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="超时时间必须是数字")
    if not (llm.MIN_TIMEOUT <= timeout <= llm.MAX_TIMEOUT):
        raise HTTPException(status_code=400, detail=f"超时时间需在 {int(llm.MIN_TIMEOUT)}–{int(llm.MAX_TIMEOUT)} 秒之间")
    extra = payload.get("extra")
    if isinstance(extra, str):
        extra = extra.strip()
        if not extra:
            extra = {}
        else:
            try:
                extra = json.loads(extra)
            except json.JSONDecodeError as exc:
                raise HTTPException(status_code=400, detail=f"附加请求参数不是合法 JSON：{exc}") from None
    if extra is None:
        extra = {}
    if not isinstance(extra, dict):
        raise HTTPException(status_code=400, detail="附加请求参数必须是 JSON 对象")
    key = payload.get("api_key")
    if key is not None:
        key = str(key).strip()
        if not key:
            key = None
    return {
        "base_url": base_url,
        "model": model,
        "timeout": timeout,
        "extra": extra,
        "api_key": key,
        "clear_key": bool(payload.get("clear_key")),
    }


@app.get("/api/settings/llm")
def get_llm_settings() -> dict:
    return llm.public_config()


@app.put("/api/settings/llm")
def put_llm_settings(payload: dict = Body(...)) -> dict:
    try:
        cfg = _llm_settings_payload(payload)
        return llm.save_settings(**cfg)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.delete("/api/settings/llm")
def delete_llm_settings() -> dict:
    try:
        return llm.clear_api_key()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.post("/api/settings/llm/test")
async def test_llm_settings(payload: dict = Body(...)) -> dict:
    try:
        cfg = _llm_settings_payload(payload)
    except HTTPException:
        raise
    return await llm.test_connection({
        "base_url": cfg["base_url"],
        "model": cfg["model"],
        "timeout": cfg["timeout"],
        "extra": cfg["extra"],
        "api_key": cfg["api_key"],
    })


@app.get("/api/templates")
def templates() -> dict:
    """模板令牌。前端渲染、打印页、DOCX 导出都读这一份，改一处三边同步。"""
    path = BASE_DIR / "app" / "templates.json"
    return json.loads(path.read_text("utf-8"))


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


@app.post("/api/resumes/{rid}/reparse")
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



@app.get("/api/resumes")
def list_resumes() -> dict:
    return {"items": db.list_resumes()}


@app.post("/api/resumes/new")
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


@app.post("/api/resumes/upload")
async def upload_resume(file: UploadFile = File(...)) -> dict:
    filename = file.filename or "resume.docx"
    raw = await file.read()
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="文件超过 15MB，请压缩后再传")
    if not filename.lower().endswith((".docx", ".pdf", ".txt", ".md")):
        raise HTTPException(status_code=400, detail="只支持 .docx / .pdf / .txt")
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


@app.get("/api/resumes/{rid}")
def get_resume(rid: str) -> dict:
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    # 打开简历就顺手预热岗位打分缓存：用户点「找岗位」时不用等全池 3.6 万条
    jobs.warm_async(item["data"])
    return item


@app.put("/api/resumes/{rid}")
def update_resume(rid: str, payload: dict = Body(...)) -> dict:
    if not db.get_resume(rid):
        raise HTTPException(status_code=404, detail="简历不存在")
    revision = payload.get("revision")
    if revision is not None:
        try:
            revision = int(revision)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="revision 必须是整数") from None
    try:
        return db.update_resume(rid, revision=revision,
                                name=payload.get("name"), target=payload.get("target"),
                                data=payload.get("data"), raw_text=payload.get("raw_text"))
    except db.RevisionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.delete("/api/resumes/{rid}")
def delete_resume(rid: str) -> dict:
    db.delete_resume(rid)
    return {"ok": True}


def _image_kind(raw: bytes) -> str:
    if raw[:3] == b"\xff\xd8\xff":
        return "jpg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    return ""


@app.post("/api/resumes/{rid}/photo")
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


@app.get("/api/resumes/{rid}/photo")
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


@app.delete("/api/resumes/{rid}/photo")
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


@app.get("/api/resumes/{rid}/versions")
def versions(rid: str) -> dict:
    return {"items": db.list_versions(rid)}


@app.post("/api/resumes/{rid}/versions")
def create_version(rid: str, payload: dict = Body(default={})) -> dict:
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    label = (payload.get("label") or "").strip()
    if not label:
        label = f"V{len(db.list_versions(rid)) + 1}"
    return db.add_version(rid, label, item["data"])


@app.post("/api/resumes/{rid}/restore/{vid}")
def restore_version(rid: str, vid: str) -> dict:
    version = db.get_version(rid, vid)
    if not version:
        raise HTTPException(status_code=404, detail="版本不存在")
    return db.update_resume(rid, data=version["data"])


@app.post("/api/analyze")
async def analyze(payload: dict = Body(...)) -> dict:
    rid = payload.get("resume_id", "")
    jd = (payload.get("jd") or "").strip()
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    if not jd:
        raise HTTPException(status_code=400, detail="请先粘贴岗位 JD")
    return await analysis.analyze(item["data"], jd)


@app.post("/api/tailor")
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


@app.post("/api/tailor/apply")
def tailor_apply(payload: dict = Body(...)) -> dict:
    """用户确认后应用选中的 diff；先落快照，再按 revision 乐观锁写回。"""
    rid = payload.get("resume_id", "")
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    revision = payload.get("revision")
    if revision is None:
        raise HTTPException(status_code=400, detail="缺少简历版本号，请刷新后重试")
    try:
        revision = int(revision)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="简历版本号不合法") from None
    if int(item.get("revision") or 0) != revision:
        raise HTTPException(status_code=409, detail="简历已在别处被修改，请刷新后重新生成定制方案")
    try:
        new_data, applied = tailor.apply_edits(item["data"], payload.get("edits"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    snapshot_label = f"AI定制前 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    db.add_version(rid, snapshot_label, item["data"])
    try:
        updated = db.update_resume(rid, revision=revision, data=new_data)
    except db.RevisionConflict:
        raise HTTPException(status_code=409, detail="简历已在别处被修改，请刷新后重试") from None
    return {"ok": True, "applied": applied, "snapshot_label": snapshot_label, "resume": updated}


@app.get("/api/jobs/meta")
def jobs_meta() -> dict:
    return jobs.stats()


@app.post("/api/jobs/sync")
def jobs_sync() -> dict:
    result = jobs.sync()
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("reason", "导入失败"))
    return result


@app.get("/api/jobs")
def jobs_list(school: str = "", q: str = "", limit: int = 120, offset: int = 0,
              resume_id: str = "", kind: str = "", status: str = "") -> dict:
    data = None
    if resume_id:
        item = db.get_resume(resume_id)
        if not item:
            raise HTTPException(status_code=404, detail="简历不存在")
        data = item["data"]
    limit = max(1, min(limit, 500))
    return jobs.query(school=school, keyword=q, limit=limit, offset=offset, data=data,
                      kind=kind, status=status)


@app.get("/api/companies")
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


@app.get("/api/companies/{key}")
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


@app.get("/api/portals")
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


@app.post("/api/portals/link")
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


@app.delete("/api/portals/{pid}/link")
def portals_clear_link(pid: str) -> dict:
    try:
        cfg = portals.clear_link(pid)
    except KeyError:
        raise HTTPException(status_code=404, detail="招聘入口不存在") from None
    return {"ok": True, "config": cfg["path"], "entries": len(cfg["entries"])}


@app.post("/api/jobs/jd")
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


@app.get("/api/applications")
def applications_list() -> dict:
    return {"items": db.list_applications()}


@app.post("/api/applications")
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


@app.get("/api/applications/export")
def applications_export() -> StreamingResponse:
    items = db.list_applications()
    if not items:
        raise HTTPException(status_code=400, detail="投递库还是空的，先加一条再导出")
    # openpyxl 导入实测 0.8s，只在导出时才需要，别让启动为它等
    from . import report

    raw = report.applications_workbook(items)
    name = f"投递库-{datetime.now():%Y%m%d-%H%M}.xlsx"
    return StreamingResponse(
        raw,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=applications.xlsx; filename*=UTF-8''{quote(name)}"},
    )


@app.patch("/api/applications/{app_id}")
def applications_update(app_id: int, payload: dict = Body(...)) -> dict:
    item = db.update_application(
        app_id,
        status=payload.get("status"),
        note=payload.get("note"),
    )
    if not item:
        raise HTTPException(status_code=404, detail="投递记录不存在")
    return {"item": item}


@app.delete("/api/applications/{app_id}")
def applications_delete(app_id: int) -> dict:
    db.delete_application(app_id)
    return {"ok": True}


@app.post("/api/rewrite")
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


@app.post("/api/export")
def export(payload: dict = Body(...)) -> FileResponse:
    rid = payload.get("resume_id", "")
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    if not item["data"].get("sections"):
        raise HTTPException(status_code=400, detail="简历还是空的，先上传或填内容")
    photo_name = (item["data"].get("basics") or {}).get("photo") or ""
    # python-docx 只在导出时用到（0.25s），按需导入
    from . import export_docx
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


@app.get("/api/resumes/{rid}/pdf")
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



# ---------------------------------------------------------------- 塔塔网申同步

@app.get("/api/resumes/{rid}/online-export")
def online_export(rid: str) -> StreamingResponse:
    """导出「网申填写」为 xlsx：51 个基础字段 + 15 个模块，空字段也留着。"""
    item = db.get_resume(rid)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    schema = tata.schema_summary()
    online = (item.get("data") or {}).get("online") or {}
    # openpyxl 体积大，导出网申模板时才加载
    from . import online_sheet
    name = ((item.get("data") or {}).get("basics") or {}).get("name") or item.get("name") or "简历"
    name = "".join(ch for ch in str(name) if ch not in '\\/:*?"<>|').strip() or "简历"
    raw = online_sheet.build_workbook(schema, online, {"name": name, "resume_id": rid})
    filename = f"网申填写_{name}_{datetime.now():%Y%m%d}.xlsx"
    return StreamingResponse(
        iter([raw]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=online.xlsx; filename*=UTF-8''{quote(filename)}"},
    )


@app.post("/api/resumes/{rid}/online-import")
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
    from . import online_sheet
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


@app.get("/api/tata/schema")
def tata_schema(refresh: int = 0) -> dict:
    return tata.schema_summary(tata.get_schema(force=bool(refresh)))


@app.get("/api/tata/form")
def tata_form(resume_id: str) -> dict:
    item = db.get_resume(resume_id)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    return tata.form_values(item["data"])


@app.get("/api/tata/preview")
def tata_preview(resume_id: str, target_name: str = "") -> dict:
    item = db.get_resume(resume_id)
    if not item:
        raise HTTPException(status_code=404, detail="简历不存在")
    return tata.preview(item["data"], target_name)


@app.post("/api/tata/sync")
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


@app.get("/api/tata/jobs")
def tata_jobs(limit: int = 20) -> dict:
    return {"jobs": db.list_tata_jobs(min(max(limit, 1), 100))}


@app.get("/api/tata/jobs/next")
def tata_job_next():
    job = db.claim_tata_job()
    if not job:
        return Response(status_code=204)
    return job


@app.get("/api/tata/jobs/{job_id}")
def tata_job_detail(job_id: str) -> dict:
    job = db.get_tata_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="同步任务不存在")
    return job


@app.post("/api/tata/jobs/{job_id}/result")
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


@app.post("/api/tata/jobs/{job_id}/retry")
def tata_job_retry(job_id: str) -> dict:
    job = db.retry_tata_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="同步任务不存在")
    return job


@app.exception_handler(HTTPException)
async def http_error(_request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.exception_handler(Exception)
async def unhandled_error(_request, exc: Exception) -> JSONResponse:
    """兜底异常也返回 JSON：不然前端 `api()` 拿到的是 HTML 500，提示语变成「Unexpected token <」。"""
    print(f"[api] 未处理异常：{type(exc).__name__} {exc}")
    return JSONResponse(status_code=500, content={"detail": f"{type(exc).__name__}: {exc}"})


if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
