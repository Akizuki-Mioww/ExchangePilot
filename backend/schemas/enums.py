"""Shared enumerations across backend schemas, rules, database, and frontend types."""

from __future__ import annotations

from enum import Enum


class EligibilityStatus(str, Enum):
    """Four-state deterministic eligibility verdict."""

    ELIGIBLE = "ELIGIBLE"  # 满足已知条件
    NOT_ELIGIBLE = "NOT_ELIGIBLE"  # 暂不满足
    NEEDS_VERIFICATION = "NEEDS_VERIFICATION"  # 待核实
    NOT_APPLICABLE = "NOT_APPLICABLE"  # 不适用


class ProjectType(str, Enum):
    """University-level vs. college-level exchange program."""

    UNIVERSITY = "校级"
    COLLEGE = "院级"


class ApplicationStatus(str, Enum):
    """Batch application window status."""

    OPEN = "开放"
    CLOSED = "截止"
    NOT_YET_OPEN = "尚未开放"
    NEEDS_VERIFICATION = "状态待核实"


class TriState(str, Enum):
    """Three-state flag to avoid guessing unknown official rules."""

    YES = "是"
    NO = "否"
    UNKNOWN = "未知"


class VerificationStatus(str, Enum):
    """Verification provenance of a project record."""

    VERIFIED = "已人工核验"
    DEMO_FIXTURE = "演示样例（非最终核验库）"
    AI_PENDING_REVIEW = "AI待复核"
    CONFLICT_PENDING = "存在冲突待核实"


class RiskLevel(str, Enum):
    """Risk severity used for timeline alerts and uncertain extraction fields."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    UNKNOWN = "UNKNOWN"
