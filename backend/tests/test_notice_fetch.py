"""Offline mocked unit tests for compliant single-notice fetching (Modules A & B).

All tests run 100% offline with zero external/campus network calls and verify:
- Public URL extraction (clean body, title, date, attachments, fetched_count == 1)
- SSRF defenses (allowlist, private/loopback IPs, DNS rebinding, schemes, redirect guards)
- CAS/NetID auth detection (302 to cas.sysu.edu.cn, 401/403, inline CAS form -> AUTH_REQUIRED)
- Interactive JWXT graceful degradation without Playwright / Chromium (DEPENDENCY_MISSING)
- Interactive JWXT localhost-only protection, strict single-notice cap (MAX_FETCH_ITEMS == 1),
  browser teardown, zero credential/cookie persistence, zero SQLite DB mutation,
  fallback capture-current flow, and cancellation
- Seamless handoff of fetched raw_text into POST /api/parse-notice
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.ai import extractor as extractor_module
from backend.ai.client import DeepSeekClient
from backend.api import fetch as fetch_api_module
from backend.database import count_projects
from backend.fetcher import jwxt_interactive as jwxt_module
from backend.fetcher import public_url as public_url_module
from backend.fetcher.jwxt_interactive import JwxtInteractiveSessionManager
from backend.fetcher.public_url import _HttpFetchResult, _ResponseTooLargeError
from backend.main import app
from backend.schemas import MAX_FETCH_ITEMS

SAMPLE_SYSU_NOTICE_HTML = """<!doctype html>
<html lang="zh-hans">
<head>
  <meta charset="utf-8" />
  <title>关于选派2026年秋季学期赴德国哥廷根大学交换生的通知 | 中山大学教务部</title>
  <style>.nav { color: red; }</style>
  <script>console.log("tracking noise");</script>
</head>
<body>
  <div id="header" class="top-header">
    <nav class="main-menu"><a href="/">首页</a><a href="/news">新闻</a></nav>
  </div>
  <div id="main" role="main">
    <article class="node node--type-article">
      <nav class="breadcrumb"><a href="/">首页</a> / <a href="/exchange">国际交流</a></nav>
      <div class="article-header">
        <div class="article-title">
          <h1>关于选派2026年秋季学期赴德国哥廷根大学交换生的通知</h1>
        </div>
        <div class="article-submit">
          <span class="article-date">发布日期：2026-03-18</span>
        </div>
      </div>
      <div data-block-plugin-id="entity_field:node:body" class="block">
        <div class="field field-body">
          <p>一、选派对象：面向中山大学全校大二、大三全日制本科生，不限专业。</p>
          <p>二、学业要求：在校累计 GPA 不低于 3.3（4.0 分制）。</p>
          <p>三、语言要求：雅思总分 6.5 及以上（写作单项不低于 6.0），或托福 iBT 90 及以上。</p>
          <table>
            <tr><th>时间节点</th><th>具体安排</th></tr>
            <tr><td>校内网申截止</td><td>2026-04-10</td></tr>
            <tr><td>交换学习起止</td><td>2026年9月—2027年2月</td></tr>
          </table>
          <p>四、补交说明：网申截止前须提交有效语言成绩单，不支持后期补交语言成绩。</p>
        </div>
      </div>
      <div data-block-plugin-id="entity_field:node:attachments" class="block">
        <div class="field field-attachments">
          <a href="/sites/default/files/2026-03/gottingen_factsheet.pdf">哥廷根大学2026秋交换项目说明.pdf</a>
          <a href="/sites/default/files/2026-03/application_form.docx">中山大学本科交换生申请表.docx</a>
        </div>
      </div>
      <div class="pager-previous-next">
        <a href="/article/999">上一篇：无关测试文章</a>
      </div>
    </article>
  </div>
  <div id="footer">
    <p>COPYRIGHT © 中山大学教务部 粤ICP备05008892号</p>
  </div>
