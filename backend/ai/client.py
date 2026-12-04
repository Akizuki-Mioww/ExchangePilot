"""Minimal OpenAI-compatible HTTP client with strict no-key detection.

Design constraints:
- No LangChain / CrewAI / autonomous agent frameworks.
- API keys are read only from local .env or per-request runtime parameters.
- API keys are NEVER logged, serialized into responses, or included in error text.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from backend.config import get_settings


class NoAPIKeyError(RuntimeError):
    """Raised when live LLM invocation is attempted without an API key."""


class LLMClientError(RuntimeError):
    """Raised when the upstream LLM API fails or returns unparseable output."""


class LLMClient:
    """Thin deterministic HTTP wrapper for OpenAI-compatible chat completions."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        settings = get_settings()
        self._api_key = (api_key or settings.llm_api_key or "").strip()
        self.base_url = (base_url or settings.llm_base_url).rstrip("/")
        self.model = (model or settings.llm_model).strip()
        self.timeout_seconds = timeout_seconds or settings.llm_timeout_seconds

    @property
    def is_available(self) -> bool:
        """Return True iff a non-empty API key is configured for this call."""
        return bool(self._api_key)

    def chat_json(
        self,
        *,
        system_prompt: str,
        user_content: str,
        temperature: float = 0.1,
    ) -> dict[str, Any]:
        """Send a structured JSON chat completion request and parse JSON safely."""
        if not self.is_available:
            raise NoAPIKeyError("未检测到可用的大模型 API Key，实时 AI 功能不可用。")

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
        }

        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.post(url, headers=headers, json=payload)
                response.raise_for_status()
                body = response.json()
        except httpx.TimeoutException as exc:
            raise LLMClientError("大模型接口请求超时，请检查网络或切换无 Key 样例模式。") from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            raise LLMClientError(
                f"大模型接口返回异常状态码（HTTP {status}），请检查 API Key、模型名称或额度配置。"
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMClientError("无法连接大模型服务（可能处于断网环境），请使用无 Key 样例模式。") from exc

        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMClientError("大模型响应结构不符合预期，无法解析返回内容。") from exc

        return _extract_json_object(content)


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse JSON from raw LLM text, stripping optional Markdown fences."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise LLMClientError("大模型未返回合法 JSON 结构，需要人工复核。") from exc
    if not isinstance(parsed, dict):
        raise LLMClientError("大模型返回的 JSON 顶层不是对象。")
    return parsed
