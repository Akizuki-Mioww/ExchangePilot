"""Deterministic hard-requirement eligibility check route (check_eligibility)."""

from __future__ import annotations

from fastapi import APIRouter

from backend.api.deps import load_target_projects
from backend.rules import evaluate_projects
from backend.schemas import CheckEligibilityRequest, CheckEligibilityResponse

router = APIRouter(prefix="/api", tags=["evaluate"])


@router.post("/check-eligibility", response_model=CheckEligibilityResponse)
def check_eligibility(payload: CheckEligibilityRequest) -> CheckEligibilityResponse:
    """Execute deterministic four-state eligibility evaluation with field-level evidence."""
    projects = load_target_projects(
        project_ids=payload.project_ids,
        session_projects=payload.session_projects,
    )
    return evaluate_projects(payload.profile, projects)
