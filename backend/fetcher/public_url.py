"""Compliant single-page public notice URL extractor (Module A).

Strict guardrails:
- Hard-coded MAX_FETCH_ITEMS = 1: reads at most 1 URL per request, never paginates,
  never crawls sub-links, and never auto-downloads attachment binaries.
- SSRF defense-in-depth:
  * Only http/https schemes allowed; userinfo (@) rejected.
  * Domain allowlist defaults strictly to *.sysu.edu.cn (extensible via env var).
  * Every hop (initial URL + up to 3 redirects) is DNS-resolved and checked against
    private, loopback, link-local, CGNAT, multicast, unspecified, and reserved IP ranges.
  * Redirects <= 3, timeout 12s, response body cap 2MB, polite User-Agent.
- CAS/NetID auth detection: 401/403, redirects to cas.sysu.edu.cn / NetID login, or
  inline CAS login forms stop immediately (no retry, no bypass) and return AUTH_REQUIRED.
- Pure-stdlib html.parser DOM cleaner (zero extra mandatory dependencies).
"""

from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

import httpx

from backend.config import get_settings
from backend.schemas.fetch import (
    MAX_FETCH_ITEMS,
    PUBLIC_FETCH_COMPLIANCE_NOTE,
    FetchedAttachment,
    FetchPublicUrlResponse,
)

MAX_REDIRECTS: int = 3
FETCH_TIMEOUT_SECONDS: float = 12.0
MAX_RESPONSE_BYTES: int = 2 * 1024 * 1024  # 2 MiB hard cap
POLITE_USER_AGENT: str = (
    "ExchangePilot/1.0 (+SYSU Exchange Eligibility Workbench; user-triggered single-notice fetch; max=1)"
)

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
# RFC 2544 benchmark range widely used by local Clash / Mihomo / Sing-box TUN Fake-IP DNS
_TUN_FAKE_IP_NETWORK = ipaddress.ip_network("198.18.0.0/15")

_AUTH_HOST_MARKERS: tuple[str, ...] = (
    "cas.sysu.edu.cn",
    "sso.sysu.edu.cn",
    "auth.sysu.edu.cn",
    "idp.sysu.edu.cn",
    "login.sysu.edu.cn",
)
_AUTH_PATH_MARKERS: tuple[str, ...] = (
    "/cas/login",
    "/caslogin",
    "/sso/login",
    "/auth/login",
    "/oauth/authorize",
    "/netid/login",
    "/user/login",
)

_ATTACHMENT_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".pdf",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".ppt",
        ".pptx",
        ".zip",
        ".rar",
        ".7z",
        ".txt",
        ".csv",
    }
)

_VOID_HTML_TAGS: frozenset[str] = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)

_DROP_TAGS: frozenset[str] = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "canvas",
        "iframe",
        "object",
        "embed",
        "audio",
        "video",
        "head",
    }
)

_CHROME_TAGS: frozenset[str] = frozenset({"header", "footer", "nav", "aside", "form"})

_NOISE_ATTR_RE = re.compile(
    r"(?:^|[\s_-])("
    r"header|top-header|footer|footer-bg|navbar|nav-menu|main-menu|level-menu|"
    r"sidebar|outsidebar|breadcrumb|pager-previous-next|pagenav|share-content|share-1|"
    r"toplinks|copyright|search-block|search_block|language-switcher|visually-hidden|"
    r"weixinblock|weixinimg|banner|skip-link|back-to-top|related-links|friendly-link"
    r")(?:$|[\s_-])",
    flags=re.IGNORECASE,
)

_MAIN_BODY_CLASS_PRIORITY: tuple[str, ...] = (
    "field-body",
    "article-content",
    "v_news_content",
    "wp_articlecontent",
    "news-content",
    "notice-content",
    "detail-content",
    "content-body",
    "trs_editor",
    "article-body",
    "post-content",
    "entry-content",
    "rich_media_content",
)

_ATTACHMENT_CONTAINER_HINTS: tuple[str, ...] = (
    "field-attachments",
    "attachment",
    "attachments",
    "fujian",
    "annex",
    "file-list",
    "download-list",
)

_DATE_LABELED_RE = re.compile(
    r"(?:发布(?:日期|时间)|发表(?:日期|时间)|更新(?:日期|时间)|日期|时间)\s*[：:]\s*"
    r"(20\d{2})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})"
)
_DATE_PLAIN_RE = re.compile(r"\b(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b")
_CHARSET_META_RE = re.compile(
    rb"""charset\s*=\s*["']?\s*([A-Za-z0-9._-]+)""",
    flags=re.IGNORECASE,
)


class _ResponseTooLargeError(Exception):
    """Raised when an upstream response exceeds MAX_RESPONSE_BYTES."""


@dataclass
class _HttpFetchResult:
    status_code: int
    headers: dict[str, str]
    content: bytes
    encoding: str | None = None
    url: str = ""


