"""End-to-end integration tests over all 20 human-verified real exchange projects in data/verified/."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from backend.ai.evidence import verify_project_evidence
from backend.ai.planner import generate_application_plan
from backend.rules import evaluate_projects
from backend.schemas import (
    EligibilityStatus,
    LanguageScore,
    ProjectRecord,
    StudentProfile,
    TriState,
    VerificationStatus,
    WhatIfOverrides,
)
from backend.simulation import run_simulation
from backend.timeline import analyze_timeline

VERIFIED_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "verified"


def _load_all_20_verified_projects() -> list[ProjectRecord]:
    paths = sorted(
        p for p in VERIFIED_DIR.glob("*.json") if p.name != "eval_manifest.json"
    )
    return [ProjectRecord.model_validate(json.loads(p.read_text(encoding="utf-8"))) for p in paths]


def test_verified_dataset_inventory_schema_and_100_percent_evidence_coverage() -> None:
    projects = _load_all_20_verified_projects()
    assert len(projects) == 20

    ids = [p.project_id for p in projects]
    assert len(set(ids)) == 20

    lingnan_count = sum(1 for p in projects if p.project_id.startswith("SYSU-LN-"))
    tourism_count = sum(1 for p in projects if p.project_id.startswith("SYSU-TOURISM-"))
    assert lingnan_count == 12
    assert tourism_count == 8

    for proj in projects:
        assert proj.verification_status == VerificationStatus.VERIFIED
        assert proj.is_demo_fixture is False
        assert proj.is_session_only is False
        ev_report = verify_project_evidence(proj)
        assert ev_report.passed is True, f"{proj.project_id} failed evidence check: {ev_report.summary}"
        assert ev_report.unverified_count == 0


def test_dual_profiles_full_verified_eligibility_and_cohort_mapping() -> None:
    projects = _load_all_20_verified_projects()

    # 1. Lingnan 2024级 finance student -> matches 2026F Lingnan (2024级), NOT 2024F (2022级) / 2025F (2023级) / Tourism
    lingnan_2024 = StudentProfile(
        college="岭南学院",
        major="金融学",
        enrollment_year=2024,
        grade="大二",
        gpa=3.6,
        gpa_scale=4.0,
        language_scores=[
            LanguageScore(
                test_type="IELTS",
                total_score=6.5,
                subscores={"listening": 6.5, "reading": 6.5, "writing": 6.0, "speaking": 6.0},
                score_valid_until="2027-08-31",
            )
        ],
        target_term="2026秋",
        preferred_regions=["欧洲", "美国"],
    )
    ln_eval = evaluate_projects(lingnan_2024, projects)
    ln_by_id = {r.project_id: r for r in ln_eval.results}

    # All 8 Tourism projects must be NOT_APPLICABLE for Lingnan student
    for p in projects:
        if p.project_id.startswith("SYSU-TOURISM-"):
            assert ln_by_id[p.project_id].overall_status == EligibilityStatus.NOT_APPLICABLE

    # 2024F (2022级) & 2025F (2023级) Lingnan batches must be NOT_APPLICABLE for 2024级 student
    assert ln_by_id["SYSU-LN-2024F-CBS"].overall_status == EligibilityStatus.NOT_APPLICABLE
    assert ln_by_id["SYSU-LN-2025F-SPRINGFIELD"].overall_status == EligibilityStatus.NOT_APPLICABLE

    # 2026F Lingnan batches target 2024级 -> cohort matches, NEEDS_VERIFICATION (qualitative GPA / missing language / conflict)
    assert ln_by_id["SYSU-LN-2026F-KPS"].overall_status == EligibilityStatus.NEEDS_VERIFICATION
    assert ln_by_id["SYSU-LN-2026F-SPRINGFIELD"].overall_status == EligibilityStatus.NEEDS_VERIFICATION

    # 2. Tourism 2024级 student -> rejects all 12 Lingnan projects, evaluates all 8 Tourism projects
    tourism_2024 = StudentProfile(
        college="旅游学院",
        major="旅游管理",
        enrollment_year=2024,
        grade="大二",
        gpa=3.5,
        gpa_scale=4.0,
        language_scores=[
            LanguageScore(
                test_type="IELTS",
                total_score=6.0,
                subscores={"listening": 6.0, "reading": 6.0, "writing": 6.0, "speaking": 6.0},
                score_valid_until="2027-10-31",
            )
        ],
        target_term="2027春",
        preferred_regions=["欧洲", "日本", "港澳台"],
    )
    tm_eval = evaluate_projects(tourism_2024, projects)
    tm_by_id = {r.project_id: r for r in tm_eval.results}

    for p in projects:
        if p.project_id.startswith("SYSU-LN-"):
            assert tm_by_id[p.project_id].overall_status == EligibilityStatus.NOT_APPLICABLE

    # MCI 2027S requires IELTS Academic 5.5 (all skills 5.5) -> IELTS 6.0 all 6.0 passes language dimension
    mci_checks = {c.dimension: c for c in tm_by_id["SYSU-TOURISM-2027S-MCI"].checks}
    assert mci_checks["language_requirements"].status == EligibilityStatus.ELIGIBLE

    # UTM 2026F accepts IELTS Overall 6.0 OR CET-6 430 OR TOEFL iBT 80 -> IELTS 6.0 passes language dimension
    utm_checks = {c.dimension: c for c in tm_by_id["SYSU-TOURISM-2026F-UTM"].checks}
    assert utm_checks["language_requirements"].status == EligibilityStatus.ELIGIBLE


def test_verified_representative_cases_springfield_conflict_cbs_qualitative_and_mci_multilang() -> None:
    projects = _load_all_20_verified_projects()
    by_id = {p.project_id: p for p in projects}

    # Case 1: SYSU-LN-2025F-SPRINGFIELD cross-notice deadline conflict preserved
    springfield = by_id["SYSU-LN-2025F-SPRINGFIELD"]
    assert springfield.application_deadline is None
    assert springfield.conflict_note is not None
    dl_evs = springfield.evidence.get("application_deadline", [])
    assert len(dl_evs) == 2
    assert all(ev.conflict_flag is True for ev in dl_evs)
    assert any("3月14日" in (ev.quote or "") for ev in dl_evs)
    assert any("4月3日" in (ev.quote or "") for ev in dl_evs)

    ln_2023 = StudentProfile(
        college="岭南学院",
        major="经济学",
        enrollment_year=2023,
        grade="大三",
        gpa=3.7,
        gpa_scale=4.0,
        language_scores=[LanguageScore(test_type="IELTS", total_score=7.0)],
        target_term="2025秋",
    )
    sf_res = evaluate_projects(ln_2023, [springfield]).results[0]
    assert sf_res.overall_status == EligibilityStatus.NEEDS_VERIFICATION
    assert sf_res.conflict_note == springfield.conflict_note

    # Case 2: SYSU-LN-2024F-CBS qualitative GPA + missing language -> NEEDS_VERIFICATION for 2022级 Lingnan student
    cbs = by_id["SYSU-LN-2024F-CBS"]
    assert cbs.gpa_requirement is not None and cbs.gpa_requirement.min_gpa is None
    assert cbs.language_requirements is None
    assert cbs.is_historical_batch == TriState.YES

    ln_2022 = StudentProfile(
        college="岭南学院",
        major="国际商务",
        enrollment_year=2022,
        grade="大四",
        gpa=3.8,
        gpa_scale=4.0,
        language_scores=[LanguageScore(test_type="TOEFL", total_score=100.0)],
        target_term="2024秋",
    )
    cbs_res = evaluate_projects(ln_2022, [cbs]).results[0]
    assert cbs_res.overall_status == EligibilityStatus.NEEDS_VERIFICATION
    cbs_checks = {c.dimension: c for c in cbs_res.checks}
    assert cbs_checks["eligible_students"].status == EligibilityStatus.ELIGIBLE
    assert cbs_checks["gpa_requirement"].status == EligibilityStatus.NEEDS_VERIFICATION
    assert cbs_checks["language_requirements"].status == EligibilityStatus.NEEDS_VERIFICATION

    # Case 3: Multi-language OR alternatives on real Tourism projects (MCI TOEFL iBT 75 & UTM CET-6 430)
    mci_2027s = by_id["SYSU-TOURISM-2027S-MCI"]
    utm_2026f = by_id["SYSU-TOURISM-2026F-UTM"]
    rikkyo_2027s = by_id["SYSU-TOURISM-2027S-RIKKYO"]
    assert rikkyo_2027s.conflict_note is not None and "Nomination" in rikkyo_2027s.conflict_note

    tourism_multi = StudentProfile(
        college="旅游学院",
        major="酒店管理",
        enrollment_year=2024,
        grade="大二",
        gpa=3.4,
        gpa_scale=4.0,
        language_scores=[
            LanguageScore(test_type="CET-6", total_score=460.0),
            LanguageScore(test_type="TOEFL", total_score=82.0),
        ],
        target_term="2027春",
    )
    multi_eval = {r.project_id: r for r in evaluate_projects(tourism_multi, [mci_2027s, utm_2026f]).results}
    assert {c.dimension: c.status for c in multi_eval["SYSU-TOURISM-2027S-MCI"].checks}["language_requirements"] == EligibilityStatus.ELIGIBLE
    assert {c.dimension: c.status for c in multi_eval["SYSU-TOURISM-2026F-UTM"].checks}["language_requirements"] == EligibilityStatus.ELIGIBLE


def test_verified_timeline_conflicts_what_if_simulation_and_offline_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    projects = _load_all_20_verified_projects()

    # Tourism student initially below MCI (IELTS 5.5) and UTM (IELTS 6.0) thresholds, with late score release
    tourism_under = StudentProfile(
        college="旅游学院",
        major="旅游管理",
        enrollment_year=2024,
        grade="大二",
        gpa=3.4,
        gpa_scale=4.0,
        language_scores=[
            LanguageScore(
                test_type="IELTS",
                total_score=5.0,
                subscores={"listening": 5.0, "reading": 5.0, "writing": 5.0, "speaking": 5.0},
                score_valid_until="2027-10-31",
            )
        ],
        expected_exam_date="2026-10-12",
        expected_score_release_date="2026-10-20",
        target_term="2027春",
        preferred_regions=["欧洲", "日本"],
    )

    # 1. Timeline conflict detection over all 20 real verified projects (fixed reference_date for stability)
    tl_resp = analyze_timeline(tourism_under, projects, reference_date=date(2026, 9, 1))
    conflict_types = {c.conflict_type for c in tl_resp.conflicts}
    assert "TERM_OVERLAP" in conflict_types  # e.g. 2027春 MCI (2027-03~06) & Rikkyo (2027-03~07)
    assert "LATE_LANGUAGE_UNKNOWN" in conflict_types  # 2026-10-20 > 2026-10-07/11 with allow_late_language="未知"

    # 2. Real What-if simulation: raise IELTS 5.0 -> 6.0 (all subscores 6.0)
    sim_resp = run_simulation(
        base_profile=tourism_under,
        overrides=WhatIfOverrides(
            language_test_type="IELTS",
            language_total_score=6.0,
            language_subscores={"listening": 6.0, "reading": 6.0, "writing": 6.0, "speaking": 6.0},
            expected_score_release_date="2026-09-20",
        ),
        projects=projects,
    )
    diffs_by_id = {d.project_id: d for d in sim_resp.diffs}

    # Both real MCI 2027S and UTM 2026F resolve their IELTS score gaps via What-if,
    # while faithfully preserving their real "已截止" batch status in remaining_gaps!
    mci_diff = diffs_by_id["SYSU-TOURISM-2027S-MCI"]
    assert mci_diff.before_status == EligibilityStatus.NOT_ELIGIBLE
    assert any("IELTS" in g for g in mci_diff.resolved_gaps)
    assert {c.dimension: c.status for c in mci_diff.after_result.checks}["language_requirements"] == EligibilityStatus.ELIGIBLE
    assert any("已截止" in g for g in mci_diff.remaining_gaps)

    utm_diff = diffs_by_id["SYSU-TOURISM-2026F-UTM"]
    assert utm_diff.before_status == EligibilityStatus.NOT_ELIGIBLE
    assert any("IELTS" in g for g in utm_diff.resolved_gaps)
    assert {c.dimension: c.status for c in utm_diff.after_result.checks}["language_requirements"] == EligibilityStatus.ELIGIBLE
    assert any("已截止" in g for g in utm_diff.remaining_gaps)

    # 3. Full offline 3-column personalized plan over all 20 verified projects
    plan_resp = generate_application_plan(profile=tourism_under, projects=projects)
    assert plan_resp.mode == "RULE_BASED_NO_KEY"
    assert len(plan_resp.source_facts) >= 20
    assert len(plan_resp.items_to_verify) > 0
    assert any(it.item_id == "tpl-inf-personalized-combo" for it in plan_resp.ai_inferences)
