"""Schemas for the optional native Function Calling Agent drawer (POST /api/agent/chat)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from backend.schemas.profile import StudentProfile
from backend.schemas.project import ProjectRecord

AGENT_DISCLAIMER_TEXT = (
    "系统只提供资格核验与决策辅助，不代表学校官方审核结果，不预测最终录取概率。"
)


class AgentMessage(BaseModel):
    """Single user or assistant turn in the bounded Agent conversation history."""

    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000, description="单轮对话正文")


class ToolCallTraceItem(BaseModel):
    """Auditable trace entry for one deterministic tool invocation by the Agent."""

    step: int = Field(..., ge=1, description="工具调用顺序编号（从 1 开始）")
    tool_name: str = Field(..., description="调用的确定性工具名称")
    arguments_summary: str = Field(..., description="工具入参摘要（脱敏可读文本）")
    result_summary: str = Field(..., description="确定性工具返回摘要")
    elapsed_ms: int = Field(..., ge=0, description="工具执行耗时（毫秒）")
    ok: bool = Field(default=True, description="工具调用是否成功执行")


class AgentChatRequest(BaseModel):
    """Payload for POST /api/agent/chat."""

    profile: StudentProfile = Field(..., description="当前脱敏学生申请档案")
    messages: list[AgentMessage] = Field(
        ...,
        min_length=1,
        max_length=20,
        description="有限轮次对话历史（至少 1 条用户消息）",
    )
    session_projects: list[ProjectRecord] = Field(
        default_factory=list,
        description="本次会话临时加入的新通知项目（仅内存比对，不写库）",
    )
    project_ids: list[str] | None = Field(
        default=None,
        description="可选限定项目 ID 列表；为空时覆盖公共项目库与会话项目",
    )
    runtime_api_key: str | None = Field(
        default=None,
        description="可选运行时内存 API Key（不落盘、不写日志）",
    )
    runtime_base_url: str | None = Field(default=None, description="可选运行时 Base URL")
    runtime_model: str | None = Field(default=None, description="可选运行时模型名")


class AgentChatResponse(BaseModel):
    """Output for POST /api/agent/chat."""

    mode: Literal["LIVE_AI", "UNAVAILABLE_NO_KEY", "ERROR"] = Field(
        ...,
        description="执行模式：LIVE_AI / UNAVAILABLE_NO_KEY / ERROR",
    )
    mode_label: str = Field(..., description="前端展示的模式说明标签")
    reply: str = Field(..., description="助手中文回复（已过滤录取承诺表述）")
    tool_trace: list[ToolCallTraceItem] = Field(
        default_factory=list,
        description="有序确定性工具调用轨迹列表",
    )
    steps_used: int = Field(default=0, ge=0, description="本次对话消耗的推理步数")
    max_steps_reached: bool = Field(
        default=False,
        description="是否触及 max_steps 防死循环上限并安全收口",
    )
    model: str | None = Field(default=None, description="本次使用的模型名称（无 Key 时为空）")
    disclaimer: str = Field(default=AGENT_DISCLAIMER_TEXT, description="合规免责声明")
    generated_at: str = Field(..., description="响应生成时间（ISO 8601 UTC）")
