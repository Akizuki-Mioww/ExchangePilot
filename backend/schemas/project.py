"""Unified 20-field Exchange Program schema (ProjectRecord)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from backend.schemas.enums import (
    ApplicationStatus,
    ProjectType,
    TriState,
    VerificationStatus,
)
from backend.schemas.evidence import EvidenceItem


class EligibleStudentsRule(BaseModel):
    """Structured eligibility rule for colleges, majors, and grades."""

    all_colleges: bool = Field(default=False, description="是否面向全校不限学院")
    colleges: list[str] = Field(default_factory=list, description="适用学院列表")
    majors: list[str] = Field(default_factory=list, description="适用专业列表（空表示不限）")
    grades: list[str] = Field(default_factory=list, description="适用年级列表，如 ['大二', '大三']")
    raw_text: str | None = Field(default=None, description="适用对象原始描述")


class GpaRequirement(BaseModel):
    """GPA threshold with explicit grading scale."""

    min_gpa: float | None = Field(default=None, description="最低 GPA 要求")
    scale: float | None = Field(default=None, description="评分分制，如 4.0 / 5.0 / 100.0")
    scale_label: str | None = Field(default=None, description="分制文字标签，如 '4.0分制'")
    raw_text: str | None = Field(default=None, description="GPA 要求原始描述")


class LanguageOption(BaseModel):
    """One accepted language exam option (multiple options represent OR alternatives)."""

    test_type: str = Field(..., description="外语考试类型，如 IELTS / TOEFL / CET-6 / JLPT / TOPIK")
    min_total: float | None = Field(default=None, description="总分最低要求（分数制考试使用）")
    min_level: str | None = Field(
        default=None,
        description="等级制考试最低级别，如 JLPT 的 N1–N5、TOPIK 的 1级–6级",
    )
    min_subscores: dict[str, float] = Field(
        default_factory=dict,
        description="单项小分要求，键名统一使用 listening/reading/writing/speaking",
    )
    raw_text: str | None = Field(default=None, description="该语种原始说明")


class ExchangePeriod(BaseModel):
    """Exchange start/end year-month used for term overlap detection."""

    start_ym: str | None = Field(default=None, description="开始年月 YYYY-MM")
    end_ym: str | None = Field(default=None, description="结束年月 YYYY-MM")
    raw_text: str | None = Field(default=None, description="原文时间描述")


class ProjectRecord(BaseModel):
    """Canonical exchange project record shared by DB, API, rules, AI, and frontend.

    Strictly includes all required core fields:
    project_id, university, country_region, project_type, academic_term,
    eligible_students, gpa_requirement, language_requirements,
    application_deadline, language_deadline, required_documents, source_url,
    application_status, allow_late_language, exchange_period,
    is_historical_batch, conflict_note, evidence, verification_status, verified_at.
    """

    project_id: str = Field(..., description="项目唯一编号")
    university: str = Field(..., description="交换院校名称")
    project_name: str | None = Field(default=None, description="项目展示名称（可选）")
    country_region: str = Field(..., description="国家或地区")
    project_type: ProjectType = Field(..., description="校级 / 院级")
    academic_term: str = Field(..., description="交换年度及学期，如 2026秋")
    eligible_students: EligibleStudentsRule | None = Field(
        default=None,
        description="适用学院、专业及年级",
    )
    gpa_requirement: GpaRequirement | None = Field(
        default=None,
        description="GPA 要求（含分制）",
    )
    language_requirements: list[LanguageOption] | None = Field(
        default=None,
        description="外语要求列表（支持多语种替代、总分与单项小分；原文未提及则为 null）",
    )
    application_deadline: str | None = Field(
        default=None,
        description="报名截止日期 YYYY-MM-DD（未知则为 null）",
    )
    language_deadline: str | None = Field(
        default=None,
        description="语言成绩提交/补交截止日期 YYYY-MM-DD（未知则为 null）",
    )
    required_documents: list[str] | None = Field(
        default=None,
        description="申请材料清单",
    )
    source_url: str | None = Field(default=None, description="原始通知链接")
    application_status: ApplicationStatus = Field(
        default=ApplicationStatus.NEEDS_VERIFICATION,
        description="开放 / 截止 / 尚未开放 / 状态待核实",
    )
    allow_late_language: TriState = Field(
        default=TriState.UNKNOWN,
        description="是否允许补交语言成绩：是 / 否 / 未知",
    )
    exchange_period: ExchangePeriod | None = Field(
        default=None,
        description="交换起止年月",
    )
    is_historical_batch: TriState = Field(
        default=TriState.UNKNOWN,
        description="是否为历史批次：是 / 否 / 未知",
    )
    conflict_note: str | None = Field(
        default=None,
        description="冲突版本、差异及待复核说明",
    )
    evidence: dict[str, list[EvidenceItem]] = Field(
        default_factory=dict,
        description="按字段路径映射的字段级证据列表",
    )
    missing_reasons: dict[str, str] = Field(
        default_factory=dict,
        description="缺失字段及其明确原因（如 '原文未提及'）",
    )
    verification_status: VerificationStatus = Field(
        default=VerificationStatus.DEMO_FIXTURE,
        description="核验状态",
    )
    verified_at: str | None = Field(
        default=None,
        description="最近核验时间（ISO-8601）",
    )
    is_demo_fixture: bool = Field(
        default=False,
        description="是否为预置演示样例（非最终核验库）",
    )
    is_session_only: bool = Field(
        default=False,
        description="是否为用户本次会话临时加入的项目（不写入公共库）",
    )


class ProjectListResponse(BaseModel):
    """Response for GET /api/projects."""

    total: int
    items: list[ProjectRecord]
    contains_demo_fixtures: bool
    note: str
