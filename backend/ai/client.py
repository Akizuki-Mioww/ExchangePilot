"""DeepSeek API client using the OpenAI-compatible SDK with JSON-mode and cloud vision guards.

Design constraints:
- P0 deterministic pipeline: NO LangChain / CrewAI / autonomous agent frameworks.
- Lightweight cloud vision only: NO PaddleOCR / Tesseract / easyocr local OCR dependencies.
- API key priority:
  - Text/JSON: runtime api_key > DEEPSEEK_API_KEY > LLM_API_KEY
  - Vision: runtime vision_api_key > VISION_API_KEY > runtime api_key > DEEPSEEK_API_KEY > LLM_API_KEY
- API keys are NEVER logged, serialized into responses, or exposed in error messages.
- No fabricated live AI output when unavailable: raises AIUnavailableError explicitly.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    OpenAI,
    OpenAIError,
    RateLimitError,
    UnprocessableEntityError,
)

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(_REPO_ROOT / ".env", override=False)

DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEFAULT_DEEPSEEK_MODEL = "deepseek-flash"
DEFAULT_DEEPSEEK_VISION_MODEL = "deepseek-flash"
DEFAULT_DEEPSEEK_TIMEOUT_SECONDS = 60.0
DEFAULT_VISION_MAX_PDF_PAGES = 5

VISION_TRANSCRIPTION_SYSTEM_PROMPT = (
    "你是一名严谨的高校官方文档逐字转录员。"
    "请严格逐字原样转录图片中的所有中文、英文、数字、小数点、日期及表格内容："
    "1. 保留原始行顺序与所有数字精度（尤其是 GPA 小数点、雅思/托福总分与单项小分、年月日截止时间）；"
    "2. 表格内容请逐行转录，同一行的各列使用 ` | ` 分隔，保留表头与数值对应关系；"
    "3. 严禁自行总结、改写、润色、省略或猜测模糊字迹；"
    "4. 若局部文字确实模糊不清、被遮挡或无法辨认，必须原位标注 `[模糊待核对]`，严禁脑补；"
    "5. 只输出转录正文，不要添加任何开场白、解释或 Markdown 标题。"
)

_MARKDOWN_JSON_FENCE_RE = re.compile(
    r"^\s*```(?:json)?\s*(\{.*\})\s*```\s*$",
    flags=re.DOTALL | re.IGNORECASE,
)

_VISION_UNSUPPORTED_HINTS = (
    "image_url",
    "image",
    "vision",
    "multimodal",
    "unknown variant",
    "does not support",
    "unsupported content",
    "invalid content type",
)


class AIUnavailableError(RuntimeError):
    """Raised when live AI invocation is attempted without an available API key."""


class AIClientError(RuntimeError):
    """Raised for upstream AI client transport or response errors."""


class VisionNotSupportedError(AIClientError):
    """Raised when the configured model/endpoint does not support image_url vision inputs."""


# Backward-compatible exception aliases
NoAPIKeyError = AIUnavailableError
LLMClientError = AIClientError


@dataclass
class ChatJSONResult:
    """Structured return object for DeepSeekClient.chat_json().

    When retries are exhausted, ``ok`` is False and structured diagnostics are returned
    so upstream callers degrade gracefully instead of crashing.
    """

    ok: bool
    data: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    attempts: int = 0
    failure_reasons: list[str] = field(default_factory=list)
    finish_reason: str | None = None
    model: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "data": self.data,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "attempts": self.attempts,
            "failure_reasons": list(self.failure_reasons),
            "finish_reason": self.finish_reason,
            "model": self.model,
        }


@dataclass
class ChatToolsResult:
    """Structured return object for DeepSeekClient.chat_with_tools()."""

    ok: bool
    content: str | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    model: str | None = None


def _normalize_tool_calls(raw_tool_calls: Any) -> list[dict[str, Any]]:
    """Normalize OpenAI SDK tool_call objects or dict mocks into plain dicts."""
    if not raw_tool_calls:
        return []
    normalized: list[dict[str, Any]] = []
    for idx, tc in enumerate(raw_tool_calls, start=1):
        if isinstance(tc, dict):
            tc_id = str(tc.get("id") or f"call_{idx}")
            fn = tc.get("function") or {}
            fn_name = str(fn.get("name") or tc.get("name") or "").strip()
            fn_args = fn.get("arguments") if "arguments" in fn else tc.get("arguments", "{}")
        else:
            tc_id = str(getattr(tc, "id", None) or f"call_{idx}")
            fn = getattr(tc, "function", None)
            fn_name = str(getattr(fn, "name", None) or getattr(tc, "name", None) or "").strip()
            fn_args = getattr(fn, "arguments", "{}") if fn is not None else getattr(tc, "arguments", "{}")

        if not fn_name:
            continue
        if isinstance(fn_args, dict):
            args_str = json.dumps(fn_args, ensure_ascii=False)
        else:
            args_str = str(fn_args) if fn_args is not None else "{}"
        normalized.append(
            {
                "id": tc_id,
                "type": "function",
                "function": {
                    "name": fn_name,
                    "arguments": args_str,
                },
            }
        )
    return normalized


def _resolve_timeout(timeout_seconds: float | None) -> float:
    if timeout_seconds is not None and timeout_seconds > 0:
        return float(timeout_seconds)
    for env_name in ("DEEPSEEK_TIMEOUT_SECONDS", "LLM_TIMEOUT_SECONDS"):
        raw = (os.getenv(env_name) or "").strip()
        if raw:
            try:
                parsed = float(raw)
                if parsed > 0:
                    return parsed
            except ValueError:
                logger.warning("Invalid %s value; falling back to next source.", env_name)
    return DEFAULT_DEEPSEEK_TIMEOUT_SECONDS


def _resolve_positive_int(value: int | None, *, env_name: str, default: int) -> int:
    if value is not None and value > 0:
        return int(value)
    raw = (os.getenv(env_name) or "").strip()
    if raw:
        try:
            parsed = int(raw)
            if parsed > 0:
                return parsed
        except ValueError:
            logger.warning("Invalid %s value; falling back to default %d.", env_name, default)
    return default


def _strip_optional_json_fence(content: str) -> str:
    cleaned = content.strip()
    match = _MARKDOWN_JSON_FENCE_RE.match(cleaned)
    if match:
        return match.group(1).strip()
    return cleaned


def _looks_like_vision_unsupported(exc: Exception) -> bool:
    if isinstance(exc, (BadRequestError, UnprocessableEntityError)):
        return True
    status_code = getattr(exc, "status_code", None)
    if status_code in (400, 415, 422):
        return True
    lowered = str(exc).lower()
    return any(hint in lowered for hint in _VISION_UNSUPPORTED_HINTS)


class DeepSeekClient:
    """Thin deterministic wrapper over OpenAI SDK targeting DeepSeek JSON & cloud vision APIs."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
        *,
        vision_api_key: str | None = None,
        vision_base_url: str | None = None,
        vision_model: str | None = None,
        vision_max_pdf_pages: int | None = None,
        openai_client: Any | None = None,
        vision_openai_client: Any | None = None,
    ) -> None:
        runtime_key = (api_key or "").strip()
        env_key = (
            (os.getenv("DEEPSEEK_API_KEY") or "").strip()
            or (os.getenv("LLM_API_KEY") or "").strip()
        )
        self._api_key = runtime_key or env_key

        resolved_base_url = (
            (base_url or "").strip()
            or (os.getenv("DEEPSEEK_BASE_URL") or "").strip()
            or (os.getenv("LLM_BASE_URL") or "").strip()
            or DEFAULT_DEEPSEEK_BASE_URL
        )
        self.base_url = resolved_base_url.rstrip("/")

        self.model = (
            (model or "").strip()
            or (os.getenv("DEEPSEEK_MODEL") or "").strip()
            or (os.getenv("LLM_MODEL") or "").strip()
            or DEFAULT_DEEPSEEK_MODEL
        )
        self.timeout_seconds = _resolve_timeout(timeout_seconds)

        # Vision settings: allow dedicated VISION_* endpoint or fallback seamlessly to DeepSeek
        runtime_vision_key = (vision_api_key or "").strip()
        env_vision_key = (os.getenv("VISION_API_KEY") or "").strip()
        self._vision_api_key = runtime_vision_key or env_vision_key or self._api_key

        resolved_vision_base = (
            (vision_base_url or "").strip()
            or (os.getenv("VISION_BASE_URL") or "").strip()
            or self.base_url
        )
        self.vision_base_url = resolved_vision_base.rstrip("/")

        self.vision_model = (
            (vision_model or "").strip()
            or (os.getenv("DEEPSEEK_VISION_MODEL") or "").strip()
            or DEFAULT_DEEPSEEK_VISION_MODEL
        )
        self.vision_max_pdf_pages = _resolve_positive_int(
            vision_max_pdf_pages,
            env_name="VISION_MAX_PDF_PAGES",
            default=DEFAULT_VISION_MAX_PDF_PAGES,
        )

        self._openai_client = openai_client
        self._vision_openai_client = vision_openai_client

    def __repr__(self) -> str:
        return (
            f"DeepSeekClient(base_url={self.base_url!r}, "
            f"model={self.model!r}, vision_model={self.vision_model!r}, "
            f"available={self.is_available()}, vision_available={self.is_vision_available()})"
        )

    def is_available(self) -> bool:
        """Return True iff a non-empty runtime key, DEEPSEEK_API_KEY, or LLM_API_KEY is configured."""
        return bool(self._api_key)

    def is_vision_available(self) -> bool:
        """Return True iff a non-empty key is configured for cloud vision transcription."""
        return bool(self._vision_api_key)

    def _sanitize(self, text: str) -> str:
        cleaned = text
        for secret in (self._api_key, self._vision_api_key):
            if secret and secret in cleaned:
                cleaned = cleaned.replace(secret, "[REDACTED]")
        return cleaned

    def _get_client(self) -> Any:
        if self._openai_client is not None:
            return self._openai_client
        return OpenAI(
            api_key=self._api_key,
            base_url=self.base_url,
            timeout=self.timeout_seconds,
            max_retries=0,
        )

    def _get_vision_client(self) -> Any:
        if self._vision_openai_client is not None:
            return self._vision_openai_client
        if (
            self._openai_client is not None
            and self._vision_api_key == self._api_key
            and self.vision_base_url == self.base_url
        ):
            return self._openai_client
        return OpenAI(
            api_key=self._vision_api_key,
            base_url=self.vision_base_url,
            timeout=self.timeout_seconds,
            max_retries=0,
        )

    def _should_disable_thinking(self) -> bool:
        """Disable default chain-of-thought on non-reasoner DeepSeek models in JSON mode.

        DeepSeek models such as ``deepseek-flash`` enable thinking by default and count
        ``reasoning_tokens`` against ``max_tokens``; in strict JSON extraction mode this
        frequently exhausts ``max_tokens=4096`` with empty/truncated ``content``.
        """
        opt_in = (os.getenv("DEEPSEEK_ENABLE_THINKING") or "").strip().lower()
        if opt_in in ("1", "true", "yes", "on"):
            return False
        model_l = (self.model or "").lower()
        return "deepseek" in model_l and "reasoner" not in model_l

    def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 4096,
        temperature: float = 0.0,
        max_retries: int = 2,
    ) -> ChatJSONResult:
        """Call DeepSeek chat completions in JSON Object mode with edge-case retries.

        Defends against known DeepSeek JSON-mode edge cases:
        - Default thinking tokens exhausting ``max_tokens`` on models like ``deepseek-flash``
        - Empty or whitespace-only ``choices[0].message.content``
        - Truncated output (``finish_reason == "length"``) with automatic token escalation
        - Invalid or non-object JSON payload
        - Ignores any ``reasoning_content`` field, reading only ``message.content``

        Raises:
            AIUnavailableError: When no API key is configured.

        Returns:
            ChatJSONResult with ``ok=True`` and ``data`` on success, or ``ok=False``
            with structured error metadata when retries are exhausted.
        """
        if not self.is_available():
            raise AIUnavailableError(
                "实时 AI 解析不可用，可使用预存样例（未检测到运行时 API Key 或环境变量 DEEPSEEK_API_KEY / LLM_API_KEY）。"
            )

        client = self._get_client()
        total_attempts = max(0, int(max_retries)) + 1
        failure_reasons: list[str] = []
        last_error_code = "UNKNOWN_ERROR"
        last_finish_reason: str | None = None
        use_disable_thinking = self._should_disable_thinking()
        current_max_tokens = int(max_tokens)

        for attempt in range(1, total_attempts + 1):
            request_kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "response_format": {"type": "json_object"},
                "max_tokens": current_max_tokens,
                "temperature": temperature,
            }
            if use_disable_thinking:
                request_kwargs["extra_body"] = {"thinking": {"type": "disabled"}}

            try:
                response = client.chat.completions.create(**request_kwargs)
            except AuthenticationError as exc:
                reason = f"第 {attempt} 次调用认证失败（请检查 DeepSeek API Key 是否有效）。"
                logger.warning("DeepSeek authentication error: %s", self._sanitize(str(exc)))
                failure_reasons.append(reason)
                return ChatJSONResult(
                    ok=False,
                    data=None,
                    error_code="AUTH_ERROR",
                    error_message=reason,
                    attempts=attempt,
                    failure_reasons=failure_reasons,
                    finish_reason=None,
                    model=self.model,
                )
            except APITimeoutError as exc:
                last_error_code = "API_TIMEOUT"
                reason = f"第 {attempt} 次调用 DeepSeek 接口超时（>{self.timeout_seconds:.0f}s）。"
                logger.warning("%s (%s)", reason, self._sanitize(str(exc)))
                failure_reasons.append(reason)
                continue
            except RateLimitError as exc:
                last_error_code = "RATE_LIMIT"
                reason = f"第 {attempt} 次调用触发 DeepSeek 频率限制或额度不足。"
                logger.warning("%s (%s)", reason, self._sanitize(str(exc)))
                failure_reasons.append(reason)
                continue
            except APIConnectionError as exc:
                last_error_code = "CONNECTION_ERROR"
                reason = f"第 {attempt} 次调用无法连接 DeepSeek 服务（请检查网络或 Base URL）。"
                logger.warning("%s (%s)", reason, self._sanitize(str(exc)))
                failure_reasons.append(reason)
                continue
            except APIStatusError as exc:
                status_code = getattr(exc, "status_code", "unknown")
                if use_disable_thinking and status_code in (400, 422):
                    # Third-party OpenAI-compatible provider rejected extra_body.thinking -> retry without it
                    use_disable_thinking = False
                    logger.info("Endpoint rejected thinking extra_body (HTTP %s); retrying without it.", status_code)
                    try:
                        request_kwargs.pop("extra_body", None)
                        response = client.chat.completions.create(**request_kwargs)
                    except Exception as retry_exc:
                        last_error_code = f"HTTP_{getattr(retry_exc, 'status_code', status_code)}"
                        reason = f"第 {attempt} 次调用接口返回异常（{self._sanitize(type(retry_exc).__name__)}）。"
                        logger.warning("%s (%s)", reason, self._sanitize(str(retry_exc)))
                        failure_reasons.append(reason)
                        continue
                else:
                    last_error_code = f"HTTP_{status_code}"
                    reason = f"第 {attempt} 次调用 DeepSeek 返回异常状态码（HTTP {status_code}）。"
                    logger.warning("%s (%s)", reason, self._sanitize(str(exc)))
                    failure_reasons.append(reason)
                    if isinstance(status_code, int) and 400 <= status_code < 500 and status_code != 429:
                        break
                    continue
            except (OpenAIError, Exception) as exc:
                last_error_code = "API_ERROR"
                reason = f"第 {attempt} 次调用 DeepSeek 发生异常：{self._sanitize(type(exc).__name__)}。"
                logger.warning("%s (%s)", reason, self._sanitize(str(exc)))
                failure_reasons.append(reason)
                continue

            choices = getattr(response, "choices", None)
            if not choices:
                last_error_code = "EMPTY_CHOICES"
                reason = f"第 {attempt} 次调用返回空的 choices 列表。"
                logger.warning(reason)
                failure_reasons.append(reason)
                continue

            first_choice = choices[0]
            last_finish_reason = getattr(first_choice, "finish_reason", None)
            message = getattr(first_choice, "message", None)
            # Explicitly read ONLY message.content and ignore any reasoning_content
            content = getattr(message, "content", None)

            if not isinstance(content, str) or content.strip() == "":
                last_error_code = "EMPTY_CONTENT"
                reason = (
                    f"第 {attempt} 次调用返回空内容（content 为空或仅含空白，"
                    f"finish_reason={last_finish_reason}）。"
                )
                logger.warning(reason)
                failure_reasons.append(reason)
                if last_finish_reason == "length":
                    current_max_tokens = min(current_max_tokens * 2, 8192)
                continue

            if last_finish_reason == "length":
                last_error_code = "TRUNCATED_OUTPUT"
                reason = (
                    f"第 {attempt} 次调用输出因达到 max_tokens={current_max_tokens} 被截断"
                    "（finish_reason=length），拒绝解析不完整 JSON。"
                )
                logger.warning(reason)
                failure_reasons.append(reason)
                current_max_tokens = min(current_max_tokens * 2, 8192)
                continue

            cleaned = _strip_optional_json_fence(content)
            try:
                parsed = json.loads(cleaned)
            except json.JSONDecodeError as exc:
                last_error_code = "INVALID_JSON"
                reason = (
                    f"第 {attempt} 次调用返回的 JSON 无法解析："
                    f"{exc.msg}（行 {exc.lineno} 列 {exc.colno}）。"
                )
                logger.warning(reason)
                failure_reasons.append(reason)
                continue

            if not isinstance(parsed, dict):
                last_error_code = "NON_OBJECT_JSON"
                reason = (
                    f"第 {attempt} 次调用返回的 JSON 顶层不是对象（实际类型：{type(parsed).__name__}）。"
                )
                logger.warning(reason)
                failure_reasons.append(reason)
                continue

            return ChatJSONResult(
                ok=True,
                data=parsed,
                error_code=None,
                error_message=None,
                attempts=attempt,
                failure_reasons=failure_reasons,
                finish_reason=last_finish_reason,
                model=self.model,
            )

        summary_msg = (
            f"DeepSeek JSON 调用在尝试 {len(failure_reasons)} 次后仍失败"
            f"（最终错误码：{last_error_code}）："
            + (failure_reasons[-1] if failure_reasons else "未知错误")
        )
        return ChatJSONResult(
            ok=False,
            data=None,
            error_code=last_error_code,
            error_message=summary_msg,
            attempts=len(failure_reasons),
            failure_reasons=failure_reasons,
            finish_reason=last_finish_reason,
            model=self.model,
        )

    def chat_with_tools(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = "auto",
        max_tokens: int = 2048,
        temperature: float = 0.0,
    ) -> ChatToolsResult:
        """Execute one native OpenAI SDK chat completion step with optional Function Calling.

        Reuses non-reasoner ``thinking: disabled`` compatibility guard with automatic
        HTTP 400/422 fallback so third-party OpenAI-compatible gateways stay supported.
        Raises ``AIUnavailableError`` when no API key is configured.
        """
        if not self.is_available():
            raise AIUnavailableError(
                "AI 对话助手不可用：未检测到运行时 API Key 或环境变量 DEEPSEEK_API_KEY / LLM_API_KEY。"
            )

        client = self._get_client()
        use_disable_thinking = self._should_disable_thinking()
        current_max_tokens = int(max_tokens)

        for attempt in range(1, 3):
            request_kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": messages,
                "max_tokens": current_max_tokens,
                "temperature": temperature,
            }
            if tools:
                request_kwargs["tools"] = tools
                if tool_choice is not None:
                    request_kwargs["tool_choice"] = tool_choice
            if use_disable_thinking:
                request_kwargs["extra_body"] = {"thinking": {"type": "disabled"}}

            try:
                response = client.chat.completions.create(**request_kwargs)
            except AuthenticationError as exc:
                logger.warning("Agent DeepSeek authentication error: %s", self._sanitize(str(exc)))
                return ChatToolsResult(
                    ok=False,
                    error_code="AUTH_ERROR",
                    error_message="API Key 认证失败，请检查运行时 Key 或本地 .env 配置是否有效。",
                    model=self.model,
                )
            except APITimeoutError as exc:
                logger.warning("Agent DeepSeek timeout: %s", self._sanitize(str(exc)))
                return ChatToolsResult(
                    ok=False,
                    error_code="API_TIMEOUT",
                    error_message=f"大模型请求超时（>{self.timeout_seconds:.0f}s），请稍后重试或直接使用左侧确定性工作台。",
                    model=self.model,
                )
            except RateLimitError as exc:
                logger.warning("Agent DeepSeek rate limit: %s", self._sanitize(str(exc)))
                return ChatToolsResult(
                    ok=False,
                    error_code="RATE_LIMIT",
                    error_message="大模型接口触发频率限制或额度不足，请稍后重试。",
                    model=self.model,
                )
            except APIConnectionError as exc:
                logger.warning("Agent DeepSeek connection error: %s", self._sanitize(str(exc)))
                return ChatToolsResult(
                    ok=False,
                    error_code="CONNECTION_ERROR",
                    error_message="无法连接大模型服务，请检查网络或 Base URL 配置；左侧确定性工作台可离线使用。",
                    model=self.model,
                )
            except APIStatusError as exc:
                status_code = getattr(exc, "status_code", "unknown")
                if use_disable_thinking and status_code in (400, 422):
                    use_disable_thinking = False
                    logger.info(
                        "Agent endpoint rejected thinking extra_body (HTTP %s); retrying without it.",
                        status_code,
                    )
                    try:
                        request_kwargs.pop("extra_body", None)
                        response = client.chat.completions.create(**request_kwargs)
                    except Exception as retry_exc:
                        logger.warning(
                            "Agent retry without thinking failed: %s",
                            self._sanitize(str(retry_exc)),
                        )
                        return ChatToolsResult(
                            ok=False,
                            error_code=f"HTTP_{getattr(retry_exc, 'status_code', status_code)}",
                            error_message=(
                                f"大模型工具调用接口返回异常（{self._sanitize(type(retry_exc).__name__)}）。"
                            ),
                            model=self.model,
                        )
                else:
                    logger.warning(
                        "Agent API status error (HTTP %s): %s",
                        status_code,
                        self._sanitize(str(exc)),
                    )
                    return ChatToolsResult(
                        ok=False,
                        error_code=f"HTTP_{status_code}",
                        error_message=f"大模型接口返回异常状态码（HTTP {status_code}）。",
                        model=self.model,
                    )
            except (OpenAIError, Exception) as exc:
                logger.warning("Agent API unexpected error: %s", self._sanitize(str(exc)))
                return ChatToolsResult(
                    ok=False,
                    error_code="API_ERROR",
                    error_message=f"大模型调用发生异常（{self._sanitize(type(exc).__name__)}）。",
                    model=self.model,
                )

            choices = getattr(response, "choices", None)
            if not choices:
                return ChatToolsResult(
                    ok=False,
                    error_code="EMPTY_CHOICES",
                    error_message="大模型返回空响应列表（choices 为空）。",
                    model=self.model,
                )

            first_choice = choices[0]
            finish_reason = getattr(first_choice, "finish_reason", None)
            message = getattr(first_choice, "message", None)
            raw_content = getattr(message, "content", None)
            content = raw_content.strip() if isinstance(raw_content, str) and raw_content.strip() else None
            tool_calls = _normalize_tool_calls(getattr(message, "tool_calls", None))

            if finish_reason == "length" and not tool_calls and attempt == 1:
                current_max_tokens = min(current_max_tokens * 2, 8192)
                logger.info(
                    "Agent completion hit length limit; escalating max_tokens to %d.",
                    current_max_tokens,
                )
                continue

            return ChatToolsResult(
                ok=True,
                content=content,
                tool_calls=tool_calls,
                finish_reason=finish_reason,
                model=self.model,
            )

        return ChatToolsResult(
            ok=False,
            error_code="TRUNCATED_OUTPUT",
            error_message="大模型输出达到长度上限被截断，请精简提问后重试。",
            model=self.model,
        )

    def transcribe_image(
        self,
        image_bytes: bytes,
        mime_type: str = "image/png",
        page_hint: str = "",
    ) -> str:
        """Transcribe an image or scanned PDF page verbatim via OpenAI-compatible vision API.

        Uses Python stdlib base64 encoding with explicit ``detail: "high"`` so small
        decimals (GPA, IELTS/TOEFL subscores, dates) are not blurred by low-res downscaling.

        Raises:
            AIUnavailableError: When no API key is configured.
            VisionNotSupportedError: When the configured endpoint/model rejects image_url input.
            AIClientError: For network, timeout, or upstream server errors.
        """
        if not self.is_vision_available():
            raise AIUnavailableError(
                "实时图片识别需配置支持视觉的 API Key（VISION_API_KEY 或 DEEPSEEK_API_KEY），当前可使用预存样例或粘贴文本解析。"
            )

        if not image_bytes:
            return ""

        safe_mime = (mime_type or "image/png").strip() or "image/png"
        b64_payload = base64.b64encode(image_bytes).decode("ascii")
        data_uri = f"data:{safe_mime};base64,{b64_payload}"

        hint_prefix = f"页面/来源提示：{page_hint.strip()}。\n" if page_hint and page_hint.strip() else ""
        user_instruction = (
            f"{hint_prefix}请逐字原样转录以下图片中的全部中文、英文、数字与表格内容"
            "（表格行用 ` | ` 分隔各列）；严禁总结、改写或猜测模糊文字，看不清处请标为 `[模糊待核对]`。"
        )

        vision_client = self._get_vision_client()
        try:
            response = vision_client.chat.completions.create(
                model=self.vision_model,
                messages=[
                    {"role": "system", "content": VISION_TRANSCRIPTION_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": user_instruction},
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": data_uri,
                                    "detail": "high",
                                },
                            },
                        ],
                    },
                ],
                max_tokens=4096,
                temperature=0.0,
            )
        except AuthenticationError as exc:
            logger.warning("Vision API authentication failed: %s", self._sanitize(str(exc)))
            raise AIUnavailableError(
                "视觉 API 认证失败，请检查 VISION_API_KEY / DEEPSEEK_API_KEY 是否有效。"
            ) from exc
        except (BadRequestError, UnprocessableEntityError) as exc:
            logger.warning("Vision model rejected image input: %s", self._sanitize(str(exc)))
            raise VisionNotSupportedError(
                f"当前配置的模型（{self.vision_model}）或接口（{self.vision_base_url}）不支持图片视觉输入，"
                "请切换支持视觉的模型配置（VISION_BASE_URL / VISION_API_KEY / DEEPSEEK_VISION_MODEL），或改为粘贴文字。"
            ) from exc
        except APIStatusError as exc:
            if _looks_like_vision_unsupported(exc):
                logger.warning("Vision API returned unsupported status: %s", self._sanitize(str(exc)))
                raise VisionNotSupportedError(
                    f"当前配置的模型（{self.vision_model}）或接口不支持图片输入（HTTP {getattr(exc, 'status_code', '400')}），"
                    "请切换支持视觉的模型配置，或改为粘贴文字。"
                ) from exc
            logger.warning("Vision API status error: %s", self._sanitize(str(exc)))
            raise AIClientError(
                f"视觉识别接口返回异常状态码（HTTP {getattr(exc, 'status_code', 'unknown')}），请稍后重试或改为粘贴文字。"
            ) from exc
        except APITimeoutError as exc:
            logger.warning("Vision API timed out: %s", self._sanitize(str(exc)))
            raise AIClientError("视觉识别接口请求超时，请检查网络或改为粘贴文字。") from exc
        except APIConnectionError as exc:
            logger.warning("Vision API connection error: %s", self._sanitize(str(exc)))
            raise AIClientError("无法连接视觉识别服务，请检查网络配置或改为粘贴文字。") from exc
        except RateLimitError as exc:
            logger.warning("Vision API rate limited: %s", self._sanitize(str(exc)))
            raise AIClientError("视觉识别接口触发频率限制或额度不足，请稍后重试或改为粘贴文字。") from exc
        except (OpenAIError, Exception) as exc:
            if _looks_like_vision_unsupported(exc):
                logger.warning("Vision unsupported exception: %s", self._sanitize(str(exc)))
                raise VisionNotSupportedError(
                    f"当前配置的模型（{self.vision_model}）不支持图片视觉输入，请切换支持视觉的模型配置或改为粘贴文字。"
                ) from exc
            logger.warning("Vision API unexpected error: %s", self._sanitize(str(exc)))
            raise AIClientError(
                f"视觉识别调用发生异常（{self._sanitize(type(exc).__name__)}），请改为粘贴文字或人工复核。"
            ) from exc

        choices = getattr(response, "choices", None)
        if not choices:
            return ""
        message = getattr(choices[0], "message", None)
        content = getattr(message, "content", None)
        if not isinstance(content, str):
            return ""
        return content.strip()


# Backward-compatible class alias
LLMClient = DeepSeekClient
