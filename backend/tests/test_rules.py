"""Deterministic unit tests for eligibility rules, timeline conflicts, simulation, and evidence."""

from __future__ import annotations

import json
from datetime import date

from backend.ai.evidence import verify_project_evidence
from backend.config import FIXTURES_DIR
from backend.database.seed import load_default_profile
from backend.rules import evaluate_project
from backend.schemas import (
    CheckTimelineResponse,
    EligibilityStatus,
    ExchangePeriod,
    LanguageOption,
    LanguageScore,
    ProjectEligibilityResult,
    ProjectRecord,
    RequirementCheckItem,
    StudentProfile,
    WhatIfOverrides,
)
from backend.simulation import run_simulation
from backend.timeline import analyze_timeline


def _load_fixture_projects() -> list[ProjectRecord]:
    raw = json.loads((FIXTURES_DIR / "sample_projects.json").read_text(encoding="utf-8"))
    return [ProjectRecord.model_validate(item) for item in raw]


def _project_copy(index: int = 0) -> ProjectRecord:
    return _load_fixture_projects()[index].model_copy(deep=True)


def _check(result: ProjectEligibilityResult, dimension: str) -> RequirementCheckItem:
    return next(c for c in result.checks if c.dimension == dimension)


def _eligible_nus_profile() -> StudentProfile:
    profile = load_default_profile()
    profile.gpa = 3.6
    profile.language_scores = [
        LanguageScore(
            test_type="IELTS",
            total_score=7.0,
            subscores={"listening": 7.0, "reading": 7.0, "writing": 6.5, "speaking": 6.5},
            score_valid_until="2027-08-31",
        )
    ]
    return profile


def _timeline_profile(valid_until: str | None = "2027-08-31") -> StudentProfile:
    profile = load_default_profile()
    profile.language_scores = [
        LanguageScore(
            test_type="IELTS",
            total_score=7.0,
            subscores={"listening": 7.0, "reading": 7.0, "writing": 6.5, "speaking": 6.5},
            score_valid_until=valid_until,
        )
    ]
    return profile


def _conflict_ids(timeline: CheckTimelineResponse) -> set[str]:
    return {conflict.conflict_id for conflict in timeline.conflicts}


def test_gpa_exact_boundary_is_eligible() -> None:
    """GPA 恰好达到最低要求（3.3 == 3.3）应判定该维度满足，且其余条件满足时整体 ELIGIBLE。"""
    projects = _load_fixture_projects()
    nus = projects[0]  # requires GPA >= 3.3/4.0, IELTS >= 6.5 (writing >= 6.0)
    profile = load_default_profile()
    profile.gpa = 3.3
    profile.gpa_scale = 4.0
    profile.language_scores = [
        LanguageScore(
            test_type="IELTS",
            total_score=6.5,
            subscores={"listening": 6.5, "reading": 6.5, "writing": 6.0, "speaking": 6.0},
        )
    ]

    result = evaluate_project(profile, nus)
    gpa_check = next(c for c in result.checks if c.dimension == "gpa_requirement")
    assert gpa_check.status == EligibilityStatus.ELIGIBLE
    assert "恰好达到最低要求" in gpa_check.reason
    assert result.overall_status == EligibilityStatus.ELIGIBLE


def test_language_total_ok_but_writing_subscore_short() -> None:
    """雅思总分达标（6.5）但写作小分不足（5.5 < 6.0）应判定暂不满足并指出写作小分缺口。"""
    projects = _load_fixture_projects()
    nus = projects[0]
    profile = load_default_profile()
    profile.gpa = 3.6
    profile.language_scores = [
        LanguageScore(
            test_type="IELTS",
            total_score=6.5,
            subscores={"listening": 7.0, "reading": 7.0, "writing": 5.5, "speaking": 6.5},
        )
    ]

    result = evaluate_project(profile, nus)
    lang_check = next(c for c in result.checks if c.dimension == "language_requirements")
    assert lang_check.status == EligibilityStatus.NOT_ELIGIBLE
    assert "写作" in lang_check.reason
    assert "5.5" in lang_check.reason
    assert result.overall_status == EligibilityStatus.NOT_ELIGIBLE


def test_multi_language_alternative_toefl_satisfies_requirement() -> None:
    """多语种替代关系：托福满足 90（写作 >= 22）时同样应通过外语核验。"""
    projects = _load_fixture_projects()
    nus = projects[0]
    profile = load_default_profile()
    profile.gpa = 3.5
    profile.language_scores = [
        LanguageScore(
            test_type="TOEFL",
            total_score=95.0,
            subscores={"listening": 24.0, "reading": 25.0, "writing": 23.0, "speaking": 23.0},
        )
    ]

    result = evaluate_project(profile, nus)
    assert result.overall_status == EligibilityStatus.ELIGIBLE


def test_gpa_scale_mismatch_protection_triggers_needs_verification() -> None:
    """不同 GPA 分制（如学生 5.0 分制 vs 项目 4.0 分制）严禁直接比较，应返回 NEEDS_VERIFICATION。"""
    projects = _load_fixture_projects()
    nus = projects[0]
    profile = load_default_profile()
    profile.gpa = 4.2
    profile.gpa_scale = 5.0
    profile.language_scores = [
        LanguageScore(
            test_type="IELTS",
            total_score=7.0,
            subscores={"writing": 6.5},
        )
    ]

    result = evaluate_project(profile, nus)
    gpa_check = next(c for c in result.checks if c.dimension == "gpa_requirement")
    assert gpa_check.status == EligibilityStatus.NEEDS_VERIFICATION
    assert "分制不一致保护" in gpa_check.reason
    assert result.overall_status == EligibilityStatus.NEEDS_VERIFICATION


