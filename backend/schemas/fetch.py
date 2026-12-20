"""Schemas for compliant single-notice fetching (public URL & local interactive JWXT).

Compliance red lines (AGENTS.md & instructor review):
- Hard-coded single-item fetch limit (fetched_count <= 1).
- Zero NetID credential/cookie collection, logging, or disk persistence.
- Extracted text is returned to View 2 for manual review and session-only comparison
  (is_session_only=true), NEVER written directly to the public SQLite knowledge base.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

MAX_FETCH_ITEMS: int = 1
JWXT_MAX_SESSION_ITEMS: int = 50

PUBLIC_FETCH_COMPLIANCE_NOTE = (
    "本次仅单次读取 1 条公开网页通知正文，不翻页、不递归爬取、不自动批量下载附件，"
    "且绝不直接写入公共 SQLite 项目库（复核后仅加入本次会话比对）。"
)

JWXT_FETCH_COMPLIANCE_NOTE = (
    "本次由用户本机自主登录后读取公告，不收集或保存 NetID 账号、密码与 Cookie，"
    "会话结束后立即关闭临时窗口并销毁内存态，绝不写入公共项目库。"
)

PublicFetchStatus = Literal["OK", "AUTH_REQUIRED", "BLOCKED_DOMAIN", "FETCH_ERROR"]

JwxtSessionStatus = Literal[
    "STARTING",
    "WAITING_LOGIN",
    "SEARCHING_NOTICE",
    "WAITING_USER_OPEN_NOTICE",
    "COMPLETED",
    "CANCELLED",
    "TIMEOUT",
    "ERROR",
    "DEPENDENCY_MISSING",
]


class FetchedAttachment(BaseModel):
    """Reference metadata for an official attachment link found on a notice page (not downloaded)."""

    name: str = Field(..., description="附件展示名称或文件名")
    url: str = Field(..., description="附件官方绝对链接（仅供用户手动查阅，不自动批量下载）")
    file_type: str | None = Field(default=None, description="可选文件后缀类型，如 .pdf / .docx / .rar")


class FetchPublicUrlRequest(BaseModel):
    """Payload for POST /api/notices/fetch-public-url."""

    url: str = Field(
        ...,
        min_length=1,
        max_length=2048,
        description="公开通知页面 URL（默认仅放行 *.sysu.edu.cn 且禁止私网/环回地址）",
    )


class FetchPublicUrlResponse(BaseModel):
    """Output for POST /api/notices/fetch-public-url."""

    status: PublicFetchStatus = Field(
        ...,
        description="提取结果状态：OK / AUTH_REQUIRED / BLOCKED_DOMAIN / FETCH_ERROR",
    )
    title: str | None = Field(default=None, description="提取到的通知标题")
    published_date: str | None = Field(default=None, description="识别到的发布日期（YYYY-MM-DD）")
    source_url: str = Field(..., description="最终归档的原文页面 URL")
    raw_text: str | None = Field(default=None, description="清洗后的通知正文纯文本（可直接进入视图 2 解析）")
    attachments: list[FetchedAttachment] = Field(
        default_factory=list,
        description="页面中的官方附件链接清单（仅展示链接，不自动批量下载）",
    )
    fetched_count: int = Field(
        default=0,
        ge=0,
        le=MAX_FETCH_ITEMS,
        description="本次读取的通知条数（硬性上限 MAX_FETCH_ITEMS = 1，恒为 0 或 1）",
    )
    warnings: list[str] = Field(default_factory=list, description="合规或解析提醒列表")
    message: str = Field(..., description="面向用户的状态说明或降级指引")
    compliance_note: str = Field(
        default=PUBLIC_FETCH_COMPLIANCE_NOTE,
        description="合规限流与隔离声明",
    )


class JwxtFetchedNoticeItem(BaseModel):
    """Single notice item captured during an interactive local JWXT session."""

    title: str | None = Field(default=None, description="提取到的通知标题")
    published_date: str | None = Field(default=None, description="识别到的发布日期（YYYY-MM-DD）")
    source_url: str | None = Field(default=None, description="提取到的通知原文 URL")
    raw_text: str = Field(..., description="清洗后的通知正文纯文本")
    attachments: list[FetchedAttachment] = Field(
        default_factory=list,
        description="页面中的官方附件链接清单（仅展示链接，不自动批量下载）",
    )
    warnings: list[str] = Field(default_factory=list, description="该条通知的解析或人工核对提示")
    captured_at: str = Field(..., description="读取时间（ISO 8601 UTC）")


class JwxtStartSessionRequest(BaseModel):
    """Payload for POST /api/notices/jwxt/start-session (localhost only, zero credentials)."""

    entry_url: str | None = Field(
        default=None,
        max_length=2048,
        description="可选：教务系统入口 URL，留空时使用可配置默认值（默认 https://jwxt.sysu.edu.cn/）",
    )
    section_keyword: str = Field(
        default="学生交流公告 / 教务部公告",
        max_length=120,
        description="目标公告栏目关键词（支持用 / 或顿号分隔多个优先级栏目）",
    )
    notice_keywords: list[str] = Field(
        default_factory=lambda: ["交换", "交流", "选派", "赴境外", "赴国（境）外"],
        max_length=12,
        description="匹配通知标题的关键词列表",
    )
    timeout_seconds: int = Field(
        default=600,
        ge=30,
        le=3600,
        description="等待用户手动完成登录与连续读取的最长超时秒数",
    )
    max_items: int | None = Field(
        default=None,
        ge=1,
        description="可选：本次会话读取条数上限；留空（null）表示不限次数",
    )
    keep_open_after_capture: bool = Field(
        default=False,
        description="读取后是否保持临时窗口开启，以便用户在同一登录后不限次数继续读取更多通知",
    )
    auto_locate: bool = Field(
        default=True,
        description="登录后是否先自动定位最新匹配通知（设为 false 时直接等待用户手动点开读取）",
    )


class JwxtCaptureRequest(BaseModel):
    """Optional payload for POST /api/notices/jwxt/capture-current/{session_id}."""

    keep_open: bool | None = Field(
        default=None,
        description="可选：覆盖本次读取后是否保持浏览器窗口开启（默认沿用会话设置）",
    )


class JwxtSessionResponse(BaseModel):
    """Status snapshot for local interactive JWXT notice fetching (single or multi-item)."""

    session_id: str | None = Field(default=None, description="临时内存会话 ID（完成后销毁浏览器）")
    status: JwxtSessionStatus = Field(..., description="交互抓取会话当前状态")
    entry_url: str = Field(..., description="本次会话使用的教务系统入口 URL")
    current_url: str | None = Field(default=None, description="临时窗口当前页面 URL（仅在会话活跃或完成时返回）")
    title: str | None = Field(default=None, description="最新一条提取到的通知标题")
    published_date: str | None = Field(default=None, description="最新一条识别到的发布日期（YYYY-MM-DD）")
    source_url: str | None = Field(default=None, description="最新一条提取到的通知原文 URL")
    raw_text: str | None = Field(default=None, description="最新一条清洗后的通知正文纯文本")
    attachments: list[FetchedAttachment] = Field(
        default_factory=list,
        description="最新一条页面中的官方附件链接清单（仅展示链接，不自动批量下载）",
    )
    fetched_items: list[JwxtFetchedNoticeItem] = Field(
        default_factory=list,
        description="本次登录会话已拉取的全部通知列表（按读取顺序）",
    )
    fetched_count: int = Field(
        default=0,
        ge=0,
        description="本次会话累计已读取的通知条数（连续读取模式不限次数）",
    )
    max_items: int | None = Field(
        default=None,
        ge=1,
        description="可选：本次会话配置的拉取条数上限；null 表示不限次数",
    )
    keep_open_after_capture: bool = Field(
        default=False,
        description="读取单条后是否保持临时窗口开启以继续拉取更多通知",
    )
    warnings: list[str] = Field(default_factory=list, description="降级或人工核对提示")
    message: str = Field(..., description="当前步骤说明")
    compliance_note: str = Field(
        default=JWXT_FETCH_COMPLIANCE_NOTE,
        description="零凭据与会话隔离声明",
    )
    install_hint: str | None = Field(
        default=None,
        description="当 status=DEPENDENCY_MISSING 时提供的可选 Playwright 安装命令指引",
    )
    can_capture_current: bool = Field(
        default=False,
        description="是否允许点击「读取当前页面」提取当前打开的通知",
    )
    browser_closed: bool = Field(
        default=False,
        description="临时浏览器窗口与无痕上下文是否已关闭销毁",
    )
    updated_at: str = Field(..., description="状态更新时间（ISO 8601 UTC）")
