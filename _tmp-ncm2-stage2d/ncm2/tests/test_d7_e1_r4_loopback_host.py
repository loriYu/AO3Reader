"""D7 批次 E1 R4：回环地址判定严格解析修正反例测试。

R3 复核发现：回环判断曾用字符串前缀匹配（``startswith("127.")``），可能把
``127.attacker.example`` 等非回环域名误判为本机回环，绕过非回环 HTTP 拦截。
本批改用标准库 :mod:`ipaddress` 严格解析，反例覆盖：

- 127.0.0.0/8 合法 IPv4 与 ``::1`` 正确识别为回环；
- ``localhost`` 精确匹配；前缀 / 别名变体、攻击者域名、外部域名、非法 IP 一律拒绝。

口径：本文件为隔离单元反例，不连真实云端、不使用真实凭据。
"""

from __future__ import annotations

import pytest

from ncm2.cloud import (
    Capabilities,
    CloudBackend,
    CloudConfig,
    CloudRequestFailedError,
    HttpReadOnlyTransport,
)
from ncm2.cloud.base import is_loopback_host


# ---------------------------------------------------------------- 纯函数判定


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1", "127.255.255.254", "::1", "localhost"],
)
def test_loopback_hosts_recognized(host: str) -> None:
    assert is_loopback_host(host) is True


@pytest.mark.parametrize(
    "host",
    [
        "127.attacker.example",
        "localhost.attacker.example",
        "cloud.example.com",
        "999.1.1.1",        # 非法 IP 字面量
        "127.0.0.1.x",      # 以 127. 开头但不是 IP 字面量
        "10.0.0.1",         # 私网但非回环
        "0.0.0.0",
        "",
    ],
)
def test_non_loopback_hosts_rejected(host: str) -> None:
    assert is_loopback_host(host) is False


# ---------------------------------------------------------------- 传输构造边界


def _cfg(endpoint: str) -> CloudConfig:
    return CloudConfig(
        backend=CloudBackend.CLOUDREVE,
        endpoint=endpoint,
        bucket="",
        object_prefix="",
        page_size=100,
        timeout_seconds=5.0,
        credential_ref="",
        capabilities=Capabilities(
            list_objects=True, head_object=True, metadata_hash=False, prefix=True,
        ),
        configured=True,
    )


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1", "127.255.255.254", "::1", "localhost"],
)
def test_loopback_http_transport_allowed(host: str) -> None:
    """回环地址的本地 HTTP 隔离测试端点：构造不拒绝。"""
    bracket = f"[{host}]" if ":" in host else host
    transport = HttpReadOnlyTransport(_cfg(f"http://{bracket}:0"))
    assert transport is not None


@pytest.mark.parametrize(
    "host",
    [
        "127.attacker.example",
        "localhost.attacker.example",
        "cloud.example.com",
        "999.1.1.1",
    ],
)
def test_non_loopback_http_transport_rejected(host: str) -> None:
    """非回环 HTTP 端点：构造即 fail-closed。"""
    with pytest.raises(CloudRequestFailedError) as exc:
        HttpReadOnlyTransport(_cfg(f"http://{host}:0"))
    assert exc.value.kind == "non_loopback_http_blocked"
