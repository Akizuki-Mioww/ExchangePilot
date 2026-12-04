"""Deterministic four-state hard-requirement evaluation engine.

All numeric comparisons, subscore checks, scale-mismatch protections, and cohort
eligibility judgments execute purely in Python — zero LLM involvement.
"""

from __future__ import annotations

from datetime import datetime, timezone

from backend.schemas import (
    ApplicationStatus,
    CheckEligibilityResponse,
    EligibilityStatus,
    EvidenceItem,
    LanguageOption,
    LanguageScore,
    ProjectEligibilityResult,
    ProjectRecord,
    RequirementCheckItem,
    StudentProfile,
    TriState,
)

SUBSCORE_LABELS = {
    "listening": "听力",
    "reading": "阅读",
    "writing": "写作",
    "speaking": "口语",
}

EPSILON = 1e-9


def _collect_evidences(project: ProjectRecord, prefixes: list[str]) -> tuple[list[str], list[EvidenceItem]]:
    matched_keys: list[str] = []
    matched_items: list[EvidenceItem] = []
    for key, items in project.evidence.items():
        if any(key == p or key.startswith(f"{p}.") for p in prefixes):
            matched_keys.append(key)
            matched_items.extend(items)
    return matched_keys, matched_items


def _normalize_text(value: str) -> str:
    return value.strip().lower()


def _matches_any(target: str, allowed_list: list[str]) -> bool:
    t = _normalize_text(target)
    if not t:
        return False
    for candidate in allowed_list:
        c = _normalize_text(candidate)
        if not c:
            continue
        if t == c or t in c or c in t:
            return True
    return False


def _check_eligible_students(
    profile: StudentProfile,
    project: ProjectRecord,
) -> RequirementCheckItem:
    ev_keys, ev_items = _collect_evidences(project, ["eligible_students"])
    rule = project.eligible_students

    if rule is None:
        missing_reason = project.missing_reasons.get(
            "eligible_students",
            "通知未明确说明适用学院、专业或年级范围，待人工核实。",
        )
        return RequirementCheckItem(
            dimension="eligible_students",
            label="适用对象（学院/专业/年级）",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=missing_reason,
            evidence_keys=ev_keys,
            evidences=ev_items,
            missing_reason=missing_reason,
        )

    if not rule.all_colleges and rule.colleges:
        if not _matches_any(profile.college, rule.colleges):
            allowed_str = "、".join(rule.colleges)
            return RequirementCheckItem(
                dimension="eligible_students",
                label="适用对象（学院/专业/年级）",
                status=EligibilityStatus.NOT_APPLICABLE,
                reason=f"该项目仅限「{allowed_str}」申请，您当前所属学院为「{profile.college}」，不属于适用对象。",
                gap_value=f"限 {allowed_str}",
                evidence_keys=ev_keys,
                evidences=ev_items,
            )

    if rule.majors:
        if not _matches_any(profile.major, rule.majors):
            allowed_str = "、".join(rule.majors)
            return RequirementCheckItem(
                dimension="eligible_students",
                label="适用对象（学院/专业/年级）",
                status=EligibilityStatus.NOT_APPLICABLE,
                reason=f"该项目限定专业为「{allowed_str}」，与当前专业「{profile.major}」不匹配。",
                gap_value=f"限 {allowed_str}",
                evidence_keys=ev_keys,
                evidences=ev_items,
            )

    if rule.grades:
        if not _matches_any(profile.grade, rule.grades):
            allowed_str = "、".join(rule.grades)
            return RequirementCheckItem(
                dimension="eligible_students",
                label="适用对象（学院/专业/年级）",
                status=EligibilityStatus.NOT_APPLICABLE,
                reason=f"该项目面向「{allowed_str}」本科生，您当前年级为「{profile.grade}」，暂不适用。",
                gap_value=f"限 {allowed_str}",
                evidence_keys=ev_keys,
                evidences=ev_items,
            )

    scope_desc = "全校不限学院" if rule.all_colleges else ("、".join(rule.colleges) or "学院未限")
    grade_desc = "、".join(rule.grades) if rule.grades else "年级未限"
    return RequirementCheckItem(
        dimension="eligible_students",
        label="适用对象（学院/专业/年级）",
        status=EligibilityStatus.ELIGIBLE,
        reason=f"符合适用对象范围（{profile.college} · {profile.major} · {profile.grade}；项目范围：{scope_desc} / {grade_desc}）。",
        evidence_keys=ev_keys,
        evidences=ev_items,
    )


