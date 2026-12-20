"""FastAPI application entrypoint hosting both /api/* routes and prebuilt frontend static assets."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse

from backend.api import ALL_ROUTERS
from backend.config import STATIC_DIR, get_settings
from backend.database import count_projects, ensure_database_ready
from backend.fetcher import get_jwxt_session_manager


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_database_ready()
    try:
        yield
    finally:
        get_jwxt_session_manager().shutdown_all()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="ExchangePilot API",
        description="中山大学本科国际交换项目条件核验与排期工作台",
        version=settings.app_version,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", tags=["system"])
    def health_check(request: Request) -> dict[str, object]:
        """Health check reporting DB readiness, static build status, and runtime AI mode."""
        runtime_key = request.headers.get("x-llm-api-key")
        runtime_model = request.headers.get("x-llm-model")
        current_settings = get_settings()
        ensure_database_ready()
        index_html = STATIC_DIR / "index.html"
        return {
            "status": "ok",
            "app": current_settings.app_name,
            "version": current_settings.app_version,
            "db_projects_count": count_projects(),
            "static_ready": index_html.exists(),
            **current_settings.runtime_mode_summary(
                runtime_api_key=runtime_key,
                runtime_model=runtime_model,
            ),
        }

    for router in ALL_ROUTERS:
        app.include_router(router)

    @app.get("/", include_in_schema=False)
    def serve_index():
        index_file = STATIC_DIR / "index.html"
        if index_file.exists():
            return FileResponse(index_file)
        return HTMLResponse(
            content=(
                "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'/>"
                "<title>ExchangePilot</title></head><body style='font-family:sans-serif;padding:2rem;'>"
                "<h1>ExchangePilot 后端已启动</h1>"
                "<p>尚未检测到 <code>backend/static/index.html</code> 前端预构建产物。</p>"
                "<p>请在 <code>frontend/</code> 目录执行 <code>npm install &amp;&amp; npm run build</code>，"
                "或访问 <a href='/docs'>/docs</a> 查看后端 API 文档。</p></body></html>"
            ),
            status_code=200,
        )

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_static_or_spa(full_path: str):
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="API endpoint not found")

        static_root = STATIC_DIR.resolve()
        candidate = (static_root / full_path).resolve()
        if _is_within_directory(candidate, static_root) and candidate.is_file():
            return FileResponse(candidate)

        index_file = static_root / "index.html"
        if index_file.exists():
            return FileResponse(index_file)

        raise HTTPException(status_code=404, detail="Static asset not found")

    return app


def _is_within_directory(path: Path, directory: Path) -> bool:
    try:
        path.relative_to(directory)
        return True
    except ValueError:
        return False


app = create_app()