</body>
</html>
"""


def _mock_public_dns(monkeypatch: pytest.MonkeyPatch, ip: str = "202.116.65.100") -> None:
    monkeypatch.setattr(public_url_module, "_resolve_host_ips", lambda _host, _port=443: [ip])


# ---------------------------------------------------------------------------
# Module A: Public URL Fetcher Tests
# ---------------------------------------------------------------------------


def test_public_url_fetch_cleans_html_extracts_metadata_and_attachments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert MAX_FETCH_ITEMS == 1
    _mock_public_dns(monkeypatch)

    http_calls: list[str] = []

    def _fake_http_get(url: str, **_kwargs: Any) -> _HttpFetchResult:
        http_calls.append(url)
        return _HttpFetchResult(
            status_code=200,
            headers={"content-type": "text/html; charset=utf-8"},
            content=SAMPLE_SYSU_NOTICE_HTML.encode("utf-8"),
            encoding="utf-8",
            url=url,
        )

    monkeypatch.setattr(public_url_module, "_http_get_once", _fake_http_get)

    target_url = "https://jwb.sysu.edu.cn/article/20260318-gottingen"
    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        resp = api_client.post("/api/notices/fetch-public-url", json={"url": target_url})

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "OK"
    assert data["fetched_count"] == 1
    assert len(http_calls) == 1  # Strictly single page fetch; never crawls attachment URLs
    assert data["title"] == "关于选派2026年秋季学期赴德国哥廷根大学交换生的通知"
    assert data["published_date"] == "2026-03-18"
    assert data["source_url"] == target_url

    raw_text = data["raw_text"]
    assert "德国哥廷根大学" in raw_text
    assert "GPA 不低于 3.3" in raw_text
    assert "校内网申截止 | 2026-04-10" in raw_text
    # Ensure navigation / script / footer / pager noise were stripped
    assert "tracking noise" not in raw_text
    assert "粤ICP备" not in raw_text
    assert "无关测试文章" not in raw_text

    # Attachments are listed by link metadata only (NOT downloaded)
    attachments = data["attachments"]
    assert len(attachments) == 2
    assert attachments[0]["name"] == "哥廷根大学2026秋交换项目说明.pdf"
    assert attachments[0]["url"] == "https://jwb.sysu.edu.cn/sites/default/files/2026-03/gottingen_factsheet.pdf"
    assert attachments[0]["file_type"] == ".pdf"
    assert attachments[1]["file_type"] == ".docx"
    assert "仅单次读取 1 条" in data["compliance_note"]


@pytest.mark.parametrize(
    "blocked_url",
    [
        "https://evil.example.com/notice/123",
        "https://fakesysu.edu.cn/notice/123",
        "http://127.0.0.1:8000/api/health",
        "http://[::1]:8000/api/health",
        "http://localhost:8000/api/health",
        "http://10.0.0.1/internal",
        "http://172.16.0.5/internal",
        "http://192.168.1.10/internal",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "ftp://jwb.sysu.edu.cn/notice.txt",
        "javascript:alert(1)",
        "https://user:pass@jwb.sysu.edu.cn/notice/1",
    ],
)
def test_public_url_ssrf_and_domain_allowlist_blocking(
    monkeypatch: pytest.MonkeyPatch,
    blocked_url: str,
) -> None:
    called = False

    def _never_called(*_args: Any, **_kwargs: Any) -> _HttpFetchResult:
        nonlocal called
        called = True
        raise AssertionError("HTTP client must never be called for blocked URLs")

    monkeypatch.setattr(public_url_module, "_http_get_once", _never_called)

    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        resp = api_client.post("/api/notices/fetch-public-url", json={"url": blocked_url})

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "BLOCKED_DOMAIN"
    assert data["fetched_count"] == 0
    assert data["raw_text"] is None
    assert called is False


@pytest.mark.parametrize("private_ip", ["127.0.0.1", "10.20.30.40", "172.16.5.4", "192.168.0.8", "169.254.169.254", "::1"])
def test_public_url_blocks_dns_rebinding_to_private_ips(
    monkeypatch: pytest.MonkeyPatch,
    private_ip: str,
) -> None:
    monkeypatch.setattr(public_url_module, "_resolve_host_ips", lambda _h, _p=443: [private_ip])
    monkeypatch.setattr(
        public_url_module,
        "_http_get_once",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("must not issue HTTP request")),
    )

    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        resp = api_client.post(
            "/api/notices/fetch-public-url",
            json={"url": "https://jwb.sysu.edu.cn/article/100"},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "BLOCKED_DOMAIN"
    assert data["fetched_count"] == 0
    assert "SSRF" in data["message"]


def test_public_url_cas_redirect_and_401_403_return_auth_required_without_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_public_dns(monkeypatch)

    # Case 1: 302 redirect to cas.sysu.edu.cn -> AUTH_REQUIRED, strictly 1 request (no retry/bypass)
    calls_cas: list[str] = []

    def _fake_cas_redirect(url: str, **_kwargs: Any) -> _HttpFetchResult:
        calls_cas.append(url)
        return _HttpFetchResult(
            status_code=302,
            headers={"location": "https://cas.sysu.edu.cn/cas/login?service=https%3A%2F%2Fjwxt.sysu.edu.cn%2F"},
            content=b"",
            url=url,
        )

    monkeypatch.setattr(public_url_module, "_http_get_once", _fake_cas_redirect)
    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        r_cas = api_client.post(
            "/api/notices/fetch-public-url",
            json={"url": "https://jwxt.sysu.edu.cn/notice/detail/1"},
        )

    assert r_cas.status_code == 200
    body_cas = r_cas.json()
    assert body_cas["status"] == "AUTH_REQUIRED"
    assert body_cas["fetched_count"] == 0
    assert len(calls_cas) == 1
    assert "通道 B" in body_cas["message"]

    # Case 2: HTTP 403 -> AUTH_REQUIRED, no retry
    calls_403: list[str] = []

    def _fake_403(url: str, **_kwargs: Any) -> _HttpFetchResult:
        calls_403.append(url)
        return _HttpFetchResult(status_code=403, headers={}, content=b"Forbidden", url=url)

    monkeypatch.setattr(public_url_module, "_http_get_once", _fake_403)
    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        r_403 = api_client.post(
            "/api/notices/fetch-public-url",
            json={"url": "https://jwb.sysu.edu.cn/internal/notice/2"},
        )

    assert r_403.status_code == 200
    assert r_403.json()["status"] == "AUTH_REQUIRED"
    assert r_403.json()["fetched_count"] == 0
    assert len(calls_403) == 1

    # Case 3: HTTP 200 inline CAS/NetID login form -> AUTH_REQUIRED
    inline_cas_html = (
        "<html><head><title>中山大学统一身份认证</title></head>"
        "<body><form id='fm1' action='https://cas.sysu.edu.cn/cas/login'>"
        "<input name='username' placeholder='NetID'/><input type='password' name='password'/>"
        "</form></body></html>"
    )
    monkeypatch.setattr(
        public_url_module,
        "_http_get_once",
        lambda url, **_kw: _HttpFetchResult(
            status_code=200,
            headers={"content-type": "text/html; charset=utf-8"},
            content=inline_cas_html.encode("utf-8"),
            url=url,
        ),
    )
    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        r_inline = api_client.post(
            "/api/notices/fetch-public-url",
            json={"url": "https://jwxt.sysu.edu.cn/notice/protected"},
        )
    assert r_inline.status_code == 200
    assert r_inline.json()["status"] == "AUTH_REQUIRED"
    assert r_inline.json()["fetched_count"] == 0


def test_public_url_blocks_redirect_to_private_ip_and_enforces_2mb_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_public_dns(monkeypatch)

    monkeypatch.setattr(
        public_url_module,
        "_http_get_once",
        lambda url, **_kw: _HttpFetchResult(
            status_code=302,
            headers={"location": "http://127.0.0.1:8000/secret"},
            content=b"",
            url=url,
        ),
    )
    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        r_redir = api_client.post(
            "/api/notices/fetch-public-url",
            json={"url": "https://jwb.sysu.edu.cn/redirect-ssrf"},
        )
    assert r_redir.status_code == 200
    assert r_redir.json()["status"] == "BLOCKED_DOMAIN"
    assert r_redir.json()["fetched_count"] == 0

    # 2MB size cap
    def _raise_too_large(*_args: Any, **_kwargs: Any) -> _HttpFetchResult:
        raise _ResponseTooLargeError("too large")

    monkeypatch.setattr(public_url_module, "_http_get_once", _raise_too_large)
    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        r_big = api_client.post(
            "/api/notices/fetch-public-url",
            json={"url": "https://jwb.sysu.edu.cn/huge-page"},
        )
    assert r_big.status_code == 200
    assert r_big.json()["status"] == "FETCH_ERROR"
    assert "2MB" in r_big.json()["message"]


# ---------------------------------------------------------------------------
# Module B: Interactive JWXT Fetcher Tests (All Mocked, Offline)
# ---------------------------------------------------------------------------


def test_jwxt_graceful_degradation_when_playwright_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raise_import_error() -> Any:
        raise ImportError("No module named 'playwright'")

    monkeypatch.setattr(jwxt_module, "_load_playwright_sync", _raise_import_error)

    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        resp = api_client.post(
            "/api/notices/jwxt/start-session",
            json={"entry_url": "https://jwxt.sysu.edu.cn/"},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "DEPENDENCY_MISSING"
    assert data["fetched_count"] == 0
    assert data["browser_closed"] is True
    assert data["install_hint"] == "pip install playwright && playwright install chromium"
    assert "playwright" in data["message"].lower()


def test_jwxt_graceful_degradation_when_chromium_binary_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _MissingBrowserChromium:
        def launch(self, **_kwargs: Any) -> Any:
            raise RuntimeError("BrowserType.launch: Executable doesn't exist at /ms-playwright/chromium")

    class _MissingBrowserPWInstance:
        chromium = _MissingBrowserChromium()

        def stop(self) -> None:
            return None

    class _MissingBrowserPWFactory:
        def start(self) -> _MissingBrowserPWInstance:
            return _MissingBrowserPWInstance()

    manager = JwxtInteractiveSessionManager(poll_interval_seconds=0.02)
    monkeypatch.setattr(jwxt_module, "_load_playwright_sync", lambda: _MissingBrowserPWFactory)
    monkeypatch.setattr(fetch_api_module, "get_jwxt_session_manager", lambda: manager)

    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        resp = api_client.post(
            "/api/notices/jwxt/start-session",
            json={"entry_url": "https://jwxt.sysu.edu.cn/"},
        )
        data = resp.json()
        deadline = time.monotonic() + 3.0
        while data["status"] == "STARTING" and data.get("session_id") and time.monotonic() < deadline:
            time.sleep(0.03)
            data = api_client.get(f"/api/notices/jwxt/session/{data['session_id']}").json()

    assert data["status"] == "DEPENDENCY_MISSING"
    assert data["fetched_count"] == 0
    assert data["browser_closed"] is True
    assert data["install_hint"] == "pip install playwright && playwright install chromium"


def test_jwxt_rejects_remote_non_localhost_requests() -> None:
    with TestClient(app, client=("203.0.113.25", 50000)) as remote_client:
        resp = remote_client.post("/api/notices/jwxt/start-session", json={})
    assert resp.status_code == 403

    # Also reject remote X-Forwarded-For even when TCP peer is loopback
    with TestClient(app, client=("127.0.0.1", 50000)) as proxied_client:
        resp_xff = proxied_client.post(
            "/api/notices/jwxt/start-session",
            json={},
            headers={"X-Forwarded-For": "198.51.100.8"},
        )
    assert resp_xff.status_code == 403


class _FakeLocatorItem:
    def __init__(self, text: str, on_click: Any) -> None:
        self._text = text
        self._on_click = on_click

    def inner_text(self, timeout: int = 1000) -> str:
        return self._text

    def click(self, timeout: int = 3000) -> None:
        self._on_click()


class _FakeLocatorCollection:
    def __init__(self, items: list[_FakeLocatorItem]) -> None:
        self._items = items

    def count(self) -> int:
        return len(self._items)

    def nth(self, idx: int) -> _FakeLocatorItem:
        return self._items[idx]

    @property
    def first(self) -> _FakeLocatorItem:
        return self._items[0]


class _FakeJwxtHarness:
    """Offline mock of Playwright sync_playwright for verifying Module B compliance."""

    def __init__(self, *, auto_find_works: bool = True) -> None:
        self.auto_find_works = auto_find_works
        self.launch_kwargs: dict[str, Any] = {}
        self.context_kwargs: dict[str, Any] = {}
        self.opened_notices: list[str] = []
        self.section_clicked = False
        self.context_closed = False
        self.browser_closed = False
        self.playwright_stopped = False
        self.page_state = "LOGIN"  # LOGIN -> HOME -> SECTION -> DETAIL
        self.current_url = "https://cas.sysu.edu.cn/cas/login?service=https://jwxt.sysu.edu.cn/"
        self._login_checks = 0
        self.pages: list[Any] = []

    def simulate_user_opened_notice_page(self) -> None:
        self.page_state = "DETAIL"
        self.current_url = "https://jwxt.sysu.edu.cn/notice/manual-detail-99"

    def make_factory(self) -> Any:
        harness = self

        class _FakePage:
            def __init__(self) -> None:
                self._closed = False

            @property
            def url(self) -> str:
                # Automatically complete simulated user login after first check
                if harness.page_state == "LOGIN":
                    harness._login_checks += 1
                    if harness._login_checks >= 2:
                        harness.page_state = "HOME"
                        harness.current_url = "https://jwxt.sysu.edu.cn/home/dashboard"
                return harness.current_url

            @property
            def frames(self) -> list[Any]:
                return [self]

            def goto(self, _url: str, **_kw: Any) -> None:
                harness.page_state = "LOGIN"
                harness.current_url = "https://cas.sysu.edu.cn/cas/login?service=https://jwxt.sysu.edu.cn/"

            def is_closed(self) -> bool:
                return self._closed

            def wait_for_timeout(self, _ms: int) -> None:
                return None

            def wait_for_load_state(self, *_args: Any, **_kw: Any) -> None:
                return None

            def title(self) -> str:
                return "中山大学教务系统"

            def content(self) -> str:
                if harness.page_state == "LOGIN":
                    return "<html><title>中山大学统一身份认证</title><form><input type='password' name='password'/></form></html>"
                if harness.page_state == "DETAIL":
                    return SAMPLE_SYSU_NOTICE_HTML
                return "<html><body><div class='dashboard'>教务系统公告栏</div></body></html>"

            def get_by_text(self, text: str, exact: bool = False) -> _FakeLocatorCollection:
                if harness.auto_find_works and harness.page_state == "HOME" and "学生交流" in text:
                    def _enter_section() -> None:
                        harness.section_clicked = True
                        harness.page_state = "SECTION"
                        harness.current_url = "https://jwxt.sysu.edu.cn/notice/list?cat=exchange"

                    return _FakeLocatorCollection([_FakeLocatorItem("学生交流公告", _enter_section)])
                return _FakeLocatorCollection([])

            def locator(self, selector: str) -> _FakeLocatorCollection:
                # Never match modal selectors in this mock
                if "dialog" in selector or "modal" in selector or "layui" in selector:
                    return _FakeLocatorCollection([])
                if harness.auto_find_works and harness.page_state in ("HOME", "SECTION"):
                    items = [
                        _FakeLocatorItem(
                            "2026-03-18 关于选派2026年秋季学期赴德国哥廷根大学交换生的通知",
                            lambda: _open_notice("notice-1-latest"),
                        ),
                        _FakeLocatorItem(
                            "2026-03-10 关于选派2026年秋季学期赴英国爱丁堡大学交换生的通知",
                            lambda: _open_notice("notice-2-older"),
                        ),
                        _FakeLocatorItem(
                            "2026-02-28 关于2026年学生出国交流奖学金申请通知",
                            lambda: _open_notice("notice-3-oldest"),
                        ),
                    ]
                    return _FakeLocatorCollection(items)
                return _FakeLocatorCollection([])

        def _open_notice(notice_id: str) -> None:
            harness.opened_notices.append(notice_id)
            harness.page_state = "DETAIL"
            harness.current_url = f"https://jwxt.sysu.edu.cn/notice/{notice_id}"

        class _FakeContext:
            def new_page(self) -> _FakePage:
                p = _FakePage()
                harness.pages.append(p)
                return p

            @property
            def pages(self) -> list[Any]:
                return harness.pages

            def close(self) -> None:
                harness.context_closed = True

        class _FakeBrowser:
            def new_context(self, **kwargs: Any) -> _FakeContext:
                harness.context_kwargs = dict(kwargs)
                return _FakeContext()

            def close(self) -> None:
                harness.browser_closed = True

        class _FakeChromium:
            def launch(self, **kwargs: Any) -> _FakeBrowser:
                harness.launch_kwargs = dict(kwargs)
                return _FakeBrowser()

        class _FakePWInstance:
            chromium = _FakeChromium()

            def stop(self) -> None:
                harness.playwright_stopped = True

        class _FakePWManager:
            def start(self) -> _FakePWInstance:
                return _FakePWInstance()

        return _FakePWManager


def test_jwxt_auto_flow_fetches_strictly_one_notice_destroys_browser_and_keeps_db_clean(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    harness = _FakeJwxtHarness(auto_find_works=True)
    manager = JwxtInteractiveSessionManager(poll_interval_seconds=0.03)
    monkeypatch.setattr(jwxt_module, "_load_playwright_sync", lambda: harness.make_factory())
    monkeypatch.setattr(fetch_api_module, "get_jwxt_session_manager", lambda: manager)

    before_db_count = count_projects()
    before_files = set(tmp_path.iterdir())

    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        start_resp = api_client.post(
            "/api/notices/jwxt/start-session",
            json={
                "entry_url": "https://jwxt.sysu.edu.cn/",
                "section_keyword": "学生交流公告 / 教务部公告",
                "notice_keywords": ["交换", "交流", "选派"],
                "timeout_seconds": 30,
            },
        )
        assert start_resp.status_code == 200
        start_data = start_resp.json()
        session_id = start_data["session_id"]
        assert session_id is not None

        # Poll until COMPLETED
        final_data = start_data
        deadline = time.monotonic() + 5.0
        while final_data["status"] != "COMPLETED" and time.monotonic() < deadline:
            time.sleep(0.05)
            poll_resp = api_client.get(f"/api/notices/jwxt/session/{session_id}")
            assert poll_resp.status_code == 200
            final_data = poll_resp.json()

    assert final_data["status"] == "COMPLETED"
    assert final_data["fetched_count"] == 1
    assert final_data["browser_closed"] is True
    assert final_data["title"] == "关于选派2026年秋季学期赴德国哥廷根大学交换生的通知"
    assert "德国哥廷根大学" in (final_data["raw_text"] or "")
    assert "不收集或保存 NetID" in final_data["compliance_note"]

    # Compliance invariants
    assert harness.launch_kwargs.get("headless") is False  # Headed window for user self-login
    assert "storage_state" not in harness.context_kwargs
    assert "user_data_dir" not in harness.launch_kwargs
    assert harness.opened_notices == ["notice-1-latest"]  # Strictly ONLY the latest 1 notice opened!
    assert harness.context_closed is True
    assert harness.browser_closed is True
    assert harness.playwright_stopped is True
    assert set(tmp_path.iterdir()) == before_files
    assert count_projects() == before_db_count  # Never pollutes public SQLite DB


def test_jwxt_fallback_waiting_user_open_notice_and_capture_current(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _FakeJwxtHarness(auto_find_works=False)
    manager = JwxtInteractiveSessionManager(poll_interval_seconds=0.03)
    monkeypatch.setattr(jwxt_module, "_load_playwright_sync", lambda: harness.make_factory())
    monkeypatch.setattr(fetch_api_module, "get_jwxt_session_manager", lambda: manager)

    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        start_resp = api_client.post(
            "/api/notices/jwxt/start-session",
            json={"entry_url": "https://jwxt.sysu.edu.cn/", "timeout_seconds": 30},
        )
        assert start_resp.status_code == 200
        session_id = start_resp.json()["session_id"]

        # Wait until auto-search misses and gracefully switches to WAITING_USER_OPEN_NOTICE
        status_data = start_resp.json()
        deadline = time.monotonic() + 5.0
        while status_data["status"] != "WAITING_USER_OPEN_NOTICE" and time.monotonic() < deadline:
            time.sleep(0.05)
            status_data = api_client.get(f"/api/notices/jwxt/session/{session_id}").json()

        assert status_data["status"] == "WAITING_USER_OPEN_NOTICE"
        assert status_data["can_capture_current"] is True
        assert status_data["browser_closed"] is False

        # User manually clicks open 1 notice in the popup browser, then clicks "读取当前页面（限 1 条）"
        harness.simulate_user_opened_notice_page()
        cap_resp = api_client.post(f"/api/notices/jwxt/capture-current/{session_id}")
        assert cap_resp.status_code == 200
        cap_data = cap_resp.json()

    assert cap_data["status"] == "COMPLETED"
    assert cap_data["fetched_count"] == 1
    assert cap_data["browser_closed"] is True
    assert "德国哥廷根大学" in (cap_data["raw_text"] or "")
    assert harness.context_closed is True
    assert harness.browser_closed is True


def test_jwxt_cancel_session_force_closes_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _FakeJwxtHarness(auto_find_works=False)
    manager = JwxtInteractiveSessionManager(poll_interval_seconds=0.03)
    monkeypatch.setattr(jwxt_module, "_load_playwright_sync", lambda: harness.make_factory())
    monkeypatch.setattr(fetch_api_module, "get_jwxt_session_manager", lambda: manager)

    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        start_resp = api_client.post(
            "/api/notices/jwxt/start-session",
            json={"entry_url": "https://jwxt.sysu.edu.cn/", "timeout_seconds": 30},
        )
        session_id = start_resp.json()["session_id"]
        cancel_resp = api_client.post(f"/api/notices/jwxt/cancel/{session_id}")
        assert cancel_resp.status_code == 200
        cancel_data = cancel_resp.json()

    assert cancel_data["status"] == "CANCELLED"
    assert cancel_data["fetched_count"] == 0
    assert cancel_data["browser_closed"] is True
    assert harness.context_closed is True
    assert harness.browser_closed is True


# ---------------------------------------------------------------------------
# End-to-End Handoff: Fetched Notice -> Existing /api/parse-notice Pipeline
# ---------------------------------------------------------------------------


def test_fetched_notice_flows_seamlessly_into_parse_notice_pipeline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_public_dns(monkeypatch)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    monkeypatch.setattr(
        public_url_module,
        "_http_get_once",
        lambda url, **_kw: _HttpFetchResult(
            status_code=200,
            headers={"content-type": "text/html; charset=utf-8"},
            content=SAMPLE_SYSU_NOTICE_HTML.encode("utf-8"),
            encoding="utf-8",
            url=url,
        ),
    )

    before_db_count = count_projects()

    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        fetch_resp = api_client.post(
            "/api/notices/fetch-public-url",
            json={"url": "https://jwb.sysu.edu.cn/article/gottingen-2026f"},
        )
        assert fetch_resp.status_code == 200
        fetched = fetch_resp.json()
        assert fetched["status"] == "OK"
        assert fetched["fetched_count"] == 1

        # 1. No-key handoff into /api/parse-notice returns clean UNAVAILABLE_NO_KEY (never fakes)
        parse_no_key = api_client.post(
            "/api/parse-notice",
            json={
                "raw_text": fetched["raw_text"],
                "source_url": fetched["source_url"],
                "notice_version": f"{fetched['published_date']} 官方公开通知",
                "use_cached_sample": False,
            },
        )
        assert parse_no_key.status_code == 200
        no_key_body = parse_no_key.json()
        assert no_key_body["mode"] == "UNAVAILABLE_NO_KEY"
        assert no_key_body["draft_project"] is None

        # 2. Mocked live AI handoff into /api/parse-notice yields session-only draft with evidence
        mocked_ai_payload = {
            "is_valid_exchange_notice": True,
            "rejection_reason": None,
            "draft_project": {
                "project_id": "SESSION-GOTTINGEN-2026F",
                "university": "哥廷根大学",
                "project_name": "2026年秋季学期赴德国哥廷根大学交换项目",
                "country_region": "德国",
                "project_type": "校级",
                "academic_term": "2026秋",
                "eligible_students": {
                    "all_colleges": True,
                    "colleges": [],
                    "majors": [],
                    "grades": ["大二", "大三"],
                    "raw_text": "面向中山大学全校大二、大三全日制本科生，不限专业。",
                },
                "gpa_requirement": {
                    "min_gpa": 3.3,
                    "scale": 4.0,
                    "scale_label": "4.0分制",
                    "raw_text": "在校累计 GPA 不低于 3.3（4.0 分制）。",
                },
                "language_requirements": [
                    {
                        "test_type": "IELTS",
                        "min_total": 6.5,
                        "min_subscores": {"writing": 6.0},
                        "raw_text": "雅思总分 6.5 及以上（写作单项不低于 6.0）",
                    }
                ],
                "application_deadline": "2026-04-10",
                "language_deadline": "2026-04-10",
                "application_status": "开放",
                "allow_late_language": "否",
                "exchange_period": {
                    "start_ym": "2026-09",
                    "end_ym": "2027-02",
                    "raw_text": "2026年9月—2027年2月",
                },
                "is_historical_batch": "否",
                "evidence": {
                    "eligible_students": [
                        {"quote": "面向中山大学全校大二、大三全日制本科生，不限专业。", "location": "正文第3段", "is_missing": False}
                    ],
                    "gpa_requirement": [
                        {"quote": "在校累计 GPA 不低于 3.3（4.0 分制）。", "location": "正文第4段", "is_missing": False}
                    ],
                    "language_requirements": [
                        {"quote": "雅思总分 6.5 及以上（写作单项不低于 6.0）", "location": "正文第5段", "is_missing": False}
                    ],
                    "application_deadline": [
                        {"quote": "校内网申截止 | 2026-04-10", "location": "正文第7段", "is_missing": False}
                    ],
                    "allow_late_language": [
                        {"quote": "不支持后期补交语言成绩。", "location": "正文第9段", "is_missing": False}
                    ],
                    "exchange_period": [
                        {"quote": "交换学习起止 | 2026年9月—2027年2月", "location": "正文第8段", "is_missing": False}
                    ],
                },
            },
            "missing_fields": {},
            "uncertain_fields": [],
        }

        class _FakeOpenAIClient:
            def __init__(self, content: str) -> None:
                self._content = content
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

            def _create(self, **_kwargs: Any) -> Any:
                msg = SimpleNamespace(content=self._content)
                return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")])

        monkeypatch.setattr(
            extractor_module,
            "DeepSeekClient",
            lambda **kw: DeepSeekClient(
                api_key=kw.get("api_key") or "sk-mock-live-test",
                openai_client=_FakeOpenAIClient(json.dumps(mocked_ai_payload, ensure_ascii=False)),
            ),
        )

        parse_live = api_client.post(
            "/api/parse-notice",
            headers={"X-LLM-API-Key": "sk-mock-live-test"},
            json={
                "raw_text": fetched["raw_text"],
                "source_url": fetched["source_url"],
                "notice_version": f"{fetched['published_date']} 官方公开通知",
                "use_cached_sample": False,
            },
        )
        assert parse_live.status_code == 200
        live_body = parse_live.json()
        assert live_body["mode"] == "LIVE_AI"
        assert live_body["draft_project"] is not None
        assert live_body["draft_project"]["university"] == "哥廷根大学"
        assert live_body["draft_project"]["is_session_only"] is True
        assert live_body["draft_project"]["source_url"] == fetched["source_url"]

    assert count_projects() == before_db_count


def test_spa_hash_login_detection_and_no_bare_jwb_section_keyword() -> None:
    # Vue hash-router JWXT login page MUST be treated as login page so auto-search waits for user
    assert public_url_module.is_auth_login_url("https://jwxt.sysu.edu.cn/jwxt/#/login") is True
    assert public_url_module.is_auth_login_url("https://jwxt.sysu.edu.cn/jwxt/#/index") is False

    jwxt_login_html = (
        "<html><head><title>中大教务系统</title></head>"
        "<body><div>用户登录</div><button>NetID登录</button><a href='https://jwb.sysu.edu.cn/'>教务部主页</a></body></html>"
    )
    assert public_url_module.is_auth_login_html(jwxt_login_html) is True

    # Real notice mentioning NetID questionnaire link MUST NOT trigger login false positive
    real_notice_html = (
        "<html><body><article><div class='field-body'>"
        "<h2>选派对象及报名条件</h2>"
        "<p>符合条件的学生请使用NetID登录https://wj.sysu.edu.cn/q/abc填写申请表，用户登录后提交。</p>"
        "</div></article></body></html>"
    )
    assert public_url_module.is_auth_login_html(real_notice_html) is False

    # Never shorten "教务部公告" to bare "教务部" (prevents clicking "教务部主页" external link)
    expanded = jwxt_module._split_section_keywords("学生交流公告 / 教务部公告")
    assert "教务部" not in expanded
    assert "教务部公告" in expanded
    assert "学生交流公告" in expanded


def test_public_url_allows_tun_fake_ip_for_allowlisted_domain_but_blocks_literal_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Allowlisted *.sysu.edu.cn behind local Clash/Mihomo TUN Fake-IP (198.18.0.0/15) succeeds
    _mock_public_dns(monkeypatch, ip="198.18.0.93")
    monkeypatch.setattr(
        public_url_module,
        "_http_get_once",
        lambda url, **_kw: _HttpFetchResult(
            status_code=200,
            headers={"content-type": "text/html; charset=utf-8"},
            content=SAMPLE_SYSU_NOTICE_HTML.encode("utf-8"),
            encoding="utf-8",
            url=url,
        ),
    )

    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        r_ok = api_client.post(
            "/api/notices/fetch-public-url",
            json={"url": "https://jwb.sysu.edu.cn/article/20260318-gottingen"},
        )
        r_literal = api_client.post(
            "/api/notices/fetch-public-url",
            json={"url": "http://198.18.0.93/article/1"},
        )

    assert r_ok.status_code == 200
    assert r_ok.json()["status"] == "OK"
    assert r_ok.json()["fetched_count"] == 1

    assert r_literal.status_code == 200
    assert r_literal.json()["status"] == "BLOCKED_DOMAIN"
    assert r_literal.json()["fetched_count"] == 0


def test_logged_in_jwxt_student_dashboard_not_misclassified_as_login_page() -> None:
    # Authenticated /jwxt/#/student SPA HTML containing a hidden password-change modal
    # and <script> references to cas.sysu.edu.cn / NetID登录 MUST NOT be flagged as login.
    student_spa_html = """<!doctype html>
    <html><head><title>中大教务系统</title>
    <script>const CAS='https://cas.sysu.edu.cn/cas/login'; const BTN='NetID登录 用户登录';</script>
    </head><body>
      <div class="header">中山大学 本科教务系统 首页 退出</div>
      <div class="dashboard">
        <div>常用服务</div><div>教务部公告</div><div>院系公告</div><div>待办事项</div>
        <div>学分情况</div><div>学业预警</div><div>我的课表</div>
      </div>
      <div class="el-dialog" style="display:none"><input type="password" name="new_pwd"/></div>
    </body></html>"""
    assert public_url_module.is_auth_login_url("https://jwxt.sysu.edu.cn/jwxt/#/student") is False
    assert public_url_module.is_auth_login_html(student_spa_html) is False

    class _FakeLoggedInStudentPage:
        url = "https://jwxt.sysu.edu.cn/jwxt/#/student"

        def inner_text(self, _selector: str, timeout: int = 1000) -> str:
            return "中山大学 本科教务系统 常用服务 教务部公告 院系公告 关于选派本科生赴英国牛津大学交流学习的启事 学分情况 我的课表"

        def content(self) -> str:
            return student_spa_html

    assert jwxt_module._is_still_on_login_page(_FakeLoggedInStudentPage()) is False


def test_jwxt_worker_pumps_playwright_events_so_url_updates_from_login_to_student(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: sync_playwright only updates page.url when wait_for_timeout pumps events."""
    state = {"url": "https://jwxt.sysu.edu.cn/jwxt/#/login", "pumps": 0, "opened": False}

    class _PumpSensitivePage:
        @property
        def url(self) -> str:
            return state["url"]

        @property
        def frames(self) -> list[Any]:
            return [self]

        def goto(self, _url: str, **_kw: Any) -> None:
            state["url"] = "https://jwxt.sysu.edu.cn/jwxt/#/login"

        def is_closed(self) -> bool:
            return False

        def wait_for_timeout(self, _ms: int) -> None:
            state["pumps"] += 1
            if state["pumps"] >= 2 and state["url"].endswith("#/login"):
                state["url"] = "https://jwxt.sysu.edu.cn/jwxt/#/student"

        def inner_text(self, _selector: str, timeout: int = 1000) -> str:
            if state["url"].endswith("#/login"):
                return "用户登录 NetID登录"
            if state["opened"]:
                return "关于选派2026年秋季学期赴德国哥廷根大学交换生的通知 GPA 不低于 3.3 雅思 6.5"
            return "中山大学 本科教务系统 常用服务 教务部公告 院系公告 学分情况 学业预警 我的课表"

        def content(self) -> str:
            if state["opened"]:
                return SAMPLE_SYSU_NOTICE_HTML
            return "<html><body><div>常用服务</div><div>教务部公告</div><div>学分情况</div><div>我的课表</div></body></html>"

        def get_by_text(self, _text: str, exact: bool = False) -> _FakeLocatorCollection:
            return _FakeLocatorCollection([])

        def locator(self, _selector: str) -> _FakeLocatorCollection:
            return _FakeLocatorCollection([])

    page_obj = _PumpSensitivePage()

    class _Ctx:
        pages = [page_obj]

        def new_page(self) -> Any:
            return page_obj

        def close(self) -> None:
            return None

    class _Browser:
        def new_context(self, **_kw: Any) -> Any:
            return _Ctx()

        def close(self) -> None:
            return None

    class _PW:
        class chromium:
            @staticmethod
            def launch(**_kw: Any) -> Any:
                return _Browser()

        def stop(self) -> None:
            return None

    class _Factory:
        def start(self) -> Any:
            return _PW()

    manager = JwxtInteractiveSessionManager(poll_interval_seconds=0.02)
    monkeypatch.setattr(jwxt_module, "_load_playwright_sync", lambda: _Factory)
    monkeypatch.setattr(fetch_api_module, "get_jwxt_session_manager", lambda: manager)

    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        start = api_client.post(
            "/api/notices/jwxt/start-session",
            json={"entry_url": "https://jwxt.sysu.edu.cn/", "timeout_seconds": 30},
        ).json()
        sid = start["session_id"]

        # Wait until worker transitions out of WAITING_LOGIN via event pumping
        cur = start
        deadline = time.monotonic() + 3.0
        while cur["status"] in ("STARTING", "WAITING_LOGIN", "SEARCHING_NOTICE") and time.monotonic() < deadline:
            time.sleep(0.04)
            cur = api_client.get(f"/api/notices/jwxt/session/{sid}").json()

        assert cur["status"] == "WAITING_USER_OPEN_NOTICE"
        assert state["pumps"] >= 2
        assert cur["current_url"] == "https://jwxt.sysu.edu.cn/jwxt/#/student"

        # Now user opens 1 notice and clicks capture-current -> COMPLETED
        state["opened"] = True
        state["url"] = "https://jwxt.sysu.edu.cn/jwxt/#/notice/1"
        cap = api_client.post(f"/api/notices/jwxt/capture-current/{sid}").json()
        assert cap["status"] == "COMPLETED"
        assert cap["fetched_count"] == 1
        assert cap["browser_closed"] is True


