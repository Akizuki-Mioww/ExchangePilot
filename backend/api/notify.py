"""Optional Feishu/Lark custom bot Webhook push route with strict SSRF protection.

Security & privacy guardrails (AGENTS.md):
- Strict allowlist: ONLY ``https://open.feishu.cn/open-apis/bot/v2/hook/<token>`` or
  ``https://open.larksuite.com/open-apis/bot/v2/hook/<token>`` is accepted.
- Blocks HTTP, userinfo (@), custom ports, path traversal, query/fragment injection,
  internal/private/arbitrary domains, and HTTP redirects (``follow_redirects=False``).
- Webhook URL is NEVER persisted to disk/DB, NEVER logged, and NEVER echoed back in responses.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException

from backend.schemas import (
    FeishuNotifyRequest,
    FeishuNotifyResponse,
    ProjectTimelineSummary,
    RiskLevel,
    TimelineConflict,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["notify"])

ALLOWED_FEISHU_PREFIXES: tuple[str, ...] = (
    "https://open.feishu.cn/open-apis/bot/v2/hook/",
    "https://open.larksuite.com/open-apis/bot/v2/hook/",
)
_ALLOWED_HOSTS = frozenset({"open.feishu.cn", "open.larksuite.com"})
_HOOK_PATH_RE = re.compile(r"^/open-apis/bot/v2/hook/[A-Za-z0-9_-]{8,128}$")

FEISHU_TIMEOUT_SECONDS = 10.0
DISCLAIMER_TEXT = "系统只提供资格核验与决策辅助，不代表学校官方审核结果，不预测最终录取概率。"


def validate_feishu_webhook_url(raw_url: str) -> str:
    """Strictly validate Feishu/Lark custom bot Webhook URL against SSRF bypasses.

    Raises ValueError with a sanitized message (never echoing the secret URL).
    """
    url = (raw_url or "").strip()
    if not url:
        raise ValueError("请提供飞书自定义机器人 Webhook 地址。")

    if not url.startswith(ALLOWED_FEISHU_PREFIXES):
        raise ValueError(
            "Webhook 地址不符合安全白名单：仅允许 https://open.feishu.cn/open-apis/bot/v2/hook/ "
            "或 https://open.larksuite.com/open-apis/bot/v2/hook/ 前缀。"
        )

    if "\\" in url or ".." in url or any(ch.isspace() for ch in url):
        raise ValueError("Webhook 地址包含非法空白或路径字符，已拒绝请求。")

    parsed = urlsplit(url)
    if parsed.scheme != "https":
        raise ValueError("Webhook 仅允许 HTTPS 协议。")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Webhook 地址禁止包含用户信息段（@）。")
    if parsed.port is not None:
        raise ValueError("Webhook 地址禁止指定非标准端口。")
    if (parsed.hostname or "").lower() not in _ALLOWED_HOSTS:
        raise ValueError("Webhook 域名不在飞书/Lark 官方白名单内，已拦截。")
    if parsed.query or parsed.fragment:
        raise ValueError("Webhook 地址禁止附带查询参数或锚点。")
    if not _HOOK_PATH_RE.match(parsed.path or ""):
        raise ValueError("Webhook 路径格式无效：请填写完整的 /open-apis/bot/v2/hook/<token> 地址。")

    return url


def build_feishu_card_payload(
    *,
    title: str | None,
    profile_summary: str | None,
    conflicts: list[TimelineConflict],
    project_timelines: list[ProjectTimelineSummary],
    only_high_risk: bool = True,
    what_if_enabled: bool = False,
) -> tuple[dict[str, Any], int, int]:
    """Build a structured Feishu interactive card payload from deterministic timeline data."""
    selected_conflicts = (
        [c for c in conflicts if c.severity == RiskLevel.HIGH]
        if only_high_risk
        else list(conflicts)
    )
    selected_projects = (
        [p for p in project_timelines if p.risk_level == RiskLevel.HIGH]
        if only_high_risk
        else list(project_timelines)
    )
    # If only_high_risk filtered project list to empty while deadlines exist, still show nearest 5 items
    if not selected_projects and project_timelines:
        selected_projects = list(project_timelines[:5])

    high_count = sum(1 for c in selected_conflicts if c.severity == RiskLevel.HIGH)
    card_template = "red" if high_count > 0 else ("orange" if selected_conflicts else "green")
    card_title = (title or "").strip() or (
        "ExchangePilot 交换排期高风险预警"
        if only_high_risk
        else "ExchangePilot 交换排期与风险摘要"
    )
    if what_if_enabled and "What-if" not in card_title:
        card_title = f"{card_title}（What-if 模拟）"

    md_lines: list[str] = []
    if profile_summary and profile_summary.strip():
        md_lines.append(f"**脱敏档案摘要**：{profile_summary.strip()}")
    md_lines.append(
        f"**预警统计**：本次推送包含 **{len(selected_conflicts)}** 条冲突/风险预警"
        f"（高风险 {high_count} 条）、**{len(selected_projects)}** 条关键项目排期。"
    )

    if selected_conflicts:
        md_lines.append("\n**一、重点排期与冲突预警**")
        for idx, c in enumerate(selected_conflicts[:10], start=1):
            sev_tag = "高风险" if c.severity == RiskLevel.HIGH else c.severity.value
            md_lines.append(f"{idx}. **[{sev_tag}] {c.title}**\n   {c.detail}")
        if len(selected_conflicts) > 10:
            md_lines.append(f"……另有 {len(selected_conflicts) - 10} 条预警，请返回工作台查看明细。")
    else:
        md_lines.append("\n**一、重点排期与冲突预警**\n当前筛选条件下未检测到高风险排期冲突。")

    if selected_projects:
        md_lines.append("\n**二、关键项目截止时间一览**")
        for pt in selected_projects[:8]:
            app_dl = pt.application_deadline or "未知"
            lang_dl = f" / 语言截止 {pt.language_deadline}" if pt.language_deadline else ""
            md_lines.append(
                f"- **{pt.university}**（{pt.academic_term}）：网申截止 `{app_dl}`{lang_dl} · "
                f"允许补交：{pt.allow_late_language.value} · 风险：`{pt.risk_level.value}`"
            )
        if len(selected_projects) > 8:
            md_lines.append(f"……另有 {len(selected_projects) - 8} 个项目排期。")

    payload: dict[str, Any] = {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": card_title},
                "template": card_template,
            },
            "elements": [
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": "\n".join(md_lines),
                    },
                },
                {"tag": "hr"},
                {
                    "tag": "note",
                    "elements": [
                        {
                            "tag": "plain_text",
                            "content": DISCLAIMER_TEXT,
                        }
                    ],
                },
            ],
        },
    }
    return payload, len(selected_conflicts), len(selected_projects)


def _post_to_feishu(webhook_url: str, card_payload: dict[str, Any]) -> httpx.Response:
    """Send POST request to Feishu/Lark webhook with redirects disabled."""
    with httpx.Client(timeout=FEISHU_TIMEOUT_SECONDS, follow_redirects=False) as client:
        return client.post(webhook_url, json=card_payload)


@router.post("/notify/feishu", response_model=FeishuNotifyResponse)
def notify_feishu(payload: FeishuNotifyRequest) -> FeishuNotifyResponse:
    """Push high-risk timeline alerts to a user-provided Feishu/Lark custom bot Webhook."""
    try:
        validated_url = validate_feishu_webhook_url(payload.webhook_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    card_payload, alerts_cnt, projects_cnt = build_feishu_card_payload(
        title=payload.title,
        profile_summary=payload.profile_summary,
        conflicts=payload.conflicts,
        project_timelines=payload.project_timelines,
        only_high_risk=payload.only_high_risk,
        what_if_enabled=payload.what_if_enabled,
    )

    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        upstream = _post_to_feishu(validated_url, card_payload)
    except httpx.TimeoutException:
        logger.warning("Feishu webhook push timed out (webhook URL redacted).")
        return FeishuNotifyResponse(
            ok=False,
            status_code=None,
            sent_alerts_count=0,
            sent_projects_count=0,
            message="推送超时：飞书 Webhook 服务未在限定时间内响应，请检查网络连接后重试。",
            sent_at=now_iso,
        )
    except httpx.HTTPError as exc:
        logger.warning("Feishu webhook transport error (%s; URL redacted).", type(exc).__name__)
        return FeishuNotifyResponse(
            ok=False,
            status_code=None,
            sent_alerts_count=0,
            sent_projects_count=0,
            message="推送失败：无法连接到飞书开放平台接口，请检查网络环境或稍后重试。",
            sent_at=now_iso,
        )

    if 300 <= upstream.status_code < 400:
        logger.warning("Feishu webhook returned redirect HTTP %d (blocked).", upstream.status_code)
        return FeishuNotifyResponse(
            ok=False,
            status_code=upstream.status_code,
            sent_alerts_count=0,
            sent_projects_count=0,
            message="推送已拦截：上游返回重定向响应，出于 SSRF 安全策略拒绝跟随跳转。",
            sent_at=now_iso,
        )

    if upstream.status_code != 200:
        logger.warning("Feishu webhook returned HTTP %d (URL redacted).", upstream.status_code)
        return FeishuNotifyResponse(
            ok=False,
            status_code=upstream.status_code,
            sent_alerts_count=0,
            sent_projects_count=0,
            message=f"飞书接口返回异常状态码（HTTP {upstream.status_code}），请检查机器人 Webhook 是否有效。",
            sent_at=now_iso,
        )

    # Check Feishu JSON body status code (code == 0 or StatusCode == 0)
    try:
        body = upstream.json()
    except ValueError:
        body = {}

    if isinstance(body, dict):
        feishu_code = body.get("code") if "code" in body else body.get("StatusCode", 0)
        if feishu_code not in (0, None):
            err_msg = str(body.get("msg") or body.get("StatusMessage") or "机器人校验未通过")
            logger.warning("Feishu webhook rejected payload with code=%s.", feishu_code)
            return FeishuNotifyResponse(
                ok=False,
                status_code=upstream.status_code,
                sent_alerts_count=0,
                sent_projects_count=0,
                message=f"飞书机器人拒收消息（code={feishu_code}：{err_msg}），请检查安全设置（如自定义关键词/加签）。",
                sent_at=now_iso,
            )

    return FeishuNotifyResponse(
        ok=True,
        status_code=upstream.status_code,
        sent_alerts_count=alerts_cnt,
        sent_projects_count=projects_cnt,
        message=f"已成功推送高风险预警卡片至飞书（含 {alerts_cnt} 条预警、{projects_cnt} 项排期摘要）。",
        sent_at=now_iso,
    )
