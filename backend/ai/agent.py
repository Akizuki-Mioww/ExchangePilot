"""Lightweight native OpenAI Function Calling Agent for ExchangePilot (P1 optional drawer).

Hard architectural guardrails (AGENTS.md):
- ZERO heavy autonomous agent frameworks (NO LangChain / CrewAI / AutoGen).
- Uses ONLY OpenAI SDK native ``tools`` / ``tool_calls`` protocol via ``DeepSeekClient``.
- NEVER overrides, bypasses, or mutates P0 deterministic pipelines: every number, date,
  four-state eligibility verdict, What-if diff, and verbatim quote comes strictly from the
  5 deterministic Python tools below.
- Controlled bounded loop (``max_steps=5`` default) to prevent infinite tool-call loops.
- Graceful no-key degradation: returns ``mode="UNAVAILABLE_NO_KEY"`` with empty ``tool_trace``
  and never fabricates conversations or tool results.
- Deterministically sanitizes admission-guarantee phrases ("稳录/必过/保过/保录/保证录取" etc.).
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from backend.ai.client import AIUnavailableError, DeepSeekClient
from backend.ai.planner import (
    DISCLAIMER_TEXT,
    REGION_MACRO_GROUPS,
    matches_region_preference,
    sanitize_no_guarantee_claims,
)
from backend.config import PROMPTS_DIR
from backend.rules import evaluate_projects
from backend.schemas import (
    AgentChatResponse,
    AgentMessage,
    EligibilityStatus,
    ProjectRecord,
    StudentProfile,
    ToolCallTraceItem,
    TriState,
    WhatIfOverrides,
)
from backend.simulation import run_simulation
from backend.timeline import analyze_timeline

logger = logging.getLogger(__name__)

DEFAULT_MAX_AGENT_STEPS = 5
MAX_HISTORY_MESSAGES = 12
MAX_TOOL_CALLS_PER_STEP = 6

_STATUS_CN: dict[EligibilityStatus, str] = {
    EligibilityStatus.ELIGIBLE: "满足已知条件",
    EligibilityStatus.NOT_ELIGIBLE: "暂不满足",
    EligibilityStatus.NEEDS_VERIFICATION: "待核实",
    EligibilityStatus.NOT_APPLICABLE: "不适用",
}


AGENT_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_projects",
            "description": (
                "按国家/地区（支持欧洲、亚洲、北美、港澳台等大区词）、交换学期、项目层级（校级/院级）、"
                "关键词、适用学院及是否包含历史批次，确定性检索当前项目库（含本次会话临时项目）。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "region": {
                        "type": "string",
                        "description": "国家或地区词，如 欧洲、日本、澳门、美国、奥地利、波兰",
                    },
                    "academic_term": {
                        "type": "string",
                        "description": "交换学期关键字，如 2026秋、2027春、2025秋",
                    },
                    "project_type": {
                        "type": "string",
                        "enum": ["校级", "院级"],
                        "description": "项目层级：校级 或 院级",
                    },
                    "keyword": {
                        "type": "string",
                        "description": "院校名称、项目名、编号或备注关键词，如 春田、立教、MCI",
                    },
                    "college": {
                        "type": "string",
                        "description": "按适用学院筛选，如 岭南学院、旅游学院",
                    },
                    "include_historical": {
                        "type": "boolean",
                        "description": "是否包含历史批次项目（默认 true；若用户只要当期/非历史批次则传 false）",
                    },
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_eligibility",
            "description": (
                "调用确定性硬性规则引擎，结合当前学生档案对全部或指定 project_ids 做四态资格核验"
                "（ELIGIBLE/NOT_ELIGIBLE/NEEDS_VERIFICATION/NOT_APPLICABLE），返回逐维度缺口与待核实项。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "project_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选限定核验的 project_id 列表；省略时核验全部项目",
                    },
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_timeline",
            "description": (
                "调用确定性排期引擎，检测预计出分晚于截止、补交规则未知、成绩过期、交换学期重叠与志愿时间过近风险。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "project_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选限定排期检测的 project_id 列表；省略时检测全部项目",
                    },
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "simulate_what_if",
            "description": (
                "调用确定性 What-if 情景模拟引擎，测算假设调整 GPA、外语总分、外语等级（JLPT/TOPIK）、"
                "外语单项小分（如 writing=6.0）或预计出分日期后，哪些项目新增满足条件及排期冲突变化。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "gpa": {"type": "number", "description": "假设调整后的 GPA"},
                    "gpa_scale": {"type": "number", "description": "假设 GPA 分制，如 4.0 或 5.0"},
                    "language_test_type": {
                        "type": "string",
                        "description": "外语考试类型：IELTS / TOEFL / CET-6 / TEM-4 / DUOLINGO / JLPT / TOPIK",
                    },
                    "language_total_score": {
                        "type": "number",
                        "description": "假设调整后的外语总分（分数制考试）",
                    },
                    "language_level": {
                        "type": "string",
                        "description": "假设调整后的外语等级（等级制考试，如 N1/N2/N3 或 6级/5级）",
                    },
                    "language_subscores": {
                        "type": "object",
                        "description": "假设调整后的单项小分字典，如 {\"writing\": 6.0, \"speaking\": 6.0}",
                        "additionalProperties": {"type": "number"},
                    },
                    "expected_exam_date": {
                        "type": "string",
                        "description": "假设调整后的预计考试日期（YYYY-MM-DD）",
                    },
                    "expected_score_release_date": {
                        "type": "string",
                        "description": "假设调整后的预计出分日期（YYYY-MM-DD）",
                    },
                    "project_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选限定模拟范围的 project_id 列表；省略时覆盖全部项目",
                    },
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_project_evidence",
            "description": (
                "按 project_id 检索指定项目的逐字段原文证据摘录（quote）、位置（location）、来源链接、"
                "缺失原因（missing_reasons）与条款冲突说明（conflict_note）。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "project_id": {
                        "type": "string",
                        "description": "目标项目编号，如 SYSU-LN-2025F-SPRINGFIELD",
                    },
                },
                "required": ["project_id"],
                "additionalProperties": False,
            },
        },
    },
]


def _load_agent_system_prompt() -> str:
    return (PROMPTS_DIR / "agent_system.txt").read_text(encoding="utf-8")


def _build_profile_context_block(
    profile: StudentProfile,
    projects: list[ProjectRecord],
) -> str:
    """Serialize read-only anonymized profile & project inventory stats for system context."""
    session_count = sum(1 for p in projects if p.is_session_only)
    lang_list = []
    for s in profile.language_scores:
        lang_list.append(
            {
                "test_type": s.test_type,
                "total_score": s.total_score,
                "level": s.level,
                "subscores": {k: v for k, v in (s.subscores or {}).items() if v is not None},
                "score_valid_until": s.score_valid_until,
            }
        )
    snapshot = {
        "college": profile.college,
        "major": profile.major,
        "enrollment_year": profile.enrollment_year,
        "grade": profile.grade,
        "gpa": profile.gpa,
        "gpa_scale": profile.gpa_scale,
        "language_scores": lang_list,
        "expected_exam_date": profile.expected_exam_date,
        "expected_score_release_date": profile.expected_score_release_date,
        "target_term": profile.target_term,
        "preferred_regions": profile.preferred_regions,
        "available_projects_count": len(projects),
        "session_projects_count": session_count,
    }
    return (
        "\n\n### 当前学生脱敏档案与项目库概览（只读参考，所有判定仍须调用确定性工具）\n"
        + json.dumps(snapshot, ensure_ascii=False)
    )


def _format_arguments_summary(args: dict[str, Any]) -> str:
    if not args:
        return "（默认全部项目）"
    parts: list[str] = []
    for key, val in args.items():
        if val is None or val == "" or val == []:
            continue
        if isinstance(val, list):
            preview = ", ".join(str(x) for x in val[:4])
            if len(val) > 4:
                preview += f" 等共{len(val)}项"
            parts.append(f"{key}=[{preview}]")
        elif isinstance(val, dict):
            parts.append(f"{key}={json.dumps(val, ensure_ascii=False)}")
        else:
            parts.append(f"{key}={val}")
    summary = "；".join(parts) if parts else "（默认全部项目）"
    return summary[:220] + ("..." if len(summary) > 220 else "")


def _select_projects(
    all_projects: list[ProjectRecord],
    project_ids: list[str] | None,
) -> list[ProjectRecord]:
    if not project_ids:
        return all_projects
    wanted = {str(pid).strip() for pid in project_ids if str(pid).strip()}
    return [p for p in all_projects if p.project_id in wanted]


def _execute_tool(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    profile: StudentProfile,
    all_projects: list[ProjectRecord],
) -> tuple[bool, str, dict[str, Any]]:
    """Execute one of the 5 deterministic Python tools and return (ok, summary, payload)."""
    if tool_name == "search_projects":
        region = arguments.get("region")
        academic_term = arguments.get("academic_term")
        project_type = arguments.get("project_type")
        keyword = arguments.get("keyword")
        college = arguments.get("college")
        include_historical = arguments.get("include_historical", True)

        matched: list[ProjectRecord] = []
        for item in all_projects:
            if include_historical is False and item.is_historical_batch == TriState.YES:
                continue
            if region and not matches_region_preference(item.country_region, str(region)):
                continue
            if academic_term and str(academic_term).strip() not in item.academic_term:
                continue
            if project_type and item.project_type.value != str(project_type).strip():
                continue
            if college and str(college).strip():
                c_str = str(college).strip()
                rule = item.eligible_students
                if rule is not None and not rule.all_colleges and rule.colleges:
                    if not any(c_str in allowed or allowed in c_str for allowed in rule.colleges):
                        continue
            if keyword and str(keyword).strip():
                kw = str(keyword).strip().lower()
                haystack = " ".join(
                    [
                        item.project_id,
                        item.university,
                        item.project_name or "",
                        item.country_region,
                        item.academic_term,
                        item.conflict_note or "",
                    ]
                ).lower()
                if kw not in haystack:
                    continue
            matched.append(item)

        items_payload = [
            {
                "project_id": p.project_id,
                "university": p.university,
                "project_name": p.project_name,
                "country_region": p.country_region,
                "project_type": p.project_type.value,
                "academic_term": p.academic_term,
                "application_status": p.application_status.value,
                "application_deadline": p.application_deadline,
                "language_deadline": p.language_deadline,
                "allow_late_language": p.allow_late_language.value,
                "exchange_period": (
                    f"{p.exchange_period.start_ym}~{p.exchange_period.end_ym}"
                    if p.exchange_period and (p.exchange_period.start_ym or p.exchange_period.end_ym)
                    else None
                ),
                "is_historical_batch": p.is_historical_batch.value,
                "has_conflict_note": bool(p.conflict_note),
                "is_session_only": p.is_session_only,
            }
            for p in matched
        ]
        preview_names = "、".join(p.university for p in matched[:4])
        if len(matched) > 4:
            preview_names += f" 等 {len(matched)} 项"
        summary = (
            f"命中 {len(matched)} 个项目：{preview_names}"
            if matched
            else "未检索到符合筛选条件的项目"
        )
        return True, summary, {"total": len(matched), "items": items_payload}

    if tool_name == "check_eligibility":
        raw_ids = arguments.get("project_ids")
        target = _select_projects(
            all_projects,
            raw_ids if isinstance(raw_ids, list) else None,
        )
        eval_resp = evaluate_projects(profile, target)
        counts = eval_resp.summary_counts
        summary = (
            f"核验 {len(eval_resp.results)} 个项目："
            f"满足已知条件 {counts.get('ELIGIBLE', 0)} · "
            f"暂不满足 {counts.get('NOT_ELIGIBLE', 0)} · "
            f"待核实 {counts.get('NEEDS_VERIFICATION', 0)} · "
            f"不适用 {counts.get('NOT_APPLICABLE', 0)}"
        )
        payload = {
            "summary_counts": counts,
            "results": [
                {
                    "project_id": r.project_id,
                    "university": r.university,
                    "country_region": r.country_region,
                    "academic_term": r.academic_term,
                    "application_status": r.application_status.value,
                    "is_historical_batch": r.is_historical_batch.value,
                    "overall_status": r.overall_status.value,
                    "overall_status_cn": _STATUS_CN[r.overall_status],
                    "summary": r.summary,
                    "gaps": r.gaps,
                    "verification_notes": r.verification_notes,
                    "conflict_note": r.conflict_note,
                    "checks": [
                        {
                            "dimension": c.dimension,
                            "label": c.label,
                            "status": c.status.value,
                            "reason": c.reason,
                            "gap_value": c.gap_value,
                        }
                        for c in r.checks
                    ],
                }
                for r in eval_resp.results
            ],
        }
        return True, summary, payload

    if tool_name == "check_timeline":
        raw_ids = arguments.get("project_ids")
        target = _select_projects(
            all_projects,
            raw_ids if isinstance(raw_ids, list) else None,
        )
        tl_resp = analyze_timeline(profile, target)
        high_cnt = sum(1 for c in tl_resp.conflicts if c.severity.value == "HIGH")
        overlap_cnt = sum(1 for c in tl_resp.conflicts if c.conflict_type == "TERM_OVERLAP")
        summary = (
            f"分析 {len(tl_resp.project_timelines)} 个项目排期："
            f"共检出 {len(tl_resp.conflicts)} 条冲突/预警"
            f"（其中高风险 {high_cnt} 条、学期重叠 {overlap_cnt} 组）"
        )
        payload = {
            "total_projects": len(tl_resp.project_timelines),
            "conflicts_count": len(tl_resp.conflicts),
            "conflicts": [c.model_dump(mode="json") for c in tl_resp.conflicts],
            "project_timelines": [t.model_dump(mode="json") for t in tl_resp.project_timelines],
            "events_preview": [e.model_dump(mode="json") for e in tl_resp.events[:40]],
        }
        return True, summary, payload

    if tool_name == "simulate_what_if":
        raw_ids = arguments.get("project_ids")
        target = _select_projects(
            all_projects,
            raw_ids if isinstance(raw_ids, list) else None,
        )
        override_fields = {
            k: arguments.get(k)
            for k in (
                "gpa",
                "gpa_scale",
                "language_test_type",
                "language_total_score",
                "language_level",
                "language_subscores",
                "expected_exam_date",
                "expected_score_release_date",
            )
            if arguments.get(k) is not None
        }
        if (
            "language_test_type" not in override_fields
            and any(
                k in override_fields
                for k in ("language_total_score", "language_level", "language_subscores")
            )
            and profile.language_scores
        ):
            override_fields["language_test_type"] = profile.language_scores[0].test_type

        try:
            overrides = WhatIfOverrides.model_validate(override_fields)
        except ValidationError as exc:
            return (
                False,
                "What-if 参数校验失败",
                {"error": f"无效的模拟参数：{exc.errors()[0].get('msg', '格式错误')}"},
            )

        sim_resp = run_simulation(profile, overrides, target)
        changed = [
            {
                "project_id": d.project_id,
                "university": d.university,
                "before_status": d.before_status.value,
                "after_status": d.after_status.value,
                "newly_eligible": d.newly_eligible,
                "status_changed": d.status_changed,
                "resolved_gaps": d.resolved_gaps,
                "remaining_gaps": d.remaining_gaps,
                "after_summary": d.after_result.summary,
            }
            for d in sim_resp.diffs
            if d.newly_eligible or d.status_changed or d.resolved_gaps
        ]
        summary = (
            f"模拟完成：新增满足条件 {len(sim_resp.newly_eligible_ids)} 个项目，"
            f"共 {len(changed)} 个项目状态或缺口发生变化，"
            f"模拟后排期冲突 {len(sim_resp.timeline_after.conflicts)} 条"
        )
        payload = {
            "before_summary_counts": sim_resp.before_summary_counts,
            "after_summary_counts": sim_resp.after_summary_counts,
            "newly_eligible_ids": sim_resp.newly_eligible_ids,
            "changed_projects": changed,
            "timeline_conflicts_after_count": len(sim_resp.timeline_after.conflicts),
            "timeline_conflicts_after": [
                c.model_dump(mode="json") for c in sim_resp.timeline_after.conflicts[:15]
            ],
        }
        return True, summary, payload

    if tool_name == "get_project_evidence":
        project_id = str(arguments.get("project_id") or "").strip()
        if not project_id:
            return False, "缺少必填参数 project_id", {"error": "请提供 project_id"}

        exact = next((p for p in all_projects if p.project_id == project_id), None)
        if exact is None:
            # Helpful deterministic candidate lookup without silently guessing
            needle = project_id.lower()
            candidates = [
                {"project_id": p.project_id, "university": p.university, "academic_term": p.academic_term}
                for p in all_projects
                if needle in p.project_id.lower() or needle in p.university.lower()
            ][:6]
            return (
                False,
                f"未找到编号 {project_id}",
                {
                    "error": f"未找到精确匹配的项目编号：{project_id}",
                    "candidate_projects": candidates,
                },
            )

        ev_count = sum(len(items) for items in exact.evidence.values())
        summary = (
            f"已获取 {exact.university}（{exact.project_id}）证据："
            f"{ev_count} 条摘录、{len(exact.missing_reasons)} 项缺失标注"
            + ("、存在冲突说明" if exact.conflict_note else "")
        )
        payload = {
            "project_id": exact.project_id,
            "university": exact.university,
            "project_name": exact.project_name,
            "country_region": exact.country_region,
            "academic_term": exact.academic_term,
            "verification_status": exact.verification_status.value,
            "is_historical_batch": exact.is_historical_batch.value,
            "application_deadline": exact.application_deadline,
            "language_deadline": exact.language_deadline,
            "allow_late_language": exact.allow_late_language.value,
            "exchange_period": exact.exchange_period.model_dump(mode="json")
            if exact.exchange_period
            else None,
            "source_url": exact.source_url,
            "conflict_note": exact.conflict_note,
            "missing_reasons": exact.missing_reasons,
            "evidence": {
                field_path: [item.model_dump(mode="json") for item in items]
                for field_path, items in exact.evidence.items()
            },
        }
        return True, summary, payload

    return False, f"未知工具：{tool_name}", {"error": f"不支持的工具名：{tool_name}"}


def _build_max_steps_fallback_reply(tool_trace: list[ToolCallTraceItem]) -> str:
    """Deterministic fallback summary when max_steps is reached and synthesis fails."""
    lines = [
        "本次查询已达到工具调用步数安全上限，已为您汇总目前确定性工具的执行结果：",
    ]
    for item in tool_trace:
        status_mark = "成功" if item.ok else "未命中/异常"
        lines.append(
            f"- 第 {item.step} 步 `{item.tool_name}`（{status_mark}）：{item.result_summary}"
        )
    lines.append("您可继续细化问题（例如指定具体项目编号或地区），或直接在左侧工作台查看完整核验明细。")
    return "\n".join(lines)


def run_agent_chat(
    *,
    profile: StudentProfile,
    messages: list[AgentMessage],
    projects: list[ProjectRecord],
    runtime_api_key: str | None = None,
    runtime_base_url: str | None = None,
    runtime_model: str | None = None,
    max_steps: int = DEFAULT_MAX_AGENT_STEPS,
    client: DeepSeekClient | None = None,
) -> AgentChatResponse:
    """Run bounded native OpenAI Function Calling chat over deterministic ExchangePilot tools."""
    now_iso = datetime.now(timezone.utc).isoformat()
    safe_max_steps = max(1, min(int(max_steps), 8))

    ai_client = client or DeepSeekClient(
        api_key=runtime_api_key,
        base_url=runtime_base_url,
        model=runtime_model,
    )

    if not ai_client.is_available():
        return AgentChatResponse(
            mode="UNAVAILABLE_NO_KEY",
            mode_label="无 Key 离线模式（AI 对话助手未启用）",
            reply=(
                "当前处于无 Key 离线模式，AI 对话助手暂不可用（绝不伪造对话或工具轨迹）。\n"
                "您可以在页面右上角点击运行模式按钮配置仅内存生效的运行时 API Key 启用对话助手，"
                "或直接使用左侧确定性工作台完成资格核验、排期冲突检测、多项目对比与导出。"
            ),
            tool_trace=[],
            steps_used=0,
            max_steps_reached=False,
            model=None,
            disclaimer=DISCLAIMER_TEXT,
            generated_at=now_iso,
        )

    system_content = _load_agent_system_prompt() + _build_profile_context_block(profile, projects)
    conversation: list[dict[str, Any]] = [{"role": "system", "content": system_content}]
    for msg in messages[-MAX_HISTORY_MESSAGES:]:
        conversation.append({"role": msg.role, "content": msg.content.strip()})

    tool_trace: list[ToolCallTraceItem] = []
    trace_counter = 0
    steps_used = 0

    for step_idx in range(1, safe_max_steps + 1):
        steps_used = step_idx
        try:
            step_res = ai_client.chat_with_tools(
                messages=conversation,
                tools=AGENT_TOOL_SCHEMAS,
                tool_choice="auto",
                max_tokens=2048,
                temperature=0.0,
            )
        except AIUnavailableError:
            return AgentChatResponse(
                mode="UNAVAILABLE_NO_KEY",
                mode_label="无 Key 离线模式（AI 对话助手未启用）",
                reply="未检测到可用 API Key，已安全退回离线模式。请配置运行时 Key 或使用左侧确定性工作台。",
                tool_trace=tool_trace,
                steps_used=steps_used - 1,
                max_steps_reached=False,
                model=None,
                disclaimer=DISCLAIMER_TEXT,
                generated_at=datetime.now(timezone.utc).isoformat(),
            )

        if not step_res.ok:
            return AgentChatResponse(
                mode="ERROR",
                mode_label="AI 对话调用异常",
                reply=(
                    f"AI 对话助手调用失败：{step_res.error_message or '模型服务返回异常'}。"
                    "您可稍后重试，或直接使用左侧离线确定性工作台。"
                ),
                tool_trace=tool_trace,
                steps_used=steps_used,
                max_steps_reached=False,
                model=step_res.model or ai_client.model,
                disclaimer=DISCLAIMER_TEXT,
                generated_at=datetime.now(timezone.utc).isoformat(),
            )

        if not step_res.tool_calls:
            final_text = sanitize_no_guarantee_claims(
                step_res.content or "已完成查询，但模型未返回正文内容，请重试或查看左侧工作台。"
            )
            return AgentChatResponse(
                mode="LIVE_AI",
                mode_label=f"在线工具调用助手（{step_res.model or ai_client.model}）",
                reply=final_text,
                tool_trace=tool_trace,
                steps_used=steps_used,
                max_steps_reached=False,
                model=step_res.model or ai_client.model,
                disclaimer=DISCLAIMER_TEXT,
                generated_at=datetime.now(timezone.utc).isoformat(),
            )

        # Record assistant tool_calls turn and execute each deterministic tool
        bounded_calls = step_res.tool_calls[:MAX_TOOL_CALLS_PER_STEP]
        conversation.append(
            {
                "role": "assistant",
                "content": step_res.content or "",
                "tool_calls": bounded_calls,
            }
        )

        for tc in bounded_calls:
            trace_counter += 1
            fn_obj = tc.get("function") or {}
            tool_name = str(fn_obj.get("name") or "").strip()
            raw_args = fn_obj.get("arguments") or "{}"

            t0 = time.perf_counter()
            parsed_args: dict[str, Any] = {}
            parse_ok = True
            if isinstance(raw_args, dict):
                parsed_args = raw_args
            else:
                try:
                    loaded = json.loads(str(raw_args))
                    if isinstance(loaded, dict):
                        parsed_args = loaded
                    else:
                        parse_ok = False
                except json.JSONDecodeError:
                    parse_ok = False

            if not parse_ok:
                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                tool_ok = False
                args_summary = str(raw_args)[:160]
                result_summary = "工具入参非合法 JSON 对象"
                result_payload: dict[str, Any] = {"error": "arguments 必须是合法 JSON 对象"}
            else:
                args_summary = _format_arguments_summary(parsed_args)
                try:
                    tool_ok, result_summary, result_payload = _execute_tool(
                        tool_name,
                        parsed_args,
                        profile=profile,
                        all_projects=projects,
                    )
                except Exception as exc:  # pragma: no cover - defensive guard
                    logger.warning("Deterministic tool %s failed: %s", tool_name, type(exc).__name__)
                    tool_ok = False
                    result_summary = f"确定性工具执行异常（{type(exc).__name__}）"
                    result_payload = {"error": result_summary}
                elapsed_ms = max(0, int((time.perf_counter() - t0) * 1000))

            tool_trace.append(
                ToolCallTraceItem(
                    step=trace_counter,
                    tool_name=tool_name or "unknown_tool",
                    arguments_summary=args_summary,
                    result_summary=result_summary,
                    elapsed_ms=elapsed_ms,
                    ok=tool_ok,
                )
            )
            conversation.append(
                {
                    "role": "tool",
                    "tool_call_id": str(tc.get("id") or f"call_{trace_counter}"),
                    "content": json.dumps(result_payload, ensure_ascii=False),
                }
            )

    # Reached max_steps without a final assistant reply -> perform one tool-free synthesis turn
    conversation.append(
        {
            "role": "user",
            "content": (
                "已达到最大工具调用步数上限，请勿再调用任何工具，直接基于上方已返回的确定性工具结果"
                "给出简洁清晰的中文总结（严格遵守四态结论、引用真实 project_id，严禁录取承诺）。"
            ),
        }
    )
    final_reply_text: str | None = None
    try:
        synth_res = ai_client.chat_with_tools(
            messages=conversation,
            tools=None,
            tool_choice=None,
            max_tokens=2048,
            temperature=0.0,
        )
        if synth_res.ok and synth_res.content:
            final_reply_text = synth_res.content
    except Exception as exc:  # pragma: no cover - defensive fallback
        logger.warning("Agent max_steps synthesis failed: %s", type(exc).__name__)

    if not final_reply_text:
        final_reply_text = _build_max_steps_fallback_reply(tool_trace)

    final_reply_text = sanitize_no_guarantee_claims(final_reply_text)
    return AgentChatResponse(
        mode="LIVE_AI",
        mode_label=f"在线工具调用助手（{ai_client.model} · 已达最大步数并安全收口）",
        reply=final_reply_text,
        tool_trace=tool_trace,
        steps_used=steps_used,
        max_steps_reached=True,
        model=ai_client.model,
        disclaimer=DISCLAIMER_TEXT,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )
