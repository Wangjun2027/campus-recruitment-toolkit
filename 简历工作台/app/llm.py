"""大模型调用（OpenAI 兼容协议）。未配置 key 时全部功能自动降级为规则模式。

配置优先级：``data/llm.json``（界面写入） > ``.env`` > 默认值。
界面写入只落在本机 data 目录，不会随代码提交，也不会出现在 GET 接口里。
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import httpx

BASE_DIR = Path(__file__).resolve().parent.parent
SETTINGS_PATH = BASE_DIR / "data" / "llm.json"

DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_TIMEOUT = 60.0
MIN_TIMEOUT = 5.0
MAX_TIMEOUT = 300.0

# 这些字段由客户端控制，界面里的“附加请求参数”不允许覆盖。
_RESERVED_PAYLOAD = {"model", "messages", "stream"}

last_error: str = ""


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
MODEL = os.environ.get("LLM_MODEL", DEFAULT_MODEL)
TIMEOUT = float(os.environ.get("LLM_TIMEOUT", str(DEFAULT_TIMEOUT)) or DEFAULT_TIMEOUT)
EXTRA: dict = {}


def _clean_base(value: str) -> str:
    return (value or "").strip().rstrip("/")


def _clean_extra(value) -> dict:
    if not isinstance(value, dict):
        return {}
    return {str(k): v for k, v in value.items() if str(k) not in _RESERVED_PAYLOAD}


def _apply_settings(data: dict) -> None:
    """把一个配置字典写进模块级运行态；调用方负责先校验字段。"""
    global BASE_URL, API_KEY, MODEL, TIMEOUT, EXTRA
    if "base_url" in data:
        BASE_URL = _clean_base(str(data.get("base_url") or ""))
    if "api_key" in data:
        API_KEY = str(data.get("api_key") or "").strip()
    if "model" in data:
        MODEL = str(data.get("model") or DEFAULT_MODEL).strip() or DEFAULT_MODEL
    if "timeout" in data:
        try:
            TIMEOUT = max(MIN_TIMEOUT, min(MAX_TIMEOUT, float(data.get("timeout"))))
        except (TypeError, ValueError):
            TIMEOUT = DEFAULT_TIMEOUT
    if "extra" in data:
        EXTRA = _clean_extra(data.get("extra"))


def _load_settings() -> None:
    global last_error
    if not SETTINGS_PATH.exists():
        return
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - 配置坏了不能挡住启动
        last_error = f"llm.json 读取失败：{exc}"[:300]
        return
    if isinstance(data, dict):
        _apply_settings(data)


_load_settings()


def configured() -> bool:
    return bool(BASE_URL and API_KEY)


def public_config() -> dict:
    """给设置界面用：不回传明文 key。"""
    return {
        "configured": configured(),
        "base_url": BASE_URL,
        "model": MODEL,
        "timeout": TIMEOUT,
        "has_key": bool(API_KEY),
        "extra": EXTRA,
        "error": last_error,
        "settings_path": str(SETTINGS_PATH),
    }


def info() -> dict:
    return {
        "configured": configured(),
        "model": MODEL if configured() else "",
        "base_url": BASE_URL if configured() else "",
        "has_key": bool(API_KEY),
        "timeout": TIMEOUT,
        "error": last_error,
    }


def _write_settings(data: dict) -> None:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_PATH.with_name(SETTINGS_PATH.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, SETTINGS_PATH)
    try:
        os.chmod(SETTINGS_PATH, 0o600)
    except OSError:
        pass


def save_settings(base_url: str, model: str, timeout: float, extra: dict | None = None,
                  api_key: str | None = None, clear_key: bool = False) -> dict:
    """写配置并立即热更新；api_key 为 None 时保留原值。"""
    global last_error
    base_url = _clean_base(base_url)
    model = (model or "").strip()
    if not base_url:
        raise ValueError("请填写 API 地址")
    if not model:
        raise ValueError("请填写模型名")
    try:
        timeout = max(MIN_TIMEOUT, min(MAX_TIMEOUT, float(timeout)))
    except (TypeError, ValueError):
        raise ValueError("超时时间必须是数字") from None
    if extra is not None and not isinstance(extra, dict):
        raise ValueError("附加请求参数必须是 JSON 对象")
    if extra:
        reserved = _RESERVED_PAYLOAD & set(extra)
        if reserved:
            raise ValueError(f"附加请求参数不能包含 {', '.join(sorted(reserved))}")

    key = API_KEY if api_key is None else str(api_key).strip()
    if clear_key:
        key = ""
    if not key:
        raise ValueError("请填写 API Key（本地无鉴权接口可填任意占位字符）")

    data = {
        "base_url": base_url,
        "api_key": key,
        "model": model,
        "timeout": timeout,
        "extra": _clean_extra(extra or {}),
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    _write_settings(data)
    _apply_settings(data)
    last_error = ""
    return public_config()


def clear_api_key() -> dict:
    """只清 key，保留地址和模型，方便下次只补 key。"""
    global last_error
    data = {
        "base_url": BASE_URL,
        "api_key": "",
        "model": MODEL,
        "timeout": TIMEOUT,
        "extra": EXTRA,
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    if SETTINGS_PATH.exists():
        try:
            saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                data.update({k: saved[k] for k in ("base_url", "model", "timeout", "extra") if k in saved})
        except Exception as exc:  # noqa: BLE001 - 损坏文件仍允许清 key
            print(f"[warn] LLM 设置文件不可读（{type(exc).__name__}: {exc}），"
                  f"本次按默认地址/模型清除 key，原配置已被覆盖")
    data["api_key"] = ""
    _write_settings(data)
    _apply_settings(data)
    last_error = "未配置 LLM_API_KEY"
    return public_config()


def _endpoint(base_url: str) -> str:
    base = _clean_base(base_url)
    if base.endswith("/chat/completions"):
        return base
    return f"{base}/chat/completions"


def _effective_config(config: dict | None) -> dict:
    base = _clean_base((config or {}).get("base_url") or BASE_URL)
    model = str((config or {}).get("model") or MODEL).strip()
    key = (config or {}).get("api_key")
    if key is None or str(key).strip() == "":
        key = API_KEY
    key = str(key or "").strip()
    try:
        timeout = float((config or {}).get("timeout") or TIMEOUT)
    except (TypeError, ValueError):
        timeout = TIMEOUT
    extra = (config or {}).get("extra")
    if extra is None:
        extra = EXTRA
    return {
        "base_url": base,
        "api_key": key,
        "model": model,
        "timeout": max(MIN_TIMEOUT, min(MAX_TIMEOUT, timeout)),
        "extra": _clean_extra(extra),
    }


async def _chat(system: str, user: str, *, config: dict, temperature: float = 0.2,
                max_tokens: int | None = None) -> tuple[str, dict]:
    if not config["base_url"] or not config["api_key"] or not config["model"]:
        raise RuntimeError("模型未配置：请填写 API 地址、Key 和模型名")
    payload = {
        "model": config["model"],
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    if max_tokens:
        payload["max_tokens"] = int(max_tokens)
    payload.update(config["extra"])
    headers = {"Content-Type": "application/json"}
    if config["api_key"]:
        headers["Authorization"] = f"Bearer {config['api_key']}"
    timeout = httpx.Timeout(config["timeout"], connect=min(10.0, config["timeout"]))
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(_endpoint(config["base_url"]), headers=headers, json=payload)
        if resp.status_code >= 400:
            body = resp.text.strip().replace("\n", " ")[:300]
            raise RuntimeError(f"HTTP {resp.status_code}：{body or resp.reason_phrase}")
        data = resp.json()
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        raise RuntimeError("模型返回结构异常：缺少 choices[0].message") from None
    content = message.get("content") or ""
    if not content and message.get("reasoning_content"):
        # 少数思考模型只把过程放在 reasoning_content，不能当正文用。
        raise RuntimeError("模型只返回了思考过程，没有返回正文；请换用会输出 content 的模型")
    return str(content), data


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
    config = _effective_config(None)
    try:
        content, _ = await _chat(system, user, config=config)
        parsed = _loads(content)
        if parsed is None:
            last_error = "模型返回内容不是合法 JSON"
            return None
        last_error = ""
        return parsed
    except Exception as exc:  # noqa: BLE001 - 任何失败都降级为规则模式
        last_error = f"{type(exc).__name__}: {exc}"[:300] if not str(exc) else str(exc)[:300]
        return None


async def test_connection(config: dict | None = None) -> dict:
    """用给定/当前配置发一条最小请求，不写配置、不影响规则降级。"""
    cfg = _effective_config(config)
    if not cfg["base_url"] or not cfg["api_key"] or not cfg["model"]:
        return {"ok": False, "error": "请先填写 API 地址、API Key 和模型名"}
    started = time.perf_counter()
    try:
        content, _ = await _chat(
            "你是连通性测试助手。只回复 JSON：{\"ok\": true}",
            "只输出 {\"ok\": true}，不要解释。",
            config=cfg,
            temperature=0.0,
            max_tokens=64,
        )
        return {
            "ok": True,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "model": cfg["model"],
            "reply": content[:160],
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "model": cfg["model"],
            "error": str(exc)[:300],
        }