def test_missing_language_and_historical_batch_returns_needs_verification() -> None:
    """历史批次且原文未提及语言要求的项目应返回 NEEDS_VERIFICATION 并保留缺失原因。"""
    projects = _load_fixture_projects()
    lmu = projects[1]
    profile = load_default_profile()

    result = evaluate_project(profile, lmu)
    assert result.overall_status == EligibilityStatus.NEEDS_VERIFICATION
    lang_check = next(c for c in result.checks if c.dimension == "language_requirements")
    assert lang_check.status == EligibilityStatus.NEEDS_VERIFICATION
    assert lang_check.missing_reason is not None and "原文未提及" in lang_check.missing_reason


def test_wrong_college_returns_not_applicable() -> None:
    """岭南学院学生核验仅限计算机学院的项目时应判定 NOT_APPLICABLE。"""
    projects = _load_fixture_projects()
    eth = projects[2]
    profile = load_default_profile()

    result = evaluate_project(profile, eth)
    assert result.overall_status == EligibilityStatus.NOT_APPLICABLE
    cohort_check = next(c for c in result.checks if c.dimension == "eligible_students")
    assert cohort_check.status == EligibilityStatus.NOT_APPLICABLE


def test_what_if_simulation_marks_newly_eligible_project() -> None:
    """What-if 将默认档案调高至 GPA 3.5 + 雅思 6.5（写作 6.0）后，样例 1 应跃迁为新增满足条件。"""
    projects = _load_fixture_projects()
    profile = load_default_profile()

    sim = run_simulation(
        profile,
        WhatIfOverrides(
            gpa=3.5,
            language_test_type="IELTS",
            language_total_score=6.5,
            language_subscores={"writing": 6.0},
        ),
        projects,
    )

    assert "DEMO-SYSU-2026F-01" in sim.newly_eligible_ids
    nus_diff = next(d for d in sim.diffs if d.project_id == "DEMO-SYSU-2026F-01")
    assert nus_diff.before_status == EligibilityStatus.NOT_ELIGIBLE
    assert nus_diff.after_status == EligibilityStatus.ELIGIBLE
    assert nus_diff.newly_eligible is True


def test_timeline_detects_unknown_late_language_and_term_overlap() -> None:
    """排期引擎应识别预计出分晚于截止且补交未知的风险，以及同批项目的学期重叠。"""
    projects = _load_fixture_projects()
    profile = load_default_profile()

    tl = analyze_timeline(profile, projects)
    conflict_types = {c.conflict_type for c in tl.conflicts}
    assert "LATE_LANGUAGE_UNKNOWN" in conflict_types
    assert "TERM_OVERLAP" in conflict_types


def test_evidence_verification_passes_for_fixtures_and_flags_unverified() -> None:
    """预置样例具备完整证据或缺失标注应校验通过；移除证据与缺失说明后应检出 UNVERIFIED。"""
    projects = _load_fixture_projects()
    for proj in projects:
        report = verify_project_evidence(proj)
        assert report.passed is True
        assert report.coverage_ratio == 1.0

    broken = projects[0].model_copy(deep=True)
    broken.evidence.pop("gpa_requirement", None)
    broken.missing_reasons.pop("gpa_requirement", None)
    broken_report = verify_project_evidence(broken)
    assert broken_report.passed is False
    assert broken_report.unverified_count >= 1


# --- Language exam alias recognition ---


def test_cet6_chinese_alias_satisfies_cet6_requirement() -> None:
    """CET-6 要求应能识别“大学英语六级”中文别名成绩。"""
    project = _project_copy(0)
    project.language_requirements = [LanguageOption(test_type="CET-6", min_total=425.0)]
    profile = _eligible_nus_profile()
    profile.language_scores = [LanguageScore(test_type="大学英语六级", total_score=480.0)]

    check = _check(evaluate_project(profile, project), "language_requirements")
    assert check.status == EligibilityStatus.ELIGIBLE
    assert "CET-6" in check.reason


def test_cet6_without_hyphen_matches_cet6_option() -> None:
    """“CET6”与“CET-6”去连字符后应视为同一考试类型。"""
    project = _project_copy(0)
    project.language_requirements = [LanguageOption(test_type="CET6", min_total=425.0)]
    profile = _eligible_nus_profile()
    profile.language_scores = [LanguageScore(test_type="CET-6", total_score=425.0)]

    check = _check(evaluate_project(profile, project), "language_requirements")
    assert check.status == EligibilityStatus.ELIGIBLE


def test_tem4_chinese_alias_satisfies_tem4_requirement() -> None:
    """TEM-4 要求应能识别“专四/英语专业四级”别名。"""
    project = _project_copy(0)
    project.language_requirements = [LanguageOption(test_type="TEM-4", min_total=70.0)]
    profile = _eligible_nus_profile()
    profile.language_scores = [LanguageScore(test_type="专四", total_score=70.0)]

    check = _check(evaluate_project(profile, project), "language_requirements")
    assert check.status == EligibilityStatus.ELIGIBLE


def test_tem4_total_short_returns_not_eligible() -> None:
    """TEM-4 总分不足时应判 NOT_ELIGIBLE，且理由指出总分缺口。"""
    project = _project_copy(0)
    project.language_requirements = [LanguageOption(test_type="TEM-4", min_total=75.0)]
    profile = _eligible_nus_profile()
    profile.language_scores = [LanguageScore(test_type="英语专业四级", total_score=70.0)]

    check = _check(evaluate_project(profile, project), "language_requirements")
    assert check.status == EligibilityStatus.NOT_ELIGIBLE
    assert "总分" in check.reason


def test_duolingo_full_alias_satisfies_requirement() -> None:
    """Duolingo 要求应能识别“多邻国英语测试”别名，且恰好踩线算达标。"""
    project = _project_copy(0)
    project.language_requirements = [LanguageOption(test_type="Duolingo", min_total=120.0)]
    profile = _eligible_nus_profile()
    profile.language_scores = [LanguageScore(test_type="多邻国英语测试", total_score=120.0)]

    check = _check(evaluate_project(profile, project), "language_requirements")
    assert check.status == EligibilityStatus.ELIGIBLE


