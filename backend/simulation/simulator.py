"""Deterministic What-if simulation comparing baseline and hypothetical profiles."""

from __future__ import annotations

from backend.rules import evaluate_projects
from backend.rules.engine import canonical_test_type
from backend.schemas import (
    EligibilityStatus,
    LanguageScore,
    ProjectRecord,
    SimulateResponse,
    SimulationProjectDiff,
    StudentProfile,
    WhatIfOverrides,
)
from backend.timeline import analyze_timeline


def apply_overrides(profile: StudentProfile, overrides: WhatIfOverrides) -> StudentProfile:
    """Return a deep-copied StudentProfile with hypothetical What-if adjustments applied."""
    sim = profile.model_copy(deep=True)

    if overrides.gpa is not None:
        sim.gpa = overrides.gpa
    if overrides.gpa_scale is not None:
        sim.gpa_scale = overrides.gpa_scale
    if overrides.expected_exam_date is not None:
        sim.expected_exam_date = overrides.expected_exam_date or None
    if overrides.expected_score_release_date is not None:
        sim.expected_score_release_date = overrides.expected_score_release_date or None

    if (
        overrides.language_total_score is not None
        or overrides.language_level is not None
        or overrides.language_subscores is not None
    ):
        target_type = (overrides.language_test_type or "IELTS").strip()
        target_family = canonical_test_type(target_type)
        existing = next(
            (
                s
                for s in sim.language_scores
                if (
                    canonical_test_type(s.test_type) == target_family
                    if target_family is not None
                    else s.test_type.strip().upper() == target_type.upper()
                )
            ),
            None,
        )
        if existing is None:
            existing = LanguageScore(
                test_type=target_family or target_type.upper(),
                total_score=overrides.language_total_score,
                level=overrides.language_level,
                subscores=dict(overrides.language_subscores or {}),
                is_estimated=True,
            )
            sim.language_scores.append(existing)
        else:
            if overrides.language_total_score is not None:
                existing.total_score = overrides.language_total_score
            if overrides.language_level is not None:
                existing.level = overrides.language_level
            if overrides.language_subscores:
                merged = dict(existing.subscores)
                for key, val in overrides.language_subscores.items():
                    merged[key] = val
                existing.subscores = merged
            existing.is_estimated = True

    return sim


def run_simulation(
    base_profile: StudentProfile,
    overrides: WhatIfOverrides,
    projects: list[ProjectRecord],
) -> SimulateResponse:
    """Run deterministic before/after eligibility and timeline comparison."""
    simulated_profile = apply_overrides(base_profile, overrides)
    before_eval = evaluate_projects(base_profile, projects)
    after_eval = evaluate_projects(simulated_profile, projects)
    timeline_after = analyze_timeline(simulated_profile, projects)

    before_map = {r.project_id: r for r in before_eval.results}
    diffs: list[SimulationProjectDiff] = []
    newly_eligible_ids: list[str] = []

    for after_res in after_eval.results:
        before_res = before_map[after_res.project_id]
        newly_eligible = (
            before_res.overall_status != EligibilityStatus.ELIGIBLE
            and after_res.overall_status == EligibilityStatus.ELIGIBLE
        )
        if newly_eligible:
            newly_eligible_ids.append(after_res.project_id)

        resolved_gaps = [g for g in before_res.gaps if g not in after_res.gaps]
        diffs.append(
            SimulationProjectDiff(
                project_id=after_res.project_id,
                university=after_res.university,
                before_status=before_res.overall_status,
                after_status=after_res.overall_status,
                newly_eligible=newly_eligible,
                status_changed=(before_res.overall_status != after_res.overall_status),
                resolved_gaps=resolved_gaps,
                remaining_gaps=after_res.gaps,
                after_result=after_res,
            )
        )

    return SimulateResponse(
        simulated_profile=simulated_profile,
        diffs=diffs,
        newly_eligible_ids=newly_eligible_ids,
        before_summary_counts=before_eval.summary_counts,
        after_summary_counts=after_eval.summary_counts,
        timeline_after=timeline_after,
    )
