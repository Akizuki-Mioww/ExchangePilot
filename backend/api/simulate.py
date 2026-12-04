"""What-if scenario simulation route (simulate_conditions)."""

from __future__ import annotations

from fastapi import APIRouter

from backend.api.deps import load_target_projects
from backend.schemas import SimulateRequest, SimulateResponse
from backend.simulation import run_simulation

router = APIRouter(prefix="/api", tags=["simulate"])


@router.post("/simulate", response_model=SimulateResponse)
def simulate_conditions(payload: SimulateRequest) -> SimulateResponse:
    """Re-run deterministic eligibility & timeline checks with hypothetical overrides."""
    projects = load_target_projects(
        project_ids=payload.project_ids,
        session_projects=payload.session_projects,
    )
    return run_simulation(payload.base_profile, payload.overrides, projects)
