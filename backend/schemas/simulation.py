"""What-if scenario simulation schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field

from backend.schemas.enums import EligibilityStatus
from backend.schemas.evaluation import ProjectEligibilityResult
from backend.schemas.profile import StudentProfile
from backend.schemas.project import ProjectRecord
from backend.schemas.timeline import CheckTimelineResponse


class WhatIfOverrides(BaseModel):
    """Hypothetical profile adjustments applied during What-if simulation."""

    gpa: float | None = Field(default=None, ge=0.0, description="假设调整后的 GPA")
    gpa_scale: float | None = Field(default=None, gt=0.0, description="假设 GPA 分制")
    language_test_type: str | None = Field(
        default="IELTS",
        description="调整的外语考试类型，默认 IELTS",
    )
    language_total_score: float | None = Field(
        default=None,
        ge=0.0,
        description="假设调整后的外语总分",
    )
    language_level: str | None = Field(
        default=None,
        description="假设调整后的外语等级（用于等级制考试，如 JLPT N1–N5 / TOPIK 1级–6级）",
    )
    language_subscores: dict[str, float] | None = Field(
        default=None,
        description="假设调整后的单项小分，如 {'writing': 6.0}",
    )
    expected_exam_date: str | None = Field(default=None, description="假设调整后的考试日期")
    expected_score_release_date: str | None = Field(
        default=None,
        description="假设调整后的预计出分日期",
    )


class SimulationProjectDiff(BaseModel):
    """Before/after comparison for one project under What-if overrides."""

    project_id: str
    university: str
    before_status: EligibilityStatus
    after_status: EligibilityStatus
    newly_eligible: bool = Field(
        ...,
        description="是否在本次假设调整后从非 ELIGIBLE 跃迁为 ELIGIBLE",
    )
    status_changed: bool
    resolved_gaps: list[str] = Field(default_factory=list)
    remaining_gaps: list[str] = Field(default_factory=list)
    after_result: ProjectEligibilityResult


class SimulateRequest(BaseModel):
    """Payload for POST /api/simulate."""

    base_profile: StudentProfile
    overrides: WhatIfOverrides
    project_ids: list[str] | None = None
    session_projects: list[ProjectRecord] = Field(default_factory=list)


class SimulateResponse(BaseModel):
    """Output for POST /api/simulate."""

    simulated_profile: StudentProfile
    diffs: list[SimulationProjectDiff]
    newly_eligible_ids: list[str]
    before_summary_counts: dict[str, int]
    after_summary_counts: dict[str, int]
    timeline_after: CheckTimelineResponse
