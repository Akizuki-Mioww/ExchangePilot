"""Project knowledge base search and demo fixture endpoints (search_projects)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend.database import (
    get_project_by_id,
    load_default_profile,
    load_sample_notice_text,
    query_projects,
)
from backend.schemas import ProjectListResponse, ProjectRecord, StudentProfile

router = APIRouter(prefix="/api", tags=["projects"])


@router.get("/projects", response_model=ProjectListResponse)
def search_projects(
    region: str | None = Query(default=None, description="按国家或地区模糊筛选，如 新加坡 / 欧洲"),
    college: str | None = Query(default=None, description="按适用学院筛选，如 岭南学院"),
    project_type: str | None = Query(default=None, description="项目层级：校级 / 院级"),
    application_status: str | None = Query(
        default=None,
        description="申请状态：开放 / 截止 / 尚未开放 / 状态待核实",
    ),
    is_historical_batch: str | None = Query(
        default=None,
        description="是否历史批次：是 / 否 / 未知",
    ),
    academic_term: str | None = Query(default=None, description="交换学期，如 2026秋"),
    keyword: str | None = Query(default=None, description="院校/项目名称关键词"),
) -> ProjectListResponse:
    """Query the exchange project knowledge base with deterministic filters."""
    items = query_projects(
        region=region,
        college=college,
        project_type=project_type,
        application_status=application_status,
        is_historical_batch=is_historical_batch,
        academic_term=academic_term,
        keyword=keyword,
    )
    has_demo = any(p.is_demo_fixture for p in items)
    note = (
        "当前包含演示样例项目（非最终核验库），供无 Key 端到端演示与开发联调；正式核验数据请放入 data/verified/。"
        if has_demo
        else "已加载人工核验项目库记录。"
    )
    return ProjectListResponse(
        total=len(items),
        items=items,
        contains_demo_fixtures=has_demo,
        note=note,
    )


@router.get("/projects/{project_id}", response_model=ProjectRecord)
def get_project_detail(project_id: str) -> ProjectRecord:
    """Fetch full 20-field record with field-level evidence for one project."""
    project = get_project_by_id(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail=f"未找到项目记录：{project_id}")
    return project


@router.get("/fixtures/default-profile", response_model=StudentProfile)
def get_default_profile() -> StudentProfile:
    """Return built-in Lingnan Finance sophomore sample profile."""
    return load_default_profile()


@router.get("/fixtures/sample-notice")
def get_sample_notice() -> dict[str, str]:
    """Return built-in sample exchange notice text for View 2 one-click demo."""
    return {
        "file_name": "sample_notice.txt",
        "source_label": "演示样例通知（摘自中大教务部 2026-12-25 香港大学启事，非公共核验库）",
        "source_url": "https://jwxt.sysu.edu.cn/demo-fixture/2027f-hku-sample",
        "notice_version": "教务部 2026-12-25 启事（预存样例 v2.0）",
        "raw_text": load_sample_notice_text(),
    }
