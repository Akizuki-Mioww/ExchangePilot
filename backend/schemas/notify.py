"""Schemas for optional Feishu/Lark custom bot high-risk alert push (POST /api/notify/feishu)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from backend.schemas.timeline import ProjectTimelineSummary, TimelineConflict


class FeishuNotifyRequest(BaseModel):
    """Payload for POST /api/notify/feishu (runtime webhook only; never persisted or logged)."""

    webhook_url: str = Field(
        ...,
        min_length=1,
        max_length=512,
        description="飞书/Lark 自定义机器人 Webhook 地址（仅允许官方 bot/v2/hook 前缀）",
    )
    title: str | None = Field(
        default=None,
        max_length=160,
        description="可选卡片主标题",
    )
    profile_summary: str | None = Field(
        default=None,
        max_length=300,
        description="可选脱敏个人档案摘要（严禁含真实姓名/学号/NetID）",
    )
    conflicts: list[TimelineConflict] = Field(
        default_factory=list,
        description="确定性排期冲突与风险预警列表",
    )
    project_timelines: list[ProjectTimelineSummary] = Field(
        default_factory=list,
        description="各项目关键截止日与风险摘要",
    )
    only_high_risk: bool = Field(
        default=True,
        description="是否仅推送 HIGH 高风险条目；为 false 时推送全部冲突预警",
    )
    what_if_enabled: bool = Field(
        default=False,
        description="当前排期是否来自 What-if 情景模拟",
    )


class FeishuNotifyResponse(BaseModel):
    """Output for POST /api/notify/feishu (never echoes webhook_url)."""

    ok: bool = Field(..., description="飞书 Webhook 推送是否成功")
    status_code: int | None = Field(default=None, description="上游飞书接口返回的 HTTP 状态码")
    sent_alerts_count: int = Field(default=0, ge=0, description="本次推送包含的风险预警条数")
    sent_projects_count: int = Field(default=0, ge=0, description="本次推送包含的项目排期条数")
    message: str = Field(..., description="推送结果或错误说明（已脱敏，不含 Webhook URL）")
    sent_at: str = Field(..., description="推送完成时间（ISO 8601 UTC）")
