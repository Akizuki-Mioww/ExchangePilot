"""Local interactive JWXT single-notice fetcher (Module B).

Compliance & security red lines:
- Hard-coded MAX_FETCH_ITEMS = 1: reads at most 1 latest notice per session, never
  paginates, never loops over multiple details, and never polls in the background.
- Zero credentials & zero persistence: NEVER accepts, stores, logs, or dumps NetID
  usernames, passwords, cookies, or storage_state files. Uses an ephemeral headed
  incognito browser context (`headless=False`) for user self-login and immediately
  closes/destroys the browser context once the single notice is extracted.
- Optional dependency isolation: Playwright is imported lazily ONLY when a session
  starts. Environments without `playwright` or Chromium degrade gracefully with
  `status="DEPENDENCY_MISSING"` and installation instructions without affecting
  FastAPI startup or any deterministic core feature.
- Resilient two-phase UX: attempts automatic single-notice extraction after login;
  if the JWXT frontend layout has changed, transitions to `WAITING_USER_OPEN_NOTICE`
  so the user can open the desired 1 notice and click "读取当前页面（限 1 条）".
"""

from __future__ import annotations

import ipaddress
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from backend.config import get_settings
from backend.fetcher.public_url import (
    ExtractedNoticeContent,
    _is_disallowed_ip,
    extract_notice_from_html,
    is_auth_login_html,
    is_auth_login_url,
)
from backend.schemas.fetch import (
    JWXT_FETCH_COMPLIANCE_NOTE,
    JWXT_MAX_SESSION_ITEMS,
    MAX_FETCH_ITEMS,
    FetchedAttachment,
    JwxtFetchedNoticeItem,
    JwxtSessionResponse,
    JwxtSessionStatus,
)

logger = logging.getLogger(__name__)

PLAYWRIGHT_INSTALL_HINT = "pip install playwright && playwright install chromium"
DEFAULT_POLL_INTERVAL_SECONDS = 0.4
MAX_RETAINED_SESSIONS = 24
SESSION_RETENTION_SECONDS = 1800.0

_NAV_NOISE_TITLES: frozenset[str] = frozenset(
    {
        "首页",
        "主页",
        "教务部",
        "教务部主页",
        "系统操作手册",
        "选课操作手册",
        "常见问题",
        "学生常见问题",
        "更多",
        "更多>>",
        "退出",
        "退出登录",
        "注销",
        "返回",
        "关闭",
        "确定",
        "取消",
        "登录",
        "NetID登录",
        "刷新",
        "修改密码",
        "个人中心",
        "帮助",
    }
)

_SECTION_FORBIDDEN_TEXT_MARKERS: tuple[str, ...] = (
    "主页",
    "首页",
    "官网",
    "手册",
    "常见问题",
    "登录",
    "退出",
)

_MODAL_SELECTORS: tuple[str, ...] = (
    ".el-dialog__wrapper:visible .el-dialog",
    ".el-dialog:visible",
    ".el-dialog:visible .el-dialog__body",
    ".el-drawer:visible .el-drawer__body",
    ".ant-modal-wrap:visible .ant-modal-content",
    ".ant-modal:visible .ant-modal-body",
    ".ivu-modal-wrap:visible .ivu-modal-content",
    ".modal.show .modal-content",
    ".modal.show .modal-body",
    ".layui-layer-content",
    "[role='dialog']",
)

_LOGGED_IN_VISIBLE_MARKERS: tuple[str, ...] = (
    "常用服务",
    "教务部公告",
    "院系公告",
    "待办事项",
    "申请进度查询",
    "学分情况",
    "学业预警",
    "我的课表",
    "培养方案",
)

