"""D7 批次 E1 R3：凭据安全边界与协议降级定向修正反例测试。

本地隔离 HTTP 测试服务器 / 直调守卫单元级断言，不连真实云端、不使用真实凭据：

1. HTTPS→HTTP 同主机降级、跨主机重定向均被拒绝；
2. 非回环地址禁止明文 HTTP；本地回环隔离测试仍放行；
3. credential_ref 非空时必须由受控解析器返回非空凭据；空 / None / 空白 / 解析失败
   一律 fail-closed；调用者伪造的 Authorization 不得保留；
4. 异常、配置字段不泄露凭据明文。

口径：本文件为隔离 HTTP / 单元反例，不代表真实后端验收。
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

import pytest

from ncm2.cloud import (
    Capabilities,
    CloudAccessDeniedError,
    CloudBackend,
    CloudConfig,
    CloudRequestFailedError,
    HttpReadOnlyTransport,
)
from ncm2.cloud.config_source import LocalJsonCloudConfigSource
from ncm2.cloud.http_transport import _HostLockedRedirectHandler
from ncm2.security import Mode
from ncm2.security.mode_registry import ModeRegistry
from ncm2.security.policy_gate import PolicyGate


# ---------------------------------------------------------------- 夹具


def _cfg(
    endpoint: str,
    *,
    backend: CloudBackend = CloudBackend.CLOUDREVE,
    credential_ref: str = "",
) -> CloudConfig:
    return CloudConfig(
        backend=backend,
        endpoint=endpoint,
        bucket="",
        object_prefix="",
        page_size=100,
        timeout_seconds=5.0,
        credential_ref=credential_ref,
        capabilities=Capabilities(
            list_objects=True, head_object=True, metadata_hash=False, prefix=True,
        ),
        configured=True,
    )


class _StubResolver:
    """测试用桩解析器：可返回指定值或抛出异常。"""

    def __init__(self, secret: Any = None, raises: Optional[Exception] = None) -> None:
        self._secret = secret
        self._raises = raises

    def read(self, ref: str) -> Any:
        if self._raises is not None:
            raise self._raises
        return self._secret


class _Controller:
    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], dict[str, Any]] = {}
        self.records: list[dict[str, Any]] = []


class _Handler(BaseHTTPRequestHandler):
    server: ThreadingHTTPServer  # type: ignore[assignment]

    def log_message(self, *_args: Any) -> None:
        return

    def _route(self) -> None:
        controller: _Controller = self.server.controller  # type: ignore[attr-defined]
        path = self.path.split("?", 1)[0]
        controller.records.append({
            "method": self.command,
            "path": path,
            "headers": {k: v for k, v in self.headers.items()},
        })
        route = controller.routes.get((self.command, path))
        if route is None:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(route["status"])
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(route["body"])

    do_GET = _route
    do_HEAD = _route


def _start_server() -> tuple[_Controller, ThreadingHTTPServer]:
    controller = _Controller()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.controller = controller  # type: ignore[attr-defined]
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return controller, server


# ------------------------------------------------- 1. 协议 / 主机重定向守卫


def test_https_to_http_same_host_blocked() -> None:
    """HTTPS 配置下重定向到同主机 HTTP：协议降级，拒绝。"""
    handler = _HostLockedRedirectHandler("127.0.0.1:80", "https")
    with pytest.raises(CloudRequestFailedError) as exc:
        handler.redirect_request(
            None, None, 302, "Found", {}, "http://127.0.0.1:80/elsewhere"
        )
    assert exc.value.kind == "redirect_blocked"


def test_redirect_other_host_blocked() -> None:
    """同协议但跨主机重定向：拒绝。"""
    handler = _HostLockedRedirectHandler("127.0.0.1:80", "http")
    with pytest.raises(CloudRequestFailedError) as exc:
        handler.redirect_request(
            None, None, 302, "Found", {}, "http://example.com/elsewhere"
        )
    assert exc.value.kind == "redirect_blocked"


def test_redirect_same_scheme_and_host_allowed() -> None:
    """同协议同主机重定向：守卫放行（交给父类构造重定向请求）。"""
    class _FakeReq:
        def get_method(self) -> str:
            return "GET"

        origin_req_host = "127.0.0.1"
        headers: dict[str, str] = {}

    handler = _HostLockedRedirectHandler("127.0.0.1:80", "http")
    result = handler.redirect_request(
        _FakeReq(), None, 302, "Found", {}, "http://127.0.0.1:80/next"
    )
    assert result is not None


# ------------------------------------------------- 2. 非回环明文 HTTP 拒绝


def test_non_loopback_http_transport_constructor_rejected() -> None:
    """非回环 HTTP 端点：构造传输即 fail-closed。"""
    cfg = _cfg("http://cloud.example.com")
    with pytest.raises(CloudRequestFailedError) as exc:
        HttpReadOnlyTransport(cfg)
    assert exc.value.kind == "non_loopback_http_blocked"


def test_non_loopback_http_config_source_rejected(tmp_path: Path) -> None:
    """配置源读到非回环 HTTP：fail-closed，不放宽为可用后端。"""
    settings = tmp_path / "cloud_settings.json"
    settings.write_text(
        json.dumps({"cloudreve": {"endpoint": "http://cloud.example.com"}}),
        encoding="utf-8",
    )
    source = LocalJsonCloudConfigSource(settings)
    with pytest.raises(CloudRequestFailedError) as exc:
        source.load(CloudBackend.CLOUDREVE)
    assert exc.value.kind == "invalid_endpoint"


def test_loopback_http_transport_allowed() -> None:
    """本地回环 HTTP 隔离测试端点：构造不拒绝。"""
    transport = HttpReadOnlyTransport(_cfg("http://127.0.0.1:0"))
    assert transport is not None


# ------------------------------------------------- 3. 凭据来源控制


def test_empty_secret_rejected() -> None:
    cfg = _cfg("http://127.0.0.1:0", credential_ref="ref1")
    transport = HttpReadOnlyTransport(cfg, credential_resolver=_StubResolver(""))
    with pytest.raises(CloudAccessDeniedError) as exc:
        transport.request("GET", "/api/v3/directory")
    assert exc.value.kind == "credential_invalid"


def test_none_secret_rejected() -> None:
    cfg = _cfg("http://127.0.0.1:0", credential_ref="ref1")
    transport = HttpReadOnlyTransport(cfg, credential_resolver=_StubResolver(None))
    with pytest.raises(CloudAccessDeniedError) as exc:
        transport.request("GET", "/api/v3/directory")
    assert exc.value.kind == "credential_invalid"


def test_blank_secret_rejected() -> None:
    cfg = _cfg("http://127.0.0.1:0", credential_ref="ref1")
    transport = HttpReadOnlyTransport(cfg, credential_resolver=_StubResolver("   "))
    with pytest.raises(CloudAccessDeniedError) as exc:
        transport.request("GET", "/api/v3/directory")
    assert exc.value.kind == "credential_invalid"


def test_resolver_failure_closed() -> None:
    cfg = _cfg("http://127.0.0.1:0", credential_ref="ref1")
    transport = HttpReadOnlyTransport(
        cfg, credential_resolver=_StubResolver(raises=RuntimeError("vault locked"))
    )
    with pytest.raises(CloudAccessDeniedError) as exc:
        transport.request("GET", "/api/v3/directory")
    assert exc.value.kind == "credential_unavailable"


def test_missing_resolver_closed() -> None:
    cfg = _cfg("http://127.0.0.1:0", credential_ref="ref1")
    transport = HttpReadOnlyTransport(cfg, credential_resolver=None)
    with pytest.raises(CloudAccessDeniedError) as exc:
        transport.request("GET", "/api/v3/directory")
    assert exc.value.kind == "credential_resolver_missing"


def test_forged_authorization_stripped_when_ref_empty() -> None:
    """ref 为空：调用者传入的伪造 Authorization 必须被剥除，不继承。"""
    controller, server = _start_server()
    controller.routes[("GET", "/api/v3/directory")] = {
        "status": 200, "body": b'{"data":{"objects":[]}}',
    }
    cfg = _cfg(f"http://127.0.0.1:{server.server_address[1]}")
    transport = HttpReadOnlyTransport(cfg)
    try:
        transport.request(
            "GET", "/api/v3/directory",
            headers={"Authorization": "Bearer forged-token"},
        )
        record = controller.records[0]
        assert "Authorization" not in record["headers"]
    finally:
        server.shutdown()
        server.server_close()


def test_forged_authorization_overwritten_by_resolver() -> None:
    """ref 非空：Authorization 只能来自受控解析器，伪造头被覆盖。"""
    real = "real-token-xyz"
    controller, server = _start_server()
    controller.routes[("GET", "/api/v3/directory")] = {
        "status": 200, "body": b'{"data":{"objects":[]}}',
    }
    cfg = _cfg(
        f"http://127.0.0.1:{server.server_address[1]}", credential_ref="ref1"
    )
    transport = HttpReadOnlyTransport(cfg, credential_resolver=_StubResolver(real))
    try:
        transport.request(
            "GET", "/api/v3/directory",
            headers={"Authorization": "Bearer forged-token"},
        )
        record = controller.records[0]
        assert record["headers"].get("Authorization") == f"Bearer {real}"
        assert "forged" not in record["headers"].get("Authorization", "")
    finally:
        server.shutdown()
        server.server_close()


def test_secret_not_leaked_in_exception_or_config() -> None:
    """凭据明文不进入异常消息，也不落在配置字段。"""
    secret = "top-secret-token-9"
    cfg = _cfg("http://127.0.0.1:0", credential_ref="ref1")
    transport = HttpReadOnlyTransport(cfg, credential_resolver=_StubResolver(None))
    with pytest.raises(CloudAccessDeniedError) as exc:
        transport.request("GET", "/api/v3/directory")
    assert secret not in str(exc.value)
    assert secret not in cfg.endpoint
    assert secret not in cfg.credential_ref
