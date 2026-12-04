"""Deterministic eligibility check request and response schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field

from backend.schemas.enums import (
    ApplicationStatus,
    EligibilityStatus,
    ProjectType,
    TriState,
    VerificationStatus,
)
from backend.schemas.evidence import EvidenceItem
from backend.schemas.profile import StudentProfile
from backend.schemas.project import ProjectRecord


class RequirementCheckItem(BaseModel):
    """Granular check result for a single eligibility dimension."""

    dimension: str = Field(..., description="核验维度键名，如 eligible_students / gpa_requirement")
    label: str = Field(..., description="中文维度标签")
    status: EligibilityStatus
    reason: str = Field(..., description="判定说明或具体缺口")
    gap_value: str | None = Field(default=None, description="量化缺口摘要，如 'GPA 差 0.10'")
    evidence_keys: list[str] = Field(default_factory=list, description="关联证据字段路径")
    evidences: list[EvidenceItem] = Field(default_factory=list, description="关联原文证据条目")
    missing_reason: str | None = Field(default=None, description="若原文缺失则展示缺失原因")


class ProjectEligibilityResult(BaseModel):
    """Four-state eligibility evaluation output for one project."""

    project_id: str
    university: str
    project_name: str | None = None
    country_region: str
    project_type: ProjectType
    academic_term: str
    application_status: ApplicationStatus
    is_historical_batch: TriState
    verification_status: VerificationStatus
    is_demo_fixture: bool = False
    is_session_only: bool = False
    overall_status: EligibilityStatus
    summary: str
    gaps: list[str] = Field(default_factory=list)
    verification_notes: list[str] = Field(default_factory=list)
    checks: list[RequirementCheckItem] = Field(default_factory=list)
    evidence: dict[str, list[EvidenceItem]] = Field(default_factory=dict)
    missing_reasons: dict[str, str] = Field(default_factory=dict)
    conflict_note: str | None = None


class CheckEligibilityRequest(BaseModel):
    """Payload for POST /api/check-eligibility."""

    profile: StudentProfile
    project_ids: list[str] | None = Field(
        default=None,
        description="可选：限定核验的项目 ID 列表；为空时核验数据库全部项目 + 会话项目",
    )
    session_projects: list[ProjectRecord] = Field(
        default_factory=list,
        description="可选：用户在本次会话中人工复核后加入比对的临时项目",
    )


class CheckEligibilityResponse(BaseModel):
    """Output for POST /api/check-eligibility."""

    results: list[ProjectEligibilityResult]
    summary_counts: dict[str, int]
    evaluated_at: str
    disclaimer: str = "系统只提供资格核验与决策辅助，不代表学校官方审核结果，不预测最终录取概率。"
