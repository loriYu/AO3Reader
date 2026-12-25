"""认证头编码：密码里混了中文/全角字符时不能抛 latin-1 报错，要能给出一条人话提示。"""
from __future__ import annotations

import base64
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.webdav import (  # noqa: E402
    WebDAVClient,
    WebDAVError,
    build_basic_auth,
)


def test_ascii_credentials_build_plain_basic_header():
    header, notice = build_basic_auth("user@example.com", "plainPass123")
    expect = base64.b64encode(b"user@example.com:plainPass123").decode("ascii")
    assert header == f"Basic {expect}"
    assert notice == ""


def test_chinese_password_no_longer_raises_and_reports_span():
    header, notice = build_basic_auth("user@example.com", "a" * 26 + "中文密码")
    assert header.startswith("Basic ")
    # 位置与 Python 报的 "position 26-29" 对齐，方便用户对照
    assert "非英文字符" in notice
    assert "26-29" in notice
    assert "密码" in notice


def test_fullwidth_space_in_username_is_reported():
    _, notice = build_basic_auth("kefi\u3000ra", "p")
    assert "用户名" in notice
    assert "第 4 位" in notice


def test_control_characters_such_as_newline_are_rejected():
    with pytest.raises(WebDAVError):
        build_basic_auth("u", "abc\ndef")


def test_client_uses_manual_header_and_keeps_notice():
    client = WebDAVClient("https://x.test/dav", "u", "p" * 10 + "中文密码")
    assert client.requests.auth is None
    assert client.requests.headers["Authorization"].startswith("Basic ")
    assert "中文密码" not in client.requests.headers["Authorization"]  # 头里是 base64，不是明文
    assert client.auth_notice
