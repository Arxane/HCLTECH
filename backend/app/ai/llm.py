"""LLM client for any OpenAI-compatible Chat Completions API, sent with HTTPX.

Default target is a local Ollama server (http://localhost:11434/v1), which
implements POST /chat/completions with `response_format` (JSON mode) and
`tools` (function calling). The same code works with OpenAI, Groq, vLLM, etc.
by changing LLM_BASE_URL / LLM_API_KEY / LLM_MODEL.

Every call is recorded in ai_usage (tokens from the response's `usage` field,
latency, status) for the admin AI Analytics page.
"""
import json
import re
import time

import httpx
from pydantic import BaseModel, ValidationError

from ..config import settings
from . import usage


class LLMUnavailable(Exception):
    """LLM not configured, unreachable, or returned an unusable answer."""


def enabled() -> bool:
    return bool(settings.LLM_BASE_URL)


def _call(messages: list[dict], tools, json_mode: bool, company_id, module: str, operation: str):
    """Returns (assistant message, usage row id)."""
    if not enabled():
        raise LLMUnavailable("LLM is not configured (LLM_BASE_URL is empty)")
    payload: dict = {"model": settings.LLM_MODEL, "messages": messages, "temperature": 0}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    headers = {"Authorization": f"Bearer {settings.LLM_API_KEY}"} if settings.LLM_API_KEY else {}
    started = time.perf_counter()
    try:
        r = httpx.post(f"{settings.LLM_BASE_URL}/chat/completions", json=payload,
                       headers=headers, timeout=settings.LLM_TIMEOUT)
        r.raise_for_status()
        data = r.json()
        message = data["choices"][0]["message"]
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
        usage.record(company_id, module, operation, "llm", "error", model=settings.LLM_MODEL,
                     latency_ms=(time.perf_counter() - started) * 1000, error=str(e))
        raise LLMUnavailable(f"LLM call failed: {e}") from e
    tokens = data.get("usage") or {}
    usage_id = usage.record(company_id, module, operation, "llm", "ok", model=data.get("model", settings.LLM_MODEL),
                            prompt_tokens=tokens.get("prompt_tokens", 0),
                            completion_tokens=tokens.get("completion_tokens", 0),
                            latency_ms=(time.perf_counter() - started) * 1000)
    return message, usage_id


def chat(messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False, *,
         company_id=None, module: str = "other", operation: str = "chat") -> dict:
    """Send one chat completion request; return the assistant message dict."""
    return _call(messages, tools, json_mode, company_id, module, operation)[0]


def _extract_json(text: str) -> str:
    """Local models sometimes wrap JSON in ``` fences or add prose: keep the {...} part."""
    text = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in the reply")
    return text[start:end + 1]


def chat_json(messages: list[dict], model_cls: type[BaseModel], *,
              company_id=None, module: str = "other", operation: str = "chat") -> BaseModel:
    """Ask for JSON and validate it with a Pydantic model (AI output validation)."""
    msg, usage_id = _call(messages, None, True, company_id, module, operation)
    try:
        return model_cls.model_validate(json.loads(_extract_json(msg.get("content", ""))))
    except (ValueError, ValidationError) as e:         # JSONDecodeError and ValidationError are ValueErrors
        usage.mark(usage_id, "invalid_output", str(e))
        raise LLMUnavailable(f"LLM output failed validation: {e}") from e
