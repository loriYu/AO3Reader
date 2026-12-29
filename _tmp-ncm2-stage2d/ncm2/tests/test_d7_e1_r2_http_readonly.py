"""D7 批次 E1 R2：受控 HTTP 只读传输 + 适配器 + 服务门面 + 对账 隔离链路测试。

本文件只在**本地隔离 HTTP 测试服务器**（127.0.0.1 临时端口）上验证链路：
- ``HttpReadOnlyTransport`` 仅放行 GET/HEAD，拒绝写方法与非空请求体；
- 受控配置源 / 凭据解析器（脚本化，不落明文）接入真实 urllib 协议层；
- 贯通 ``CloudTransport → 适配器 → CloudReadService → ReconcileEngine``；
- 网络失败 / 超时 / 权限失败 / 限流严格区分，不得误判为远端缺失；
- 对账只生成只读结果，不回写本地库。

口径区分（与任务书一致）：
- 本文件是**隔离 HTTP 测试**，不代表真实后端验收；
- 真实 Cloudreve / S3 端点、字段、鉴权头、Vault 解锁凭据联调仍为挂账事项；
- 不连接 N1 正式库 / 正式资料目录 / 真实云端，不使用真实账号凭据。
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

import pytest

from ncm2.cloud import (
    Capabilities,
    CloudAccessDeniedError,
    CloudBackend,
    CloudConfig,
    CloudNotFoundError,
    CloudRateLimitedError,
    CloudReadService,
    CloudRequestFailedError,
    CloudTimeoutError,
    HttpReadOnlyTransport,
    ScriptedCredentialResolver,
)
from ncm2.cloud.reconcile import MatchStatus, collect_local_inventory
from ncm2.db.database import Database
from ncm2.library.orm import BookFileRow, BookRow
from ncm2.security import Mode
from ncm2.security.mode_registry import ModeRegistry
from ncm2.security.policy_gate import PolicyGate


# ---------------------------------------------------------------- 隔离 HTTP 服务器


class _Controller:
    """脚本化响应与请求记录（不接触持久化 / 真实云盘）。"""

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], dict[str, Any]] = {}
        self.records: list[dict[str, Any]] = []
        self.delay_seconds: float = 0.0


class _Handler(BaseHTTPRequestHandler):
    server: ThreadingHTTPServer  # type: ignore[assignment]

    def log_message(self, *_args: Any) -> None:  # 静音测试服务器日志
        return

    def _send(self, status: int, body: bytes, headers: dict[str, str]) -> None:
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        if self.command != "HEAD":
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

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
            self._send(404, b'{"error":"no route"}', {"Content-Type": "application/json"})
            return
        if controller.delay_seconds:
            time.sleep(controller.delay_seconds)
        body = route["body"]
        self._send(route["status"], body, route.get("headers", {}))

    do_GET = _route
    do_HEAD = _route


def _start_server() -> tuple[_Controller, ThreadingHTTPServer]:
    controller = _Controller()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.controller = controller  # type: ignore[attr-defined]
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return controller, server


def _route_json(controller: _Controller, method: str, path: str, payload: Any) -> None:
    controller.routes[(method, path)] = {
        "status": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload).encode("utf-8"),
    }


# ---------------------------------------------------------------- 夹具


def _cfg(
    backend: CloudBackend,
    endpoint: str,
    *,
    bucket: str = "",
    credential_ref: str = "",
    timeout: float = 5.0,
) -> CloudConfig:
    return CloudConfig(
        backend=backend,
        endpoint=endpoint,
        bucket=bucket,
        object_prefix="",
        page_size=100,
        timeout_seconds=timeout,
        credential_ref=credential_ref,
        capabilities=Capabilities(
            list_objects=True, head_object=True, metadata_hash=False, prefix=True,
        ),
        configured=True,
    )


def _home_service(
    *,
    configs: Optional[dict[CloudBackend, CloudConfig]] = None,
    resolver: Optional[ScriptedCredentialResolver] = None,
) -> CloudReadService:
    registry = ModeRegistry(Mode.HOME.value, "rw", available=True)
    gate = PolicyGate(registry)
    return CloudReadService(gate, registry, configs=configs or {}, credential_resolver=resolver)


def _seed_book(
    db: Database, *, book_id: str, title: str, source_path: str,
    sha256: str, size: int,
) -> None:
    with db.session() as s:
        s.add(BookRow(book_id=book_id, title=title, author="甲"))
        s.add(BookFileRow(
            file_id=f"f-{book_id}", book_id=book_id, source_path=source_path,
            sha256=sha256, size=size,
        ))


def _seed_one_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    _seed_book(
        db, book_id="b1", title="已匹配",
        source_path="books/matched.txt", sha256="a" * 64, size=11,
    )
    return db


_CLOUDREVE_DIR = {"data": {"page": 1, "total": 1, "objects": [
    {"name": "books/matched.txt", "size": 11, "sha256": "a" * 64,
     "updated_at": "2026-12-23T01:02:03Z"},
]}}

_S3_PAGE = """<?xml version="1.0" encoding="UTF-8"?>
<ListBucketResult>
  <Bucket>backup-bucket</Bucket>
  <Contents><Key>dir/甲.txt</Key><ETag>"d41d8cd98f00b204e9800998ecf8427e"</ETag>
    <Size>11</Size><LastModified>2026-12-23T01:02:03.000Z</LastModified></Contents>
  <Contents><Key>dir/乙.txt</Key><ETag>"9f8b5d3"</ETag>
    <Size>22</Size><LastModified>2026-12-23T02:02:03.000Z</LastModified></Contents>
  <IsTruncated>false</IsTruncated>