def test_duolingo_det_acronym_matches_full_option_name() -> None:
    """项目写全称“Duolingo English Test”时，档案中的“DET”缩写也应命中。"""
    project = _project_copy(0)
    project.language_requirements = [
        LanguageOption(test_type="Duolingo English Test", min_total=120.0)
    ]
    profile = _eligible_nus_profile()
    profile.language_scores = [LanguageScore(test_type="DET", total_score=125.0)]

    check = _check(evaluate_project(profile, project), "language_requirements")
    assert check.status == EligibilityStatus.ELIGIBLE


def test_cet4_score_does_not_satisfy_cet6_requirement() -> None:
    """CET-4 不得因别名包含“CET”而误命中 CET-6 要求。"""
    project = _project_copy(0)
    project.language_requirements = [LanguageOption(test_type="CET-6", min_total=425.0)]
    profile = _eligible_nus_profile()
    profile.language_scores = [LanguageScore(test_type="CET-4", total_score=500.0)]

    check = _check(evaluate_project(profile, project), "language_requirements")
    assert check.status == EligibilityStatus.NOT_ELIGIBLE
    assert "未录入 CET-6" in check.reason


def test_toefl_ibt_alias_matches_toefl_requirement() -> None:
    """“托福 iBT”应命中 TOEFL 要求，并继续校验写作小分。"""
    project = _project_copy(0)
    project.language_requirements = [
        LanguageOption(test_type="TOEFL", min_total=90.0, min_subscores={"writing": 22.0})
    ]
    profile = _eligible_nus_profile()
    profile.language_scores = [
        LanguageScore(test_type="托福 iBT", total_score=95.0, subscores={"writing": 23.0})
    ]

    check = _check(evaluate_project(profile, project), "language_requirements")
    assert check.status == EligibilityStatus.ELIGIBLE


# --- Dual major and broad-category routing ---


def test_dual_major_second_major_matches_project() -> None:
    """双专业学生只要任一专业命中项目专业范围即算符合。"""
    project = _project_copy(1)
    profile = load_default_profile()
    profile.major = "计算机科学与技术/金融学"

    check = _check(evaluate_project(profile, project), "eligible_students")
    assert check.status == EligibilityStatus.ELIGIBLE
    assert "双专业" in check.reason


def test_dual_major_without_match_returns_not_applicable() -> None:
    """双专业均不在项目专业范围内时应判 NOT_APPLICABLE。"""
    project = _project_copy(1)
    profile = load_default_profile()
    profile.major = "数学与应用数学/化学"

    check = _check(evaluate_project(profile, project), "eligible_students")
    assert check.status == EligibilityStatus.NOT_APPLICABLE
    assert "双专业/大类" in check.reason


def test_broad_category_student_matches_specific_major() -> None:
    """学生为大类“经济学类”时，应能匹配要求“金融学”的项目。"""
    project = _project_copy(1)
    project.eligible_students.majors = ["金融学"]
    profile = load_default_profile()
    profile.major = "经济学类"

    check = _check(evaluate_project(profile, project), "eligible_students")
    assert check.status == EligibilityStatus.ELIGIBLE


def test_specific_major_student_matches_broad_category_project() -> None:
    """项目要求大类“经济学类”时，具体专业“财政学”应算分流范围内。"""
    project = _project_copy(1)
    project.eligible_students.majors = ["经济学类"]
    profile = load_default_profile()
    profile.major = "财政学"

    check = _check(evaluate_project(profile, project), "eligible_students")
    assert check.status == EligibilityStatus.ELIGIBLE


def test_dual_major_separator_variants_are_supported() -> None:
    """双专业使用中文分号/括号标注时仍应正确拆分并匹配。"""
    project = _project_copy(1)
    profile = load_default_profile()
    profile.major = "金融学；经济学（第二专业）"

    check = _check(evaluate_project(profile, project), "eligible_students")
    assert check.status == EligibilityStatus.ELIGIBLE


# --- Special restriction clauses ---


def test_gender_restriction_returns_needs_verification() -> None:
    """性别限制无法由隐私最小化档案判断，应返回 NEEDS_VERIFICATION。"""
    project = _project_copy(0)
    project.eligible_students.raw_text = "本项目仅限男生申请。"
    profile = _eligible_nus_profile()

    check = _check(evaluate_project(profile, project), "special_restrictions")
    assert check.status == EligibilityStatus.NEEDS_VERIFICATION
    assert "性别限制" in check.reason


def test_political_restriction_returns_needs_verification() -> None:
    """政治面貌限制应提示人工核实，不得直接判为满足。"""
    project = _project_copy(0)
    project.eligible_students.raw_text = "申请者须为中共党员。"
    profile = _eligible_nus_profile()

    check = _check(evaluate_project(profile, project), "special_restrictions")
    assert check.status == EligibilityStatus.NEEDS_VERIFICATION
    assert "政治面貌" in check.reason


def test_second_major_restriction_flags_dual_major_student() -> None:
    """“不接受第二专业”条款遇到双专业档案时应提示人工确认主修归属。"""
    project = _project_copy(0)
    project.eligible_students.raw_text = "本项目不接受第二专业申请。"
    profile = _eligible_nus_profile()
    profile.major = "金融学/计算机科学与技术"

    check = _check(evaluate_project(profile, project), "special_restrictions")
    assert check.status == EligibilityStatus.NEEDS_VERIFICATION
    assert "第二专业" in check.reason


def test_second_major_restriction_passes_single_major_student() -> None:
    """单专业学生遇到“不接受第二专业”条款时不受影响。"""
    project = _project_copy(0)
    project.eligible_students.raw_text = "本项目不接受第二专业申请。"
    profile = _eligible_nus_profile()
    profile.major = "金融学"

    check = _check(evaluate_project(profile, project), "special_restrictions")
    assert check.status == EligibilityStatus.ELIGIBLE


