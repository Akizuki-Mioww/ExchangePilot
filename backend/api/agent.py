"""Optional native Function Calling Agent chat route (POST /api/agent/chat)."""

from __future__ import annotations

from fastapi import APIRouter, Request

from backend.ai.agent import run_agent_chat
from backend.api.deps import load_target_projects
from backend.schemas import AgentChatRequest, AgentChatResponse

router = APIRouter(prefix="/api", tags=["agent"])


@router.post("/agent/chat", response_model=AgentChatResponse)
def agent_chat(payload: AgentChatRequest, request: Request) -> AgentChatResponse:
    """Chat with the bounded deterministic-tool Agent (optional P1 enhancement)."""
    projects = load_target_projects(
        project_ids=payload.project_ids,
        session_projects=payload.session_projects,
    )
    runtime_key = payload.runtime_api_key or request.headers.get("x-llm-api-key")
    runtime_base = payload.runtime_base_url or request.headers.get("x-llm-base-url")
    runtime_model = payload.runtime_model or request.headers.get("x-llm-model")

    return run_agent_chat(
        profile=payload.profile,
        messages=payload.messages,
        projects=projects,
        runtime_api_key=runtime_key,
        runtime_base_url=runtime_base,
        runtime_model=runtime_model,
    )