@dataclass
class ExtractedNoticeContent:
    """Cleaned single-notice content extracted from HTML."""

    title: str | None
    published_date: str | None
    raw_text: str
    attachments: list[FetchedAttachment]
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 1. URL & SSRF Validation
# ---------------------------------------------------------------------------


def _is_tun_fake_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if IP falls in 198.18.0.0/15 (local proxy TUN Fake-IP pool)."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return _is_tun_fake_ip(ip_obj.ipv4_mapped)
    return isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _TUN_FAKE_IP_NETWORK


def _is_disallowed_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_tun_fake_ip: bool = False,
) -> bool:
    """Return True for any private, loopback, link-local, CGNAT, reserved, or non-global IP."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return _is_disallowed_ip(ip_obj.ipv4_mapped, allow_tun_fake_ip=allow_tun_fake_ip)
    if allow_tun_fake_ip and _is_tun_fake_ip(ip_obj):
        return False
    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    ):
        return True
    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NETWORK:
        return True
    return False


def _resolve_host_ips(hostname: str, port: int = 443) -> list[str]:
    """Resolve hostname via system DNS into unique IP strings (mockable in unit tests)."""
    infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and isinstance(sockaddr[0], str):
            ip_str = sockaddr[0].split("%", 1)[0]
            if ip_str not in ips:
                ips.append(ip_str)
    return ips


def is_auth_login_url(url: str) -> bool:
    """Return True if URL clearly points to SYSU CAS / NetID / SSO or SPA hash login."""
    parsed = urlsplit((url or "").strip())
    host = (parsed.hostname or "").lower()
    path = (parsed.path or "").lower()
    query = (parsed.query or "").lower()
    fragment = (parsed.fragment or "").lower()

    if any(host == m or host.endswith("." + m) for m in _AUTH_HOST_MARKERS):
        return True
    if host.startswith("cas.") or ".cas." in host or host.startswith("sso."):
        return True
    if any(marker in path for marker in _AUTH_PATH_MARKERS):
        return True
    # Vue/SPA hash-router login pages such as https://jwxt.sysu.edu.cn/jwxt/#/login
    if fragment:
        frag_path = fragment.split("?", 1)[0].lstrip("!")
        if (
            frag_path in ("/login", "login", "/sso", "/auth", "/cas/login")
            or frag_path.endswith("/login")
            or any(marker in frag_path for marker in _AUTH_PATH_MARKERS)
        ):
            return True
    if "service=" in query and ("cas" in host or "login" in path or "login" in fragment):
        return True
    return False


_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", flags=re.IGNORECASE | re.DOTALL)
_LOGGED_IN_PORTAL_MARKERS: tuple[str, ...] = (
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


def is_auth_login_html(html_text: str, title: str | None = None) -> bool:
    """Detect HTTP 200 inline CAS / NetID / SPA SSO login pages without attempting auth."""
    combined_title = (title or "").lower()
    raw_html = html_text or ""
    # Strip <script>/<style> so SPA JS bundles mentioning "cas.sysu.edu.cn" or "NetID登录"
    # never cause false positives on already-logged-in pages.
    cleaned_html = _SCRIPT_STYLE_RE.sub("", raw_html)
    snippet = cleaned_html[:24000].lower()

    # Authenticated JWXT dashboard/portal pages (e.g. /jwxt/#/student) may contain hidden
    # password-change modals; never misclassify them as login pages.
    if sum(1 for marker in _LOGGED_IN_PORTAL_MARKERS if marker in snippet) >= 2:
        return False

    has_password_input = 'type="password"' in snippet or "type='password'" in snippet
    if has_password_input:
        auth_signals = (
            "统一身份认证",
            "cas.sysu.edu.cn",
            "netid",
            "中央认证",
            "统一门户登录",
            "id=\"fm1\"",
        )
        if any(sig in combined_title for sig in ("统一身份认证", "cas", "登录", "login")):
            return True
        return sum(1 for sig in auth_signals if sig in snippet) >= 2

    # SPA SSO gateway landing pages (e.g. jwxt.sysu.edu.cn/jwxt/#/login) show a "NetID登录"
    # button without an inline password input; guard against false positives on notice articles
    # that mention "请使用NetID登录问卷" in prose.
    if (
        "netid登录" in snippet
        and "用户登录" in snippet
        and "<article" not in snippet
        and "field-body" not in snippet
        and "选派对象" not in snippet
        and "报名条件" not in snippet
    ):
        return True
    return False


def validate_public_notice_url(
    raw_url: str,
    *,
    allowed_domains: tuple[str, ...] | None = None,
    check_dns: bool = True,
) -> tuple[str | None, str | None, str | None]:
    """Validate URL against scheme, allowlist, CAS login, and SSRF DNS rules.

    Returns ``(normalized_url, error_status, error_message)`` where ``error_status``
    is ``None`` when valid, or one of ``"BLOCKED_DOMAIN"``, ``"AUTH_REQUIRED"``,
    ``"FETCH_ERROR"``.
    """
    url = (raw_url or "").strip()
    if not url:
        return None, "FETCH_ERROR", "请输入待提取的公开通知网页链接。"

    if "\\" in url or any(ch.isspace() or ord(ch) < 32 for ch in url):
        return None, "BLOCKED_DOMAIN", "链接包含非法空白或控制字符，出于安全策略已拦截。"

    parsed = urlsplit(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return (
            None,
            "BLOCKED_DOMAIN",
            f"出于安全限制，仅允许 http / https 协议的公开通知链接（已拦截协议：{scheme or '无'}）。",
        )

    if parsed.username is not None or parsed.password is not None:
        return None, "BLOCKED_DOMAIN", "链接禁止携带用户信息段（@），出于安全策略已拦截。"

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        return None, "BLOCKED_DOMAIN", "链接缺少合法主机域名，已拦截。"

    if hostname == "localhost" or hostname.endswith(".localhost") or hostname.endswith(".local"):
        return None, "BLOCKED_DOMAIN", "禁止访问本机或局域网保留主机名（SSRF 安全防护已拦截）。"

    # Reject raw IP literals immediately (with specific SSRF hint for private/loopback IPs)
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_disallowed_ip(literal_ip):
            return (
                None,
                "BLOCKED_DOMAIN",
                f"检测到私网/环回/保留 IP 地址（{hostname}），已触发 SSRF 防护拦截。",
            )
        return (
            None,
            "BLOCKED_DOMAIN",
            "出于安全白名单限制，不允许直接抓取纯 IP 地址链接，请提供 *.sysu.edu.cn 官方域名通知链接。",
        )

    # Detect direct CAS/NetID login URL before domain/DNS fetch
    if is_auth_login_url(url):
        return (
            None,
            "AUTH_REQUIRED",
            "该链接指向校内统一身份认证（CAS / NetID）登录页，公开通道不自动登录或绕过认证；"
            "请改用「通道 B：教务系统弹窗自登录拉取（限最新 1 条）」或手动复制正文粘贴。",
        )

    domains = allowed_domains if allowed_domains is not None else get_settings().resolved_allowed_fetch_domains()
    domain_allowed = any(hostname == suffix or hostname.endswith("." + suffix) for suffix in domains)
    if not domain_allowed:
        display_domains = "、".join(f"*.{d}" for d in domains)
        return (
            None,
            "BLOCKED_DOMAIN",
            f"域名「{hostname}」不在默认安全白名单（{display_domains}）内，已拒绝抓取。"
            "如需处理其他高校页面，请手动复制正文或上传 PDF/Word 文件至视图 2。",
        )

    if check_dns:
        port = parsed.port or (443 if scheme == "https" else 80)
        try:
            resolved_ips = _resolve_host_ips(hostname, port)
        except OSError:
            return (
                None,
                "FETCH_ERROR",
                f"无法解析域名「{hostname}」的 DNS 地址，请检查网络连接或确认链接是否可从当前网络访问。",
            )

        if not resolved_ips:
            return None, "FETCH_ERROR", f"域名「{hostname}」未返回有效 DNS 记录。"

        for ip_str in resolved_ips:
            try:
                ip_obj = ipaddress.ip_address(ip_str)
            except ValueError:
                return None, "BLOCKED_DOMAIN", f"域名「{hostname}」解析出异常地址，已拦截。"
            if _is_disallowed_ip(ip_obj, allow_tun_fake_ip=True):
                return (
                    None,
                    "BLOCKED_DOMAIN",
                    f"域名「{hostname}」解析到内网/环回/保留 IP（{ip_str}），已触发 SSRF 安全拦截。",
                )

    return url, None, None


# ---------------------------------------------------------------------------
# 2. Pure-Stdlib HTML DOM Tree & Notice Extractor
# ---------------------------------------------------------------------------


@dataclass
class _MiniNode:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[_MiniNode | str] = field(default_factory=list)
    parent: _MiniNode | None = None

    def attr(self, name: str) -> str:
        return self.attrs.get(name, "")

    @property
    def classes(self) -> list[str]:
        raw = self.attrs.get("class", "")
        return [c.strip().lower() for c in raw.split() if c.strip()]

    @property
    def id_lower(self) -> str:
        return self.attrs.get("id", "").strip().lower()

    def iter_elements(self):
        yield self
        for child in self.children:
            if isinstance(child, _MiniNode):
                yield from child.iter_elements()

    def text_content(self) -> str:
        parts: list[str] = []
        for child in self.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.tag == "br":
                parts.append("\n")
            elif child.tag not in _DROP_TAGS:
                parts.append(child.text_content())
        return "".join(parts)


class _MiniDOMBuilder(HTMLParser):
    """Tolerant stdlib HTML parser producing a lightweight DOM tree."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _MiniNode(tag="document")
        self._stack: list[_MiniNode] = [self.root]
        self._skip_depth: int = 0
        self.title_parts: list[str] = []
        self._in_title: bool = False
        self.meta_tags: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs if k}

        if tag_l == "meta":
            self.meta_tags.append(attr_map)
            return

        if tag_l == "title":
            self._in_title = True
            return

        if self._skip_depth > 0:
            if tag_l not in _VOID_HTML_TAGS:
                self._skip_depth += 1
            return

        if tag_l in _DROP_TAGS:
            if tag_l not in _VOID_HTML_TAGS:
                self._skip_depth = 1
            return

        node = _MiniNode(tag=tag_l, attrs=attr_map, parent=self._stack[-1])
        self._stack[-1].children.append(node)
        if tag_l not in _VOID_HTML_TAGS:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs if k}
        if tag_l == "meta":
            self.meta_tags.append(attr_map)
            return
        if self._skip_depth > 0 or tag_l in _DROP_TAGS:
            return
        node = _MiniNode(tag=tag_l, attrs=attr_map, parent=self._stack[-1])
        self._stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l == "title":
            self._in_title = False
            return
        if self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if tag_l in _VOID_HTML_TAGS:
            return
        # Pop matching tag (tolerant to minor unclosed tags)
        for idx in range(len(self._stack) - 1, 0, -1):
            if self._stack[idx].tag == tag_l:
                del self._stack[idx:]
                break

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
            return
        if self._skip_depth > 0:
            return
        if data:
            self._stack[-1].children.append(data)


