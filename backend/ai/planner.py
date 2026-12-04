"""Three-column application planning engine (原文事实 / AI 推断 / 待核实项).

Design rules:
- source_facts and items_to_verify are ALWAYS built deterministically from the
  rules engine and timeline engine so AI can never fabricate hard requirements
  or override deterministic verdicts.
- In no-key mode, ai_inferences uses an explicitly labeled rule-based template
  (RULE_BASED_NO_KEY) rather than pretending to be live AI output.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from backend.ai.client import LLMClient, LLMClientError, NoAPIKeyError
from backend.config import PROMPTS_DIR
from backend.rules import evaluate_projects
from backend.schemas import (
    CheckEligibilityResponse,
    CheckTimelineResponse,
    EligibilityStatus,
    GeneratePlanResponse,
    PlanItem,
    ProjectRecord,
    StudentProfile,
    TriState,
)
from backend.timeline import analyze_timeline


def _build_deterministic_facts_and_verifications(
    eval_resp: CheckEligibilityResponse,
    timeline_resp: CheckTimelineResponse,
    projects: list[ProjectRecord],
) -> tuple[list[PlanItem], list[PlanItem]]:
    source_facts: list[PlanItem] = []
    items_to_verify: list[PlanItem] = []
    project_map = {p.project_id: p for p in projects}

    for res in eval_resp.results:
        proj = project_map.get(res.project_id)
        deadline = proj.application_deadline if proj else None
        status_cn = {
            EligibilityStatus.ELIGIBLE: "满足已知条件",
            EligibilityStatus.NOT_ELIGIBLE: "暂不满足",
            EligibilityStatus.NEEDS_VERIFICATION: "待核实",
            EligibilityStatus.NOT_APPLICABLE: "不适用",
        }[res.overall_status]

        gap_text = "；".join(res.gaps) if res.gaps else res.summary
        source_facts.append(
            PlanItem(
                item_id=f"fact-eval-{res.project_id}",
                title=f"{res.university}：{status_cn}（{res.academic_term}）",
                detail=f"{gap_text}" + (f" 网申截止：{deadline}。" if deadline else ""),
                project_id=res.project_id,
                suggested_due_date=deadline,
                priority="HIGH" if res.overall_status == EligibilityStatus.ELIGIBLE else "MEDIUM",
                source_tag="原文事实 · 确定性规则引擎",
                evidence_refs=list(res.evidence.keys())[:5],
            )
        )

        # Collect verification items from rules
        for idx, note in enumerate(res.verification_notes, start=1):
            items_to_verify.append(
                PlanItem(
                    item_id=f"verify-rule-{res.project_id}-{idx}",
                    title=f"待核实 · {res.university}",
                    detail=note,
                    project_id=res.project_id,
                    suggested_due_date=deadline,
                    priority="HIGH" if res.is_historical_batch == TriState.YES else "MEDIUM",
                    source_tag="待核实项 · 规则与批次检查",
                    evidence_refs=list(res.missing_reasons.keys()) or ["is_historical_batch"],
                )
            )

    # Add timeline conflicts into facts / verify columns
    for conflict in timeline_resp.conflicts:
        target_pid = conflict.project_ids[0] if conflict.project_ids else None
        if conflict.needs_verification:
            items_to_verify.append(
                PlanItem(
                    item_id=f"verify-tl-{conflict.conflict_id}",
                    title=conflict.title,
                    detail=conflict.detail,
                    project_id=target_pid,
                    priority="HIGH" if conflict.severity.value == "HIGH" else "MEDIUM",
                    source_tag="待核实项 · 排期引擎",
                    evidence_refs=conflict.evidence_keys,
                )
            )
        else:
            source_facts.append(
                PlanItem(
                    item_id=f"fact-tl-{conflict.conflict_id}",
                    title=conflict.title,
                    detail=conflict.detail,
                    project_id=target_pid,
                    priority="HIGH" if conflict.severity.value == "HIGH" else "MEDIUM",
                    source_tag="原文事实 · 排期冲突检测",
                    evidence_refs=conflict.evidence_keys,
                )
            )

    return source_facts, items_to_verify


def _build_rule_based_inferences(
    profile: StudentProfile,
    eval_resp: CheckEligibilityResponse,
    timeline_resp: CheckTimelineResponse,
    projects: list[ProjectRecord],
) -> tuple[str, list[PlanItem]]:
    """Deterministic fallback advice explicitly labeled as rule-based template."""
    inferences: list[PlanItem] = []
    project_map = {p.project_id: p for p in projects}

    eligible_list = [r for r in eval_resp.results if r.overall_status == EligibilityStatus.ELIGIBLE]
    not_eligible_list = [r for r in eval_resp.results if r.overall_status == EligibilityStatus.NOT_ELIGIBLE]
    verify_list = [r for r in eval_resp.results if r.overall_status == EligibilityStatus.NEEDS_VERIFICATION]

    if eligible_list:
        for res in eligible_list:
            proj = project_map.get(res.project_id)
            docs = "、".join(proj.required_documents or []) if proj else "官方要求材料"
            inferences.append(
                PlanItem(
                    item_id=f"rule-inf-ready-{res.project_id}",
                    title=f"优先准备 {res.university} 申请材料",
                    detail=f"您已满足该项目已知硬性条件，建议按截止日倒排准备：{docs}。",
                    project_id=res.project_id,
                    suggested_due_date=proj.application_deadline if proj else None,
                    priority="HIGH",
                    source_tag="规则模板建议（无 Key 模式）",
                    evidence_refs=["required_documents", "application_deadline"],
                )
            )

    if not_eligible_list:
        for res in not_eligible_list:
            proj = project_map.get(res.project_id)
            gap_summary = "；".join(
                c.gap_value for c in res.checks if c.gap_value and c.status == EligibilityStatus.NOT_ELIGIBLE
            )
            inferences.append(
                PlanItem(
                    item_id=f"rule-inf-gap-{res.project_id}",
                    title=f"定向补齐 {res.university} 缺口（可在 What-if 中模拟）",
                    detail=(
                        f"当前主要缺口：{gap_summary or '见原文事实栏'}。"
                        "建议在工作台左侧使用 What-if 滑块测算优先提分（GPA 或语言单项）带来的边际收益。"
                    ),
                    project_id=res.project_id,
                    suggested_due_date=profile.expected_exam_date or (proj.application_deadline if proj else None),
                    priority="HIGH",
                    source_tag="规则模板建议（无 Key 模式）",
                    evidence_refs=["gpa_requirement", "language_requirements"],
                )
            )

    overlap_conflicts = [c for c in timeline_resp.conflicts if c.conflict_type == "TERM_OVERLAP"]
    if overlap_conflicts:
        inferences.append(
            PlanItem(
                item_id="rule-inf-overlap",
                title="制定同批次志愿优先级排序",
                detail=f"检测到 {len(overlap_conflicts)} 组项目交换学期重叠，建议结合意向地区（{'、'.join(profile.preferred_regions) or '未填'}）与通过把握确定主申/备选顺序。",
                project_id=None,
                priority="MEDIUM",
                source_tag="规则模板建议（无 Key 模式）",
                evidence_refs=["exchange_period"],
            )
        )

    if verify_list:
        inferences.append(
            PlanItem(
                item_id="rule-inf-verify-first",
                title="在投入备考前先确认待核实项目的新批次通知",
                detail=f"共有 {len(verify_list)} 个项目存在历史批次或缺失语言门槛，建议向教务部/学院外事老师核实后再投入专项备考资源。",
                project_id=verify_list[0].project_id,
                priority="MEDIUM",
                source_tag="规则模板建议（无 Key 模式）",
                evidence_refs=["is_historical_batch", "language_requirements"],
            )
        )

    if not inferences:
        inferences.append(
            PlanItem(
                item_id="rule-inf-general",
                title="补充最新通知扩充备选清单",
                detail="当前样例库中暂无可直接申报的开放项目，建议在「新通知 AI 解析与复核」页上传目标学院最新简章继续比对。",
                project_id=None,
                priority="LOW",
                source_tag="规则模板建议（无 Key 模式）",
                evidence_refs=[],
            )
        )

    overview = (
        f"共核验 {len(eval_resp.results)} 个项目：满足已知条件 {len(eligible_list)} 项、"
        f"暂不满足 {len(not_eligible_list)} 项、待核实 {len(verify_list)} 项；"
        f"检测到 {len(timeline_resp.conflicts)} 条时间/学期风险。当前为无 Key 规则模板输出，仅供决策辅助。"
    )
    return overview, inferences


def generate_application_plan(
    *,
    profile: StudentProfile,
    projects: list[ProjectRecord],
    runtime_api_key: str | None = None,
    runtime_base_url: str | None = None,
    runtime_model: str | None = None,
) -> GeneratePlanResponse:
    """Generate a three-column plan grounded on deterministic rule/timeline results."""
    eval_resp = evaluate_projects(profile, projects)
    timeline_resp = analyze_timeline(profile, projects)

    source_facts, items_to_verify = _build_deterministic_facts_and_verifications(
        eval_resp,
        timeline_resp,
        projects,
    )

    client = LLMClient(
        api_key=runtime_api_key,
        base_url=runtime_base_url,
        model=runtime_model,
    )

    if not client.is_available:
        overview, inferences = _build_rule_based_inferences(
            profile, eval_resp, timeline_resp, projects
        )
        return GeneratePlanResponse(
            mode="RULE_BASED_NO_KEY",
            mode_label="无 Key 规则模板模式（确定性推导，未调用大模型）",
            overview=overview,
            source_facts=source_facts,
            ai_inferences=inferences,
            items_to_verify=items_to_verify,
            generated_at=datetime.now(timezone.utc).isoformat(),
        )

    # Live AI mode: ask LLM ONLY for ai_inferences + overview; deterministic facts stay untouched
    system_prompt = (PROMPTS_DIR / "planning.txt").read_text(encoding="utf-8")
    context = {
        "profile": profile.model_dump(mode="json"),
        "eligibility_summary": eval_resp.summary_counts,
        "eligibility_results": [
            {
                "project_id": r.project_id,
                "university": r.university,
                "overall_status": r.overall_status.value,
                "gaps": r.gaps,
                "verification_notes": r.verification_notes,
            }
            for r in eval_resp.results
        ],
        "timeline_conflicts": [c.model_dump(mode="json") for c in timeline_resp.conflicts],
    }

    try:
        llm_out = client.chat_json(
            system_prompt=system_prompt,
            user_content=json.dumps(context, ensure_ascii=False),
            temperature=0.2,
        )
        raw_items = llm_out.get("ai_inferences", [])
        parsed_inferences: list[PlanItem] = []
        for idx, entry in enumerate(raw_items, start=1):
            if isinstance(entry, dict) and entry.get("title"):
                parsed_inferences.append(
                    PlanItem(
                        item_id=str(entry.get("item_id") or f"ai-inf-{idx}"),
                        title=str(entry["title"]),
                        detail=str(entry.get("detail") or ""),
                        project_id=entry.get("project_id"),
                        suggested_due_date=entry.get("suggested_due_date"),
                        priority=entry.get("priority") if entry.get("priority") in ("HIGH", "MEDIUM", "LOW") else "MEDIUM",
                        source_tag=f"AI 推断（模型：{client.model}）",
                        evidence_refs=[str(x) for x in entry.get("evidence_refs", [])],
                    )
                )
        if not parsed_inferences:
            raise LLMClientError("模型未返回有效规划条目。")
        overview = str(llm_out.get("overview") or "已结合确定性核验与排期结果生成个性化建议（仅供决策辅助）。")
        return GeneratePlanResponse(
            mode="LIVE_AI",
            mode_label=f"在线 AI 规划模式（模型：{client.model}）",
            overview=overview,
            source_facts=source_facts,
            ai_inferences=parsed_inferences,
            items_to_verify=items_to_verify,
            generated_at=datetime.now(timezone.utc).isoformat(),
        )
    except (NoAPIKeyError, LLMClientError) as exc:
        overview, inferences = _build_rule_based_inferences(
            profile, eval_resp, timeline_resp, projects
        )
        return GeneratePlanResponse(
            mode="RULE_BASED_NO_KEY",
            mode_label="AI 调用失败 · 已安全降级为规则模板模式",
            overview=f"实时 AI 规划调用失败（{exc}），已降级为确定性规则模板。{overview}",
            source_facts=source_facts,
            ai_inferences=inferences,
            items_to_verify=items_to_verify,
            generated_at=datetime.now(timezone.utc).isoformat(),
        )
