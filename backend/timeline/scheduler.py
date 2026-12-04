"""Deterministic timeline builder and date/term conflict detector.

Rules:
- All date arithmetic and overlap checks run strictly in Python.
- Unknown or missing dates are NEVER fabricated or force-compared; instead
  explicit MISSING_DATE / needs_verification alerts are emitted.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from backend.schemas import (
    CheckTimelineResponse,
    ProjectRecord,
    ProjectTimelineSummary,
    RiskLevel,
    StudentProfile,
    TimelineConflict,
    TimelineEvent,
    TriState,
)


def _parse_iso_date(raw: str | None) -> date | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(raw.strip()[:10])
    except ValueError:
        return None


def _parse_ym(raw: str | None) -> int | None:
    """Convert YYYY-MM to monotonic month integer for exact interval overlap checks."""
    if not raw:
        return None
    parts = raw.strip().split("-")
    if len(parts) < 2:
        return None
    try:
        year = int(parts[0])
        month = int(parts[1])
        if 1 <= month <= 12:
            return year * 12 + (month - 1)
    except ValueError:
        return None
    return None


def _format_ym(month_idx: int) -> str:
    year = month_idx // 12
    month = (month_idx % 12) + 1
    return f"{year:04d}-{month:02d}"


def _event_sort_key(event: TimelineEvent) -> str:
    # Normalize YYYY-MM to YYYY-MM-01 for deterministic chronological sorting
    if len(event.date) == 7:
        return f"{event.date}-01"
    return event.date


def analyze_timeline(
    profile: StudentProfile,
    projects: list[ProjectRecord],
) -> CheckTimelineResponse:
    """Generate chronological events and detect date/term conflicts."""
    events: list[TimelineEvent] = []
    conflicts: list[TimelineConflict] = []
    project_timelines: list[ProjectTimelineSummary] = []

    exam_date = _parse_iso_date(profile.expected_exam_date)
    release_date = _parse_iso_date(profile.expected_score_release_date)

    if profile.expected_exam_date and exam_date:
        events.append(
            TimelineEvent(
                event_id="profile-expected-exam",
                project_id=None,
                project_label="个人备考计划",
                event_type="EXPECTED_EXAM",
                date=exam_date.isoformat(),
                title="预计参加外语考试",
                risk_level=RiskLevel.LOW,
                note="来自个人申请档案，可在 What-if 中模拟提前/延后考试。",
            )
        )

    if profile.expected_score_release_date and release_date:
        events.append(
            TimelineEvent(
                event_id="profile-expected-release",
                project_id=None,
                project_label="个人备考计划",
                event_type="EXPECTED_SCORE_RELEASE",
                date=release_date.isoformat(),
                title="预计语言成绩出分",
                risk_level=RiskLevel.MEDIUM,
                note="将自动与各项目网申截止日、语言补交截止日比对。",
            )
        )

    for idx, score in enumerate(profile.language_scores):
        expiry = _parse_iso_date(score.score_valid_until)
        if expiry:
            events.append(
                TimelineEvent(
                    event_id=f"profile-score-expiry-{idx}",
                    project_id=None,
                    project_label=f"已有成绩（{score.test_type}）",
                    event_type="SCORE_EXPIRY",
                    date=expiry.isoformat(),
                    title=f"{score.test_type} 成绩有效期截止",
                    risk_level=RiskLevel.LOW,
                    note="须确保在项目要求的时间节点内保持有效。",
                )
            )

    parsed_periods: list[tuple[ProjectRecord, int, int]] = []

    for proj in projects:
        app_dl = _parse_iso_date(proj.application_deadline)
        lang_dl = _parse_iso_date(proj.language_deadline)
        proj_risk = RiskLevel.LOW
        risk_notes: list[str] = []

        if app_dl:
            events.append(
                TimelineEvent(
                    event_id=f"{proj.project_id}-app-deadline",
                    project_id=proj.project_id,
                    project_label=proj.university,
                    event_type="APPLICATION_DEADLINE",
                    date=app_dl.isoformat(),
                    title=f"{proj.university} 网申截止",
                    risk_level=RiskLevel.MEDIUM if proj.is_historical_batch != TriState.YES else RiskLevel.UNKNOWN,
                    note="历史批次参考日期" if proj.is_historical_batch == TriState.YES else "当期网申截止日",
                )
            )
        else:
            proj_risk = RiskLevel.UNKNOWN
            risk_notes.append("缺少报名截止日期，无法判断出分冲突。")
            conflicts.append(
                TimelineConflict(
                    conflict_id=f"missing-app-dl-{proj.project_id}",
                    conflict_type="MISSING_DATE",
                    severity=RiskLevel.MEDIUM,
                    project_ids=[proj.project_id],
                    title=f"{proj.university}：报名截止日期未知",
                    detail="通知未明确报名截止日期，程序不强行推断，请人工核实官方时间表。",
                    needs_verification=True,
                    evidence_keys=["application_deadline"],
                )
            )

        if lang_dl:
            events.append(
                TimelineEvent(
                    event_id=f"{proj.project_id}-lang-deadline",
                    project_id=proj.project_id,
                    project_label=proj.university,
                    event_type="LANGUAGE_DEADLINE",
                    date=lang_dl.isoformat(),
                    title=f"{proj.university} 语言成绩提交/补交截止",
                    risk_level=RiskLevel.LOW,
                    note=f"允许补交：{proj.allow_late_language.value}",
                )
            )

        # Check expected score release against project deadlines (only for non-historical batches)
        if release_date and app_dl and proj.is_historical_batch != TriState.YES:
            if release_date > app_dl:
                days_late = (release_date - app_dl).days
                if proj.allow_late_language == TriState.YES:
                    if lang_dl and release_date > lang_dl:
                        proj_risk = RiskLevel.HIGH
                        msg = (
                            f"预计出分日（{release_date.isoformat()}）不仅晚于网申截止（{app_dl.isoformat()}），"
                            f"也晚于语言补交截止日（{lang_dl.isoformat()}），存在明确时间冲突。"
                        )
                        risk_notes.append(msg)
                        conflicts.append(
                            TimelineConflict(
                                conflict_id=f"after-lang-dl-{proj.project_id}",
                                conflict_type="SCORE_AFTER_DEADLINE",
                                severity=RiskLevel.HIGH,
                                project_ids=[proj.project_id],
                                title=f"{proj.university}：预计出分晚于语言补交截止日",
                                detail=msg,
                                needs_verification=False,
                                evidence_keys=["application_deadline", "language_deadline", "allow_late_language"],
                            )
                        )
                    elif lang_dl:
                        buffer_days = (lang_dl - release_date).days
                        if proj_risk == RiskLevel.LOW:
                            proj_risk = RiskLevel.MEDIUM if buffer_days <= 5 else RiskLevel.LOW
                        risk_notes.append(
                            f"预计出分晚于网申截止 {days_late} 天，但该项目允许补交语言成绩且早于补交截止日（{lang_dl.isoformat()}，余量 {buffer_days} 天）。"
                        )
                    else:
                        proj_risk = RiskLevel.MEDIUM
                        msg = (
                            f"预计出分日（{release_date.isoformat()}）晚于网申截止（{app_dl.isoformat()}）；"
                            "虽然通知允许补交语言成绩，但未明确补交截止日期，请人工核实。"
                        )
                        risk_notes.append(msg)
                        conflicts.append(
                            TimelineConflict(
                                conflict_id=f"missing-lang-dl-{proj.project_id}",
                                conflict_type="MISSING_DATE",
                                severity=RiskLevel.MEDIUM,
                                project_ids=[proj.project_id],
                                title=f"{proj.university}：允许补交但补交截止日未知",
                                detail=msg,
                                needs_verification=True,
                                evidence_keys=["allow_late_language", "language_deadline"],
                            )
                        )
                elif proj.allow_late_language == TriState.NO:
                    proj_risk = RiskLevel.HIGH
                    msg = (
                        f"预计出分日（{release_date.isoformat()}）晚于网申截止日（{app_dl.isoformat()}）{days_late} 天，"
                        "且该项目明确不允许截止后补交语言成绩，需使用已有成绩或提前考试。"
                    )
                    risk_notes.append(msg)
                    conflicts.append(
                        TimelineConflict(
                            conflict_id=f"no-late-lang-{proj.project_id}",
                            conflict_type="SCORE_AFTER_DEADLINE",
                            severity=RiskLevel.HIGH,
                            project_ids=[proj.project_id],
                            title=f"{proj.university}：出分晚于截止且不允许补交语言成绩",
                            detail=msg,
                            needs_verification=False,
                            evidence_keys=["application_deadline", "allow_late_language"],
                        )
                    )
                else:
                    proj_risk = RiskLevel.HIGH
                    msg = (
                        f"预计出分日（{release_date.isoformat()}）晚于网申截止日（{app_dl.isoformat()}）{days_late} 天，"
                        "且通知未说明是否允许补交语言成绩（当前状态：未知），存在高风险，必须向学院/教务部核实补交规则。"
                    )
                    risk_notes.append(msg)
                    conflicts.append(
                        TimelineConflict(
                            conflict_id=f"unknown-late-lang-{proj.project_id}",
                            conflict_type="LATE_LANGUAGE_UNKNOWN",
                            severity=RiskLevel.HIGH,
                            project_ids=[proj.project_id],
                            title=f"{proj.university}：出分晚于截止且补交规则未知（待核实）",
                            detail=msg,
                            needs_verification=True,
                            evidence_keys=["application_deadline", "allow_late_language"],
                        )
                    )
            else:
                days_margin = (app_dl - release_date).days
                if 0 <= days_margin <= 5:
                    if proj_risk == RiskLevel.LOW:
                        proj_risk = RiskLevel.MEDIUM
                    msg = (
                        f"预计出分日（{release_date.isoformat()}）仅早于网申截止（{app_dl.isoformat()}）{days_margin} 天，"
                        "若成绩复议或延迟出分将面临赶不上网申的风险。"
                    )
                    risk_notes.append(msg)
                    conflicts.append(
                        TimelineConflict(
                            conflict_id=f"tight-dl-{proj.project_id}",
                            conflict_type="TIGHT_DEADLINE",
                            severity=RiskLevel.MEDIUM,
                            project_ids=[proj.project_id],
                            title=f"{proj.university}：出分与网申截止间隔过紧（仅 {days_margin} 天）",
                            detail=msg,
                            needs_verification=False,
                            evidence_keys=["application_deadline"],
                        )
                    )

        # Check existing score validity against project deadline
        if app_dl and proj.is_historical_batch != TriState.YES:
            for score in profile.language_scores:
                expiry = _parse_iso_date(score.score_valid_until)
                if expiry and expiry < app_dl:
                    proj_risk = RiskLevel.HIGH
                    msg = (
                        f"已有 {score.test_type} 成绩有效期至 {expiry.isoformat()}，"
                        f"早于该项目报名截止日（{app_dl.isoformat()}），可能无法用于本次申报。"
                    )
                    risk_notes.append(msg)
                    conflicts.append(
                        TimelineConflict(
                            conflict_id=f"score-expired-{proj.project_id}-{score.test_type}",
                            conflict_type="SCORE_EXPIRED",
                            severity=RiskLevel.HIGH,
                            project_ids=[proj.project_id],
                            title=f"{proj.university}：已有 {score.test_type} 成绩将在截止前过期",
                            detail=msg,
                            needs_verification=False,
                            evidence_keys=["application_deadline"],
                        )
                    )

        # Collect exchange period for overlap detection
        period = proj.exchange_period
        start_idx = _parse_ym(period.start_ym) if period else None
        end_idx = _parse_ym(period.end_ym) if period else None
        if period and period.start_ym and start_idx is not None:
            events.append(
                TimelineEvent(
                    event_id=f"{proj.project_id}-exchange-start",
                    project_id=proj.project_id,
                    project_label=proj.university,
                    event_type="EXCHANGE_START",
                    date=period.start_ym,
                    title=f"{proj.university} 预计派出开始",
                    risk_level=RiskLevel.LOW,
                    note=period.raw_text,
                )
            )
        if period and period.end_ym and end_idx is not None:
            events.append(
                TimelineEvent(
                    event_id=f"{proj.project_id}-exchange-end",
                    project_id=proj.project_id,
                    project_label=proj.university,
                    event_type="EXCHANGE_END",
                    date=period.end_ym,
                    title=f"{proj.university} 预计交换结束",
                    risk_level=RiskLevel.LOW,
                    note=period.raw_text,
                )
            )

        if start_idx is not None and end_idx is not None and start_idx <= end_idx:
            if proj.is_historical_batch != TriState.YES:
                parsed_periods.append((proj, start_idx, end_idx))
        elif proj.is_historical_batch != TriState.YES:
            conflicts.append(
                TimelineConflict(
                    conflict_id=f"missing-period-{proj.project_id}",
                    conflict_type="MISSING_DATE",
                    severity=RiskLevel.LOW,
                    project_ids=[proj.project_id],
                    title=f"{proj.university}：交换起止年月缺失",
                    detail="原文未完整提供交换起止年月，程序不强行判断学期重叠，请人工核实。",
                    needs_verification=True,
                    evidence_keys=["exchange_period"],
                )
            )

        if proj.is_historical_batch == TriState.YES:
            proj_risk = RiskLevel.UNKNOWN
            risk_notes.append("历史批次日期仅供参考，需等待新批次通知更新。")

        project_timelines.append(
            ProjectTimelineSummary(
                project_id=proj.project_id,
                university=proj.university,
                academic_term=proj.academic_term,
                application_deadline=proj.application_deadline,
                language_deadline=proj.language_deadline,
                allow_late_language=proj.allow_late_language,
                exchange_period=proj.exchange_period,
                is_historical_batch=proj.is_historical_batch,
                risk_level=proj_risk,
                risk_summary=" ".join(risk_notes) if risk_notes else "时间节点清晰，暂未发现明显出分冲突。",
            )
        )

    # Pairwise exchange term overlap detection
    for i in range(len(parsed_periods)):
        proj_a, start_a, end_a = parsed_periods[i]
        for j in range(i + 1, len(parsed_periods)):
            proj_b, start_b, end_b = parsed_periods[j]
            overlap_start = max(start_a, start_b)
            overlap_end = min(end_a, end_b)
            if overlap_start <= overlap_end:
                conflicts.append(
                    TimelineConflict(
                        conflict_id=f"overlap-{proj_a.project_id}-{proj_b.project_id}",
                        conflict_type="TERM_OVERLAP",
                        severity=RiskLevel.MEDIUM,
                        project_ids=[proj_a.project_id, proj_b.project_id],
                        title=f"学期重叠预警：{proj_a.university} 与 {proj_b.university}",
                        detail=(
                            f"两个项目的交换时段存在重叠（重叠区间：{_format_ym(overlap_start)} 至 {_format_ym(overlap_end)}），"
                            "同一学期通常只能派出一个交换项目，建议确定志愿排序。"
                        ),
                        needs_verification=False,
                        evidence_keys=["exchange_period"],
                    )
                )

    events.sort(key=_event_sort_key)

    return CheckTimelineResponse(
        events=events,
        conflicts=conflicts,
        project_timelines=project_timelines,
        checked_at=datetime.now(timezone.utc).isoformat(),
    )