def test_enrollment_year_mismatch_returns_not_applicable() -> None:
    """通知限定 2023 级而档案为 2024 级时应判 NOT_APPLICABLE。"""
    project = _project_copy(0)
    project.eligible_students.raw_text = "本项目仅限2023级本科生申请。"
    profile = _eligible_nus_profile()
    profile.enrollment_year = 2024

    check = _check(evaluate_project(profile, project), "special_restrictions")
    assert check.status == EligibilityStatus.NOT_APPLICABLE
    assert "2023" in check.reason and "2024" in check.reason


def test_enrollment_year_match_passes() -> None:
    """入学年级与通知限定一致时应通过特殊限制检查。"""
    project = _project_copy(0)
    project.eligible_students.raw_text = "本项目仅限2024级本科生申请。"
    profile = _eligible_nus_profile()
    profile.enrollment_year = 2024

    check = _check(evaluate_project(profile, project), "special_restrictions")
    assert check.status == EligibilityStatus.ELIGIBLE


def test_graduating_grade_restriction_returns_not_applicable() -> None:
    """应届毕业生不得申请时，大四档案应判 NOT_APPLICABLE。"""
    project = _project_copy(0)
    project.eligible_students.raw_text = "应届毕业生不得申请本项目。"
    profile = _eligible_nus_profile()
    profile.grade = "大四"

    check = _check(evaluate_project(profile, project), "special_restrictions")
    assert check.status == EligibilityStatus.NOT_APPLICABLE
    assert "毕业" in check.reason


def test_test_mode_restriction_returns_needs_verification() -> None:
    """“不接受拼分”等考试形式限制无法由档案判断，应待人工核实。"""
    project = _project_copy(0)
    project.eligible_students.raw_text = "本项目不接受拼分成绩。"
    profile = _eligible_nus_profile()

    check = _check(evaluate_project(profile, project), "special_restrictions")
    assert check.status == EligibilityStatus.NEEDS_VERIFICATION
    assert "拼分" in check.reason


def test_plain_notice_has_no_special_restriction_false_positive() -> None:
    """预置样例中的“不限学院”“专业优先”等表述不得误判为特殊限制。"""
    profile = load_default_profile()
    for project in _load_fixture_projects():
        check = _check(evaluate_project(profile, project), "special_restrictions")
        assert check.status == EligibilityStatus.ELIGIBLE


# --- Score validity timeline checks ---


def test_score_expired_before_application_deadline_detected() -> None:
    """成绩有效期早于网申截止日时应输出 SCORE_EXPIRED。"""
    project = _project_copy(0)
    profile = _timeline_profile("2026-03-01")

    timeline = analyze_timeline(profile, [project], reference_date=date(2026, 1, 1))
    ids = _conflict_ids(timeline)
    assert any(item.startswith(f"score-expired-{project.project_id}-") for item in ids)
    expired = next(
        c for c in timeline.conflicts if c.conflict_id.startswith("score-expired-")
    )
    assert "报名截止日" in expired.detail


def test_score_expiring_on_deadline_is_tight_but_not_expired() -> None:
    """成绩恰好在网申截止日过期仍可当天使用，但应提示间隔为 0 天的紧边界。"""
    project = _project_copy(0)
    project.language_deadline = None
    project.exchange_period = None
    profile = _timeline_profile("2026-03-25")

    timeline = analyze_timeline(profile, [project], reference_date=date(2026, 1, 1))
    ids = _conflict_ids(timeline)
    assert not any(item.startswith(f"score-expired-{project.project_id}-") for item in ids)
    assert any(item.startswith(f"score-expiring-{project.project_id}-") for item in ids)


def test_score_expired_before_language_deadline_detected() -> None:
    """成绩晚于网申截止但早于语言补交截止时，应指出补交节点过期风险。"""
    project = _project_copy(0)
    profile = _timeline_profile("2026-04-01")

    timeline = analyze_timeline(profile, [project], reference_date=date(2026, 1, 1))
    expired = next(
        c
        for c in timeline.conflicts
        if c.conflict_id.startswith(f"score-expired-{project.project_id}-")
    )
    assert "语言成绩补交截止日" in expired.detail


def test_missing_score_validity_returns_needs_verification() -> None:
    """档案未填写成绩有效期时应输出 MISSING_DATE 并提示人工核实。"""
    project = _project_copy(0)
    profile = _timeline_profile(None)

    timeline = analyze_timeline(profile, [project], reference_date=date(2026, 1, 1))
    assert any(
        conflict.conflict_id.startswith("missing-score-expiry-")
        and conflict.needs_verification is True
        for conflict in timeline.conflicts
    )


def test_score_already_expired_relative_to_reference_date_detected() -> None:
    """成绩有效期早于参考日期时应直接判为已过期。"""
    project = _project_copy(0)
    profile = _timeline_profile("2025-12-31")

    timeline = analyze_timeline(profile, [project], reference_date=date(2026, 1, 1))
    assert any(
        conflict.conflict_id.startswith("score-already-expired-")
        and conflict.conflict_type == "SCORE_EXPIRED"
        for conflict in timeline.conflicts
    )


def test_valid_score_has_no_expiry_conflict() -> None:
    """有效期充足的成绩不应产生过期或临近过期冲突。"""
    project = _project_copy(0)
    profile = _timeline_profile("2027-08-31")

    timeline = analyze_timeline(profile, [project], reference_date=date(2026, 1, 1))
    score_ids = [item for item in _conflict_ids(timeline) if "score-" in item]
    assert score_ids == []


# --- Exchange date legality checks ---


def test_exchange_start_after_end_returns_invalid_period() -> None:
    """交换开始年月晚于结束年月时应输出顺序异常。"""
    project = _project_copy(0)
    project.exchange_period = ExchangePeriod(
        start_ym="2026-12", end_ym="2026-08", raw_text="演示异常区间"
    )
    profile = _timeline_profile()

    timeline = analyze_timeline(profile, [project], reference_date=date(2026, 1, 1))
    conflict = next(
        c
        for c in timeline.conflicts
        if c.conflict_id == f"invalid-exchange-period-{project.project_id}"
    )
    assert "晚于结束" in conflict.detail