def _check_gpa(
    profile: StudentProfile,
    project: ProjectRecord,
) -> RequirementCheckItem:
    ev_keys, ev_items = _collect_evidences(project, ["gpa_requirement"])
    req = project.gpa_requirement

    if req is None or req.min_gpa is None:
        missing_reason = project.missing_reasons.get(
            "gpa_requirement",
            "原文未提及明确 GPA 门槛，请核查官方简章。",
        )
        return RequirementCheckItem(
            dimension="gpa_requirement",
            label="GPA 要求",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=missing_reason,
            evidence_keys=ev_keys,
            evidences=ev_items,
            missing_reason=missing_reason,
        )

    if profile.gpa is None:
        return RequirementCheckItem(
            dimension="gpa_requirement",
            label="GPA 要求",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=f"个人档案尚未填写 GPA，无法与项目要求（≥ {req.min_gpa}/{req.scale or '?'}）比对。",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    # Scale mismatch protection: never compare across different GPA scales without official conversion
    if req.scale is None:
        return RequirementCheckItem(
            dimension="gpa_requirement",
            label="GPA 要求",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=f"项目通知提及 GPA ≥ {req.min_gpa}，但未写明分制；为避免换算误差，不直接与您的 {profile.gpa}/{profile.gpa_scale} 比较。",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    if abs(req.scale - profile.gpa_scale) > 1e-6:
        return RequirementCheckItem(
            dimension="gpa_requirement",
            label="GPA 要求",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=(
                f"分制不一致保护：项目要求为 {req.min_gpa}/{req.scale:g} 分制，"
                f"您填写的成绩为 {profile.gpa}/{profile.gpa_scale:g} 分制；"
                "在无学校官方换算依据时不直接比较，请人工核实换算结果。"
            ),
            gap_value=f"分制不一致（{profile.gpa_scale:g} vs {req.scale:g}）",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    if profile.gpa + EPSILON >= req.min_gpa:
        boundary_tag = "（恰好达到最低要求）" if abs(profile.gpa - req.min_gpa) <= 1e-6 else ""
        return RequirementCheckItem(
            dimension="gpa_requirement",
            label="GPA 要求",
            status=EligibilityStatus.ELIGIBLE,
            reason=f"当前 GPA {profile.gpa:.2f}/{profile.gpa_scale:g} 满足 ≥ {req.min_gpa:.2f}/{req.scale:g} 要求{boundary_tag}。",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    diff = req.min_gpa - profile.gpa
    return RequirementCheckItem(
        dimension="gpa_requirement",
        label="GPA 要求",
        status=EligibilityStatus.NOT_ELIGIBLE,
        reason=f"当前 GPA {profile.gpa:.2f}/{profile.gpa_scale:g} 低于最低要求 {req.min_gpa:.2f}/{req.scale:g}（差 {diff:.2f}）。",
        gap_value=f"GPA 差 {diff:.2f}",
        evidence_keys=ev_keys,
        evidences=ev_items,
    )


def _evaluate_single_language_option(
    option: LanguageOption,
    scores: list[LanguageScore],
) -> tuple[EligibilityStatus, str, str | None, int]:
    """Evaluate one accepted language option against student's scores.

    Returns (status, reason, gap_value, failure_count).
    """
    target_type = _normalize_text(option.test_type)
    matched_scores = [s for s in scores if _normalize_text(s.test_type) == target_type]

    if not matched_scores:
        req_desc = f"{option.test_type} 总分 ≥ {option.min_total:g}" if option.min_total is not None else option.test_type
        if option.min_subscores:
            sub_desc = "、".join(
                f"{SUBSCORE_LABELS.get(k, k)} ≥ {v:g}" for k, v in option.min_subscores.items()
            )
            req_desc = f"{req_desc}（{sub_desc}）"
        return (
            EligibilityStatus.NOT_ELIGIBLE,
            f"未录入 {option.test_type} 成绩（项目要求：{req_desc}）",
            f"缺少 {option.test_type} 成绩",
            10,
        )

    best_outcome: tuple[EligibilityStatus, str, str | None, int] | None = None

    for score in matched_scores:
        gaps: list[str] = []
        gap_short: list[str] = []
        missing_items: list[str] = []

        if option.min_total is not None:
            if score.total_score is None:
                missing_items.append(f"{option.test_type} 总分未填写")
            elif score.total_score + EPSILON < option.min_total:
                diff = option.min_total - score.total_score
                gaps.append(
                    f"{option.test_type} 总分 {score.total_score:g} < 要求 {option.min_total:g}（差 {diff:g}）"
                )
                gap_short.append(f"总分差 {diff:g}")

        for sub_key, min_val in option.min_subscores.items():
            cn_label = SUBSCORE_LABELS.get(sub_key, sub_key)
            stu_val = score.subscores.get(sub_key)
            if stu_val is None:
                missing_items.append(f"{option.test_type} {cn_label}小分未填写（要求 ≥ {min_val:g}）")
            elif stu_val + EPSILON < min_val:
                diff = min_val - stu_val
                gaps.append(
                    f"{option.test_type} {cn_label}单项 {stu_val:g} < 要求 {min_val:g}（差 {diff:g}）"
                )
                gap_short.append(f"{cn_label}差 {diff:g}")

        if not gaps and not missing_items:
            total_str = f"总分 {score.total_score:g}" if score.total_score is not None else ""
            sub_str = ""
            if option.min_subscores:
                sub_parts = [
                    f"{SUBSCORE_LABELS.get(k, k)} {score.subscores.get(k):g} ≥ {v:g}"
                    for k, v in option.min_subscores.items()
                ]
                sub_str = "，" + "、".join(sub_parts)
            return (
                EligibilityStatus.ELIGIBLE,
                f"{option.test_type} 成绩达标（{total_str}{sub_str}）。",
                None,
                0,
            )

        if gaps:
            total_ok_prefix = ""
            if (
                option.min_total is not None
                and score.total_score is not None
                and score.total_score + EPSILON >= option.min_total
            ):
                total_ok_prefix = f"{option.test_type} 总分 {score.total_score:g} 已达标，但"
            reason = total_ok_prefix + "；".join(gaps) + "。"
            if missing_items:
                reason += " 另缺：" + "；".join(missing_items) + "。"
            outcome = (
                EligibilityStatus.NOT_ELIGIBLE,
                reason,
                " / ".join(gap_short),
                len(gaps),
            )
        else:
            outcome = (
                EligibilityStatus.NEEDS_VERIFICATION,
                "个人档案缺少必要单项成绩：" + "；".join(missing_items) + "。",
                "单项成绩待补充",
                len(missing_items),
            )

        if best_outcome is None or outcome[3] < best_outcome[3]:
            best_outcome = outcome

    assert best_outcome is not None
    return best_outcome


def _check_language(
    profile: StudentProfile,
    project: ProjectRecord,
) -> RequirementCheckItem:
    ev_keys, ev_items = _collect_evidences(project, ["language_requirements"])
    options = project.language_requirements

    if not options:
        missing_reason = project.missing_reasons.get(
            "language_requirements",
            "原文未提及具体外语考试类型或分数线，请核查最新官方通知或外方院校官网。",
        )
        return RequirementCheckItem(
            dimension="language_requirements",
            label="外语成绩要求",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=missing_reason,
            evidence_keys=ev_keys,
            evidences=ev_items,
            missing_reason=missing_reason,
        )

    outcomes = [_evaluate_single_language_option(opt, profile.language_scores) for opt in options]

    # Multi-language OR semantics: meeting ANY accepted option passes the language check
    for status, reason, gap_val, _ in outcomes:
        if status == EligibilityStatus.ELIGIBLE:
            return RequirementCheckItem(
                dimension="language_requirements",
                label="外语成绩要求",
                status=EligibilityStatus.ELIGIBLE,
                reason=reason,
                evidence_keys=ev_keys,
                evidences=ev_items,
            )

    # Check if any option only needs verification (missing student subscores, no hard failure)
    verify_outcomes = [o for o in outcomes if o[0] == EligibilityStatus.NEEDS_VERIFICATION]
    if verify_outcomes:
        _, reason, gap_val, _ = verify_outcomes[0]
        return RequirementCheckItem(
            dimension="language_requirements",
            label="外语成绩要求",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=reason,
            gap_value=gap_val,
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    # Pick the closest matching option (lowest failure count) to give actionable gap feedback
    best_fail = min(outcomes, key=lambda o: o[3])
    return RequirementCheckItem(
        dimension="language_requirements",
        label="外语成绩要求",
        status=EligibilityStatus.NOT_ELIGIBLE,
        reason=best_fail[1],
        gap_value=best_fail[2],
        evidence_keys=ev_keys,
        evidences=ev_items,
    )


def _check_batch_and_status(project: ProjectRecord) -> RequirementCheckItem:
    ev_keys, ev_items = _collect_evidences(
        project,
        ["is_historical_batch", "application_deadline", "application_status"],
    )

    if project.is_historical_batch == TriState.YES:
        return RequirementCheckItem(
            dimension="batch_and_status",
            label="批次时效与开放状态",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=(
                f"该记录标注为历史批次（{project.academic_term}），"
                "不可直接将上一年度条件套用于新批次，请核实本年度最新通知与开放状态。"
            ),
            gap_value="历史批次待核实",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    if project.is_historical_batch == TriState.UNKNOWN:
        return RequirementCheckItem(
            dimension="batch_and_status",
            label="批次时效与开放状态",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason="项目批次归属标记为“未知”，请人工核实是否为当期有效批次。",
            gap_value="批次归属未知",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    if project.application_status == ApplicationStatus.CLOSED:
        return RequirementCheckItem(
            dimension="batch_and_status",
            label="批次时效与开放状态",
            status=EligibilityStatus.NOT_ELIGIBLE,
            reason=f"该项目（{project.academic_term}）当前申请状态为「已截止」。",
            gap_value="已截止报名",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    if project.application_status in (
        ApplicationStatus.NOT_YET_OPEN,
        ApplicationStatus.NEEDS_VERIFICATION,
    ):
        return RequirementCheckItem(
            dimension="batch_and_status",
            label="批次时效与开放状态",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=f"项目当前申请状态为「{project.application_status.value}」，请以教务部/学院最新通知为准。",
            gap_value=project.application_status.value,
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    if project.conflict_note:
        return RequirementCheckItem(
            dimension="batch_and_status",
            label="批次时效与开放状态",
            status=EligibilityStatus.NEEDS_VERIFICATION,
            reason=f"当期状态开放，但存在待复核差异或冲突说明：{project.conflict_note}",
            gap_value="存在待复核冲突",
            evidence_keys=ev_keys,
            evidences=ev_items,
        )

    return RequirementCheckItem(
        dimension="batch_and_status",
        label="批次时效与开放状态",
        status=EligibilityStatus.ELIGIBLE,
        reason=f"当期批次（{project.academic_term}）状态为「开放」，无已知批次冲突。",
        evidence_keys=ev_keys,
        evidences=ev_items,
    )


def evaluate_project(
    profile: StudentProfile,
    project: ProjectRecord,
) -> ProjectEligibilityResult:
    """Evaluate one project deterministically and return a 4-state verdict."""
    checks = [
        _check_eligible_students(profile, project),
        _check_gpa(profile, project),
        _check_language(profile, project),
        _check_batch_and_status(project),
    ]

    statuses = [c.status for c in checks]

    # Strict aggregation priority:
    # NOT_APPLICABLE > NOT_ELIGIBLE > NEEDS_VERIFICATION > ELIGIBLE
    if EligibilityStatus.NOT_APPLICABLE in statuses:
        overall = EligibilityStatus.NOT_APPLICABLE
    elif EligibilityStatus.NOT_ELIGIBLE in statuses:
        overall = EligibilityStatus.NOT_ELIGIBLE
    elif EligibilityStatus.NEEDS_VERIFICATION in statuses:
        overall = EligibilityStatus.NEEDS_VERIFICATION
    else:
        overall = EligibilityStatus.ELIGIBLE

    gaps = [
        c.reason
        for c in checks
        if c.status in (EligibilityStatus.NOT_ELIGIBLE, EligibilityStatus.NOT_APPLICABLE)
    ]
    verification_notes = [
        c.reason for c in checks if c.status == EligibilityStatus.NEEDS_VERIFICATION
    ]

    if overall == EligibilityStatus.ELIGIBLE:
        summary = "已取得的明确硬性条件均满足，且当前批次无关键待核实项。"
    elif overall == EligibilityStatus.NOT_APPLICABLE:
        summary = "不属于该项目通知规定的适用对象范围（不适用）。"
    elif overall == EligibilityStatus.NOT_ELIGIBLE:
        summary = f"存在 {len(gaps)} 项明确未达到的硬性条件。"
    else:
        summary = f"无明确硬性不达标项，但存在 {len(verification_notes)} 项关键信息待核实。"

    return ProjectEligibilityResult(
        project_id=project.project_id,
        university=project.university,
        project_name=project.project_name or f"{project.university}（{project.academic_term}）",
        country_region=project.country_region,
        project_type=project.project_type,
        academic_term=project.academic_term,
        application_status=project.application_status,
        is_historical_batch=project.is_historical_batch,
        verification_status=project.verification_status,
        is_demo_fixture=project.is_demo_fixture,
        is_session_only=project.is_session_only,
        overall_status=overall,
        summary=summary,
        gaps=gaps,
        verification_notes=verification_notes,
        checks=checks,
        evidence=project.evidence,
        missing_reasons=project.missing_reasons,
        conflict_note=project.conflict_note,
    )


def evaluate_projects(
    profile: StudentProfile,
    projects: list[ProjectRecord],
) -> CheckEligibilityResponse:
    """Evaluate a list of projects and summarize four-state counts."""
    results = [evaluate_project(profile, proj) for proj in projects]
    counts = {
        EligibilityStatus.ELIGIBLE.value: 0,
        EligibilityStatus.NOT_ELIGIBLE.value: 0,
        EligibilityStatus.NEEDS_VERIFICATION.value: 0,
        EligibilityStatus.NOT_APPLICABLE.value: 0,
    }
    for res in results:
        counts[res.overall_status.value] += 1

    return CheckEligibilityResponse(
        results=results,
        summary_counts=counts,
        evaluated_at=datetime.now(timezone.utc).isoformat(),
    )
