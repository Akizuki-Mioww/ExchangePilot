"""Three-column structured application planning schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from backend.schemas.profile import StudentProfile
from backend.schemas.project import ProjectRecord


class PlanItem(BaseModel):
    """Single actionable item placed into one of the three strict columns."""

    item_id: str
    title: str
    detail: str
    project_id: str | None = None
    suggested_due_date: str | None = None
    priority: Literal["HIGH", "MEDIUM", "LOW"] = "MEDIUM"
    source_tag: str = Field(
        ...,
        description="来源标注，如 '原文事实 · 规则引擎' / '规则模板建议（无 Key 模式）' / 'AI 推断' / '待人工核实'",
    )
    evidence_refs: list[str] = Field(default_factory=list)


class GeneratePlanRequest(BaseModel):
    """Payload for POST /api/generate-plan."""

    profile: StudentProfile
    project_ids: list[str] | None = None
    session_projects: list[ProjectRecord] = Field(default_factory=list)
    runtime_api_key: str | None = Field(
        default=None,
        description="可选：前端运行时 API Key（仅内存使用，绝不记录日志）",
    )
    runtime_base_url: str | None = None
    runtime_model: str | None = None


class GeneratePlanResponse(BaseModel):
    """Output for POST /api/generate-plan strictly partitioned into 3 columns."""

    mode: Literal["LIVE_AI", "RULE_BASED_NO_KEY"]
    mode_label: str
    overview: str
    source_facts: list[PlanItem] = Field(
        default_factory=list,
        description="原文事实栏：完全来自确定性核验与项目原文记录",
    )
    ai_inferences: list[PlanItem] = Field(
        default_factory=list,
        description="AI 推断栏：在线模式由模型生成建议，无 Key 模式为明确标注的规则模板推导",
    )
    items_to_verify: list[PlanItem] = Field(
        default_factory=list,
        description="待核实项栏：历史批次、缺失字段、未知补交规则与冲突条款",
    )
    disclaimer: str = "系统只提供资格核验与决策辅助，不代表学校官方审核结果，不预测最终录取概率。"
    generated_at: str
