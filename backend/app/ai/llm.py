"""LLM client for any OpenAI-compatible Chat Completions API, sent with HTTPX.

Default target is a local Ollama server (http://localhost:11434/v1), which
implements POST /chat/completions with `response_format` (JSON mode) and
`tools` (function calling). The same code works with OpenAI, Groq, vLLM, etc.
by changing LLM_BASE_URL / LLM_API_KEY / LLM_MODEL.
"""
import json
import re

import httpx
from pydantic import BaseModel, ValidationError

from ..config import settings


class LLMUnavailable(Exception):
    """LLM not configured, unreachable, or returned an unusable answer."""


def enabled() -> bool:
    return bool(settings.LLM_BASE_URL)


def chat(messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False) -> dict:
    """Send one chat completion request; return the assistant message dict."""
    if not enabled():
        raise LLMUnavailable("LLM is not configured (LLM_BASE_URL is empty)")
    payload: dict = {"model": settings.LLM_MODEL, "messages": messages, "temperature": 0}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    headers = {"Authorization": f"Bearer {settings.LLM_API_KEY}"} if settings.LLM_API_KEY else {}
    try:
        r = httpx.post(f"{settings.LLM_BASE_URL}/chat/completions", json=payload,
                       headers=headers, timeout=settings.LLM_TIMEOUT)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
        raise LLMUnavailable(f"LLM call failed: {e}") from e


def _extract_json(text: str) -> str:
    """Local models sometimes wrap JSON in ``` fences or add prose: keep the {...} part."""
    text = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise LLMUnavailable("LLM did not return JSON")
    return text[start:end + 1]


def chat_json(messages: list[dict], model_cls: type[BaseModel]) -> BaseModel:
    """Ask for JSON and validate it with a Pydantic model (AI output validation)."""
    msg = chat(messages, json_mode=True)
    try:
        return model_cls.model_validate(json.loads(_extract_json(msg.get("content", ""))))
    except (json.JSONDecodeError, ValidationError) as e:
        raise LLMUnavailable(f"LLM output failed validation: {e}") from e