def test_malformed_exchange_period_flagged() -> None:
    """交换年月格式不合法时应输出 MISSING_DATE，而不是静默忽略。"""
    project = _project_copy(0)
    project.exchange_period = ExchangePeriod(
        start_ym="2026/08", end_ym="2026-12", raw_text="演示异常格式"
    )
    profile = _timeline_profile()

    timeline = analyze_timeline(profile, [project], reference_date=date(2026, 1, 1))
    conflict = next(
        c
        for c in timeline.conflicts
        if c.conflict_id == f"missing-period-{project.project_id}"
    )
    assert "格式不合法" in conflict.detail


def test_dispatch_before_application_deadline_flagged() -> None:
    """派出开始不晚于网申截止日时应输出日期顺序异常。"""
    project = _project_copy(0)
    project.language_deadline = None
    project.exchange_period = ExchangePeriod(start_ym="2026-03", end_ym="2026-12")
    profile = _timeline_profile()

    timeline = analyze_timeline(profile, [project], reference_date=date(2026, 1, 1))
    assert f"dispatch-before-deadline-{project.project_id}" in _conflict_ids(timeline)


def test_dispatch_before_language_deadline_flagged() -> None:
    """派出开始晚于网申截止但早于语言补交截止时，应单独提示补交冲突。"""
    project = _project_copy(0)
    project.exchange_period = ExchangePeriod(start_ym="2026-04", end_ym="2026-12")
    profile = _timeline_profile()

    timeline = analyze_timeline(profile, [project], reference_date=date(2026, 1, 1))
    ids = _conflict_ids(timeline)
    assert f"dispatch-before-lang-dl-{project.project_id}" in ids
    assert f"dispatch-before-deadline-{project.project_id}" not in ids


def test_language_deadline_before_application_deadline_flagged() -> None:
    """语言补交截止日早于网申截止日时应提示日期顺序异常。"""
    project = _project_copy(0)
    project.language_deadline = "2026-03-01"
    project.exchange_period = ExchangePeriod(start_ym="2026-08", end_ym="2026-12")
    profile = _timeline_profile()

    timeline = analyze_timeline(profile, [project], reference_date=date(2026, 1, 1))
    assert f"deadline-order-{project.project_id}" in _conflict_ids(timeline)


def test_exchange_ended_before_reference_month_flagged() -> None:
    """交换结束年月早于参考月份时应提示项目可能已结束。"""
    project = _project_copy(0)
    project.exchange_period = ExchangePeriod(start_ym="2025-01", end_ym="2025-05")
    profile = _timeline_profile()

    timeline = analyze_timeline(profile, [project], reference_date=date(2026, 1, 1))
    assert f"exchange-ended-{project.project_id}" in _conflict_ids(timeline)


def test_valid_exchange_period_has_no_legality_conflict() -> None:
    """正常交换区间不应产生区间非法、派出顺序或已结束冲突。"""
    project = _project_copy(0)
    profile = _timeline_profile()

    timeline = analyze_timeline(profile, [project], reference_date=date(2026, 1, 1))
    ids = _conflict_ids(timeline)
    assert f"invalid-exchange-period-{project.project_id}" not in ids
    assert f"missing-period-{project.project_id}" not in ids
    assert f"dispatch-before-deadline-{project.project_id}" not in ids
    assert f"dispatch-before-lang-dl-{project.project_id}" not in ids
    assert f"exchange-ended-{project.project_id}" not in ids
    assert f"deadline-order-{project.project_id}" not in ids


# --- Multiple preference timeline comparison ---


def test_close_application_deadlines_between_preferences_flagged() -> None:
    """两个志愿网申截止日相差不超过 7 天时应提示准备时间重叠。"""
    first = _project_copy(0)
    first.project_id = "PREF-A"
    first.application_deadline = "2026-03-10"
    first.language_deadline = None
    first.exchange_period = None

    second = _project_copy(0)
    second.project_id = "PREF-B"
    second.application_deadline = "2026-03-12"
    second.language_deadline = None
    second.exchange_period = None

    timeline = analyze_timeline(
        _timeline_profile(), [first, second], reference_date=date(2026, 1, 1)
    )
    assert "close-app-deadlines-PREF-A-PREF-B" in _conflict_ids(timeline)


def test_close_language_deadlines_between_preferences_flagged() -> None:
    """两个志愿语言补交截止日相差不超过 7 天时应提示补交时间重叠。"""
    first = _project_copy(0)
    first.project_id = "PREF-A"
    first.application_deadline = "2026-02-01"
    first.language_deadline = "2026-04-10"
    first.exchange_period = None

    second = _project_copy(0)
    second.project_id = "PREF-B"
    second.application_deadline = "2026-02-20"
    second.language_deadline = "2026-04-12"
    second.exchange_period = None

    timeline = analyze_timeline(
        _timeline_profile(), [first, second], reference_date=date(2026, 1, 1)
    )
    assert "close-lang-deadlines-PREF-A-PREF-B" in _conflict_ids(timeline)


def test_preference_timeline_order_conflict_detected() -> None:
    """A 志愿派出开始不晚于 B 志愿网申截止时，应提示 B 在时间上不可行。"""
    first = _project_copy(0)
    first.project_id = "PREF-A"
    first.application_deadline = "2026-01-10"
    first.language_deadline = None
    first.exchange_period = ExchangePeriod(start_ym="2026-03", end_ym="2026-06")

    second = _project_copy(0)
    second.project_id = "PREF-B"
    second.application_deadline = "2026-03-15"
    second.language_deadline = None
    second.exchange_period = ExchangePeriod(start_ym="2026-08", end_ym="2026-12")

    timeline = analyze_timeline(
        _timeline_profile(), [first, second], reference_date=date(2026, 1, 1)
    )
    assert "timeline-order-PREF-A-PREF-B" in _conflict_ids(timeline)


