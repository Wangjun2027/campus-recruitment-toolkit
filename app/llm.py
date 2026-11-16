"""大模型调用（OpenAI 兼容协议）。未配置 key 时全部功能自动降级为规则模式。"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import httpx

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env() -> None:
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_env()

BASE_URL = os.environ.get("LLM_BASE_URL", "").rstrip("/")
API_KEY = os.environ.get("LLM_API_KEY", "")
MODEL = os.environ.get("LLM_MODEL", "gpt-4o-mini")
TIMEOUT = float(os.environ.get("LLM_TIMEOUT", "60"))

last_error: str = ""


def configured() -> bool:
    return bool(BASE_URL and API_KEY)


def info() -> dict:
    return {
        "configured": configured(),
        "model": MODEL if configured() else "",
        "base_url": BASE_URL if configured() else "",
        "error": last_error,
    }


def _loads(content: str) -> dict | None:
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```[a-zA-Z]*\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        start, end = content.find("{"), content.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(content[start:end + 1])
            except json.JSONDecodeError:
                return None
    return None


async def chat_json(system: str, user: str) -> dict | None:
    global last_error
    if not configured():
        last_error = "未配置 LLM_API_KEY"
        return None
    payload = {
        "model": MODEL,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            resp = await client.post(
                f"{BASE_URL}/chat/completions",
                headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
                json=payload,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
        parsed = _loads(content)
        if parsed is None:
            last_error = "模型返回内容不是合法 JSON"
        else:
            last_error = ""
        return parsed
    except Exception as exc:  # noqa: BLE001 - 任何失败都降级为规则模式
        last_error = f"{type(exc).__name__}: {exc}"[:300]
        return None
