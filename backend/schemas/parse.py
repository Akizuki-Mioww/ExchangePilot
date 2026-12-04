"""Notice document parsing and structured extraction schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from backend.schemas.enums import RiskLevel
from backend.schemas.project import ProjectRecord


class UncertainFieldItem(BaseModel):
    """Highlighted uncertain or conflicting extracted field requiring manual review."""

    field_path: str
    reason: str
    severity: RiskLevel = RiskLevel.MEDIUM


class ParseNoticeRequest(BaseModel):
    """JSON payload for POST /api/parse-notice (multipart upload also supported)."""

    raw_text: str | None = Field(default=None, description="直接粘贴的通知文本")
    source_url: str | None = Field(default=None, description="原始通知网址（可选）")
    notice_version: str | None = Field(default=None, description="通知版本或附件标识（可选）")
    use_cached_sample: bool = Field(
        default=False,
        description="是否加载明确标注的预存样例解析结果（无 Key 演示专用）",
    )
    runtime_api_key: str | None = Field(
        default=None,
        description="可选：前端运行时传入的大模型 API Key（仅内存使用，绝不落盘或打印日志）",
    )
    runtime_base_url: str | None = Field(default=None, description="可选：运行时 API Base URL")
    runtime_model: str | None = Field(default=None, description="可选：运行时模型名称")


class ParseNoticeResponse(BaseModel):
    """Output for POST /api/parse-notice."""

    mode: Literal["LIVE_AI", "CACHED_SAMPLE", "UNAVAILABLE_NO_KEY", "DOCUMENT_ERROR"]
    is_live_ai: bool
    is_cached_sample: bool
    source_label: str
    message: str
    file_name: str | None = None
    extracted_text_preview: str | None = None
    draft_project: ProjectRecord | None = None
    needs_manual_review: bool = Field(
        default=False,
        description="是否需要人工重点复核（如图片/扫描件视觉识别、文档解析异常或硬性条件缺少精确原文证据）",
    )
    uncertain_fields: list[UncertainFieldItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
