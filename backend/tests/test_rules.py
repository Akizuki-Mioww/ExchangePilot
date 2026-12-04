"""Deterministic unit tests for eligibility rules, timeline conflicts, simulation, and evidence."""

from __future__ import annotations

import json

from backend.ai.evidence import verify_project_evidence
from backend.config import FIXTURES_DIR
from backend.database.seed import load_default_profile
from backend.rules import evaluate_project
from backend.schemas import (
    EligibilityStatus,
    LanguageScore,
    ProjectRecord,
    WhatIfOverrides,
)
from backend.simulation import run_simulation
from backend.timeline import analyze_timeline


def _load_fixture_projects() -> list[ProjectRecord]:
    raw = json.loads((FIXTURES_DIR / "sample_projects.json").read_text(encoding="utf-8"))
    return [ProjectRecord.model_validate(item) for item in raw]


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
