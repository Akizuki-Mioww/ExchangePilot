"""Student application profile schema (privacy-minimized by design)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class LanguageScore(BaseModel):
    """Single language test score record in the student profile."""

    test_type: str = Field(..., description="外语考试类型，如 IELTS / TOEFL / CET-6 / JLPT / TOPIK")
    total_score: float | None = Field(default=None, description="总分（分数制考试必填，等级制考试可选）")
    level: str | None = Field(
        default=None,
        description="等级制考试级别，如 JLPT 的 N1–N5、TOPIK 的 1级–6级",
    )
    subscores: dict[str, float | None] = Field(
        default_factory=dict,
        description="单项小分，键名：listening / reading / writing / speaking",
    )
    score_valid_until: str | None = Field(
        default=None,
        description="成绩有效期截止日 YYYY-MM-DD",
    )
    is_estimated: bool = Field(
        default=False,
        description="是否为目标/预估分数（情景模拟时可标记）",
    )


class StudentProfile(BaseModel):
    """Privacy-minimized student profile for eligibility, timeline, and planning.

    Design constraint: Do NOT collect real name, student ID, NetID, or full transcript.
    """

    college: str = Field(..., description="所属学院，如 岭南学院")
    major: str = Field(..., description="专业，如 金融学")
    enrollment_year: int = Field(..., ge=2018, le=2035, description="入学年份，如 2024")
    grade: str = Field(..., description="当前年级，如 大一 / 大二 / 大三 / 大四")
    gpa: float | None = Field(default=None, ge=0.0, description="当前 GPA")
    gpa_scale: float = Field(default=4.0, gt=0.0, description="GPA 评分分制，如 4.0 / 5.0 / 100.0")
    language_scores: list[LanguageScore] = Field(
        default_factory=list,
        description="已取得的外语成绩列表",
    )
    expected_exam_date: str | None = Field(
        default=None,
        description="预计参加外语考试日期 YYYY-MM-DD",
    )
    expected_score_release_date: str | None = Field(
        default=None,
        description="预计语言出分日期 YYYY-MM-DD",
    )
    target_term: str = Field(default="2026秋", description="目标交换学期，如 2026秋")
    preferred_regions: list[str] = Field(
        default_factory=list,
        description="意向国家或地区偏好",
    )
