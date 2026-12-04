"""Timeline scheduling and date conflict detection route (check_timeline)."""

from __future__ import annotations

from fastapi import APIRouter

from backend.api.deps import load_target_projects
from backend.schemas import CheckTimelineRequest, CheckTimelineResponse
from backend.timeline import analyze_timeline

router = APIRouter(prefix="/api", tags=["timeline"])


@router.post("/check-timeline", response_model=CheckTimelineResponse)
def check_timeline(payload: CheckTimelineRequest) -> CheckTimelineResponse:
    """Detect score release risks, late-language uncertainties, and term overlaps."""
    projects = load_target_projects(
        project_ids=payload.project_ids,
        session_projects=payload.session_projects,
    )
    return analyze_timeline(payload.profile, projects)
