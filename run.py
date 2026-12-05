#!/usr/bin/env python3
"""Cross-platform single-command launcher for ExchangePilot.

Usage:
    python run.py
    python run.py --port 8000 --host 127.0.0.1
    python run.py --reload
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import uvicorn

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.config import STATIC_DIR, get_settings
from backend.database import ensure_database_ready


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


def main() -> None:
    _ensure_utf8_console()
    settings = get_settings()
    settings = get_settings()
    parser = argparse.ArgumentParser(
        description="ExchangePilot 单命令启动入口（自动初始化 SQLite 并托管前端静态产物）"
    )
    parser.add_argument("--host", default=settings.exchangepilot_host, help="监听主机地址")
    parser.add_argument("--port", type=int, default=settings.exchangepilot_port, help="监听端口")
    parser.add_argument("--reload", action="store_true", help="开发模式自动热重载后端代码")
    args = parser.parse_args()

    db_info = ensure_database_ready()
    mode_info = settings.runtime_mode_summary()
    static_ready = (STATIC_DIR / "index.html").exists()

    print("=" * 64)
    print(f" ExchangePilot {settings.app_version} · 中山大学国际交换核验与排期工作台")
    print("=" * 64)
    print(f" 访问地址 : http://{args.host}:{args.port}")
    print(f" API 文档 : http://{args.host}:{args.port}/docs")
    print(f" 运行模式 : {mode_info['mode_label']}")
    print(f" 项目库   : SQLite 就绪（共 {db_info['total_projects']} 条记录）")
    print(
        f" 前端产物 : {'已就绪 (backend/static/index.html)' if static_ready else '未构建（请先在 frontend/ 执行 npm run build）'}"
    )
    print("=" * 64)

    uvicorn.run(
        "backend.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