def _is_noise_node(node: _MiniNode) -> bool:
    if node.tag in _DROP_TAGS or node.tag in _CHROME_TAGS:
        return True
    role = node.attr("role").lower()
    if role in ("navigation", "banner", "contentinfo", "search", "complementary"):
        return True
    style = node.attr("style").replace(" ", "").lower()
    if "display:none" in style or "visibility:hidden" in style:
        return True
    marker_text = f"{node.id_lower} {' '.join(node.classes)} {node.attr('data-block-plugin-id').lower()}"
    if _NOISE_ATTR_RE.search(marker_text):
        return True
    return False


def _has_noise_ancestor(node: _MiniNode) -> bool:
    cur = node.parent
    while cur is not None and cur.tag != "document":
        if _is_noise_node(cur):
            return True
        cur = cur.parent
    return False


def _clean_inline_whitespace(text: str) -> str:
    cleaned = unescape(text or "").replace("\xa0", " ").replace("\u3000", " ")
    cleaned = re.sub(r"[ \t\r\f\v]+", " ", cleaned)
    return cleaned.strip()


def _normalize_date_tuple(year: str, month: str, day: str) -> str | None:
    try:
        y, m, d = int(year), int(month), int(day)
        if 2000 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{m:02d}-{d:02d}"
    except ValueError:
        return None
    return None