def test_adjacent_exchange_periods_do_not_overlap() -> None:
    """前一个项目 8 月结束、后一个项目 9 月开始时不构成学期重叠。"""
    first = _project_copy(0)
    first.project_id = "PREF-A"
    first.application_deadline = "2025-11-01"
    first.language_deadline = None
    first.exchange_period = ExchangePeriod(start_ym="2026-01", end_ym="2026-08")

    second = _project_copy(0)
    second.project_id = "PREF-B"
    second.application_deadline = "2025-11-15"
    second.language_deadline = None
    second.exchange_period = ExchangePeriod(start_ym="2026-09", end_ym="2026-12")

    timeline = analyze_timeline(
        _timeline_profile(), [first, second], reference_date=date(2026, 1, 1)
    )
    assert not any(
        conflict.conflict_type == "TERM_OVERLAP" for conflict in timeline.conflicts
    )


def test_historical_project_excluded_from_pairwise_comparison() -> None:
    """历史批次项目仅作参考，不应参与当期志愿的截止日对比。"""
    historical = _project_copy(1)
    historical.project_id = "PREF-HIST"
    historical.application_deadline = "2026-03-11"
    historical.language_deadline = None
    historical.exchange_period = None

    active = _project_copy(0)
    active.project_id = "PREF-ACT"
    active.application_deadline = "2026-03-10"
    active.language_deadline = None
    active.exchange_period = None

    timeline = analyze_timeline(
        _timeline_profile(), [historical, active], reference_date=date(2026, 1, 1)
    )
    assert not any(
        conflict.conflict_id.startswith("close-app-deadlines-")
        for conflict in timeline.conflicts
    )


# --- What-if alias integration ---


def test_what_if_cet6_alias_creates_canonical_score_and_marks_eligible() -> None:
    """What-if 使用“六级”别名时应生成规范 CET-6 成绩并使项目跃迁为满足。"""
    project = _project_copy(0)
    project.language_requirements = [LanguageOption(test_type="CET-6", min_total=425.0)]
    profile = load_default_profile()
    profile.gpa = 3.6
    profile.language_scores = []

    simulation = run_simulation(
        profile,
        WhatIfOverrides(language_test_type="六级", language_total_score=480.0),
        [project],
    )

    assert any(
        score.test_type == "CET-6" for score in simulation.simulated_profile.language_scores
    )
    assert project.project_id in simulation.newly_eligible_ids


def test_jlpt_chinese_alias_satisfies_jlpt_requirement() -> None:
    """JLPT 要求应能识别“日语能力考”中文别名成绩。"""
    project = _project_copy(0)
    project.language_requirements = [LanguageOption(test_type="JLPT", min_total=100.0)]
    profile = _eligible_nus_profile()
    profile.language_scores = [LanguageScore(test_type="日语能力考", total_score=120.0)]

    check = _check(evaluate_project(profile, project), "language_requirements")
    assert check.status == EligibilityStatus.ELIGIBLE
    assert "JLPT" in check.reason


def test_topik_chinese_alias_satisfies_topik_requirement() -> None:
    """TOPIK 要求应能识别“韩语能力考/韩国语能力考试”中文别名成绩。"""
    project = _project_copy(0)
    project.language_requirements = [LanguageOption(test_type="TOPIK", min_total=5.0)]
    profile = _eligible_nus_profile()
    profile.language_scores = [LanguageScore(test_type="韩语能力考", total_score=6.0)]

    check = _check(evaluate_project(profile, project), "language_requirements")
    assert check.status == EligibilityStatus.ELIGIBLE
    assert "TOPIK" in check.reason


def test_jlpt_and_topik_do_not_cross_match() -> None:
    """JLPT 与 TOPIK 别名必须彼此隔离，也不得误命中其他证书。"""
    jlpt_project = _project_copy(0)
    jlpt_project.language_requirements = [LanguageOption(test_type="JLPT", min_total=100.0)]
    profile = _eligible_nus_profile()
    profile.language_scores = [LanguageScore(test_type="韩语能力考", total_score=6.0)]

    jlpt_check = _check(evaluate_project(profile, jlpt_project), "language_requirements")
    assert jlpt_check.status == EligibilityStatus.NOT_ELIGIBLE
    assert "未录入 JLPT" in jlpt_check.reason

    topik_project = _project_copy(0)
    topik_project.language_requirements = [LanguageOption(test_type="TOPIK", min_total=5.0)]
    profile.language_scores = [LanguageScore(test_type="日语能力考", total_score=120.0)]

    topik_check = _check(evaluate_project(profile, topik_project), "language_requirements")
    assert topik_check.status == EligibilityStatus.NOT_ELIGIBLE
    assert "未录入 TOPIK" in topik_check.reason


def test_test_mode_restriction_in_language_raw_text_returns_needs_verification() -> None:
    """“不接受家考/不接受拼分”写在 language_requirements[].raw_text 中时也应触发待核实。"""
    project = _project_copy(0)
    project.language_requirements = [
        LanguageOption(
            test_type="TOEFL",
            min_total=90.0,
            raw_text="托福 iBT 总分不低于 90，不接受家考与拼分成绩。",
        )
    ]
    profile = _eligible_nus_profile()
    profile.language_scores = [LanguageScore(test_type="TOEFL", total_score=98.0)]

    result = evaluate_project(profile, project)
    check = _check(result, "special_restrictions")
    assert check.status == EligibilityStatus.NEEDS_VERIFICATION
    assert "考试形式或拼分限制" in check.reason
    assert result.overall_status == EligibilityStatus.NEEDS_VERIFICATION


