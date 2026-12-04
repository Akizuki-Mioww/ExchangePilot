"""Field-level evidence schema and evidence verification contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class EvidenceItem(BaseModel):
    """Single source-traceable evidence entry mapped to a field path.

    Rules:
    - Each field path maps to a list[EvidenceItem] so multiple/conflicting evidences
      are preserved side-by-side without silent overwriting.
    - Missing fields store quote=None with is_missing=True and missing_reason;
      never fabricate quotes.
    """

    quote: str | None = Field(
        default=None,
        description="原文摘录；缺失字段必须为 null，严禁虚构",
    )
    location: str | None = Field(
        default=None,
        description="来源位置，例如“正文第2段”、“附件表第3行”",
    )
    source_url: str | None = Field(
        default=None,
        description="原始通知链接",
    )
    notice_version: str | None = Field(
        default=None,
        description="通知版本或附件标识，例如“2026秋批次 v1.0 / 附件1”",
    )
    is_missing: bool = Field(
        default=False,
        description="该字段原文是否缺失",
    )
    missing_reason: str | None = Field(
        default=None,
        description="缺失原因说明，例如“原文未提及”",
    )
    conflict_flag: bool = Field(
        default=False,
        description="是否与其他来源存在冲突（冲突证据并列保留）",
    )


class EvidenceVerificationItem(BaseModel):
    """Verification result for one critical project field or conclusion."""

    field_path: str
    label: str
    status: Literal["VERIFIED", "MISSING_ANNOTATED", "CONFLICT_PRESERVED", "UNVERIFIED"]
    has_evidence: bool
    has_missing_annotation: bool
    evidence_count: int
    note: str


class VerifyEvidenceRequest(BaseModel):
    """Input payload for POST /api/verify-evidence."""

    project_id: str | None = Field(
        default=None,
        description="项目库中的 project_id（若提供 project 则优先校核传入对象）",
    )
    project: dict | None = Field(
        default=None,
        description="可选：待核验的 ProjectRecord JSON（如会话内临时解析项目）",
    )
    required_fields: list[str] = Field(
        default_factory=lambda: [
            "eligible_students",
            "gpa_requirement",
            "language_requirements",
            "application_deadline",
            "allow_late_language",
            "exchange_period",
        ],
        description="需要检查证据覆盖的关键字段列表",
    )


class VerifyEvidenceResponse(BaseModel):
    """Output payload for POST /api/verify-evidence."""

    project_id: str
    passed: bool
    coverage_ratio: float
    total_checked: int
    verified_count: int
    missing_annotated_count: int
    unverified_count: int
    conflict_count: int
    items: list[EvidenceVerificationItem]
    summary: str