def _extract_title(builder: _MiniDOMBuilder) -> str | None:
    # Priority 1: explicit article title container or h1 inside main/article
    for node in builder.root.iter_elements():
        cls = " ".join(node.classes)
        if "article-title" in cls or "news-title" in cls or "notice-title" in cls:
            candidate = _clean_inline_whitespace(node.text_content())
            if len(candidate) >= 4:
                return candidate

    for node in builder.root.iter_elements():
        if node.tag == "h1" and not _has_noise_ancestor(node):
            candidate = _clean_inline_whitespace(node.text_content())
            if len(candidate) >= 4:
                return candidate

    # Priority 2: og:title meta
    for meta in builder.meta_tags:
        if meta.get("property", "").lower() == "og:title" or meta.get("name", "").lower() == "title":
            candidate = _clean_inline_whitespace(meta.get("content", ""))
            if len(candidate) >= 4:
                return candidate

    # Priority 3: <title> stripped of site suffix
    raw_title = _clean_inline_whitespace("".join(builder.title_parts))
    if raw_title:
        stripped = re.split(r"\s*[|｜\-—_]\s*(?:中山大学|SYSU)", raw_title, maxsplit=1)[0].strip()
        return stripped or raw_title

    return None


def _extract_published_date(builder: _MiniDOMBuilder) -> str | None:
    # Priority 1: article-date / publish-time / <time>
    for node in builder.root.iter_elements():
        cls_id = f"{node.id_lower} {' '.join(node.classes)}"
        if node.tag == "time" or any(
            hint in cls_id for hint in ("article-date", "article-submit", "pubdate", "publish-time", "publish_time", "news-date", "post-date")
        ):
            dt_attr = node.attr("datetime")
            for text_src in (dt_attr, node.text_content()):
                if not text_src:
                    continue
                m = _DATE_LABELED_RE.search(text_src) or _DATE_PLAIN_RE.search(text_src)
                if m:
                    normalized = _normalize_date_tuple(m.group(1), m.group(2), m.group(3))
                    if normalized:
                        return normalized

    # Priority 2: meta article:published_time / pubdate
    for meta in builder.meta_tags:
        key = (meta.get("property") or meta.get("name") or "").lower()
        if any(k in key for k in ("published", "pubdate", "date", "created")):
            m = _DATE_PLAIN_RE.search(meta.get("content", ""))
            if m:
                normalized = _normalize_date_tuple(m.group(1), m.group(2), m.group(3))
                if normalized:
                    return normalized

    # Priority 3: labeled date anywhere in non-noise top text
    full_text = builder.root.text_content()[:3000]
    m = _DATE_LABELED_RE.search(full_text)
    if m:
        return _normalize_date_tuple(m.group(1), m.group(2), m.group(3))
    return None


