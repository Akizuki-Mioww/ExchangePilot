#!/usr/bin/env python3
"""Cross-platform single-command launcher for ExchangePilot.

Usage:
    python run.py
    python run.py --port 8000 --host 127.0.0.1
    python run.py --no-browser
    python run.py --reload
"""

from __future__ import annotations

import argparse
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Callable

import uvicorn

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.config import STATIC_DIR, get_settings
from backend.database import ensure_database_ready

DEFAULT_PORT_SCAN_MAX = 8020


def _ensure_utf8_console() -> None:
    """Force UTF-8 on stdout/stderr so the Chinese banner never crashes startup.

    On Windows consoles whose default encoding cannot represent the banner text
    (e.g. cp1252, or when output is piped/redirected on a Western-locale system),
    the startup banner otherwise raises UnicodeEncodeError before the server binds.
    All banner characters are kept intact; unencodable fallback is replaced.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def build_browser_url(host: str, port: int) -> str:
    """Build a local browser-accessible URL (mapping 0.0.0.0/:: to 127.0.0.1)."""
    clean_host = (host or "").strip()
    if clean_host in ("", "0.0.0.0", "::", "[::]"):
        clean_host = "127.0.0.1"
    return f"http://{clean_host}:{port}"


def is_port_available(host: str, port: int) -> bool:
    """Deterministically check whether ``(host, port)`` is free to bind."""
    probe_host = "127.0.0.1" if (host or "").strip() in ("", "0.0.0.0", "::", "[::]") else host
    # 1. If an active listener already accepts TCP connections on probe_host:port, it's busy.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.15)
            if probe.connect_ex((probe_host, port)) == 0:
                return False
    except OSError:
        pass

    # 2. Verify we can actually bind (without SO_REUSEADDR, which allows dual-bind on Windows).
    bind_host = (host or "127.0.0.1").strip() or "127.0.0.1"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((bind_host, port))
            return True
    except OSError:
        return False


def find_available_port(
    host: str,
    preferred_port: int = 8000,
    max_port: int = DEFAULT_PORT_SCAN_MAX,
) -> int:
    """Return ``preferred_port`` if free, otherwise scan upward up to ``max_port``.

    When ``preferred_port`` is 8000 (default), scans 8000 then 8001–8020.
    Raises ``RuntimeError`` when no port in range is available.
    """
    if preferred_port <= 0 or preferred_port > 65535:
        raise ValueError(f"端口号无效：{preferred_port}（须位于 1–65535 之间）")

    effective_max = min(65535, max(max_port, preferred_port))
    for candidate in range(preferred_port, effective_max + 1):
        if is_port_available(host, candidate):
            return candidate

    raise RuntimeError(
        f"端口 {preferred_port}–{effective_max} 均已被占用，请关闭占用进程或通过 --port 指定其他空闲端口。"
    )


def _wait_and_open_browser(
    probe_host: str,
    port: int,
    url: str,
    *,
    timeout_seconds: float = 15.0,
    poll_interval: float = 0.2,
    opener: Callable[[str], bool] = webbrowser.open,
) -> bool:
    """Poll until the local server accepts TCP connections, then open the browser."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(0.2)
                if sock.connect_ex((probe_host, port)) == 0:
                    opener(url)
                    return True
        except OSError:
            pass
        time.sleep(poll_interval)
    return False


def schedule_browser_open(
    host: str,
    port: int,
    *,
    timeout_seconds: float = 15.0,
    poll_interval: float = 0.2,
    opener: Callable[[str], bool] = webbrowser.open,
) -> threading.Thread:
    """Start a daemon thread that opens the system default browser once ready."""
    probe_host = "127.0.0.1" if (host or "").strip() in ("", "0.0.0.0", "::", "[::]") else host
    url = build_browser_url(host, port)
    thread = threading.Thread(
        target=_wait_and_open_browser,
        args=(probe_host, port, url),
        kwargs={
            "timeout_seconds": timeout_seconds,
            "poll_interval": poll_interval,
            "opener": opener,
        },
        name="exchangepilot-browser-open",
        daemon=True,
    )
    thread.start()
    return thread


def main() -> None:
    _ensure_utf8_console()
    settings = get_settings()
    parser = argparse.ArgumentParser(
        description="ExchangePilot 单命令启动入口（自动初始化 SQLite、探测空闲端口并托管前端静态产物）"
    )
    parser.add_argument("--host", default=settings.exchangepilot_host, help="监听主机地址")
    parser.add_argument(
        "--port",
        type=int,
        default=settings.exchangepilot_port,
        help="首选监听端口（被占用时自动递增探测至 8020）",
    )
    parser.add_argument("--reload", action="store_true", help="开发模式自动热重载后端代码")
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="启动就绪后不自动打开系统默认浏览器（适合脚本与自动化测试）",
    )
    args = parser.parse_args()

    max_probe_port = max(DEFAULT_PORT_SCAN_MAX, args.port + 20)
    try:
        actual_port = find_available_port(
            args.host,
            preferred_port=args.port,
            max_port=max_probe_port,
        )
    except (RuntimeError, ValueError) as exc:
        print(f"[启动失败] {exc}", file=sys.stderr)
        sys.exit(1)

    db_info = ensure_database_ready()
    mode_info = settings.runtime_mode_summary()
    static_ready = (STATIC_DIR / "index.html").exists()
    browser_url = build_browser_url(args.host, actual_port)

    print("=" * 64)
    print(f" ExchangePilot {settings.app_version} · 中山大学国际交换核验与排期工作台")
    print("=" * 64)
    if actual_port != args.port:
        print(f" 端口提示 : 首选端口 {args.port} 已被占用，已自动切换至空闲端口 {actual_port}")
    print(f" 访问地址 : {browser_url}")
    print(f" API 文档 : {browser_url}/docs")
    print(f" 运行模式 : {mode_info['mode_label']}")
    print(f" 项目库   : SQLite 就绪（共 {db_info['total_projects']} 条记录）")
    print(
        f" 前端产物 : {'已就绪 (backend/static/index.html)' if static_ready else '未构建（请先在 frontend/ 执行 npm run build）'}"
    )
    print(
        f" 浏览器   : {'已禁用自动打开 (--no-browser)' if args.no_browser else '服务就绪后将自动打开默认浏览器'}"
    )
    print(" 关闭方式 : 按 Ctrl+C 或直接关闭本窗口即可停止服务")
    print("=" * 64)

    if not args.no_browser:
        schedule_browser_open(args.host, actual_port)

    uvicorn.run(
        "backend.main:app",
        host=args.host,
        port=actual_port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
