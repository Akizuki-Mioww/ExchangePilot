"""Compliant single-notice fetchers (Public URL + Local Interactive JWXT).

Hard-coded single-item limit: ``MAX_FETCH_ITEMS = 1``.
"""

from backend.fetcher.jwxt_interactive import (
    PLAYWRIGHT_INSTALL_HINT,
    JwxtInteractiveSessionManager,
    get_jwxt_session_manager,
    validate_jwxt_entry_url,
)
from backend.fetcher.public_url import (
    FETCH_TIMEOUT_SECONDS,
    MAX_REDIRECTS,
    MAX_RESPONSE_BYTES,
    POLITE_USER_AGENT,
    ExtractedNoticeContent,
    extract_notice_from_html,
    fetch_public_notice_url,
    is_auth_login_html,
    is_auth_login_url,
    validate_public_notice_url,
)
from backend.schemas.fetch import (
    JWXT_FETCH_COMPLIANCE_NOTE,
    MAX_FETCH_ITEMS,
    PUBLIC_FETCH_COMPLIANCE_NOTE,
)

__all__ = [
    "ExtractedNoticeContent",
    "FETCH_TIMEOUT_SECONDS",
    "JWXT_FETCH_COMPLIANCE_NOTE",
    "JwxtInteractiveSessionManager",
    "MAX_FETCH_ITEMS",
    "MAX_REDIRECTS",
    "MAX_RESPONSE_BYTES",
    "PLAYWRIGHT_INSTALL_HINT",
    "POLITE_USER_AGENT",
    "PUBLIC_FETCH_COMPLIANCE_NOTE",
    "extract_notice_from_html",
    "fetch_public_notice_url",
    "get_jwxt_session_manager",
    "is_auth_login_html",
    "is_auth_login_url",
    "validate_jwxt_entry_url",
    "validate_public_notice_url",
]