def _extract_table_lines(table_node: _MiniNode) -> list[str]:
    lines: list[str] = []
    for node in table_node.iter_elements():
        if node.tag == "tr":
            cells: list[str] = []
            for child in node.children:
                if isinstance(child, _MiniNode) and child.tag in ("td", "th"):
                    cell_text = _clean_inline_whitespace(child.text_content())
                    cells.append(cell_text)
            non_empty = [c for c in cells if c]
            if non_empty:
                lines.append(" | ".join(cells).strip(" |"))
    return lines


def _node_to_clean_lines(node: _MiniNode) -> list[str]:
    """Convert a cleaned DOM container into structured text lines preserving paragraphs & tables."""
    lines: list[str] = []
    inline_buf: list[str] = []

    def flush_inline() -> None:
        if not inline_buf:
            return
        text = _clean_inline_whitespace("".join(inline_buf))
        inline_buf.clear()
        if text:
            lines.append(text)

    block_tags = {
        "p",
        "div",
        "section",
        "article",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "li",
        "blockquote",
        "pre",
        "dt",
        "dd",
        "hr",
    }

    def walk(cur: _MiniNode) -> None:
        if _is_noise_node(cur):
            return
        if cur.tag == "table":
            flush_inline()
            lines.extend(_extract_table_lines(cur))
            return
        if cur.tag == "br":
            flush_inline()
            return

        is_block = cur.tag in block_tags
        if is_block:
            flush_inline()

        for child in cur.children:
            if isinstance(child, str):
                inline_buf.append(child)
            elif isinstance(child, _MiniNode):
                walk(child)

        if is_block:
            flush_inline()

    walk(node)
    flush_inline()

    # Deduplicate trivial consecutive blank lines and normalize
    cleaned_lines: list[str] = []
    for line in lines:
        norm = line.strip()
        if not norm:
            continue
        # Avoid exact duplicate adjacent lines caused by nested wrappers
        if cleaned_lines and cleaned_lines[-1] == norm and len(norm) > 20:
            continue
        cleaned_lines.append(norm)
    return cleaned_lines


def _select_main_body_node(builder: _MiniDOMBuilder) -> _MiniNode:
    """Locate the primary notice content container while ignoring header/footer/menu blocks."""
    # Priority 1: SYSU Drupal entity_field:node:body block
    for node in builder.root.iter_elements():
        plugin_id = node.attr("data-block-plugin-id").lower()
        if plugin_id == "entity_field:node:body" and not _has_noise_ancestor(node):
            text_len = len(re.sub(r"\s+", "", node.text_content()))
            if text_len >= 40:
                return node

    # Priority 2: known article body classes (skipping banner/footer field-body blocks)
    best_class_node: _MiniNode | None = None
    best_class_score = 0
    for node in builder.root.iter_elements():
        if _is_noise_node(node) or _has_noise_ancestor(node):
            continue
        cls_set = set(node.classes)
        matched_priority = any(c in cls_set for c in _MAIN_BODY_CLASS_PRIORITY)
        if not matched_priority:
            continue
        # Exclude Drupal banner block's tiny field-body
        if node.parent and node.parent.id_lower == "block-banner":
            continue
        text_len = len(re.sub(r"\s+", "", node.text_content()))
        if text_len > best_class_score:
            best_class_score = text_len
            best_class_node = node

    if best_class_node is not None and best_class_score >= 40:
        return best_class_node

    # Priority 3: <article>, <main>, #content, #main
    for selector_fn in (
        lambda n: n.tag == "article",
        lambda n: n.tag == "main",
        lambda n: n.id_lower in ("content", "main", "article", "news-content"),
    ):
        best_node: _MiniNode | None = None
        best_len = 0
        for node in builder.root.iter_elements():
            if _is_noise_node(node) or _has_noise_ancestor(node):
                continue
            if selector_fn(node):
                text_len = len(re.sub(r"\s+", "", node.text_content()))
                if text_len > best_len:
                    best_len = text_len
                    best_node = node
        if best_node is not None and best_len >= 40:
            return best_node

    # Priority 4: <body> fallback
    for node in builder.root.iter_elements():
        if node.tag == "body":
            return node

    return builder.root