</ListBucketResult>"""


# ------------------------------------------------- 1. Cloudreve 全链路：列表 / 元数据 / 对账


def test_http_cloudreve_list_head_and_reconcile(tmp_path: Path) -> None:
    controller, server = _start_server()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    _route_json(controller, "GET", "/api/v3/directory", _CLOUDREVE_DIR)
    _route_json(controller, "GET", "/api/v3/file/books/matched.txt", {
        "data": {"id": 9, "name": "books/matched.txt", "size": 11,
                 "updated_at": "2026-12-23T05:06:07Z"},
    })
    cfg = _cfg(CloudBackend.CLOUDREVE, base)
    service = _home_service(configs={CloudBackend.CLOUDREVE: cfg})
    db = _seed_one_db(tmp_path)
    try:
        page = service.list_remote(CloudBackend.CLOUDREVE)
        assert len(page.items) == 1
        assert page.items[0].name == "matched.txt"

        head = service.head_object(CloudBackend.CLOUDREVE, "books/matched.txt")
        assert head.size == 11

        report = service.reconcile(backend=CloudBackend.CLOUDREVE, db=db)
        assert report.incomplete is False
        assert report.count(MatchStatus.MATCHED) == 1
        # 全链路只发出 GET 只读请求。
        for call in controller.records:
            assert call["method"] == "GET", call
    finally:
        db.close()
        server.shutdown()
        server.server_close()


# ------------------------------------------------- 2. S3 兼容列表解析走真实 HTTP


def test_http_s3_list_parse(tmp_path: Path) -> None:
    controller, server = _start_server()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    controller.routes[("GET", "/backup-bucket")] = {
        "status": 200,
        "headers": {"Content-Type": "application/xml"},
        "body": _S3_PAGE.encode("utf-8"),
    }
    cfg = _cfg(CloudBackend.S3_COMPAT, base, bucket="backup-bucket")
    service = _home_service(configs={CloudBackend.S3_COMPAT: cfg})
    try:
        page = service.list_remote(CloudBackend.S3_COMPAT)
        assert len(page.items) == 2
        assert [o.name for o in page.items] == ["甲.txt", "乙.txt"]
        for call in controller.records:
            assert call["method"] == "GET"
    finally:
        server.shutdown()
        server.server_close()


# ------------------------------------------------- 3. 只读约束：写方法 / 非空体拒绝


def test_http_transport_rejects_write_method_and_body() -> None:
    cfg = _cfg(CloudBackend.CLOUDREVE, "http://127.0.0.1:1")
    transport = HttpReadOnlyTransport(cfg)

    with pytest.raises(CloudRequestFailedError) as post_exc:
        transport.request("POST", "/api/v3/directory")
    assert post_exc.value.kind == "unsupported_method"

    with pytest.raises(CloudRequestFailedError) as body_exc:
        transport.request("GET", "/api/v3/directory", body=b"payload")
    assert body_exc.value.kind == "body_not_allowed"

    # 未发出任何写请求：上述拒绝在到达网络层之前。
    assert transport.ALLOWED_METHODS == frozenset({"GET", "HEAD"})


# ------------------------------------------------- 4. HTTP 状态码分类：404 / 403 / 429


def test_http_status_classification_distinct(tmp_path: Path) -> None:
    controller, server = _start_server()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    cfg = _cfg(CloudBackend.CLOUDREVE, base)
    service = _home_service(configs={CloudBackend.CLOUDREVE: cfg})

    controller.routes[("GET", "/api/v3/file/missing.txt")] = {
        "status": 404, "body": b"", "headers": {},
    }
    with pytest.raises(CloudNotFoundError):
        service.head_object(CloudBackend.CLOUDREVE, "missing.txt")

    controller.routes[("GET", "/api/v3/file/forbidden.txt")] = {
        "status": 403, "body": b"", "headers": {},
    }
    with pytest.raises(CloudAccessDeniedError):
        service.head_object(CloudBackend.CLOUDREVE, "forbidden.txt")

    controller.routes[("GET", "/api/v3/directory")] = {
        "status": 429, "body": b"", "headers": {},
    }
    with pytest.raises(CloudRateLimitedError):
        service.list_remote(CloudBackend.CLOUDREVE)

    server.shutdown()
    server.server_close()


# ------------------------------------------------- 5. 连接拒绝 ≠ 远端不存在


def test_http_connection_refused_is_not_notfound() -> None:
    _controller, server = _start_server()
    port = server.server_address[1]
    server.server_close()  # 关闭后再用该端口，确保连接被拒。

    cfg = _cfg(CloudBackend.CLOUDREVE, f"http://127.0.0.1:{port}")
    service = _home_service(configs={CloudBackend.CLOUDREVE: cfg})
    with pytest.raises(CloudRequestFailedError) as exc:
        service.list_remote(CloudBackend.CLOUDREVE)
    assert not isinstance(exc.value, CloudNotFoundError)


# ------------------------------------------------- 6. 超时 ≠ 远端不存在


def test_http_timeout_is_not_notfound() -> None:
    controller, server = _start_server()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    controller.delay_seconds = 1.0
    _route_json(controller, "GET", "/api/v3/directory", _CLOUDREVE_DIR)
    cfg = _cfg(CloudBackend.CLOUDREVE, base, timeout=0.3)
    service = _home_service(configs={CloudBackend.CLOUDREVE: cfg})
    with pytest.raises(CloudTimeoutError) as exc:
        service.list_remote(CloudBackend.CLOUDREVE)
    assert not isinstance(exc.value, CloudNotFoundError)
    server.shutdown()
    server.server_close()


# ------------------------------------------------- 7. 凭据经解析器即时取用，不落配置


def test_http_bearer_from_resolver_not_in_config() -> None:
    controller, server = _start_server()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    secret = "secret-token-xyz"
    resolver = ScriptedCredentialResolver({"ref1": secret})
    cfg = _cfg(CloudBackend.CLOUDREVE, base, credential_ref="ref1")
    service = _home_service(
        configs={CloudBackend.CLOUDREVE: cfg}, resolver=resolver,
    )
    _route_json(controller, "GET", "/api/v3/directory", _CLOUDREVE_DIR)
    try:
        service.list_remote(CloudBackend.CLOUDREVE)
        record = controller.records[0]
        assert record["headers"].get("Authorization") == f"Bearer {secret}"
        # 配置只持有引用名，明文不进配置字段 / endpoint。
        assert secret not in cfg.endpoint
        assert secret not in cfg.credential_ref
    finally:
        server.shutdown()
        server.server_close()


# ------------------------------------------------- 8. 重定向锁定同主机，跳未授权主机拒绝


def test_http_redirect_to_other_host_blocked() -> None:
    controller, server = _start_server()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    controller.routes[("GET", "/api/v3/directory")] = {
        "status": 302,
        "headers": {"Location": "http://example.com/elsewhere"},
        "body": b"",
    }
    cfg = _cfg(CloudBackend.CLOUDREVE, base)
    service = _home_service(configs={CloudBackend.CLOUDREVE: cfg})
    with pytest.raises(CloudRequestFailedError) as exc:
        service.list_remote(CloudBackend.CLOUDREVE)
    assert exc.value.kind == "redirect_blocked"
    server.shutdown()
    server.server_close()


# ------------------------------------------------- 9. 未配置后端 fail-closed，不触达网络


def test_unconfigured_backend_fails_closed() -> None:
    service = _home_service()  # 无 configs / 配置源 / 凭据解析器
    with pytest.raises(CloudRequestFailedError) as exc:
        service.list_remote(CloudBackend.CLOUDREVE)
    assert exc.value.kind == "backend_not_configured"


# ------------------------------------------------- 10. 轻量只读连接检查（显式触发）


def test_check_connection_probe_readonly() -> None:
    controller, server = _start_server()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    _route_json(controller, "GET", "/api/v3/directory", _CLOUDREVE_DIR)
    cfg = _cfg(CloudBackend.CLOUDREVE, base)
    service = _home_service(configs={CloudBackend.CLOUDREVE: cfg})
    try:
        result = service.check_connection(CloudBackend.CLOUDREVE)
        assert result["reachable"] is True
        assert result["backend"] == "cloudreve"
        for call in controller.records:
            assert call["method"] == "GET"
    finally:
        server.shutdown()
        server.server_close()


# ------------------------------------------------- 11. 远端读取失败记 REMOTE_READ_FAILED，不记远端缺失


def test_http_remote_failure_not_remote_missing(tmp_path: Path) -> None:
    controller, server = _start_server()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    controller.routes[("GET", "/api/v3/directory")] = {
        "status": 500, "body": b"", "headers": {},
    }
    cfg = _cfg(CloudBackend.CLOUDREVE, base)
    service = _home_service(configs={CloudBackend.CLOUDREVE: cfg})
    db = _seed_one_db(tmp_path)
    try:
        report = service.reconcile(backend=CloudBackend.CLOUDREVE, db=db)
        assert report.incomplete is True
        assert report.count(MatchStatus.REMOTE_READ_FAILED) == 1
        assert report.count(MatchStatus.REMOTE_MISSING) == 0
    finally:
        db.close()
        server.shutdown()
        server.server_close()
