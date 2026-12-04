"""Field-level evidence coverage and consistency verification."""

from __future__ import annotations

from backend.schemas import (
    EvidenceItem,
    EvidenceVerificationItem,
    ProjectRecord,
    VerifyEvidenceResponse,
)

FIELD_LABELS: dict[str, str] = {
    "eligible_students": "适用对象（学院/专业/年级）",
    "gpa_requirement": "GPA 要求与分制",
    "language_requirements": "外语成绩要求（总分/单项）",
    "application_deadline": "报名截止日期",
    "language_deadline": "语言成绩补交截止日期",
    "allow_late_language": "是否允许补交语言成绩",
    "exchange_period": "交换起止年月",
    "is_historical_batch": "历史批次标记",
    "required_documents": "申请材料清单",
}


def _find_matching_evidences(project: ProjectRecord, field_path: str) -> list[EvidenceItem]:
    items: list[EvidenceItem] = []
    for key, ev_list in project.evidence.items():
        if key == field_path or key.startswith(f"{field_path}."):
            items.extend(ev_list)
    return items


def verify_project_evidence(
    project: ProjectRecord,
    *,
    required_fields: list[str] | None = None,
    source_text: str | None = None,
) -> VerifyEvidenceResponse:
    """Verify every required field has original evidence or explicit missing annotation."""
    fields_to_check = required_fields or [
        "eligible_students",
        "gpa_requirement",
        "language_requirements",
        "application_deadline",
        "allow_late_language",
        "exchange_period",
    ]

    items: list[EvidenceVerificationItem] = []
    verified_count = 0
    missing_annotated_count = 0
    unverified_count = 0
    conflict_count = 0

    normalized_source = source_text.replace(" ", "").replace("\n", "") if source_text else None

    for field_path in fields_to_check:
        label = FIELD_LABELS.get(field_path, field_path)
        ev_list = _find_matching_evidences(project, field_path)
        non_empty_quotes = [e for e in ev_list if not e.is_missing and e.quote and e.quote.strip()]
        missing_ev = [e for e in ev_list if e.is_missing and e.missing_reason]
        explicit_missing_reason = project.missing_reasons.get(field_path)
        has_conflict = any(e.conflict_flag for e in ev_list)

        if has_conflict and non_empty_quotes:
            conflict_count += 1
            verified_count += 1
            items.append(
                EvidenceVerificationItem(
                    field_path=field_path,
                    label=label,
                    status="CONFLICT_PRESERVED",
                    has_evidence=True,
                    has_missing_annotation=False,
                    evidence_count=len(non_empty_quotes),
                    note=f"已并列保留 {len(non_empty_quotes)} 条冲突/补充来源证据，未自动覆盖，请人工复核。",
                )
            )
            continue

        if non_empty_quotes:
            ungrounded_warning = ""
            if normalized_source is not None:
                grounded = any(
                    (e.quote or "").replace(" ", "").replace("\n", "") in normalized_source
                    for e in non_empty_quotes
                )
                if not grounded:
                    ungrounded_warning = "（提示：摘录文本与原始输入存在格式差异，建议人工复核原文位置）"
            verified_count += 1
            items.append(
                EvidenceVerificationItem(
                    field_path=field_path,
                    label=label,
                    status="VERIFIED",
                    has_evidence=True,
                    has_missing_annotation=False,
                    evidence_count=len(non_empty_quotes),
                    note=f"已关联 {len(non_empty_quotes)} 条原文摘录与定位证据。{ungrounded_warning}",
                )
            )
            continue

        if missing_ev or explicit_missing_reason:
            missing_annotated_count += 1
            reason_text = explicit_missing_reason or (missing_ev[0].missing_reason or "原文未提及")
            items.append(
                EvidenceVerificationItem(
                    field_path=field_path,
                    label=label,
                    status="MISSING_ANNOTATED",
                    has_evidence=False,
                    has_missing_annotation=True,
                    evidence_count=len(ev_list),
                    note=f"已明确标注缺失原因：{reason_text}",
                )
            )
            continue

        unverified_count += 1
        items.append(
            EvidenceVerificationItem(
                field_path=field_path,
                label=label,
                status="UNVERIFIED",
                has_evidence=False,
                has_missing_annotation=False,
                evidence_count=0,
                note="缺少原文证据摘录，也未标注缺失原因；在人工补全前不得视作已核实结论。",
            )
        )

    total_checked = len(fields_to_check)
    covered = verified_count + missing_annotated_count
    coverage_ratio = round(covered / total_checked, 4) if total_checked > 0 else 1.0
    passed = unverified_count == 0

    if passed:
        summary = (
            f"证据校验通过：共检查 {total_checked} 项关键字段，"
            f"{verified_count} 项具备原文证据，{missing_annotated_count} 项已明确标注缺失原因。"
        )
    else:
        summary = (
            f"证据校验未通过：共 {unverified_count}/{total_checked} 项关键字段既无原文证据也无缺失标注，请补充核验。"
        )

    return VerifyEvidenceResponse(
        project_id=project.project_id,
        passed=passed,
        coverage_ratio=coverage_ratio,
        total_checked=total_checked,
        verified_count=verified_count,
        missing_annotated_count=missing_annotated_count,
        unverified_count=unverified_count,
        conflict_count=conflict_count,
        items=items,
        summary=summary,
    )