def _extract_attachments(
    builder: _MiniDOMBuilder,
    source_url: str,
    scope_nodes: list[_MiniNode],
) -> list[FetchedAttachment]:
    """Extract official attachment links (metadata ONLY; never downloads files)."""
    attachments: list[FetchedAttachment] = []
    seen_urls: set[str] = set()

    def maybe_add_anchor(anchor: _MiniNode, *, from_attachment_block: bool) -> None:
        href = (anchor.attr("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            return
        abs_url = urljoin(source_url, href)
        parsed = urlsplit(abs_url)
        if parsed.scheme.lower() not in ("http", "https"):
            return

        path_suffix = Path(unquote(parsed.path)).suffix.lower()
        link_text = _clean_inline_whitespace(anchor.text_content()) or _clean_inline_whitespace(
            anchor.attr("title")
        )
        is_attachment_file = path_suffix in _ATTACHMENT_EXTENSIONS
        has_attachment_hint = from_attachment_block or (
            "附件" in link_text and ("download" in parsed.path.lower() or "file" in parsed.path.lower() or bool(path_suffix))
        )

        if not (is_attachment_file or has_attachment_hint):
            return
        if abs_url in seen_urls:
            return
        seen_urls.add(abs_url)

        fallback_name = Path(unquote(parsed.path)).name or abs_url
        display_name = link_text or fallback_name
        attachments.append(
            FetchedAttachment(
                name=display_name,
                url=abs_url,
                file_type=path_suffix or None,
            )
        )

    # 1. Explicit attachment blocks across the page (e.g. Drupal entity_field:node:attachments)
    for node in builder.root.iter_elements():
        if _is_noise_node(node) or _has_noise_ancestor(node):
            continue
        marker = f"{node.id_lower} {' '.join(node.classes)} {node.attr('data-block-plugin-id').lower()}"
        if any(hint in marker for hint in _ATTACHMENT_CONTAINER_HINTS):
            for el in node.iter_elements():
                if el.tag == "a":
                    maybe_add_anchor(el, from_attachment_block=True)

    # 2. Inline attachment links inside article / main content scope
    for scope in scope_nodes:
        for el in scope.iter_elements():
            if el.tag == "a" and not _has_noise_ancestor(el):
                maybe_add_anchor(el, from_attachment_block=False)

    return attachments


def extract_notice_from_html(html_text: str, source_url: str) -> ExtractedNoticeContent:
    """Clean a single notice HTML document into title, date, body plain text, and attachment links."""
    builder = _MiniDOMBuilder()
    builder.feed(html_text or "")
    builder.close()

    title = _extract_title(builder)
    published_date = _extract_published_date(builder)
    body_node = _select_main_body_node(builder)
    lines = _node_to_clean_lines(body_node)

    # Collect attachments from body container + enclosing <article> if present
    scope_nodes: list[_MiniNode] = [body_node]
    cur = body_node.parent
    while cur is not None:
        if cur.tag in ("article", "main"):
            scope_nodes.append(cur)
            break
        cur = cur.parent
    attachments = _extract_attachments(builder, source_url, scope_nodes)

    # Build clean header + body text for direct consumption by View 2 /api/parse-notice
    assembled: list[str] = []
    if title and (not lines or title not in lines[0]):
        assembled.append(title)
    if published_date and not any(published_date in ln for ln in lines[:3]):
        assembled.append(f"发布日期：{published_date}")
    assembled.extend(lines)

    raw_text = "\n".join(assembled).strip()
    warnings: list[str] = []
    if attachments:
        warnings.append(
            f"页面包含 {len(attachments)} 个官方附件链接（已仅提取链接清单供手动查阅，不自动批量下载；"
            "若核心门槛位于附件 PDF/Word 中，请手动下载后上传至视图 2 合并核验）。"
        )
    if len(re.sub(r"\s+", "", raw_text)) < 40:
        warnings.append("提取到的正文内容较短，可能为动态渲染页面或摘要页，建议核对原文或手动补充粘贴。")

    return ExtractedNoticeContent(
        title=title,
        published_date=published_date,
        raw_text=raw_text,
        attachments=attachments,
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# 3. Single-Notice HTTP Fetcher (Manual Redirect + 2MB Cap + Auth Detection)
# ---------------------------------------------------------------------------


def _decode_html_bytes(content: bytes, content_type_header: str | None = None) -> str:
    candidates: list[str] = []
    if content_type_header:
        m = re.search(r"charset\s*=\s*['\"]?([A-Za-z0-9._-]+)", content_type_header, flags=re.IGNORECASE)
        if m:
            candidates.append(m.group(1).strip())
    meta_match = _CHARSET_META_RE.search(content[:4096])
    if meta_match:
        try:
            candidates.append(meta_match.group(1).decode("ascii", errors="ignore").strip())
        except Exception:
            pass
    for fallback in ("utf-8", "utf-8-sig", "gb18030", "gbk"):
        if fallback not in candidates:
            candidates.append(fallback)

    for enc in candidates:
        if not enc:
            continue
        try:
            return content.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return content.decode("utf-8", errors="replace")


def _http_get_once(
    url: str,
    *,
    headers: dict[str, str],
    timeout_seconds: float = FETCH_TIMEOUT_SECONDS,
    max_bytes: int = MAX_RESPONSE_BYTES,
) -> _HttpFetchResult:
    """Perform a single non-redirecting HTTP GET with strict timeout and response size cap."""
    with httpx.Client(
        timeout=timeout_seconds,
        follow_redirects=False,
        headers=headers,
    ) as client:
        with client.stream("GET", url) as resp:
            content_length = resp.headers.get("content-length")
            if content_length:
                try:
                    if int(content_length) > max_bytes:
                        raise _ResponseTooLargeError(f"Content-Length {content_length} exceeds {max_bytes}")
                except ValueError:
                    pass

            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise _ResponseTooLargeError(f"Response stream exceeded {max_bytes} bytes")
                chunks.append(chunk)

            lower_headers = {k.lower(): v for k, v in resp.headers.items()}
            return _HttpFetchResult(
                status_code=resp.status_code,
                headers=lower_headers,
                content=b"".join(chunks),
                encoding=resp.encoding,
                url=str(resp.url),
            )


def fetch_public_notice_url(
    url: str,
    *,
    allowed_domains: tuple[str, ...] | None = None,
) -> FetchPublicUrlResponse:
    """Fetch and clean exactly ONE public notice webpage with full SSRF & auth compliance."""
    # Enforce hard single-item limit constant
    assert MAX_FETCH_ITEMS == 1

    current_url, err_status, err_msg = validate_public_notice_url(
        url,
        allowed_domains=allowed_domains,
        check_dns=True,
    )
    if err_status is not None or current_url is None:
        return FetchPublicUrlResponse(
            status=err_status or "FETCH_ERROR",  # type: ignore[arg-type]
            source_url=(url or "").strip(),
            fetched_count=0,
            message=err_msg or "链接校验失败。",
            compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
        )

    request_headers = {
        "User-Agent": POLITE_USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.1",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }

    visited_hops = 0
    response: _HttpFetchResult | None = None

    while True:
        try:
            response = _http_get_once(
                current_url,
                headers=request_headers,
                timeout_seconds=FETCH_TIMEOUT_SECONDS,
                max_bytes=MAX_RESPONSE_BYTES,
            )
        except _ResponseTooLargeError:
            return FetchPublicUrlResponse(
                status="FETCH_ERROR",
                source_url=current_url,
                fetched_count=0,
                message="目标页面响应体超过 2MB 安全上限，已中止读取。建议直接复制通知正文或上传附件文件。",
                compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
            )
        except httpx.TimeoutException:
            return FetchPublicUrlResponse(
                status="FETCH_ERROR",
                source_url=current_url,
                fetched_count=0,
                message=f"请求超时（超过 {int(FETCH_TIMEOUT_SECONDS)} 秒未响应），请检查校园网连接或手动复制通知正文。",
                compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
            )
        except httpx.HTTPError as exc:
            return FetchPublicUrlResponse(
                status="FETCH_ERROR",
                source_url=current_url,
                fetched_count=0,
                message=f"无法访问目标公开页面（{type(exc).__name__}），请确认链接有效或是否需要校园网环境。",
                compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
            )

        # Auth required: 401/403 -> never retry, never bypass
        if response.status_code in (401, 403):
            return FetchPublicUrlResponse(
                status="AUTH_REQUIRED",
                source_url=current_url,
                fetched_count=0,
                message=(
                    f"目标页面返回 HTTP {response.status_code}（需校内身份认证或权限受限），"
                    "系统严格不重试、不强爬；请改用「通道 B：教务系统弹窗自登录拉取（限最新 1 条）」或手动复制粘贴。"
                ),
                compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
            )

        # Redirects: validate every hop for CAS/NetID & SSRF, max 3 hops
        if response.status_code in (301, 302, 303, 307, 308):
            location = (response.headers.get("location") or "").strip()
            if not location:
                return FetchPublicUrlResponse(
                    status="FETCH_ERROR",
                    source_url=current_url,
                    fetched_count=0,
                    message=f"目标页面返回重定向（HTTP {response.status_code}）但缺少跳转地址。",
                    compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
                )

            next_url = urljoin(current_url, location)
            if is_auth_login_url(next_url):
                return FetchPublicUrlResponse(
                    status="AUTH_REQUIRED",
                    source_url=current_url,
                    fetched_count=0,
                    message=(
                        "检测到页面跳转至校内统一身份认证（CAS / NetID 登录页），"
                        "公开通道已自动停止抓取；请改用「通道 B：教务系统弹窗自登录拉取（限最新 1 条）」或手动复制粘贴。"
                    ),
                    compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
                )

            visited_hops += 1
            if visited_hops > MAX_REDIRECTS:
                return FetchPublicUrlResponse(
                    status="FETCH_ERROR",
                    source_url=current_url,
                    fetched_count=0,
                    message=f"页面重定向次数超过安全上限（最多允许 {MAX_REDIRECTS} 次），已中止提取。",
                    compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
                )

            validated_next, next_err_status, next_err_msg = validate_public_notice_url(
                next_url,
                allowed_domains=allowed_domains,
                check_dns=True,
            )
            if next_err_status is not None or validated_next is None:
                return FetchPublicUrlResponse(
                    status=next_err_status or "BLOCKED_DOMAIN",  # type: ignore[arg-type]
                    source_url=current_url,
                    fetched_count=0,
                    message=f"重定向目标被安全策略拦截：{next_err_msg}",
                    compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
                )

            current_url = validated_next
            continue

        break

    assert response is not None

    if response.status_code < 200 or response.status_code >= 300:
        return FetchPublicUrlResponse(
            status="FETCH_ERROR",
            source_url=current_url,
            fetched_count=0,
            message=f"目标网页返回异常状态码（HTTP {response.status_code}），无法提取通知正文。",
            compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
        )

    content_type = (response.headers.get("content-type") or "").lower()
    if content_type and not any(
        allowed_ct in content_type for allowed_ct in ("text/html", "application/xhtml+xml", "text/plain")
    ):
        return FetchPublicUrlResponse(
            status="FETCH_ERROR",
            source_url=current_url,
            fetched_count=0,
            message=(
                f"该链接返回非网页内容（Content-Type: {content_type.split(';')[0]}），"
                "若为 PDF / Word / Excel 官方附件，请直接下载后通过上方文件区上传解析。"
            ),
            compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
        )

    decoded = _decode_html_bytes(response.content, content_type_header=content_type)

    # Plain text response support
    if "text/plain" in content_type and "<html" not in decoded[:512].lower():
        raw_plain = decoded.strip()
        if not raw_plain:
            return FetchPublicUrlResponse(
                status="FETCH_ERROR",
                source_url=current_url,
                fetched_count=0,
                message="目标文本页面内容为空，无法提取正文。",
                compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
            )
        first_line = raw_plain.splitlines()[0].strip()[:120]
        return FetchPublicUrlResponse(
            status="OK",
            title=first_line or None,
            published_date=None,
            source_url=current_url,
            raw_text=raw_plain,
            attachments=[],
            fetched_count=MAX_FETCH_ITEMS,
            warnings=[],
            message="已合规单次提取 1 条公开文本通知正文，请核对后启动 AI 结构化解析与复核。",
            compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
        )

    extracted = extract_notice_from_html(decoded, current_url)
    if is_auth_login_html(decoded, title=extracted.title):
        return FetchPublicUrlResponse(
            status="AUTH_REQUIRED",
            source_url=current_url,
            fetched_count=0,
            message=(
                "检测到页面返回校内统一身份认证（CAS / NetID）登录表单，"
                "公开通道不自动登录；请改用「通道 B：教务系统弹窗自登录拉取（限最新 1 条）」或手动复制粘贴。"
            ),
            compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
        )

    if not extracted.raw_text or len(re.sub(r"\s+", "", extracted.raw_text)) < 15:
        return FetchPublicUrlResponse(
            status="FETCH_ERROR",
            source_url=current_url,
            title=extracted.title,
            published_date=extracted.published_date,
            attachments=extracted.attachments,
            fetched_count=0,
            warnings=extracted.warnings,
            message="未能从该网页提取到有效通知正文（可能依赖前端脚本动态渲染或需要校内登录），建议改用通道 B 或手动复制粘贴。",
            compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
        )

    return FetchPublicUrlResponse(
        status="OK",
        title=extracted.title,
        published_date=extracted.published_date,
        source_url=current_url,
        raw_text=extracted.raw_text,
        attachments=extracted.attachments,
        fetched_count=MAX_FETCH_ITEMS,
        warnings=extracted.warnings,
        message="已合规提取 1 条公开通知正文并清洗导航噪声，已回填至下方原文框，请核对后启动结构化解析。",
        compliance_note=PUBLIC_FETCH_COMPLIANCE_NOTE,
    )
