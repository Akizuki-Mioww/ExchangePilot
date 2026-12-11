"""Unit tests for run.py port probing, browser launcher, and frozen path resolution."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

import run as launcher
from backend.config import REPO_ROOT, resolve_db_path, resolve_runtime_paths


def _reserve_ephemeral_port() -> tuple[socket.socket, int]:
    """Bind and listen on an ephemeral localhost port so it stays occupied."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    port = int(sock.getsockname()[1])
    return sock, port


# --- Free port probing & browser opening ---


def test_build_browser_url_normalizes_wildcard_hosts() -> None:
    assert launcher.build_browser_url("127.0.0.1", 8000) == "http://127.0.0.1:8000"
    assert launcher.build_browser_url("0.0.0.0", 8005) == "http://127.0.0.1:8005"
    assert launcher.build_browser_url("", 8010) == "http://127.0.0.1:8010"
    assert launcher.build_browser_url("localhost", 8001) == "http://localhost:8001"


def test_find_available_port_returns_preferred_when_free() -> None:
    sock, free_port = _reserve_ephemeral_port()
    sock.close()

    found = launcher.find_available_port(
        "127.0.0.1",
        preferred_port=free_port,
        max_port=free_port + 5,
    )
    assert found == free_port


def test_find_available_port_skips_occupied_port() -> None:
    sock, busy_port = _reserve_ephemeral_port()
    try:
        assert launcher.is_port_available("127.0.0.1", busy_port) is False
        found = launcher.find_available_port(
            "127.0.0.1",
            preferred_port=busy_port,
            max_port=busy_port + 10,
        )
        assert found > busy_port
        assert found <= busy_port + 10
    finally:
        sock.close()


def test_find_available_port_raises_when_entire_range_occupied() -> None:
    sock, busy_port = _reserve_ephemeral_port()
    try:
        with pytest.raises(RuntimeError, match="均已被占用"):
            launcher.find_available_port(
                "127.0.0.1",
                preferred_port=busy_port,
                max_port=busy_port,
            )
    finally:
        sock.close()


def test_wait_and_open_browser_invokes_opener_once_port_listens() -> None:
    sock, listening_port = _reserve_ephemeral_port()
    opened_urls: list[str] = []
    try:
        ok = launcher._wait_and_open_browser(
            "127.0.0.1",
            listening_port,
            f"http://127.0.0.1:{listening_port}",
            timeout_seconds=2.0,
            poll_interval=0.05,
            opener=lambda url: (opened_urls.append(url) or True),
        )
        assert ok is True
        assert opened_urls == [f"http://127.0.0.1:{listening_port}"]
    finally:
        sock.close()


def test_wait_and_open_browser_returns_false_when_server_never_starts() -> None:
    sock, closed_port = _reserve_ephemeral_port()
    sock.close()
    opened_urls: list[str] = []

    ok = launcher._wait_and_open_browser(
        "127.0.0.1",
        closed_port,
        f"http://127.0.0.1:{closed_port}",
        timeout_seconds=0.25,
        poll_interval=0.05,
        opener=lambda url: (opened_urls.append(url) or True),
    )
    assert ok is False
    assert opened_urls == []


# --- Frozen vs. source runtime path resolution ---


def test_resolve_runtime_paths_source_mode_points_both_to_repo_root() -> None:
    bundle_root, runtime_root = resolve_runtime_paths(frozen=False, repo_root=REPO_ROOT)
    assert bundle_root == REPO_ROOT.resolve()
    assert runtime_root == REPO_ROOT.resolve()


def test_resolve_runtime_paths_frozen_mode_splits_bundle_and_writable_dir(
    tmp_path: Path,
) -> None:
    portable_dir = tmp_path / "ExchangePilotPortable"
    internal_dir = portable_dir / "_internal"
    fake_exe = portable_dir / "ExchangePilot.exe"

    bundle_root, runtime_root = resolve_runtime_paths(
        frozen=True,
        meipass=internal_dir,
        executable=fake_exe,
    )
    assert bundle_root == internal_dir.resolve()
    assert runtime_root == portable_dir.resolve()
    assert bundle_root != runtime_root


def test_resolve_db_path_uses_runtime_root_for_relative_and_preserves_absolute(
    tmp_path: Path,
) -> None:
    portable_dir = tmp_path / "PortableApp"
    rel_resolved = resolve_db_path("runtime_data/exchangepilot.db", runtime_root=portable_dir)
    assert rel_resolved == (portable_dir / "runtime_data" / "exchangepilot.db").resolve()

    abs_target = (tmp_path / "custom" / "explicit.db").resolve()
    assert resolve_db_path(abs_target, runtime_root=portable_dir) == abs_target
