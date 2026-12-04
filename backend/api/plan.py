"""Three-column application planning route (generate_plan)."""

from __future__ import annotations

from fastapi import APIRouter, Request

from backend.ai import generate_application_plan
from backend.api.deps import load_target_projects
from backend.schemas import GeneratePlanRequest, GeneratePlanResponse

router = APIRouter(prefix="/api", tags=["plan"])


@router.post("/generate-plan", response_model=GeneratePlanResponse)
def generate_plan(payload: GeneratePlanRequest, request: Request) -> GeneratePlanResponse:
    """Return a three-column action plan (原文事实 / AI 推断 / 待核实项)."""
    projects = load_target_projects(
        project_ids=payload.project_ids,
        session_projects=payload.session_projects,
    )
    runtime_key = payload.runtime_api_key or request.headers.get("x-llm-api-key")
    runtime_base = payload.runtime_base_url or request.headers.get("x-llm-base-url")
    runtime_model = payload.runtime_model or request.headers.get("x-llm-model")

    return generate_application_plan(
        profile=payload.profile,
        projects=projects,
        runtime_api_key=runtime_key,
        runtime_base_url=runtime_base,
        runtime_model=runtime_model,
    )
