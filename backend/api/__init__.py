"""API router registry for ExchangePilot."""

from backend.api.agent import router as agent_router
from backend.api.evaluate import router as evaluate_router
from backend.api.fetch import router as fetch_router
from backend.api.notify import router as notify_router
from backend.api.parse import router as parse_router
from backend.api.plan import router as plan_router
from backend.api.projects import router as projects_router
from backend.api.simulate import router as simulate_router
from backend.api.timeline import router as timeline_router

ALL_ROUTERS = (
    projects_router,
    parse_router,
    fetch_router,
    evaluate_router,
    timeline_router,
    simulate_router,
    plan_router,
    agent_router,
    notify_router,
)

__all__ = ["ALL_ROUTERS"]
