"""Timeline scheduling and date conflict detection schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from backend.schemas.enums import RiskLevel, TriState
from backend.schemas.profile import StudentProfile
from backend.schemas.project import ExchangePeriod, ProjectRecord


class TimelineEvent(BaseModel):
    """Single chronological milestone on the applicant timeline."""

    event_id: str
    project_id: str | None = None
    project_label: str
    event_type: Literal[
        "APPLICATION_DEADLINE",
        "LANGUAGE_DEADLINE",
        "EXPECTED_EXAM",
        "EXPECTED_SCORE_RELEASE",
        "SCORE_EXPIRY",
        "EXCHANGE_START",
        "EXCHANGE_END",
    ]
    date: str = Field(..., description="YYYY-MM-DD 或 YYYY-MM")
    title: str
    risk_level: RiskLevel = RiskLevel.LOW
    note: str | None = None


class TimelineConflict(BaseModel):
    """Detected date conflict, score release risk, or exchange term overlap."""

    conflict_id: str
    conflict_type: Literal[
        "SCORE_AFTER_DEADLINE",
        "LATE_LANGUAGE_UNKNOWN",
        "SCORE_EXPIRED",
        "TERM_OVERLAP",
        "MISSING_DATE",
        "TIGHT_DEADLINE",
    ]
    severity: RiskLevel
    project_ids: list[str]
    title: str
    detail: str
    needs_verification: bool = False
    evidence_keys: list[str] = Field(default_factory=list)


class ProjectTimelineSummary(BaseModel):
    """Per-project date summary displayed in View 3."""

    project_id: str
    university: str
    academic_term: str
    application_deadline: str | None = None
    language_deadline: str | None = None
    allow_late_language: TriState = TriState.UNKNOWN
    exchange_period: ExchangePeriod | None = None
    is_historical_batch: TriState = TriState.UNKNOWN
    risk_level: RiskLevel = RiskLevel.LOW
    risk_summary: str


class CheckTimelineRequest(BaseModel):
    """Payload for POST /api/check-timeline."""

    profile: StudentProfile
    project_ids: list[str] | None = None
    session_projects: list[ProjectRecord] = Field(default_factory=list)


class CheckTimelineResponse(BaseModel):
    """Output for POST /api/check-timeline."""

    events: list[TimelineEvent]
    conflicts: list[TimelineConflict]
    project_timelines: list[ProjectTimelineSummary]
    checked_at: str