def test_jwxt_continuous_unlimited_captures_keep_window_open_until_finish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P2 continuous mode: log in once, capture multiple notices without count limit, close on finish."""
    notices = [
        (
            "https://jwxt.sysu.edu.cn/jwxt/#/notice/oxford",
            "<html><head><title>牛津大学交流启事</title></head><body><article>"
            "<h1>关于选派本科生赴英国牛津大学交流学习的启事</h1>"
            "<p>发布日期：2026-12-16</p><p>一、选派对象：全日制本科生，GPA 不低于 3.5，雅思 7.0。</p>"
            "</article></body></html>",
        ),
        (
            "https://jwxt.sysu.edu.cn/jwxt/#/notice/hkust",
            "<html><head><title>香港科技大学暑期交流启事</title></head><body><article>"
            "<h1>关于选派本科生赴香港科技大学2027年暑期学校交流学习的启事</h1>"
            "<p>发布日期：2026-12-10</p><p>一、选派对象：大二、大三本科生，GPA 不低于 3.2，雅思 6.5。</p>"
            "</article></body></html>",
        ),
        (
            "https://jwxt.sysu.edu.cn/jwxt/#/notice/cambridge",
            "<html><head><title>剑桥大学交流启事</title></head><body><article>"
            "<h1>关于选派本科生赴英国剑桥大学交流学习的启事</h1>"
            "<p>发布日期：2026-10-26</p><p>一、选派对象：全日制本科生，GPA 不低于 3.6，托福 100。</p>"
            "</article></body></html>",
        ),
    ]
    state = {"idx": -1, "url": "https://jwxt.sysu.edu.cn/jwxt/#/student", "closed": False}

    class _MultiPage:
        @property
        def url(self) -> str:
            return state["url"]

        @property
        def frames(self) -> list[Any]:
            return [self]

        def goto(self, _u: str, **_kw: Any) -> None:
            state["url"] = "https://jwxt.sysu.edu.cn/jwxt/#/student"

        def is_closed(self) -> bool:
            return bool(state["closed"])

        def wait_for_timeout(self, _ms: int) -> None:
            return None

        def inner_text(self, _sel: str, timeout: int = 1000) -> str:
            if state["idx"] < 0:
                return "中山大学 本科教务系统 常用服务 教务部公告 院系公告 学分情况 学业预警 我的课表"
            return notices[state["idx"]][1]

        def content(self) -> str:
            if state["idx"] < 0:
                return "<html><body><div>常用服务</div><div>教务部公告</div><div>学分情况</div><div>我的课表</div></body></html>"
            return notices[state["idx"]][1]

        def get_by_text(self, _t: str, exact: bool = False) -> _FakeLocatorCollection:
            return _FakeLocatorCollection([])

        def locator(self, _s: str) -> _FakeLocatorCollection:
            return _FakeLocatorCollection([])

    page_obj = _MultiPage()

    class _Ctx:
        pages = [page_obj]

        def new_page(self) -> Any:
            return page_obj

        def close(self) -> None:
            state["closed"] = True

    class _Browser:
        def new_context(self, **_kw: Any) -> Any:
            return _Ctx()

        def close(self) -> None:
            state["closed"] = True

    class _PW:
        class chromium:
            @staticmethod
            def launch(**_kw: Any) -> Any:
                return _Browser()

        def stop(self) -> None:
            return None

    class _Factory:
        def start(self) -> Any:
            return _PW()

    manager = JwxtInteractiveSessionManager(poll_interval_seconds=0.02)
    monkeypatch.setattr(jwxt_module, "_load_playwright_sync", lambda: _Factory)
    monkeypatch.setattr(fetch_api_module, "get_jwxt_session_manager", lambda: manager)

    before_db_count = count_projects()
    with TestClient(app, client=("127.0.0.1", 50000)) as api_client:
        start = api_client.post(
            "/api/notices/jwxt/start-session",
            json={
                "entry_url": "https://jwxt.sysu.edu.cn/",
                "timeout_seconds": 600,
                "max_items": None,
                "keep_open_after_capture": True,
                "auto_locate": True,
            },
        ).json()
        sid = start["session_id"]

        # Wait until dashboard recognized -> WAITING_USER_OPEN_NOTICE
        cur = start
        deadline = time.monotonic() + 3.0
        while cur["status"] in ("STARTING", "WAITING_LOGIN", "SEARCHING_NOTICE") and time.monotonic() < deadline:
            time.sleep(0.03)
            cur = api_client.get(f"/api/notices/jwxt/session/{sid}").json()
        assert cur["status"] == "WAITING_USER_OPEN_NOTICE"
        assert cur["browser_closed"] is False

        # Capture 3 notices consecutively without closing the browser
        for idx, (n_url, _n_html) in enumerate(notices):
            state["idx"] = idx
            state["url"] = n_url
            cap = api_client.post(
                f"/api/notices/jwxt/capture-current/{sid}",
                json={"keep_open": True},
            ).json()
            assert cap["status"] == "WAITING_USER_OPEN_NOTICE"
            assert cap["browser_closed"] is False
            assert cap["fetched_count"] == idx + 1
            assert len(cap["fetched_items"]) == idx + 1

        # User clicks "完成并关闭窗口" -> COMPLETED, browser closed, all 3 items preserved
        fin = api_client.post(f"/api/notices/jwxt/finish/{sid}").json()
        assert fin["status"] == "COMPLETED"
        assert fin["browser_closed"] is True
        assert fin["fetched_count"] == 3
        assert len(fin["fetched_items"]) == 3
        assert "牛津大学" in (fin["fetched_items"][0]["title"] or "")
        assert "香港科技大学" in (fin["fetched_items"][1]["title"] or "")
        assert "剑桥大学" in (fin["fetched_items"][2]["title"] or "")

    assert count_projects() == before_db_count


def test_jwxt_browser_launch_prefers_system_edge_then_chrome_then_chromium() -> None:
    # Case 1: System Edge available -> launches msedge directly without touching Chrome/Chromium
    edge_attempts: list[dict[str, Any]] = []

    class _EdgeFirstChromium:
        def launch(self, **kwargs: Any) -> Any:
            edge_attempts.append(dict(kwargs))
            if kwargs.get("channel") == "msedge":
                return "MOCK_MSEDGE_BROWSER"
            raise RuntimeError("unexpected channel")

    class _EdgePW:
        chromium = _EdgeFirstChromium()

    assert jwxt_module._launch_headed_browser(_EdgePW()) == "MOCK_MSEDGE_BROWSER"
    assert edge_attempts == [{"headless": False, "channel": "msedge"}]

    # Case 2: Edge unavailable -> falls back to system Chrome
    chrome_attempts: list[dict[str, Any]] = []

    class _ChromeFallbackChromium:
        def launch(self, **kwargs: Any) -> Any:
            chrome_attempts.append(dict(kwargs))
            if kwargs.get("channel") == "msedge":
                raise RuntimeError("BrowserType.launch: Chromium distribution 'msedge' is not found")
            if kwargs.get("channel") == "chrome":
                return "MOCK_CHROME_BROWSER"
            raise RuntimeError("unexpected channel")

    class _ChromePW:
        chromium = _ChromeFallbackChromium()

    assert jwxt_module._launch_headed_browser(_ChromePW()) == "MOCK_CHROME_BROWSER"
    assert chrome_attempts == [
        {"headless": False, "channel": "msedge"},
        {"headless": False, "channel": "chrome"},
    ]

    # Case 3: Neither Edge nor Chrome available -> falls back to Playwright bundled Chromium
    bundled_attempts: list[dict[str, Any]] = []

    class _BundledFallbackChromium:
        def launch(self, **kwargs: Any) -> Any:
            bundled_attempts.append(dict(kwargs))
            if kwargs.get("channel") in ("msedge", "chrome"):
                raise RuntimeError(f"BrowserType.launch: Chromium distribution '{kwargs['channel']}' is not found")
            return "MOCK_BUNDLED_CHROMIUM"

    class _BundledPW:
        chromium = _BundledFallbackChromium()

    assert jwxt_module._launch_headed_browser(_BundledPW()) == "MOCK_BUNDLED_CHROMIUM"
    assert bundled_attempts == [
        {"headless": False, "channel": "msedge"},
        {"headless": False, "channel": "chrome"},
        {"headless": False},
    ]
