"""Unified Pydantic v2 schemas shared across the entire ExchangePilot codebase.

Any breaking changes here MUST be synchronized with:
1. docs/api_contract.md
2. frontend/src/types/index.ts
3. backend/database/db.py (when project record columns change)
"""

from backend.schemas.agent import (
    AgentChatRequest,
    AgentChatResponse,
    AgentMessage,
    ToolCallTraceItem,
)
from backend.schemas.enums import (
    ApplicationStatus,
    EligibilityStatus,
    ProjectType,
    RiskLevel,
    TriState,
    VerificationStatus,
)
from backend.schemas.evaluation import (
    CheckEligibilityRequest,
    CheckEligibilityResponse,
    ProjectEligibilityResult,
    RequirementCheckItem,
)
from backend.schemas.evidence import (
    EvidenceItem,
    EvidenceVerificationItem,
    VerifyEvidenceRequest,
    VerifyEvidenceResponse,
)
from backend.schemas.fetch import (
    JWXT_FETCH_COMPLIANCE_NOTE,
    JWXT_MAX_SESSION_ITEMS,
    MAX_FETCH_ITEMS,
    PUBLIC_FETCH_COMPLIANCE_NOTE,
    FetchedAttachment,
    FetchPublicUrlRequest,
    FetchPublicUrlResponse,
    JwxtCaptureRequest,
    JwxtFetchedNoticeItem,
    JwxtSessionResponse,
    JwxtSessionStatus,
    JwxtStartSessionRequest,
    PublicFetchStatus,
)
from backend.schemas.notify import (
    FeishuNotifyRequest,
    FeishuNotifyResponse,
)
from backend.schemas.parse import (
    ParseNoticeRequest,
    ParseNoticeResponse,
    UncertainFieldItem,
)
from backend.schemas.plan import (
    GeneratePlanRequest,
    GeneratePlanResponse,
    PlanItem,
)
from backend.schemas.profile import (
    LanguageScore,
    StudentProfile,
)
from backend.schemas.project import (
    EligibleStudentsRule,
    ExchangePeriod,
    GpaRequirement,
    LanguageOption,
    ProjectListResponse,
    ProjectRecord,
)
from backend.schemas.simulation import (
    SimulateRequest,
    SimulateResponse,
    SimulationProjectDiff,
    WhatIfOverrides,
)
from backend.schemas.timeline import (
    CheckTimelineRequest,
    CheckTimelineResponse,
    ProjectTimelineSummary,
    TimelineConflict,
    TimelineEvent,
)

__all__ = [
    "AgentChatRequest",
    "AgentChatResponse",
    "AgentMessage",
    "ApplicationStatus",
    "CheckEligibilityRequest",
    "CheckEligibilityResponse",
    "CheckTimelineRequest",
    "CheckTimelineResponse",
    "EligibilityStatus",
    "EligibleStudentsRule",
    "EvidenceItem",
    "EvidenceVerificationItem",
    "ExchangePeriod",
    "FeishuNotifyRequest",
    "FeishuNotifyResponse",
    "FetchPublicUrlRequest",
    "FetchPublicUrlResponse",
    "FetchedAttachment",
    "GeneratePlanRequest",
    "GeneratePlanResponse",
    "GpaRequirement",
    "JWXT_FETCH_COMPLIANCE_NOTE",
    "JWXT_MAX_SESSION_ITEMS",
    "JwxtCaptureRequest",
    "JwxtFetchedNoticeItem",
    "JwxtSessionResponse",
    "JwxtSessionStatus",
    "JwxtStartSessionRequest",
    "LanguageOption",
    "LanguageScore",
    "MAX_FETCH_ITEMS",
    "PUBLIC_FETCH_COMPLIANCE_NOTE",
    "ParseNoticeRequest",
    "ParseNoticeResponse",
    "PlanItem",
    "ProjectEligibilityResult",
    "ProjectListResponse",
    "ProjectRecord",
    "ProjectTimelineSummary",
    "ProjectType",
    "PublicFetchStatus",
    "RequirementCheckItem",
    "RiskLevel",
    "SimulateRequest",
    "SimulateResponse",
    "SimulationProjectDiff",
    "StudentProfile",
    "TimelineConflict",
    "TimelineEvent",
    "ToolCallTraceItem",
    "TriState",
    "UncertainFieldItem",
    "VerificationStatus",
    "VerifyEvidenceRequest",
    "VerifyEvidenceResponse",
    "WhatIfOverrides",
]
