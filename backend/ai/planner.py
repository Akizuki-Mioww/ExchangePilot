"""Three-column application planning engine (原文事实 / AI 推断 / 待核实项).

Hard architectural constraints:
1. Read-only consumption of D-module outputs: NEVER mutate or override any project's
   deterministic four-state eligibility verdict (ELIGIBLE / NOT_ELIGIBLE /
   NEEDS_VERIFICATION / NOT_APPLICABLE) or timeline conflict calculations.
2. Strict 3-column partition:
   - source_facts: always anchored deterministically on rule engine + timeline outputs.
   - ai_inferences: DeepSeek prioritization & prep strategy (with deterministic
     anti-admission-promise sanitizer), or deterministic offline template fallback.
   - items_to_verify: deterministic missing fields / historical batches / unknown
     late-language rules / conflicts (plus optional deduplicated AI verification tips).
3. Graceful no-key degradation: when DeepSeekClient.is_available() is False (or API
   call fails), falls back to the local deterministic template with
   ``mode = "offline_template"`` (mapped to ``RULE_BASED_NO_KEY`` in the API schema).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from backend.ai.client import AIUnavailableError, DeepSeekClient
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

logger = logging.getLogger(__name__)

DISCLAIMER_TEXT = "系统只提供资格核验与决策辅助，不代表学校官方审核结果，不预测最终录取概率。"

_STATUS_CN: dict[EligibilityStatus, str] = {
    EligibilityStatus.ELIGIBLE: "满足已知条件",
    EligibilityStatus.NOT_ELIGIBLE: "暂不满足",
    EligibilityStatus.NEEDS_VERIFICATION: "待核实",
    EligibilityStatus.NOT_APPLICABLE: "不适用",
}

_FORBIDDEN_GUARANTEE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"保证录取"),
    re.compile(r"一定(?:能|会)?通过"),
    re.compile(r"一定(?:能|会)?录取"),
    re.compile(r"必定(?:能|会)?(?:通过|录取)"),
    re.compile(r"肯定(?:能|会)?(?:通过|录取)"),
    re.compile(r"确保(?:通过|录取)"),
    re.compile(r"(?:100%|百分百)(?:通过|录取)"),
    re.compile(r"稳录"),
    re.compile(r"必过"),
    re.compile(r"保录"),
    re.compile(r"保过"),
)

REGION_MACRO_GROUPS: dict[str, tuple[str, ...]] = {
    "欧洲": (
        "欧洲",
        "英国",
        "德国",
        "法国",
        "意大利",
        "奥地利",
        "丹麦",
        "挪威",
        "波兰",
        "荷兰",
        "瑞士",
        "瑞典",
        "西班牙",
        "比利时",
        "芬兰",
        "爱尔兰",
        "捷克",
        "葡萄牙",
        "希腊",
        "匈牙利",
        "冰岛",
        "卢森堡",
    ),
    "北欧": ("北欧", "丹麦", "挪威", "瑞典", "芬兰", "冰岛"),
    "西欧": ("西欧", "英国", "法国", "德国", "荷兰", "比利时", "瑞士", "奥地利", "爱尔兰", "卢森堡"),
    "中欧": ("中欧", "奥地利", "德国", "波兰", "瑞士", "捷克", "匈牙利"),
    "东欧": ("东欧", "波兰", "捷克", "匈牙利", "罗马尼亚"),
    "亚洲": (
        "亚洲",
        "日本",
        "韩国",
        "新加坡",
        "中国香港",
        "香港",
        "中国澳门",
        "澳门",
        "中国台湾",
        "台湾",
        "马来西亚",
        "泰国",
    ),
    "东亚": ("东亚", "日本", "韩国", "中国香港", "香港", "中国澳门", "澳门", "中国台湾", "台湾"),
    "港澳台": ("港澳台", "中国香港", "香港", "中国澳门", "澳门", "中国台湾", "台湾"),
    "北美": ("北美", "北美洲", "美国", "加拿大"),
    "北美洲": ("北美", "北美洲", "美国", "加拿大"),
    "大洋洲": ("大洋洲", "澳新", "澳大利亚", "澳洲", "新西兰"),
    "澳新": ("大洋洲", "澳新", "澳大利亚", "澳洲", "新西兰"),
}


def matches_region_preference(country_region: str, target_region: str) -> bool:
    """Deterministic matcher supporting both country names and macro regions (e.g. 欧洲)."""
    cr = (country_region or "").strip().lower()
    tr = (target_region or "").strip().lower()
    if not cr or not tr:
        return False
    if tr in cr or cr in tr:
        return True
    for macro_key, members in REGION_MACRO_GROUPS.items():
        if tr == macro_key.lower() or macro_key.lower() in tr:
            if any(m.lower() in cr or cr in m.lower() for m in members):
                return True
    return False


def _matches_any_preferred_region(country_region: str, preferred_regions: list[str]) -> str | None:
    for pref in preferred_regions:
        if pref and matches_region_preference(country_region, pref):
            return pref
    return None


@dataclass
class PlannerOutput:
    """Structured output returned by generate_plan() with explicit offline_template mode."""

    mode: Literal["live_ai", "offline_template"]
    mode_label: str
    overview: str
    source_facts: list[PlanItem] = field(default_factory=list)
    ai_inferences: list[PlanItem] = field(default_factory=list)
    items_to_verify: list[PlanItem] = field(default_factory=list)
    preserved_statuses: dict[str, EligibilityStatus] = field(default_factory=dict)
    disclaimer: str = DISCLAIMER_TEXT
    generated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_api_response(self) -> GeneratePlanResponse:
        """Convert into the FastAPI contract schema (GeneratePlanResponse)."""
        api_mode: Literal["LIVE_AI", "RULE_BASED_NO_KEY"] = (
            "LIVE_AI" if self.mode == "live_ai" else "RULE_BASED_NO_KEY"
        )
        return GeneratePlanResponse(
            mode=api_mode,
            mode_label=self.mode_label,
            overview=self.overview,
            source_facts=list(self.source_facts),
            ai_inferences=list(self.ai_inferences),
            items_to_verify=list(self.items_to_verify),
            disclaimer=self.disclaimer,
            generated_at=self.generated_at,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "mode_label": self.mode_label,
            "overview": self.overview,
            "source_facts": [item.model_dump(mode="json") for item in self.source_facts],
            "ai_inferences": [item.model_dump(mode="json") for item in self.ai_inferences],
            "items_to_verify": [item.model_dump(mode="json") for item in self.items_to_verify],
            "preserved_statuses": {k: v.value for k, v in self.preserved_statuses.items()},
            "disclaimer": self.disclaimer,
            "generated_at": self.generated_at,
        }


def sanitize_no_guarantee_claims(text: str) -> str:
    """Deterministically neutralize any forbidden admission-guarantee phrasing."""
    sanitized = text
    replaced = False
    for pattern in _FORBIDDEN_GUARANTEE_PATTERNS:
        if pattern.search(sanitized):
            sanitized = pattern.sub("具备申报基础（最终以官方审核为准）", sanitized)
            replaced = True
    if replaced:
        logger.warning("Sanitized forbidden admission-guarantee wording in AI output.")
    return sanitized


# Backward-compatible internal alias
_sanitize_no_guarantee_claims = sanitize_no_guarantee_claims


def build_personalized_combo_hints(
    profile: StudentProfile,
    eval_resp: CheckEligibilityResponse,
    timeline_resp: CheckTimelineResponse,
    projects: list[ProjectRecord] | None = None,
    *,
    max_combo_size: int = 3,
) -> dict[str, Any]:
    """Deterministically compute preferred-region matches and a TERM_OVERLAP-free combo.

    Read-only over D-module outputs: never alters any project's four-state verdict or
    timeline conflict list.
    """
    project_map = {p.project_id: p for p in (projects or [])}
    timeline_map = {t.project_id: t for t in timeline_resp.project_timelines}

    # Pairwise overlap graph strictly from D-module TERM_OVERLAP conflicts
    overlap_pairs: set[tuple[str, str]] = set()
    for conflict in timeline_resp.conflicts:
        if conflict.conflict_type != "TERM_OVERLAP":
            continue
        pids = list(conflict.project_ids)
        for i in range(len(pids)):
            for j in range(i + 1, len(pids)):
                overlap_pairs.add((pids[i], pids[j]))
                overlap_pairs.add((pids[j], pids[i]))

    status_rank = {
        EligibilityStatus.ELIGIBLE: 0,
        EligibilityStatus.NEEDS_VERIFICATION: 1,
        EligibilityStatus.NOT_ELIGIBLE: 2,
        EligibilityStatus.NOT_APPLICABLE: 3,
    }
    risk_rank = {"LOW": 0, "MEDIUM": 1, "UNKNOWN": 2, "HIGH": 3}

    candidates: list[dict[str, Any]] = []
    preferred_region_matches: list[dict[str, Any]] = []

    for res in eval_resp.results:
        if res.overall_status == EligibilityStatus.NOT_APPLICABLE:
            continue
        proj = project_map.get(res.project_id)
        tl = timeline_map.get(res.project_id)
        matched_pref = _matches_any_preferred_region(res.country_region, profile.preferred_regions)
        is_hist = res.is_historical_batch == TriState.YES
        deadline = (
            proj.application_deadline
            if proj and proj.application_deadline
            else (tl.application_deadline if tl else None)
        )
        risk_val = tl.risk_level.value if tl else "UNKNOWN"
        entry = {
            "project_id": res.project_id,
            "university": res.university,
            "country_region": res.country_region,
            "academic_term": res.academic_term,
            "overall_status": res.overall_status.value,
            "overall_status_cn": _STATUS_CN[res.overall_status],
            "is_historical_batch": res.is_historical_batch.value,
            "region_matched": matched_pref is not None,
            "matched_preference": matched_pref,
            "application_deadline": deadline,
            "risk_level": risk_val,
            "_sort_key": (
                status_rank[res.overall_status],
                1 if is_hist else 0,
                0 if matched_pref is not None else 1,
                risk_rank.get(risk_val, 2),
                deadline or "9999-99-99",
                res.project_id,
            ),
        }
        candidates.append(entry)
        if matched_pref is not None:
            preferred_region_matches.append(
                {
                    "project_id": res.project_id,
                    "university": res.university,
                    "country_region": res.country_region,
                    "academic_term": res.academic_term,
                    "matched_preference": matched_pref,
                    "overall_status": res.overall_status.value,
                    "overall_status_cn": _STATUS_CN[res.overall_status],
                    "is_historical_batch": res.is_historical_batch.value,
                }
            )

    candidates.sort(key=lambda item: item["_sort_key"])

    recommended_combo: list[dict[str, Any]] = []
    skipped_for_overlap: list[dict[str, Any]] = []
    selected_ids: list[str] = []

    for cand in candidates:
        pid = cand["project_id"]
        conflicting_with = [sel for sel in selected_ids if (pid, sel) in overlap_pairs]
        if conflicting_with:
            skipped_for_overlap.append(
                {
                    "project_id": pid,
                    "university": cand["university"],
                    "academic_term": cand["academic_term"],
                    "conflicts_with": conflicting_with,
                }
            )
            continue
        if len(recommended_combo) < max_combo_size:
            selected_ids.append(pid)
            clean_entry = {k: v for k, v in cand.items() if k != "_sort_key"}
            clean_entry["rank"] = len(recommended_combo) + 1
            recommended_combo.append(clean_entry)

    return {
        "preferred_regions": list(profile.preferred_regions),
        "preferred_region_matches": preferred_region_matches,
        "recommended_combo": recommended_combo,
        "skipped_for_overlap": skipped_for_overlap,
    }


def _build_deterministic_facts_and_verifications(
    eval_resp: CheckEligibilityResponse,
    timeline_resp: CheckTimelineResponse,
    projects: list[ProjectRecord] | None = None,
) -> tuple[list[PlanItem], list[PlanItem]]:
    """Build source_facts and items_to_verify purely deterministically from D-module outputs."""
    source_facts: list[PlanItem] = []
    items_to_verify: list[PlanItem] = []
    project_map = {p.project_id: p for p in (projects or [])}
    timeline_map = {t.project_id: t for t in timeline_resp.project_timelines}

    for res in eval_resp.results:
        proj = project_map.get(res.project_id)
        tl_summary = timeline_map.get(res.project_id)
        deadline = (
            proj.application_deadline
            if proj and proj.application_deadline
            else (tl_summary.application_deadline if tl_summary else None)
        )
        status_cn = _STATUS_CN[res.overall_status]
        gap_text = "；".join(res.gaps) if res.gaps else res.summary
        deadline_suffix = f" 网申截止：{deadline}。" if deadline else ""

        source_facts.append(
            PlanItem(
                item_id=f"fact-eval-{res.project_id}",
                title=f"{res.university}：{status_cn}（{res.academic_term}）",
                detail=f"{gap_text}{deadline_suffix}",
                project_id=res.project_id,
                suggested_due_date=deadline,
                priority="HIGH" if res.overall_status == EligibilityStatus.ELIGIBLE else "MEDIUM",
                source_tag="原文事实 · 确定性规则引擎",
                evidence_refs=list(res.evidence.keys())[:5],
            )
        )

        # Deterministic verification alerts from rule checks
        seen_notes: set[str] = set()
        for idx, note in enumerate(res.verification_notes, start=1):
            clean_note = note.strip()
            if not clean_note or clean_note in seen_notes:
                continue
            seen_notes.add(clean_note)
            items_to_verify.append(
                PlanItem(
                    item_id=f"verify-rule-{res.project_id}-{idx}",
                    title=f"待核实 · {res.university}",
                    detail=clean_note,
                    project_id=res.project_id,
                    suggested_due_date=deadline,
                    priority="HIGH" if res.is_historical_batch == TriState.YES else "MEDIUM",
                    source_tag="待核实项 · 规则与批次检查",
                    evidence_refs=list(res.missing_reasons.keys()) or ["is_historical_batch"],
                )
            )

        # Surface conflict notes explicitly if not already captured in verification_notes
        if res.conflict_note and res.conflict_note.strip() not in seen_notes:
            items_to_verify.append(
                PlanItem(
                    item_id=f"verify-conflict-{res.project_id}",
                    title=f"条款冲突待核实 · {res.university}",
                    detail=res.conflict_note.strip(),
                    project_id=res.project_id,
                    suggested_due_date=deadline,
                    priority="HIGH",
                    source_tag="待核实项 · 原文冲突标注",
                    evidence_refs=["conflict_note"],
                )
            )

    # Partition timeline conflicts into verified date facts vs. items requiring verification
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
                    evidence_refs=list(conflict.evidence_keys),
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
                    evidence_refs=list(conflict.evidence_keys),
                )
            )

    return source_facts, items_to_verify


def _build_offline_template_inferences(
    profile: StudentProfile,
    eval_resp: CheckEligibilityResponse,
    timeline_resp: CheckTimelineResponse,
    projects: list[ProjectRecord] | None = None,
) -> tuple[str, list[PlanItem]]:
    """Deterministic offline template fallback when DeepSeek API Key is unavailable."""
    inferences: list[PlanItem] = []
    project_map = {p.project_id: p for p in (projects or [])}
    timeline_map = {t.project_id: t for t in timeline_resp.project_timelines}

    eligible_list = [r for r in eval_resp.results if r.overall_status == EligibilityStatus.ELIGIBLE]
    not_eligible_list = [r for r in eval_resp.results if r.overall_status == EligibilityStatus.NOT_ELIGIBLE]
    verify_list = [r for r in eval_resp.results if r.overall_status == EligibilityStatus.NEEDS_VERIFICATION]
    na_list = [r for r in eval_resp.results if r.overall_status == EligibilityStatus.NOT_APPLICABLE]

    combo_hints = build_personalized_combo_hints(
        profile,
        eval_resp,
        timeline_resp,
        projects,
    )
    recommended_combo = combo_hints["recommended_combo"]
    if recommended_combo:
        pref_str = "、".join(profile.preferred_regions) if profile.preferred_regions else "未限定"
        matched_count = sum(1 for item in recommended_combo if item["region_matched"])
        combo_parts: list[str] = []
        for item in recommended_combo:
            tags = [item["overall_status_cn"]]
            if item["region_matched"]:
                tags.append(f"匹配意向「{item['matched_preference']}」")
            if item["is_historical_batch"] == "是":
                tags.append("历史批次须核实新简章")
            combo_parts.append(
                f"第 {item['rank']} 志愿：{item['university']}（{item['country_region']} · "
                f"{item['academic_term']}，{' / '.join(tags)}）"
            )
        overlap_note = (
            "经确定性排期引擎核验，该推荐组合内各项目间无交换学期重叠。"
            if len(recommended_combo) > 1
            else "当前满足或可跟进的候选池仅产生 1 项无重叠志愿。"
        )
        skipped_items = combo_hints["skipped_for_overlap"]
        skipped_note = ""
        if skipped_items:
            skipped_names = "、".join(
                f"{s['university']}（{s['academic_term']}）" for s in skipped_items[:3]
            )
            skipped_note = f" 以下项目与已选主申志愿存在交换时段重叠，建议作为同批次替换备选：{skipped_names}。"
        region_note = (
            f"结合您的意向地区（{pref_str}），本次组合优先命中 {matched_count} 个意向地区项目；"
            if profile.preferred_regions
            else "您暂未填写意向地区，本次组合按四态满足度、当期优先与时间风险排序；"
        )
        inferences.append(
            PlanItem(
                item_id="tpl-inf-personalized-combo",
                title="个性多志愿组合建议（优先匹配意向地区 · 无学期重叠）",
                detail=(
                    f"{region_note}{'；'.join(combo_parts)}。"
                    f"{overlap_note}{skipped_note}"
                    "（以上排序仅供志愿组合规划参考，不改变任何项目四态核验结论，最终以官方审核为准。）"
                ),
                project_id=recommended_combo[0]["project_id"],
                suggested_due_date=recommended_combo[0]["application_deadline"],
                priority="HIGH",
                source_tag="本地规则模板建议（offline_template · 个性化多志愿组合）",
                evidence_refs=["exchange_period", "application_deadline"],
            )
        )

    for res in eligible_list:
        proj = project_map.get(res.project_id)
        tl = timeline_map.get(res.project_id)
        docs = "、".join(proj.required_documents or []) if proj and proj.required_documents else "官方要求材料"
        deadline = proj.application_deadline if proj else (tl.application_deadline if tl else None)
        inferences.append(
            PlanItem(
                item_id=f"tpl-inf-ready-{res.project_id}",
                title=f"优先准备 {res.university} 申请材料",
                detail=f"您已满足该项目已知硬性条件，建议按截止日倒排准备：{docs}（仅供申报规划参考，最终以官方审核为准）。",
                project_id=res.project_id,
                suggested_due_date=deadline,
                priority="HIGH",
                source_tag="本地规则模板建议（offline_template）",
                evidence_refs=["required_documents", "application_deadline"],
            )
        )

    for res in not_eligible_list:
        proj = project_map.get(res.project_id)
        tl = timeline_map.get(res.project_id)
        gap_summary = "；".join(
            c.gap_value for c in res.checks if c.gap_value and c.status == EligibilityStatus.NOT_ELIGIBLE
        )
        due_date = (
            profile.expected_exam_date
            or (proj.language_deadline if proj else None)
            or (proj.application_deadline if proj else None)
            or (tl.application_deadline if tl else None)
        )
        inferences.append(
            PlanItem(
                item_id=f"tpl-inf-gap-{res.project_id}",
                title=f"定向补齐 {res.university} 缺口（可在 What-if 中模拟）",
                detail=(
                    f"当前主要缺口：{gap_summary or '见原文事实栏'}。"
                    "建议结合 What-if 情景模拟测算优先提升 GPA 或外语单项成绩带来的边际解锁收益，合理分配备考资源。"
                ),
                project_id=res.project_id,
                suggested_due_date=due_date,
                priority="HIGH",
                source_tag="本地规则模板建议（offline_template）",
                evidence_refs=["gpa_requirement", "language_requirements"],
            )
        )

    expired_conflicts = [c for c in timeline_resp.conflicts if c.conflict_type == "SCORE_EXPIRED"]
    if expired_conflicts:
        inferences.append(
            PlanItem(
                item_id="tpl-inf-score-expired",
                title="尽快重新安排外语考试或核实成绩有效期",
                detail=(
                    f"检测到 {len(expired_conflicts)} 条外语成绩已过期或将在申报/派出节点前过期，"
                    "建议优先规划重考并预留成绩复核与寄送周期，避免错过申报窗口。"
                ),
                project_id=expired_conflicts[0].project_ids[0] if expired_conflicts[0].project_ids else None,
                suggested_due_date=profile.expected_exam_date,
                priority="HIGH",
                source_tag="本地规则模板建议（offline_template）",
                evidence_refs=["application_deadline", "language_deadline", "exchange_period"],
            )
        )

    tight_conflicts = [c for c in timeline_resp.conflicts if c.conflict_type == "TIGHT_DEADLINE"]
    if tight_conflicts:
        inferences.append(
            PlanItem(
                item_id="tpl-inf-tight-deadline",
                title="错峰准备临近截止志愿并预留时间缓冲",
                detail=(
                    f"检测到 {len(tight_conflicts)} 条时间紧凑风险（如志愿截止日相近、成绩临近过期或时间线顺序冲突），"
                    "建议提前准备通用材料（成绩单、推荐信、学习计划）并明确主申/保底志愿顺序。"
                ),
                project_id=tight_conflicts[0].project_ids[0] if tight_conflicts[0].project_ids else None,
                priority="MEDIUM",
                source_tag="本地规则模板建议（offline_template）",
                evidence_refs=["application_deadline", "language_deadline", "exchange_period"],
            )
        )

    overlap_conflicts = [c for c in timeline_resp.conflicts if c.conflict_type == "TERM_OVERLAP"]
    if overlap_conflicts:
        inferences.append(
            PlanItem(
                item_id="tpl-inf-overlap",
                title="制定同批次志愿优先级排序",
                detail=(
                    f"检测到 {len(overlap_conflicts)} 组项目交换学期重叠，建议结合意向地区"
                    f"（{'、'.join(profile.preferred_regions) or '未填'}）与条件满足进度确定主申/备选顺序。"
                ),
                project_id=None,
                priority="MEDIUM",
                source_tag="本地规则模板建议（offline_template）",
                evidence_refs=["exchange_period"],
            )
        )

    if verify_list:
        inferences.append(
            PlanItem(
                item_id="tpl-inf-verify-first",
                title="投入备考前先向学院/教务部核实待核实项目",
                detail=(
                    f"共有 {len(verify_list)} 个项目处于待核实状态（如历史批次、缺失语言门槛或补交规则未知），"
                    "建议先核查最新官方通知后再投入专项备考成本。"
                ),
                project_id=verify_list[0].project_id,
                priority="MEDIUM",
                source_tag="本地规则模板建议（offline_template）",
                evidence_refs=["is_historical_batch", "language_requirements", "allow_late_language"],
            )
        )

    if not inferences:
        inferences.append(
            PlanItem(
                item_id="tpl-inf-general",
                title="补充最新通知扩充备选清单",
                detail="当前暂无满足已知条件或待冲刺的项目，建议上传目标学院最新交换通知继续核验比对。",
                project_id=None,
                priority="LOW",
                source_tag="本地规则模板建议（offline_template）",
                evidence_refs=[],
            )
        )

    overview = (
        f"共核验 {len(eval_resp.results)} 个项目：满足已知条件 {len(eligible_list)} 项、"
        f"暂不满足 {len(not_eligible_list)} 项、待核实 {len(verify_list)} 项、不适用 {len(na_list)} 项；"
        f"检测到 {len(timeline_resp.conflicts)} 条时间/学期风险。当前为本地确定性模板输出（offline_template），仅供决策辅助。"
    )
    return overview, inferences


def _load_planning_prompt() -> str:
    return (PROMPTS_DIR / "planning.txt").read_text(encoding="utf-8")


def generate_plan(
    *,
    profile: StudentProfile,
    eligibility_result: CheckEligibilityResponse,
    timeline_result: CheckTimelineResponse,
    projects: list[ProjectRecord] | None = None,
    runtime_api_key: str | None = None,
    runtime_base_url: str | None = None,
    runtime_model: str | None = None,
    client: DeepSeekClient | None = None,
) -> PlannerOutput:
    """Generate a strict three-column application plan from read-only D-module outputs.

    Hard constraints enforced in code:
    - Takes deep read-only snapshots of ``eligibility_result`` and ``timeline_result``
      so D-module four-state verdicts can NEVER be modified.
    - When ``DeepSeekClient.is_available()`` is False, falls back cleanly to local
      deterministic template generation with ``mode="offline_template"``.
    """
    # Deep read-only copies ensure input objects from D-module are never mutated
    readonly_eval = eligibility_result.model_copy(deep=True)
    readonly_timeline = timeline_result.model_copy(deep=True)
    preserved_statuses: dict[str, EligibilityStatus] = {
        r.project_id: r.overall_status for r in readonly_eval.results
    }
    valid_project_ids = set(preserved_statuses.keys())

    # Deterministic columns: source_facts & items_to_verify are ALWAYS grounded in D-module
    source_facts, items_to_verify = _build_deterministic_facts_and_verifications(
        readonly_eval,
        readonly_timeline,
        projects,
    )

    ai_client = client or DeepSeekClient(
        api_key=runtime_api_key,
        base_url=runtime_base_url,
        model=runtime_model,
    )

    if not ai_client.is_available():
        overview, inferences = _build_offline_template_inferences(
            profile,
            readonly_eval,
            readonly_timeline,
            projects,
        )
        return PlannerOutput(
            mode="offline_template",
            mode_label="无 Key 规则模板模式（offline_template，确定性推导，未调用大模型）",
            overview=overview,
            source_facts=source_facts,
            ai_inferences=inferences,
            items_to_verify=items_to_verify,
            preserved_statuses=preserved_statuses,
        )

    system_prompt = _load_planning_prompt()
    combo_hints = build_personalized_combo_hints(
        profile,
        readonly_eval,
        readonly_timeline,
        projects,
    )
    readonly_context = {
        "profile": profile.model_dump(mode="json"),
        "eligibility_summary": readonly_eval.summary_counts,
        "eligibility_results": [
            {
                "project_id": r.project_id,
                "university": r.university,
                "country_region": r.country_region,
                "academic_term": r.academic_term,
                "overall_status": r.overall_status.value,
                "overall_status_cn": _STATUS_CN[r.overall_status],
                "summary": r.summary,
                "gaps": r.gaps,
                "verification_notes": r.verification_notes,
                "is_historical_batch": r.is_historical_batch.value,
                "conflict_note": r.conflict_note,
            }
            for r in readonly_eval.results
        ],
        "timeline_conflicts": [c.model_dump(mode="json") for c in readonly_timeline.conflicts],
        "project_timelines": [t.model_dump(mode="json") for t in readonly_timeline.project_timelines],
        "personalized_combo_hints": combo_hints,
    }

    try:
        chat_result = ai_client.chat_json(
            system_prompt=system_prompt,
            user_prompt=json.dumps(readonly_context, ensure_ascii=False),
            max_tokens=4096,
            temperature=0.0,
            max_retries=2,
        )
    except AIUnavailableError:
        overview, inferences = _build_offline_template_inferences(
            profile,
            readonly_eval,
            readonly_timeline,
            projects,
        )
        return PlannerOutput(
            mode="offline_template",
            mode_label="无 Key 规则模板模式（offline_template，确定性推导，未调用大模型）",
            overview=overview,
            source_facts=source_facts,
            ai_inferences=inferences,
            items_to_verify=items_to_verify,
            preserved_statuses=preserved_statuses,
        )

    if not chat_result.ok or not isinstance(chat_result.data, dict):
        overview, inferences = _build_offline_template_inferences(
            profile,
            readonly_eval,
            readonly_timeline,
            projects,
        )
        err_note = chat_result.error_message or "DeepSeek 接口返回异常"
        return PlannerOutput(
            mode="offline_template",
            mode_label="AI 调用失败 · 已安全降级为本地模板模式（offline_template）",
            overview=f"实时 AI 规划调用失败（{err_note}），已自动回退至本地确定性模板。{overview}",
            source_facts=source_facts,
            ai_inferences=inferences,
            items_to_verify=items_to_verify,
            preserved_statuses=preserved_statuses,
        )

    llm_out = chat_result.data
    raw_inferences = llm_out.get("ai_inferences")
    parsed_inferences: list[PlanItem] = []

    if isinstance(raw_inferences, list):
        for idx, entry in enumerate(raw_inferences, start=1):
            if not isinstance(entry, dict) or not entry.get("title"):
                continue
            pid = entry.get("project_id")
            safe_pid = str(pid) if pid and str(pid) in valid_project_ids else None
            priority = entry.get("priority")
            safe_priority: Literal["HIGH", "MEDIUM", "LOW"] = (
                priority if priority in ("HIGH", "MEDIUM", "LOW") else "MEDIUM"
            )
            due_date = entry.get("suggested_due_date")
            safe_due = str(due_date).strip() if isinstance(due_date, str) and due_date.strip() else None
            raw_refs = entry.get("evidence_refs")
            safe_refs = [str(x) for x in raw_refs] if isinstance(raw_refs, list) else []

            parsed_inferences.append(
                PlanItem(
                    item_id=str(entry.get("item_id") or f"ai-inf-{idx}"),
                    title=_sanitize_no_guarantee_claims(str(entry["title"]).strip()),
                    detail=_sanitize_no_guarantee_claims(str(entry.get("detail") or "").strip()),
                    project_id=safe_pid,
                    suggested_due_date=safe_due,
                    priority=safe_priority,
                    source_tag=f"AI 推断（DeepSeek: {ai_client.model}）",
                    evidence_refs=safe_refs,
                )
            )

    if not parsed_inferences:
        overview, inferences = _build_offline_template_inferences(
            profile,
            readonly_eval,
            readonly_timeline,
            projects,
        )
        return PlannerOutput(
            mode="offline_template",
            mode_label="AI 输出条目为空 · 已安全降级为本地模板模式（offline_template）",
            overview=f"模型未返回有效规划建议条目，已回退至本地确定性模板。{overview}",
            source_facts=source_facts,
            ai_inferences=inferences,
            items_to_verify=items_to_verify,
            preserved_statuses=preserved_statuses,
        )

    # Optionally append deduplicated AI-flagged verification reminders without touching deterministic items
    existing_verify_keys = {(it.project_id, it.detail) for it in items_to_verify}
    raw_verify = llm_out.get("items_to_verify")
    if isinstance(raw_verify, list):
        for idx, entry in enumerate(raw_verify, start=1):
            if not isinstance(entry, dict) or not entry.get("detail"):
                continue
            pid = entry.get("project_id")
            safe_pid = str(pid) if pid and str(pid) in valid_project_ids else None
            detail_str = _sanitize_no_guarantee_claims(str(entry["detail"]).strip())
            if not detail_str or (safe_pid, detail_str) in existing_verify_keys:
                continue
            # Skip near-duplicates already covered by deterministic items_to_verify
            if any(detail_str in it.detail or it.detail in detail_str for it in items_to_verify if it.project_id == safe_pid):
                continue
            existing_verify_keys.add((safe_pid, detail_str))
            priority = entry.get("priority")
            safe_priority = priority if priority in ("HIGH", "MEDIUM", "LOW") else "MEDIUM"
            items_to_verify.append(
                PlanItem(
                    item_id=str(entry.get("item_id") or f"verify-ai-{idx}"),
                    title=str(entry.get("title") or "AI 补充待核实提示").strip(),
                    detail=detail_str,
                    project_id=safe_pid,
                    suggested_due_date=(
                        str(entry["suggested_due_date"]).strip()
                        if isinstance(entry.get("suggested_due_date"), str) and entry["suggested_due_date"].strip()
                        else None
                    ),
                    priority=safe_priority,
                    source_tag="待核实项 · AI 补充提示",
                    evidence_refs=[str(x) for x in entry.get("evidence_refs", [])]
                    if isinstance(entry.get("evidence_refs"), list)
                    else [],
                )
            )

    overview = _sanitize_no_guarantee_claims(
        str(llm_out.get("overview") or "已结合确定性核验与排期结果生成个性化申请规划（仅供决策辅助）。").strip()
    )

    return PlannerOutput(
        mode="live_ai",
        mode_label=f"在线 AI 规划模式（DeepSeek: {ai_client.model}）",
        overview=overview,
        source_facts=source_facts,
        ai_inferences=parsed_inferences,
        items_to_verify=items_to_verify,
        preserved_statuses=preserved_statuses,
    )


def generate_application_plan(
    *,
    profile: StudentProfile,
    projects: list[ProjectRecord],
    runtime_api_key: str | None = None,
    runtime_base_url: str | None = None,
    runtime_model: str | None = None,
    client: DeepSeekClient | None = None,
) -> GeneratePlanResponse:
    """FastAPI pipeline entrypoint: runs deterministic rules + timeline, then generates 3-column plan."""
    eval_resp = evaluate_projects(profile, projects)
    timeline_resp = analyze_timeline(profile, projects)

    plan_output = generate_plan(
        profile=profile,
        eligibility_result=eval_resp,
        timeline_result=timeline_resp,
        projects=projects,
        runtime_api_key=runtime_api_key,
        runtime_base_url=runtime_base_url,
        runtime_model=runtime_model,
        client=client,
    )
    return plan_output.to_api_response()