_DASHBOARD_ONLY_MARKERS: tuple[str, ...] = (
    "常用服务",
    "学分情况",
    "学业预警",
    "我的课表",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_playwright_sync() -> Any:
    """Lazily import playwright.sync_api.sync_playwright (mockable in unit tests)."""
    from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

    return sync_playwright


_PREFERRED_SYSTEM_BROWSER_CHANNELS: tuple[str, ...] = ("msedge", "chrome")


def _is_missing_browser_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    markers = (
        "executable doesn't exist",
        "playwright install",
        "browser has not been downloaded",
        "cannot find browser",
        "please run the following command to download new browsers",
        "distribution 'msedge' is not found",
        "distribution 'chrome' is not found",
    )
    return any(m in msg for m in markers)


def _launch_headed_browser(pw_instance: Any) -> Any:
    """Launch ephemeral headed browser: prefer system Edge / Chrome first, then Playwright Chromium."""
    for channel in _PREFERRED_SYSTEM_BROWSER_CHANNELS:
        try:
            browser = pw_instance.chromium.launch(headless=False, channel=channel)
            logger.info("Launched ephemeral system browser channel: %s.", channel)
            return browser
        except Exception as channel_exc:
            logger.debug("System browser channel %s unavailable (%s).", channel, type(channel_exc).__name__)
            continue
    return pw_instance.chromium.launch(headless=False)


def validate_jwxt_entry_url(
    raw_url: str | None,
    *,
    allowed_domains: tuple[str, ...] | None = None,
) -> tuple[str | None, str | None]:
    """Validate interactive JWXT entry URL against scheme, private IPs, and domain allowlist."""
    settings = get_settings()
    candidate = (raw_url or "").strip() or settings.jwxt_entry_url.strip() or "https://jwxt.sysu.edu.cn/"
    if "\\" in candidate or any(ch.isspace() or ord(ch) < 32 for ch in candidate):
        return None, "教务系统入口链接包含非法字符，已拦截。"

    parsed = urlsplit(candidate)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return None, f"仅允许 http / https 入口链接（已拦截协议：{scheme or '无'}）。"
    if parsed.username is not None or parsed.password is not None:
        return None, "入口链接禁止携带用户信息（@），系统严禁通过 URL 传递 NetID 凭据。"

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname or hostname == "localhost" or hostname.endswith((".localhost", ".local")):
        return None, "禁止将本机或局域网地址作为教务系统入口链接。"

    try:
        ip_obj = ipaddress.ip_address(hostname)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if _is_disallowed_ip(ip_obj):
            return None, "禁止使用私网/环回/保留 IP 作为教务系统入口地址。"
        return None, "入口链接必须使用 *.sysu.edu.cn 官方域名，禁止直接填写 IP 地址。"

    domains = allowed_domains if allowed_domains is not None else settings.resolved_allowed_fetch_domains()
    if not any(hostname == suffix or hostname.endswith("." + suffix) for suffix in domains):
        display_domains = "、".join(f"*.{d}" for d in domains)
        return (
            None,
            f"入口域名「{hostname}」不在白名单（{display_domains}）内，已拒绝启动浏览器窗口。",
        )

    return candidate, None


def _split_section_keywords(section_keyword: str) -> list[str]:
    parts = [
        p.strip()
        for p in re.split(r"[/、,，|；;]+", section_keyword or "")
        if p.strip()
    ]
    expanded: list[str] = []
    for p in parts:
        if p not in expanded:
            expanded.append(p)
        # Only shorten specific exchange-notice tab labels; NEVER shorten "教务部公告" to bare
        # "教务部" because headers and login-screen "教务部主页" links contain "教务部".
        if p == "学生交流公告" and "学生交流" not in expanded:
            expanded.append("学生交流")
    for fallback in ("学生交流公告", "学生交流", "教务部公告", "通知公告"):
        if fallback not in expanded:
            expanded.append(fallback)
    return expanded


def _is_page_closed(page: Any) -> bool:
    try:
        fn = getattr(page, "is_closed", None)
        return bool(fn()) if callable(fn) else False
    except Exception:
        return True


def _pump_playwright_events(page: Any, ms: int = 40) -> None:
    """Pump Playwright sync_api event loop so page.url and context.pages reflect live browser navigation."""
    if page is None or _is_page_closed(page):
        return
    wait_fn = getattr(page, "wait_for_timeout", None)
    if callable(wait_fn):
        try:
            wait_fn(max(1, int(ms)))
        except Exception:
            pass


def _sleep_and_pump(page: Any, seconds: float) -> None:
    """Sleep for ``seconds`` while pumping Playwright sync_api events (never freezing page.url)."""
    start = time.monotonic()
    _pump_playwright_events(page, max(20, int(seconds * 1000)))
    remaining = seconds - (time.monotonic() - start)
    if remaining > 0.005:
        time.sleep(remaining)


def _safe_page_url(page: Any) -> str:
    try:
        return str(getattr(page, "url", "") or "")
    except Exception:
        return ""


def _safe_frames(page: Any) -> list[Any]:
    frames: list[Any] = []
    try:
        raw_frames = getattr(page, "frames", None)
        if callable(raw_frames):
            raw_frames = raw_frames()
        if raw_frames:
            frames.extend(list(raw_frames))
    except Exception:
        pass
    if not frames:
        frames.append(page)
    return frames


def _is_still_on_login_page(page: Any) -> bool:
    url = _safe_page_url(page)
    if not url or url.startswith(("about:", "chrome:", "data:")):
        return True
    if is_auth_login_url(url):
        return True

    # Prefer visible rendered text on real Playwright pages (main frame + iframes) so hidden
    # Vue/ElementUI password-change modals or JS bundle strings never trigger login false positives.
    visible_chunks: list[str] = []
    for frame in _safe_frames(page):
        inner_text_fn = getattr(frame, "inner_text", None)
        if not callable(inner_text_fn):
            continue
        try:
            chunk = str(inner_text_fn("body", timeout=1000) or "")
            if chunk.strip():
                visible_chunks.append(chunk)
        except Exception:
            continue

    if visible_chunks:
        visible_text = "\n".join(visible_chunks)
        if sum(1 for m in _LOGGED_IN_VISIBLE_MARKERS if m in visible_text) >= 2:
            return False
        lowered_visible = visible_text.lower()
        if (
            "netid登录" in lowered_visible
            and "用户登录" in lowered_visible
            and "选派对象" not in visible_text
            and "报名条件" not in visible_text
        ):
            return True
        # Check whether an actually visible password input exists on the screen
        locator_fn = getattr(page, "locator", None)
        if callable(locator_fn):
            try:
                if locator_fn("input[type='password']:visible").count() > 0:
                    if any(sig in lowered_visible for sig in ("统一身份认证", "netid", "用户登录", "密码", "cas")):
                        return True
            except Exception:
                pass
        # If page has substantial visible body content and no visible login controls,
        # treat it as authenticated rather than scanning raw <script>/hidden HTML.
        if len(re.sub(r"\s+", "", visible_text)) >= 20:
            return False

    try:
        html_snippet = str(page.content() or "")
        if is_auth_login_html(html_snippet):
            return True
    except Exception:
        pass
    return False


def _looks_like_unopened_dashboard(raw_text: str) -> bool:
    """Return True if extracted text is just the JWXT student dashboard rather than a notice detail."""
    return sum(1 for m in _DASHBOARD_ONLY_MARKERS if m in (raw_text or "")) >= 3


_GENERIC_PAGE_TITLES: frozenset[str] = frozenset(
    {
        "中大教务系统",
        "中山大学教务系统",
        "中山大学本科教务系统",
        "本科教务系统",
        "中山大学教务部",
        "教务系统",
        "通知",
        "公告",
        "通知公告",
        "详情",
        "通知详情",
        "公告详情",
        "消息详情",
    }
)
_META_LINE_RE = re.compile(
    r"^(?:发布(?:人|日期|时间|单位)?|发表(?:日期|时间)?|来源|作者|浏览(?:次数)?|阅读(?:量|次数)?|点击(?:率|次数)?|日期|时间|附件\s*\d*|打印|关闭|返回)\s*[：:]*",
)
_PURE_DATE_LINE_RE = re.compile(r"^\d{4}\s*[-/.年]\s*\d{1,2}\s*[-/.月]\s*\d{1,2}")


def _infer_notice_title(extracted: ExtractedNoticeContent | None) -> None:
    """Fill missing or generic SPA titles from the leading heading line of ``raw_text``."""
    if extracted is None:
        return
    current = (extracted.title or "").strip()
    if current and current not in _GENERIC_PAGE_TITLES and len(current) >= 4:
        return

    candidates: list[str] = []
    for raw_line in (extracted.raw_text or "").splitlines():
        line = " ".join(raw_line.split()).strip()
        if len(line) < 6 or len(line) > 120:
            continue
        if line in _GENERIC_PAGE_TITLES or line in _NAV_NOISE_TITLES:
            continue
        if _PURE_DATE_LINE_RE.match(line) or _META_LINE_RE.match(line):
            continue
        candidates.append(line)
        if len(candidates) >= 6:
            break

    for line in candidates:
        if any(k in line for k in ("关于", "启事", "通知", "选派", "交换", "交流", "项目")):
            extracted.title = line[:100]
            return
    if candidates:
        extracted.title = candidates[0][:90]


def _extract_best_content_from_page(page: Any) -> tuple[ExtractedNoticeContent | None, str]:
    """Extract cleaned notice content from the active page, open modal dialog, or richest iframe."""
    active_url = _safe_page_url(page)
    best_extracted: ExtractedNoticeContent | None = None
    best_url = active_url
    best_score = 0

    frames = _safe_frames(page)

    # 1. Check visible modal/dialog popups first (common in modern JWXT SPAs)
    for frame in frames:
        for sel in _MODAL_SELECTORS:
            try:
                locator = frame.locator(sel)
                count = locator.count()
                if count <= 0:
                    continue
                inner_html = locator.first.inner_html(timeout=1500)
                if not inner_html or len(inner_html.strip()) < 30:
                    continue
                frame_url = _safe_page_url(frame) or active_url
                extracted = extract_notice_from_html(f"<article>{inner_html}</article>", frame_url)
                score = len(re.sub(r"\s+", "", extracted.raw_text))
                if score > best_score and score >= 30:
                    best_score = score
                    best_extracted = extracted
                    best_url = frame_url
            except Exception:
                continue

    if best_extracted is not None and best_score >= 60:
        _infer_notice_title(best_extracted)
        return best_extracted, best_url

    # 2. Scan main document + accessible iframes
    for frame in frames:
        try:
            frame_url = _safe_page_url(frame) or active_url
            if frame_url.startswith(("about:", "javascript:")):
                continue
            html = str(frame.content() or "")
            if not html or is_auth_login_html(html):
                continue
            extracted = extract_notice_from_html(html, frame_url)
            score = len(re.sub(r"\s+", "", extracted.raw_text))
            if score > best_score:
                best_score = score
                best_extracted = extracted
                best_url = frame_url
        except Exception:
            continue

    # 3. Fallback to plain inner_text("body") for JS shadow/canvas-heavy pages
    if best_extracted is None or best_score < 30:
        try:
            body_text = str(page.inner_text("body", timeout=2000) or "").strip()
            cleaned_lines = [ln.strip() for ln in body_text.splitlines() if ln.strip()]
            joined = "\n".join(cleaned_lines)
            if len(re.sub(r"\s+", "", joined)) >= 30:
                title = None
                try:
                    t = str(page.title() or "").strip()
                    title = t or (cleaned_lines[0][:100] if cleaned_lines else None)
                except Exception:
                    title = cleaned_lines[0][:100] if cleaned_lines else None
                best_extracted = ExtractedNoticeContent(
                    title=title,
                    published_date=None,
                    raw_text=joined,
                    attachments=[],
                    warnings=["页面采用动态脚本渲染，已使用纯文本兜底提取，请人工核对正文完整性。"],
                )
                best_url = active_url
        except Exception:
            pass

    _infer_notice_title(best_extracted)
    return best_extracted, best_url


def _is_external_link_element(cand: Any, current_host: str) -> bool:
    """Return True if a candidate locator is an external or new-tab link (e.g. 教务部主页)."""
    try:
        target = cand.get_attribute("target", timeout=300)
        if target and str(target).strip().lower() == "_blank":
            return True
    except Exception:
        pass
    try:
        href = cand.get_attribute("href", timeout=300)
        if href:
            href_str = str(href).strip()
            if href_str.startswith(("http://", "https://")):
                href_host = (urlsplit(href_str).hostname or "").lower()
                if current_host and href_host and href_host != current_host:
                    return True
    except Exception:
        pass
    return False


_MODAL_CLOSE_SELECTORS: tuple[str, ...] = (
    ".el-dialog__wrapper:visible .el-dialog__headerbtn",
    ".el-dialog:visible .el-dialog__headerbtn",
    ".el-drawer:visible .el-drawer__close-btn",
    ".ant-modal-wrap:visible .ant-modal-close",
    ".ivu-modal-wrap:visible .ivu-modal-close",
    ".modal.show .close",
    ".modal.show .btn-close",
    ".layui-layer-close",
)


def _notice_fingerprint(title: str | None, raw_text: str) -> str:
    norm_title = re.sub(r"\s+", "", (title or "").strip()).lower()
    norm_body = re.sub(r"\s+", "", (raw_text or "").strip())[:160].lower()
    return f"{norm_title}::{norm_body}"


def _close_detail_view_between_items(
    context: Any,
    main_page: Any,
    target_page: Any,
    *,
    opened_new_tab: bool,
    original_url: str,
) -> None:
    """Close opened modal/tab or navigate back between notices during multi-item auto-fetch."""
    if opened_new_tab and target_page is not main_page:
        try:
            target_page.close()
        except Exception:
            pass
        _pump_playwright_events(main_page, ms=600)
        return

    closed_modal = False
    for frame in _safe_frames(main_page):
        for sel in _MODAL_CLOSE_SELECTORS:
            try:
                loc = frame.locator(sel)
                if loc.count() > 0:
                    loc.first.click(timeout=1200)
                    closed_modal = True
                    break
            except Exception:
                continue
        if closed_modal:
            break

    if not closed_modal:
        cur_url = _safe_page_url(main_page)
        if original_url and cur_url and cur_url != original_url:
            go_back = getattr(main_page, "go_back", None)
            if callable(go_back):
                try:
                    go_back(timeout=4000)
                except Exception:
                    pass
        else:
            keyboard = getattr(main_page, "keyboard", None)
            press_fn = getattr(keyboard, "press", None)
            if callable(press_fn):
                try:
                    press_fn("Escape")
                except Exception:
                    pass

    _pump_playwright_events(main_page, ms=800)


def _auto_find_and_extract_notices(
    context: Any,
    page: Any,
    *,
    section_keyword: str,
    notice_keywords: list[str],
    max_items: int = 1,
) -> list[tuple[ExtractedNoticeContent, str]]:
    """Attempt automatic location & extraction of up to ``max_items`` matching notices.

    Returns an empty list (without erroring) if the JWXT layout cannot be matched so
    the session falls back cleanly to manual page capture.
    """
    cap = max(1, min(int(max_items), JWXT_MAX_SESSION_ITEMS))
    opened_notices = 0
    original_url = _safe_page_url(page)
    current_host = (urlsplit(original_url).hostname or "").lower()
    section_targets = _split_section_keywords(section_keyword)
    kw_list = [kw.strip().lower() for kw in notice_keywords if kw and kw.strip()]
    if not kw_list:
        kw_list = ["交换", "交流", "选派", "赴境外", "赴国（境）外"]

    # Stage 1: Try clicking into the preferred announcement section tab/menu (at most 1 click)
    in_target_section = False
    for target in section_targets:
        if in_target_section:
            break
        for frame in _safe_frames(page):
            try:
                loc = frame.get_by_text(target, exact=False)
                count = min(loc.count(), 5)
                for idx in range(count):
                    cand = loc.nth(idx)
                    try:
                        txt = (cand.inner_text(timeout=800) or "").strip()
                    except Exception:
                        continue
                    if not txt or len(txt) > 24:
                        continue
                    if txt in _NAV_NOISE_TITLES or any(m in txt for m in _SECTION_FORBIDDEN_TEXT_MARKERS):
                        continue
                    if _is_external_link_element(cand, current_host):
                        continue
                    pages_before_tab = len(getattr(context, "pages", []) or [])
                    cand.click(timeout=2500)
                    _pump_playwright_events(page, ms=1200)
                    # If clicking accidentally opened an external new tab, close that stray tab
                    pages_after_tab = list(getattr(context, "pages", []) or [])
                    if len(pages_after_tab) > pages_before_tab:
                        extra = pages_after_tab[-1]
                        extra_host = (urlsplit(_safe_page_url(extra)).hostname or "").lower()
                        if current_host and extra_host and extra_host != current_host:
                            try:
                                extra.close()
                            except Exception:
                                pass
                            continue
                    in_target_section = True
                    original_url = _safe_page_url(page) or original_url
                    break
                if in_target_section:
                    break
            except Exception:
                continue

    # Stage 2: Collect up to `cap` distinct candidate notice entries in DOM order (latest/top-most first)
    selector = "a, li, tr, .notice-item, .announcement-item, .el-table__row, [role='row']"
    matched_candidates: list[tuple[Any, str, bool]] = []
    seen_labels: set[str] = set()
    first_fallback_candidate: tuple[Any, str, bool] | None = None

    for frame in _safe_frames(page):
        try:
            locator = frame.locator(selector)
            total = min(locator.count(), 120)
        except Exception:
            continue

        for idx in range(total):
            el = locator.nth(idx)
            try:
                raw_label = " ".join((el.inner_text(timeout=500) or "").split()).strip()
            except Exception:
                continue
            if len(raw_label) < 6 or len(raw_label) > 180:
                continue
            if raw_label in _NAV_NOISE_TITLES:
                continue
            norm_lbl = re.sub(r"\s+", "", raw_label).lower()
            if norm_lbl in seen_labels:
                continue

            lowered = raw_label.lower()
            if any(kw in lowered for kw in kw_list):
                seen_labels.add(norm_lbl)
                matched_candidates.append((el, raw_label, True))
                if len(matched_candidates) >= cap:
                    break

            if in_target_section and first_fallback_candidate is None and (
                "通知" in raw_label or "公告" in raw_label or "关于" in raw_label
            ):
                first_fallback_candidate = (el, raw_label, False)

        if len(matched_candidates) >= cap:
            break

    # Secondary pass for Vue/ElementUI cards where notice rows use <span>/<p>/<div> instead of <a>/<li>
    if len(matched_candidates) < cap:
        for frame in _safe_frames(page):
            for kw in kw_list:
                try:
                    loc = frame.get_by_text(kw, exact=False)
                    count = min(loc.count(), 20)
                except Exception:
                    continue
                for idx in range(count):
                    el = loc.nth(idx)
                    try:
                        raw_label = " ".join((el.inner_text(timeout=500) or "").split()).strip()
                    except Exception:
                        continue
                    if len(raw_label) < 8 or len(raw_label) > 140:
                        continue
                    if raw_label in _NAV_NOISE_TITLES or any(
                        m in raw_label for m in _SECTION_FORBIDDEN_TEXT_MARKERS
                    ):
                        continue
                    if raw_label in ("学生交流公告", "教务部公告", "院系公告", "通知公告"):
                        continue
                    norm_lbl = re.sub(r"\s+", "", raw_label).lower()
                    if norm_lbl in seen_labels:
                        continue
                    seen_labels.add(norm_lbl)
                    matched_candidates.append((el, raw_label, True))
                    if len(matched_candidates) >= cap:
                        break
                if len(matched_candidates) >= cap:
                    break
            if len(matched_candidates) >= cap:
                break

    chosen_list = matched_candidates if matched_candidates else (
        [first_fallback_candidate] if first_fallback_candidate is not None else []
    )
    if not chosen_list:
        return []

    # Stage 3: Sequentially open and extract up to `cap` notices with polite pacing
    results: list[tuple[ExtractedNoticeContent, str]] = []
    seen_fingerprints: set[str] = set()

    for idx_cand, (chosen_locator, chosen_label, was_keyword_matched) in enumerate(chosen_list):
        if opened_notices >= cap or len(results) >= cap:
            break
        opened_notices += 1

        pages_before = 0
        try:
            pages_before = len([p for p in (getattr(context, "pages", []) or []) if not _is_page_closed(p)])
        except Exception:
            pages_before = 0

        clicked = False
        try:
            chosen_locator.click(timeout=3000)
            clicked = True
        except Exception:
            # After closing a modal / navigating back, re-locate by exact visible title text
            for frame in _safe_frames(page):
                try:
                    retry_loc = frame.get_by_text(chosen_label[:40], exact=False)
                    if retry_loc.count() > 0:
                        retry_loc.first.click(timeout=3000)
                        clicked = True
                        break
                except Exception:
                    continue
        if not clicked:
            continue

        _pump_playwright_events(page, ms=1800)

        target_page = page
        opened_new_tab = False
        try:
            current_pages = [p for p in (getattr(context, "pages", []) or []) if not _is_page_closed(p)]
            if len(current_pages) > pages_before and current_pages:
                target_page = current_pages[-1]
                opened_new_tab = True
                try:
                    target_page.wait_for_load_state("domcontentloaded", timeout=5000)
                except Exception:
                    pass
        except Exception:
            pass

        extracted, final_url = _extract_best_content_from_page(target_page)
        valid_item = (
            extracted is not None
            and len(re.sub(r"\s+", "", extracted.raw_text)) >= 30
            and (opened_new_tab or not _looks_like_unopened_dashboard(extracted.raw_text))
        )

        if valid_item and extracted is not None:
            if not extracted.title and chosen_label:
                extracted.title = chosen_label
            if not was_keyword_matched:
                extracted.warnings.insert(
                    0,
                    "目标栏目内未精确命中默认交换关键词，已回退提取该栏目最新公告，请人工确认相关性。",
                )
            fp = _notice_fingerprint(extracted.title, extracted.raw_text)
            if fp not in seen_fingerprints:
                seen_fingerprints.add(fp)
                results.append((extracted, final_url))

        # Close opened modal/tab before moving on to the next candidate
        has_more = (idx_cand + 1 < len(chosen_list)) and (len(results) < cap)
        if has_more:
            _close_detail_view_between_items(
                context,
                page,
                target_page,
                opened_new_tab=opened_new_tab,
                original_url=original_url,
            )

    return results


def _auto_find_and_extract_single_notice(
    context: Any,
    page: Any,
    *,
    section_keyword: str,
    notice_keywords: list[str],
) -> tuple[ExtractedNoticeContent, str] | None:
    """Backward-compatible single-item wrapper around ``_auto_find_and_extract_notices``."""
    assert MAX_FETCH_ITEMS == 1
    items = _auto_find_and_extract_notices(
        context,
        page,
        section_keyword=section_keyword,
        notice_keywords=notice_keywords,
        max_items=MAX_FETCH_ITEMS,
    )
    return items[0] if items else None


@dataclass
class _JwxtSessionRecord:
    session_id: str
    entry_url: str
    section_keyword: str
    notice_keywords: list[str]
    timeout_seconds: int
    max_items: int | None = None
    keep_open_after_capture: bool = False
    auto_locate: bool = True
    status: JwxtSessionStatus = "STARTING"
    current_url: str | None = None
    title: str | None = None
    published_date: str | None = None
    source_url: str | None = None
    raw_text: str | None = None
    attachments: list[FetchedAttachment] = field(default_factory=list)
    fetched_items: list[JwxtFetchedNoticeItem] = field(default_factory=list)
    fetched_fingerprints: set[str] = field(default_factory=set)
    fetched_count: int = 0
    warnings: list[str] = field(default_factory=list)
    message: str = "正在本机启动临时无痕浏览器窗口..."
    install_hint: str | None = None
    can_capture_current: bool = False
    browser_closed: bool = False
    updated_at: str = field(default_factory=_utc_now_iso)
    created_monotonic: float = field(default_factory=time.monotonic)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    finish_event: threading.Event = field(default_factory=threading.Event)
    capture_event: threading.Event = field(default_factory=threading.Event)
    capture_ack_event: threading.Event = field(default_factory=threading.Event)
    capture_keep_open_override: bool | None = None
    done_event: threading.Event = field(default_factory=threading.Event)
    worker_thread: threading.Thread | None = None

    def to_response(self) -> JwxtSessionResponse:
        effective_count = len(self.fetched_items) if self.fetched_items else self.fetched_count
        return JwxtSessionResponse(
            session_id=self.session_id,
            status=self.status,
            entry_url=self.entry_url,
            current_url=self.current_url,
            title=self.title,
            published_date=self.published_date,
            source_url=self.source_url,
            raw_text=self.raw_text,
            attachments=list(self.attachments),
            fetched_items=list(self.fetched_items),
            fetched_count=max(0, effective_count),
            max_items=self.max_items,
            keep_open_after_capture=self.keep_open_after_capture,
            warnings=list(self.warnings),
            message=self.message,
            compliance_note=JWXT_FETCH_COMPLIANCE_NOTE,
            install_hint=self.install_hint,
            can_capture_current=self.can_capture_current,
            browser_closed=self.browser_closed,
            updated_at=self.updated_at,
        )


class JwxtInteractiveSessionManager:
    """Thread-safe ephemeral in-memory manager for local interactive JWXT sessions."""

    def __init__(self, *, poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, _JwxtSessionRecord] = {}
        self._poll_interval = max(0.02, float(poll_interval_seconds))

    def _prune_old_sessions_locked(self) -> None:
        now = time.monotonic()
        expired_ids = [
            sid
            for sid, rec in self._sessions.items()
            if rec.browser_closed and (now - rec.created_monotonic) > SESSION_RETENTION_SECONDS
        ]
        for sid in expired_ids:
            self._sessions.pop(sid, None)

        if len(self._sessions) > MAX_RETAINED_SESSIONS:
            closed_sorted = sorted(
                (rec for rec in self._sessions.values() if rec.browser_closed),
                key=lambda r: r.created_monotonic,
            )
            for rec in closed_sorted[: len(self._sessions) - MAX_RETAINED_SESSIONS]:
                self._sessions.pop(rec.session_id, None)

    def start_session(
        self,
        *,
        entry_url: str | None = None,
        section_keyword: str = "学生交流公告 / 教务部公告",
        notice_keywords: list[str] | None = None,
        timeout_seconds: int = 600,
        max_items: int | None = None,
        keep_open_after_capture: bool = False,
        auto_locate: bool = True,
    ) -> JwxtSessionResponse:
        resolved_max_items = max(1, int(max_items)) if max_items is not None else None
        validated_url, err_msg = validate_jwxt_entry_url(entry_url)
        if err_msg is not None or validated_url is None:
            return JwxtSessionResponse(
                session_id=None,
                status="ERROR",
                entry_url=(entry_url or get_settings().jwxt_entry_url).strip(),
                fetched_count=0,
                max_items=resolved_max_items,
                keep_open_after_capture=bool(keep_open_after_capture),
                message=err_msg or "教务系统入口地址无效。",
                compliance_note=JWXT_FETCH_COMPLIANCE_NOTE,
                browser_closed=True,
                updated_at=_utc_now_iso(),
            )

        # Graceful degradation when Playwright optional dependency is not installed
        try:
            sync_playwright_factory = _load_playwright_sync()
        except ImportError:
            return JwxtSessionResponse(
                session_id=None,
                status="DEPENDENCY_MISSING",
                entry_url=validated_url,
                fetched_count=0,
                max_items=resolved_max_items,
                keep_open_after_capture=bool(keep_open_after_capture),
                warnings=[
                    "当前运行环境未安装可选依赖 Playwright，已自动降级（不影响现有 20 条核验、公开链接抓取与文件上传解析功能）。"
                ],
                message=(
                    "尚未安装可选浏览器自动化依赖 Playwright，无法弹出教务系统登录窗口。"
                    f"如需启用，请在本机执行：{PLAYWRIGHT_INSTALL_HINT}，完成后重试；"
                    "或直接在教务系统复制通知正文粘贴至下方。"
                ),
                compliance_note=JWXT_FETCH_COMPLIANCE_NOTE,
                install_hint=PLAYWRIGHT_INSTALL_HINT,
                can_capture_current=False,
                browser_closed=True,
                updated_at=_utc_now_iso(),
            )

        keywords = list(notice_keywords) if notice_keywords else ["交换", "交流", "选派", "赴境外", "赴国（境）外"]

        # Cancel any lingering active session so we never leak multiple headed browser windows
        active_to_cancel: list[_JwxtSessionRecord] = []
        with self._lock:
            self._prune_old_sessions_locked()
            for existing in self._sessions.values():
                if not existing.done_event.is_set():
                    existing.cancel_event.set()
                    active_to_cancel.append(existing)
        for existing in active_to_cancel:
            existing.done_event.wait(timeout=3.0)

        session_id = f"jwxt-{uuid.uuid4().hex[:12]}"
        record = _JwxtSessionRecord(
            session_id=session_id,
            entry_url=validated_url,
            section_keyword=(section_keyword or "学生交流公告 / 教务部公告").strip(),
            notice_keywords=keywords,
            timeout_seconds=timeout_seconds,
            max_items=resolved_max_items,
            keep_open_after_capture=bool(keep_open_after_capture),
            auto_locate=bool(auto_locate),
            status="STARTING",
            message="正在本机启动临时无痕浏览器窗口并打开教务系统入口，请稍候...",
        )

        with self._lock:
            self._sessions[session_id] = record

        worker = threading.Thread(
            target=self._run_session_worker,
            args=(record, sync_playwright_factory),
            name=f"exchangepilot-{session_id}",
            daemon=True,
        )
        record.worker_thread = worker
        worker.start()

        # Give the worker a brief moment to catch immediate missing Chromium binary errors
        deadline = time.monotonic() + 0.35
        while time.monotonic() < deadline and not record.done_event.is_set():
            with self._lock:
                if record.status != "STARTING":
                    break
            time.sleep(0.03)

        with self._lock:
            return record.to_response()

    def get_session(self, session_id: str) -> JwxtSessionResponse | None:
        with self._lock:
            rec = self._sessions.get(session_id)
            return rec.to_response() if rec is not None else None

    def capture_current(
        self,
        session_id: str,
        *,
        keep_open: bool | None = None,
        wait_seconds: float = 12.0,
    ) -> JwxtSessionResponse | None:
        with self._lock:
            rec = self._sessions.get(session_id)
            if rec is None:
                return None
            if rec.done_event.is_set():
                return rec.to_response()
            rec.capture_keep_open_override = keep_open
            rec.capture_ack_event.clear()
            rec.capture_event.set()

        # Wait until either this capture finishes (browser may stay open) or the session ends
        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            if rec.capture_ack_event.is_set() or rec.done_event.is_set():
                break
            rec.capture_ack_event.wait(timeout=0.05)

        with self._lock:
            return rec.to_response()

    def finish_session(self, session_id: str, *, wait_seconds: float = 6.0) -> JwxtSessionResponse | None:
        with self._lock:
            rec = self._sessions.get(session_id)
            if rec is None:
                return None
            if rec.done_event.is_set():
                return rec.to_response()
            rec.finish_event.set()

        rec.done_event.wait(timeout=wait_seconds)
        with self._lock:
            return rec.to_response()

    def cancel_session(self, session_id: str, *, wait_seconds: float = 6.0) -> JwxtSessionResponse | None:
        with self._lock:
            rec = self._sessions.get(session_id)
            if rec is None:
                return None
            if rec.done_event.is_set():
                return rec.to_response()
            rec.cancel_event.set()

        rec.done_event.wait(timeout=wait_seconds)
        with self._lock:
            return rec.to_response()

    def _append_fetched_notice(
        self,
        record: _JwxtSessionRecord,
        extracted: ExtractedNoticeContent,
        final_url: str,
    ) -> tuple[bool, int]:
        """Append a newly extracted notice to ``record.fetched_items`` with deduplication."""
        _infer_notice_title(extracted)
        fp = _notice_fingerprint(extracted.title, extracted.raw_text)
        with self._lock:
            if fp in record.fetched_fingerprints:
                return False, len(record.fetched_items)
            item = JwxtFetchedNoticeItem(
                title=extracted.title,
                published_date=extracted.published_date,
                source_url=final_url or record.entry_url,
                raw_text=extracted.raw_text,
                attachments=list(extracted.attachments),
                warnings=list(extracted.warnings),
                captured_at=_utc_now_iso(),
            )
            record.fetched_fingerprints.add(fp)
            record.fetched_items.append(item)
            record.fetched_count = len(record.fetched_items)
            record.current_url = final_url or record.current_url
            record.title = item.title
            record.published_date = item.published_date
            record.source_url = item.source_url
            record.raw_text = item.raw_text
            record.attachments = list(item.attachments)
            record.warnings = list(item.warnings)
            record.updated_at = _utc_now_iso()
            return True, len(record.fetched_items)

    def shutdown_all(self) -> None:
        """Force-close all active ephemeral browser sessions (called on FastAPI shutdown)."""
        with self._lock:
            records = list(self._sessions.values())
            for rec in records:
                rec.cancel_event.set()
        for rec in records:
            rec.done_event.wait(timeout=4.0)

    def _update(
        self,
        record: _JwxtSessionRecord,
        *,
        status: JwxtSessionStatus | None = None,
        current_url: str | None = None,
        title: str | None = None,
        published_date: str | None = None,
        source_url: str | None = None,
        raw_text: str | None = None,
        attachments: list[FetchedAttachment] | None = None,
        fetched_count: int | None = None,
        warnings: list[str] | None = None,
        message: str | None = None,
        install_hint: str | None = None,
        can_capture_current: bool | None = None,
        browser_closed: bool | None = None,
    ) -> None:
        with self._lock:
            if status is not None:
                record.status = status
            if current_url is not None:
                record.current_url = current_url
            if title is not None:
                record.title = title
            if published_date is not None:
                record.published_date = published_date
            if source_url is not None:
                record.source_url = source_url
            if raw_text is not None:
                record.raw_text = raw_text
            if attachments is not None:
                record.attachments = attachments
            if fetched_count is not None:
                record.fetched_count = max(0, int(fetched_count))
            if warnings is not None:
                record.warnings = warnings
            if message is not None:
                record.message = message
            if install_hint is not None:
                record.install_hint = install_hint
            if can_capture_current is not None:
                record.can_capture_current = can_capture_current
            if browser_closed is not None:
                record.browser_closed = browser_closed
            record.updated_at = _utc_now_iso()

    def _run_session_worker(
        self,
        record: _JwxtSessionRecord,
        sync_playwright_factory: Any,
    ) -> None:
        pw_cm: Any = None
        pw_instance: Any = None
        browser: Any = None
        context: Any = None
        page: Any = None

        try:
            pw_cm = sync_playwright_factory()
            pw_instance = pw_cm.start()

            # Headed ephemeral browser (headless=False) with NO user_data_dir / NO storage_state.
            # Prefers system Edge / Chrome first, then falls back to Playwright bundled Chromium.
            browser = _launch_headed_browser(pw_instance)
            context = browser.new_context()
            page = context.new_page()

            try:
                page.goto(record.entry_url, wait_until="domcontentloaded", timeout=25000)
            except Exception as nav_exc:
                # Even if initial redirect/load takes time, let user continue in visible window if page exists
                logger.info("Initial JWXT navigation notice (%s); keeping window open for user.", type(nav_exc).__name__)

            login_goal_desc = (
                "登录后可直接在弹出窗口中不限次数切换并读取多条公告正文，用完点击「完成并关闭窗口」即可"
                if record.keep_open_after_capture
                else "登录后系统将自动查找最新交换/交流公告并立即关闭窗口"
            )
            self._update(
                record,
                status="WAITING_LOGIN",
                current_url=_safe_page_url(page) or record.entry_url,
                can_capture_current=False,
                message=(
                    f"已在本机弹出官方临时浏览器窗口。请在弹出的窗口中手动完成 NetID 登录（含扫码或二次验证）；"
                    f"{login_goal_desc}。"
                ),
            )

            deadline = time.monotonic() + record.timeout_seconds
            auto_search_attempted = False
            active_page = page

            while time.monotonic() < deadline:
                if record.cancel_event.is_set():
                    self._update(
                        record,
                        status="CANCELLED",
                        fetched_count=len(record.fetched_items),
                        can_capture_current=False,
                        message="已取消教务系统拉取，并立即关闭临时浏览器与清空内存态。",
                    )
                    return

                if record.finish_event.is_set():
                    count_now = len(record.fetched_items)
                    self._update(
                        record,
                        status="COMPLETED" if count_now > 0 else "CANCELLED",
                        fetched_count=count_now,
                        can_capture_current=False,
                        message=(
                            f"已完成本次拉取（共读取 {count_now} 条公告），并已立即关闭临时浏览器窗口、销毁内存态。"
                            if count_now > 0
                            else "已结束本次会话并立即关闭临时浏览器窗口（未读取通知）。"
                        ),
                    )
                    return

                # Pump Playwright sync_api event loop before inspecting context.pages / page.url
                # so manual user navigations (e.g. #/login -> CAS -> #/student) and manual window
                # closes are always reflected immediately instead of reading stale cached URLs.
                _pump_playwright_events(active_page, ms=40)

                # Check if user closed the popup browser manually
                try:
                    pages_now = [
                        p
                        for p in (getattr(context, "pages", []) or [])
                        if not _is_page_closed(p)
                    ]
                    if not pages_now:
                        count_now = len(record.fetched_items)
                        self._update(
                            record,
                            status="COMPLETED" if count_now > 0 else "CANCELLED",
                            fetched_count=count_now,
                            can_capture_current=False,
                            message=(
                                f"检测到临时浏览器窗口已关闭，已保留本次拉取的 {count_now} 条公告并清理内存态。"
                                if count_now > 0
                                else "检测到临时浏览器窗口已被手动关闭，本次会话已安全结束。"
                            ),
                        )
                        return
                    active_page = pages_now[-1]
                except Exception:
                    active_page = page

                cur_url = _safe_page_url(active_page)
                if cur_url:
                    self._update(record, current_url=cur_url)

                # Explicit user capture trigger: single-item close OR multi-item continuous append
                if record.capture_event.is_set():
                    _pump_playwright_events(active_page, ms=50)
                    override_keep = record.capture_keep_open_override
                    record.capture_keep_open_override = None
                    effective_keep_open = (
                        record.keep_open_after_capture
                        if override_keep is None
                        else bool(override_keep)
                    )

                    if _is_still_on_login_page(active_page):
                        record.capture_event.clear()
                        self._update(
                            record,
                            warnings=["当前窗口仍停留在统一身份认证登录页，请先完成登录并打开目标通知后再点击读取。"],
                            message="当前窗口尚未完成登录，请先在弹出窗口中完成 NetID 登录并打开目标通知。",
                        )
                        record.capture_ack_event.set()
                        _sleep_and_pump(active_page, self._poll_interval)
                        continue

                    extracted, final_url = _extract_best_content_from_page(active_page)
                    if extracted is None or len(re.sub(r"\s+", "", extracted.raw_text)) < 15:
                        record.capture_event.clear()
                        self._update(
                            record,
                            status="WAITING_USER_OPEN_NOTICE",
                            can_capture_current=True,
                            warnings=["当前打开的页面未识别出足够正文，请确认已在弹出窗口中点开通知正文详情页后再试。"],
                            message="未能从当前页面提取到有效正文，请确认已点开通知详情页后再次点击读取。",
                        )
                        record.capture_ack_event.set()
                        _sleep_and_pump(active_page, self._poll_interval)
                        continue
                    if _looks_like_unopened_dashboard(extracted.raw_text):
                        record.capture_event.clear()
                        self._update(
                            record,
                            status="WAITING_USER_OPEN_NOTICE",
                            can_capture_current=True,
                            warnings=["当前窗口停留在教务系统首页，请先点开目标通知正文后再点击读取。"],
                            message="已检测到您登录成功，请先在弹出窗口的「教务部公告」或「院系公告」中点开 1 条通知正文，再点读取。",
                        )
                        record.capture_ack_event.set()
                        _sleep_and_pump(active_page, self._poll_interval)
                        continue

                    added, total_now = self._append_fetched_notice(record, extracted, final_url)
                    record.capture_event.clear()

                    if not added:
                        # Still refresh top-level fields to this notice so user sees it loaded cleanly
                        with self._lock:
                            record.current_url = final_url or record.current_url
                            record.title = extracted.title
                            record.published_date = extracted.published_date
                            record.source_url = final_url or record.entry_url
                            record.raw_text = extracted.raw_text
                            record.attachments = list(extracted.attachments)
                            record.warnings = list(extracted.warnings)
                            record.updated_at = _utc_now_iso()
                        self._update(
                            record,
                            status="WAITING_USER_OPEN_NOTICE",
                            can_capture_current=True,
                            message=f"已重新载入该条公告（本次累计已读取 {total_now} 条）。您可在弹出窗口切换其他通知继续点击「读取当前已打开页面」，全部完成后点「完成并关闭窗口」。",
                        )
                        record.capture_ack_event.set()
                        _sleep_and_pump(active_page, self._poll_interval)
                        continue

                    reached_cap = record.max_items is not None and total_now >= record.max_items
                    should_stay_open = effective_keep_open and not reached_cap
                    if should_stay_open:
                        self._update(
                            record,
                            status="WAITING_USER_OPEN_NOTICE",
                            can_capture_current=True,
                            message=(
                                f"已读取第 {total_now} 条公告并回填下方解析框，临时窗口保持开启。"
                                "您可在教务系统继续点开下一条通知并点「读取当前已打开页面」（不限次数），完成后点「完成并关闭窗口」。"
                            ),
                        )
                        record.capture_ack_event.set()
                        _sleep_and_pump(active_page, self._poll_interval)
                        continue

                    self._update(
                        record,
                        status="COMPLETED",
                        can_capture_current=False,
                        message=(
                            f"已读取当前页面（本次共 {total_now} 条），并已立即关闭临时浏览器窗口、销毁内存态。"
                        ),
                    )
                    record.capture_ack_event.set()
                    return

                # Automatic Phase 1: once login finishes, allow SPA dashboard to render then locate matching notices
                if not auto_search_attempted and not _is_still_on_login_page(active_page):
                    # Brief settle check: Vue hash-router redirects from /jwxt/ -> /jwxt/#/login shortly after load
                    _pump_playwright_events(active_page, ms=1200)
                    if _is_still_on_login_page(active_page):
                        _sleep_and_pump(active_page, self._poll_interval)
                        continue

                    auto_search_attempted = True
                    if not record.auto_locate:
                        self._update(
                            record,
                            status="WAITING_USER_OPEN_NOTICE",
                            current_url=_safe_page_url(active_page) or cur_url,
                            can_capture_current=True,
                            message=(
                                "已检测到登录成功。请在弹出窗口中点开任意通知，再点下方「读取当前已打开页面」"
                                "（不限次数，读取后窗口保持开启，全部完成后点「完成并关闭窗口」）。"
                            ),
                        )
                        _sleep_and_pump(active_page, self._poll_interval)
                        continue

                    auto_cap = record.max_items if record.max_items is not None else 1
                    self._update(
                        record,
                        status="SEARCHING_NOTICE",
                        current_url=_safe_page_url(active_page) or cur_url,
                        can_capture_current=True,
                        message="已检测到登录成功，正在目标公告栏自动定位最新交换/交流通知...",
                    )

                    auto_results = _auto_find_and_extract_notices(
                        context,
                        active_page,
                        section_keyword=record.section_keyword,
                        notice_keywords=record.notice_keywords,
                        max_items=auto_cap,
                    )

                    for extracted, final_url in auto_results:
                        self._append_fetched_notice(record, extracted, final_url)

                    total_auto = len(record.fetched_items)
                    if total_auto > 0:
                        reached_cap = record.max_items is not None and total_auto >= record.max_items
                        if not record.keep_open_after_capture or reached_cap:
                            self._update(
                                record,
                                status="COMPLETED",
                                can_capture_current=False,
                                message=(
                                    f"已自动提取 {total_auto} 条交换/交流公告正文，并立即关闭临时浏览器窗口、销毁全部内存会话态。"
                                ),
                            )
                            return

                        self._update(
                            record,
                            status="WAITING_USER_OPEN_NOTICE",
                            current_url=_safe_page_url(active_page) or cur_url,
                            can_capture_current=True,
                            message=(
                                f"已自动读取第 {total_auto} 条公告并回填下方解析框；临时窗口保持开启，"
                                "您可继续点开「教务部公告 / 院系公告」中任意其他通知并点「读取当前已打开页面」（不限次数），完成后点「完成并关闭窗口」。"
                            ),
                        )
                        _sleep_and_pump(active_page, self._poll_interval)
                        continue

                    # Resilient Phase 2 fallback: keep browser open and invite user to open notices
                    self._update(
                        record,
                        status="WAITING_USER_OPEN_NOTICE",
                        current_url=_safe_page_url(active_page) or cur_url,
                        can_capture_current=True,
                        message=(
                            "已检测到登录成功，请在弹出的教务系统窗口中点开您想核验的通知，"
                            + (
                                "再点击下方「读取当前已打开页面」（不限次数，抓完后点「完成并关闭窗口」）。"
                                if record.keep_open_after_capture
                                else "然后点击下方「读取当前已打开页面」按钮。"
                            )
                        ),
                    )

                _sleep_and_pump(active_page, self._poll_interval)

            # Timeout reached
            count_now = len(record.fetched_items)
            self._update(
                record,
                status="COMPLETED" if count_now > 0 else "TIMEOUT",
                fetched_count=count_now,
                can_capture_current=False,
                message=(
                    f"会话已达 {record.timeout_seconds} 秒上限，已保留本次拉取的 {count_now} 条公告并自动关闭临时浏览器。"
                    if count_now > 0
                    else f"等待登录或打开通知已超过 {record.timeout_seconds} 秒，已自动关闭临时浏览器并清理会话。"
                ),
            )
        except Exception as exc:
            if _is_missing_browser_error(exc):
                self._update(
                    record,
                    status="DEPENDENCY_MISSING",
                    fetched_count=0,
                    install_hint=PLAYWRIGHT_INSTALL_HINT,
                    can_capture_current=False,
                    warnings=["本机未找到可用的系统 Edge / Chrome，且尚未下载 Playwright Chromium 浏览器内核。"],
                    message=(
                        "本机未找到可用的系统 Edge / Chrome 或 Playwright Chromium 浏览器内核，无法弹出教务系统登录窗口。"
                        f"请安装 Edge/Chrome 或在本机执行：{PLAYWRIGHT_INSTALL_HINT} 后重试，也可手动复制通知正文粘贴。"
                    ),
                )
            else:
                logger.warning("JWXT interactive session failed (%s).", type(exc).__name__)
                self._update(
                    record,
                    status="ERROR",
                    fetched_count=0,
                    can_capture_current=False,
                    message=f"教务系统交互拉取未能完成（{type(exc).__name__}），临时窗口已清理。您可重试或直接复制正文粘贴。",
                )
        finally:
            # Unconditionally destroy ephemeral context, close browser, and stop Playwright
            for resource_name, obj, method in (
                ("context", context, "close"),
                ("browser", browser, "close"),
                ("playwright", pw_instance, "stop"),
            ):
                if obj is None:
                    continue
                try:
                    fn = getattr(obj, method, None)
                    if callable(fn):
                        fn()
                except Exception as close_exc:
                    logger.debug("Ignoring cleanup error for %s: %s", resource_name, type(close_exc).__name__)

            self._update(record, browser_closed=True, can_capture_current=False)
            record.capture_ack_event.set()
            record.done_event.set()


# Module-level singleton manager (in-memory only; zero disk persistence)
_session_manager = JwxtInteractiveSessionManager()


def get_jwxt_session_manager() -> JwxtInteractiveSessionManager:
    """Return process-wide in-memory JWXT interactive session manager."""
    return _session_manager
