"""Compliant notice fetch routes (Public URL + Local Interactive JWXT).

Routes:
- POST /api/notices/fetch-public-url                  (hard cap: MAX_FETCH_ITEMS = 1)
- POST /api/notices/jwxt/start-session                (localhost only)
- GET  /api/notices/jwxt/session/{session_id}         (localhost only)
- POST /api/notices/jwxt/capture-current/{session_id} (localhost only)
- POST /api/notices/jwxt/finish/{session_id}          (localhost only)
- POST /api/notices/jwxt/cancel/{session_id}          (localhost only)

Guardrails:
- Public URL fetch enforces a hard single-item cap (MAX_FETCH_ITEMS = 1).
- Local JWXT interactive sessions support user-triggered single or continuous capture
  and immediately destroy the ephemeral browser context on finish/cancel.
- Never collects/persists NetID credentials or cookies.
- Never writes fetched text into the public SQLite project knowledge base.
"""

from __future__ import annotations

import ipaddress

from fastapi import APIRouter, Body, HTTPException, Request

from backend.fetcher import (
    fetch_public_notice_url,
    get_jwxt_session_manager,
)
from backend.schemas import (
    FetchPublicUrlRequest,
    FetchPublicUrlResponse,
    JwxtCaptureRequest,
    JwxtSessionResponse,
    JwxtStartSessionRequest,
)

router = APIRouter(prefix="/api/notices", tags=["notice-fetch"])

_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "::ffff:127.0.0.1"})


def _is_loopback_address(raw_host: str | None) -> bool:
    host = (raw_host or "").strip().lower()
    if not host:
        return False
    if host in _LOOPBACK_HOSTS:
        return True
    try:
        ip_obj = ipaddress.ip_address(host)
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
            return ip_obj.ipv4_mapped.is_loopback
        return ip_obj.is_loopback
    except ValueError:
        return False


def _require_localhost(request: Request) -> None:
    """Strictly restrict interactive local browser routes to loopback callers (127.0.0.1 / ::1)."""
    client_host = request.client.host if request.client else None
    if not _is_loopback_address(client_host):
        raise HTTPException(
            status_code=403,
            detail="教务系统弹窗自登录拉取接口仅允许本机（127.0.0.1 / ::1）调用，已拒绝非本机来源请求。",
        )

    forwarded_for = (request.headers.get("x-forwarded-for") or "").strip()
    if forwarded_for:
        first_hop = forwarded_for.split(",", 1)[0].strip()
        if not _is_loopback_address(first_hop):
            raise HTTPException(
                status_code=403,
                detail="检测到远程代理转发来源，教务系统弹窗自登录接口仅允许本机直连调用。",
            )


@router.post("/fetch-public-url", response_model=FetchPublicUrlResponse)
def fetch_public_url_endpoint(payload: FetchPublicUrlRequest) -> FetchPublicUrlResponse:
    """Fetch and clean a single public SYSU notice page (strict SSRF + CAS detection, max 1 item)."""
    return fetch_public_notice_url(payload.url)


@router.post("/jwxt/start-session", response_model=JwxtSessionResponse)
def start_jwxt_session_endpoint(
    payload: JwxtStartSessionRequest,
    request: Request,
) -> JwxtSessionResponse:
    """Start an ephemeral local headed browser for user self-login and notice extraction."""
    _require_localhost(request)
    manager = get_jwxt_session_manager()
    return manager.start_session(
        entry_url=payload.entry_url,
        section_keyword=payload.section_keyword,
        notice_keywords=payload.notice_keywords,
        timeout_seconds=payload.timeout_seconds,
        max_items=payload.max_items,
        keep_open_after_capture=payload.keep_open_after_capture,
        auto_locate=payload.auto_locate,
    )


@router.get("/jwxt/session/{session_id}", response_model=JwxtSessionResponse)
def get_jwxt_session_endpoint(
    session_id: str,
    request: Request,
) -> JwxtSessionResponse:
    """Poll status of an active or recently finished local JWXT interactive session."""
    _require_localhost(request)
    manager = get_jwxt_session_manager()
    snapshot = manager.get_session(session_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail=f"未找到教务抓取会话（可能已过期清理）：{session_id}")
    return snapshot


@router.post("/jwxt/capture-current/{session_id}", response_model=JwxtSessionResponse)
def capture_jwxt_current_endpoint(
    session_id: str,
    request: Request,
    payload: JwxtCaptureRequest | None = Body(default=None),
) -> JwxtSessionResponse:
    """Extract the currently opened notice page; keeps browser open if keep_open is enabled."""
    _require_localhost(request)
    manager = get_jwxt_session_manager()
    snapshot = manager.capture_current(
        session_id,
        keep_open=payload.keep_open if payload is not None else None,
    )
    if snapshot is None:
        raise HTTPException(status_code=404, detail=f"未找到教务抓取会话：{session_id}")
    return snapshot


@router.post("/jwxt/finish/{session_id}", response_model=JwxtSessionResponse)
def finish_jwxt_session_endpoint(
    session_id: str,
    request: Request,
) -> JwxtSessionResponse:
    """Finish a multi-item JWXT session, preserve all fetched notices, and close browser."""
    _require_localhost(request)
    manager = get_jwxt_session_manager()
    snapshot = manager.finish_session(session_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail=f"未找到教务抓取会话：{session_id}")
    return snapshot


@router.post("/jwxt/cancel/{session_id}", response_model=JwxtSessionResponse)
def cancel_jwxt_session_endpoint(
    session_id: str,
    request: Request,
) -> JwxtSessionResponse:
    """Cancel an interactive JWXT session and forcefully close its temporary browser."""
    _require_localhost(request)
    manager = get_jwxt_session_manager()
    snapshot = manager.cancel_session(session_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail=f"未找到教务抓取会话：{session_id}")
    return snapshot