def test_jlpt_level_comparison_n1_gt_n2_gt_n3_and_what_if_simulation() -> None:
    """JLPT 采用 N1 > N2 > N3 > N4 > N5 等级序：N1 满足 N2，N3 不满足 N2，What-if 可模拟升档。"""
    project = _project_copy(0)
    project.language_requirements = [
        LanguageOption(test_type="JLPT", min_level="N2", raw_text="日语能力考 N2 及以上")
    ]
    profile = _eligible_nus_profile()

    # N1 >= N2 -> ELIGIBLE
    profile.language_scores = [LanguageScore(test_type="JLPT", level="N1")]
    ok_check = _check(evaluate_project(profile, project), "language_requirements")
    assert ok_check.status == EligibilityStatus.ELIGIBLE
    assert "N1 ≥ N2" in ok_check.reason

    # N3 < N2 -> NOT_ELIGIBLE
    profile.language_scores = [LanguageScore(test_type="JLPT", level="N3")]
    fail_check = _check(evaluate_project(profile, project), "language_requirements")
    assert fail_check.status == EligibilityStatus.NOT_ELIGIBLE
    assert "N3 低于最低要求 N2" in fail_check.reason

    # Missing level -> NEEDS_VERIFICATION
    profile.language_scores = [LanguageScore(test_type="JLPT", level=None, total_score=None)]
    miss_check = _check(evaluate_project(profile, project), "language_requirements")
    assert miss_check.status == EligibilityStatus.NEEDS_VERIFICATION

    # What-if: upgrade from N3 to N1 -> newly eligible
    profile.language_scores = [LanguageScore(test_type="JLPT", level="N3")]
    sim = run_simulation(
        profile,
        WhatIfOverrides(language_test_type="JLPT", language_level="N1"),
        [project],
    )
    assert project.project_id in sim.newly_eligible_ids
    assert sim.simulated_profile.language_scores[0].level == "N1"


def test_topik_level_comparison_matches_level_and_legacy_numeric_requirement() -> None:
    """TOPIK 6级 > 5级 > 4级，且兼容旧版 min_total=5.0 写法。"""
    project = _project_copy(0)
    project.language_requirements = [LanguageOption(test_type="TOPIK", min_total=5.0)]
    profile = _eligible_nus_profile()

    profile.language_scores = [LanguageScore(test_type="TOPIK", level="6级")]
    ok_check = _check(evaluate_project(profile, project), "language_requirements")
    assert ok_check.status == EligibilityStatus.ELIGIBLE
    assert "6级 ≥ 5级" in ok_check.reason

    profile.language_scores = [LanguageScore(test_type="TOPIK", level="4级")]
    fail_check = _check(evaluate_project(profile, project), "language_requirements")
    assert fail_check.status == EligibilityStatus.NOT_ELIGIBLE
    assert "4级 低于最低要求 5级" in fail_check.reason


def test_cohort_grade_matching_maps_enrollment_year_to_20xx_ji() -> None:
    """项目 grades 写 ['2024级'] 时，2024 入学的大二学生应匹配成功，2023级项目仍为不适用。"""
    project_2024 = _project_copy(0)
    assert project_2024.eligible_students is not None
    project_2024.eligible_students.grades = ["2024级"]

    profile = _eligible_nus_profile()
    profile.enrollment_year = 2024
    profile.grade = "大二"

    ok_check = _check(evaluate_project(profile, project_2024), "eligible_students")
    assert ok_check.status == EligibilityStatus.ELIGIBLE

    project_2023 = _project_copy(0)
    assert project_2023.eligible_students is not None
    project_2023.eligible_students.grades = ["2023级"]
    na_check = _check(evaluate_project(profile, project_2023), "eligible_students")
    assert na_check.status == EligibilityStatus.NOT_APPLICABLE
    assert "2024级（大二）" in na_check.reason


# --- SYSU college alias normalization & cross-college isolation (U02-01) ---


def test_college_alias_tourism_management_matches_tourism_school() -> None:
    """填入「旅游管理学院 / 中大旅游学院 / 旅游系 / 旅院」应准确匹配「旅游学院」。"""
    project = _project_copy(0)
    assert project.eligible_students is not None
    project.eligible_students.all_colleges = False
    project.eligible_students.colleges = ["旅游学院"]
    project.eligible_students.majors = []
    project.eligible_students.grades = ["大二", "大三"]

    for alias in ("旅游管理学院", "中大旅游学院", "中山大学旅游管理学院", "旅游系", "旅院"):
        profile = _eligible_nus_profile()
        profile.college = alias
        check = _check(evaluate_project(profile, project), "eligible_students")
        assert check.status == EligibilityStatus.ELIGIBLE, f"alias {alias} should match 旅游学院"
        assert "已归一为「旅游学院」" in check.reason


def test_college_alias_lingnan_and_other_sysu_colleges() -> None:
    """「岭院 / 中山大学岭南学院 / 岭南(大学)学院」匹配岭南学院，「管院」「计院/数据科学与计算机学院」正常归一。"""
    ln_project = _project_copy(0)
    assert ln_project.eligible_students is not None
    ln_project.eligible_students.all_colleges = False
    ln_project.eligible_students.colleges = ["岭南学院"]
    ln_project.eligible_students.majors = []

    for alias in ("岭院", "中山大学岭南学院", "岭南(大学)学院", "岭南（大学）学院"):
        profile = _eligible_nus_profile()
        profile.college = alias
        check = _check(evaluate_project(profile, ln_project), "eligible_students")
        assert check.status == EligibilityStatus.ELIGIBLE, f"alias {alias} should match 岭南学院"

    cs_project = _project_copy(0)
    assert cs_project.eligible_students is not None
    cs_project.eligible_students.all_colleges = False
    cs_project.eligible_students.colleges = ["计算机学院"]
    cs_project.eligible_students.majors = []

    for alias in ("计院", "数据科学与计算机学院", "中山大学计算机学院"):
        profile = _eligible_nus_profile()
        profile.college = alias
        check = _check(evaluate_project(profile, cs_project), "eligible_students")
        assert check.status == EligibilityStatus.ELIGIBLE, f"alias {alias} should match 计算机学院"

    mgmt_project = _project_copy(0)
    assert mgmt_project.eligible_students is not None
    mgmt_project.eligible_students.all_colleges = False
    mgmt_project.eligible_students.colleges = ["管理学院"]
    mgmt_project.eligible_students.majors = []
    profile = _eligible_nus_profile()
    profile.college = "管院"
    assert _check(evaluate_project(profile, mgmt_project), "eligible_students").status == EligibilityStatus.ELIGIBLE


