# -*- coding: utf-8 -*-
"""简历工作台后端装配：应用创建、启动任务、异常处理与静态资源挂载。

各域接口在 ``app/routers/`` 下按 APIRouter 拆分；main.py 只负责装配，
路由路径、方法、请求/响应模型与拆分前完全一致。
"""
from __future__ import annotations

import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import db, jobs, llm
from .routers import analysis, export, photos, portals, resumes, settings, tata
from .routers import jobs as jobs_router

BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass


def _startup_sync_jobs() -> None:
    """启动后台任务：爬虫重跑过就同步岗位池。"""
    try:
        jobs.sync_if_stale()
    except Exception as exc:  # noqa: BLE001
        print(f"[jobs] 自动同步失败：{exc}")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    threading.Thread(target=_startup_sync_jobs, name="startup-sync", daemon=True).start()
    yield


app = FastAPI(title="简历工作台", version="1.0", lifespan=lifespan)
db.init_db()
jobs.init_db()


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "app": "resume-workbench", "llm": llm.info()}


app.include_router(settings.router)
app.include_router(resumes.router)
app.include_router(photos.router)
app.include_router(analysis.router)
app.include_router(jobs_router.router)
app.include_router(portals.router)
app.include_router(export.router)
app.include_router(tata.router)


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
