# -*- coding: utf-8 -*-
"""LLM 设置与模板令牌接口。"""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException

from .. import llm

router = APIRouter()
BASE_DIR = Path(__file__).resolve().parents[2]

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


@router.get("/api/settings/llm")
def get_llm_settings() -> dict:
    return llm.public_config()


@router.put("/api/settings/llm")
def put_llm_settings(payload: dict = Body(...)) -> dict:
    try:
        cfg = _llm_settings_payload(payload)
        return llm.save_settings(**cfg)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.delete("/api/settings/llm")
def delete_llm_settings() -> dict:
    try:
        return llm.clear_api_key()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/api/settings/llm/test")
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


@router.get("/api/templates")
def templates() -> dict:
    """模板令牌。前端渲染、打印页、DOCX 导出都读这一份，改一处三边同步。"""
    path = BASE_DIR / "app" / "templates.json"
    return json.loads(path.read_text("utf-8"))