def test_college_alias_cross_college_isolation() -> None:
    """跨学院严格隔离：管理学院绝不可误匹配旅游学院/旅游管理学院，旅游管理学院也不可匹配岭南学院。"""
    tourism_project = _project_copy(0)
    assert tourism_project.eligible_students is not None
    tourism_project.eligible_students.all_colleges = False
    tourism_project.eligible_students.colleges = ["旅游学院"]
    tourism_project.eligible_students.majors = []

    # 管理学院 vs 旅游学院 -> NOT_APPLICABLE
    profile_mgmt = _eligible_nus_profile()
    profile_mgmt.college = "管理学院"
    assert _check(evaluate_project(profile_mgmt, tourism_project), "eligible_students").status == EligibilityStatus.NOT_APPLICABLE

    # Even if a notice writes 旅游管理学院, 管理学院 must still be strictly isolated (no loose substring leak)
    tourism_alias_project = tourism_project.model_copy(deep=True)
    assert tourism_alias_project.eligible_students is not None
    tourism_alias_project.eligible_students.colleges = ["旅游管理学院"]
    assert _check(evaluate_project(profile_mgmt, tourism_alias_project), "eligible_students").status == EligibilityStatus.NOT_APPLICABLE

    # 旅游管理学院 vs 岭南学院 -> NOT_APPLICABLE
    ln_project = _project_copy(0)
    assert ln_project.eligible_students is not None
    ln_project.eligible_students.all_colleges = False
    ln_project.eligible_students.colleges = ["岭南学院"]
    ln_project.eligible_students.majors = []

    profile_tourism = _eligible_nus_profile()
    profile_tourism.college = "旅游管理学院"
    res = evaluate_project(profile_tourism, ln_project)
    assert _check(res, "eligible_students").status == EligibilityStatus.NOT_APPLICABLE
    assert res.overall_status == EligibilityStatus.NOT_APPLICABLE


# --- What-if full four-skill subscore transitions (U01-01) ---


def test_what_if_ielts_listening_reading_speaking_subscores_unlock_eligibility() -> None:
    """What-if 调整雅思听力/阅读/口语单项小分时应能消除小分缺口并触发 ELIGIBLE 跃迁。"""
    project = _project_copy(0)
    project.language_requirements = [
        LanguageOption(
            test_type="IELTS",
            min_total=6.5,
            min_subscores={"listening": 6.0, "reading": 6.0, "writing": 6.0, "speaking": 6.0},
        )
    ]
    profile = _eligible_nus_profile()
    profile.language_scores = [
        LanguageScore(
            test_type="IELTS",
            total_score=6.5,
            subscores={"listening": 5.5, "reading": 5.5, "writing": 6.0, "speaking": 5.5},
            score_valid_until="2027-08-31",
        )
    ]

    # Baseline fails on listening, reading, speaking
    base_res = evaluate_project(profile, project)
    assert base_res.overall_status == EligibilityStatus.NOT_ELIGIBLE

    # Raising only listening + reading leaves speaking short -> still NOT_ELIGIBLE
    partial_sim = run_simulation(
        profile,
        WhatIfOverrides(
            language_test_type="IELTS",
            language_total_score=6.5,
            language_subscores={"listening": 6.5, "reading": 6.5},
        ),
        [project],
    )
    assert project.project_id not in partial_sim.newly_eligible_ids
    assert partial_sim.diffs[0].after_status == EligibilityStatus.NOT_ELIGIBLE
    # Untouched writing & speaking subscores remain preserved
    sim_subs = partial_sim.simulated_profile.language_scores[0].subscores
    assert sim_subs["writing"] == 6.0
    assert sim_subs["speaking"] == 5.5

    # Raising all three deficient subscores (listening, reading, speaking) -> unlocks ELIGIBLE
    full_sim = run_simulation(
        profile,
        WhatIfOverrides(
            language_test_type="IELTS",
            language_total_score=6.5,
            language_subscores={"listening": 6.5, "reading": 6.0, "speaking": 6.0},
        ),
        [project],
    )
    assert project.project_id in full_sim.newly_eligible_ids
    assert full_sim.diffs[0].after_status == EligibilityStatus.ELIGIBLE


def test_what_if_toefl_all_four_subscores_unlock_eligibility() -> None:
    """What-if 调整托福听/读/写/说四项小分应正确触发状态跃迁。"""
    project = _project_copy(0)
    project.language_requirements = [
        LanguageOption(
            test_type="TOEFL",
            min_total=90.0,
            min_subscores={"listening": 22.0, "reading": 22.0, "writing": 22.0, "speaking": 22.0},
        )
    ]
    profile = _eligible_nus_profile()
    profile.language_scores = [
        LanguageScore(
            test_type="TOEFL",
            total_score=92.0,
            subscores={"listening": 20.0, "reading": 25.0, "writing": 24.0, "speaking": 19.0},
            score_valid_until="2027-08-31",
        )
    ]

    sim = run_simulation(
        profile,
        WhatIfOverrides(
            language_test_type="TOEFL",
            language_total_score=96.0,
            language_subscores={"listening": 23.0, "reading": 25.0, "writing": 24.0, "speaking": 22.0},
        ),
        [project],
    )
    assert project.project_id in sim.newly_eligible_ids
    assert sim.diffs[0].after_status == EligibilityStatus.ELIGIBLE


