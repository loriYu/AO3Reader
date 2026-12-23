"""D7 批次 E1：云端只读适配层与本地 ↔ 远端对账引擎隔离测试。

覆盖（mock transport + 隔离库 / 临时目录，不连真实云盘、不碰正式资料）：

1. Cloudreve v4 正常列表 / 分页 / 对象元数据；
2. S3 兼容正常列表 / 分页 / 对象元数据；
3. 空目录与请求失败的区别（空目录不是错误，也不是远端缺失）；
4. 权限失败（401/403）与对象不存在（404）的区别；
5. 哈希缺失、ETag 不等于 SHA-256；
6. 同名多对象 / 路径冲突 / 身份不确定；
7. 分页中断与恢复；
8. 对账七类结果（一致 / 远端缺 / 本地缺 / 身份不一致 / 元数据不全 / 冲突 / 读取失败）；
9. 网络超时、限流、畸形 / 异常响应；
10. 日志脱敏（认证信息不进错误消息 / 远端快照）；
11. 本地数据库无写入；
12. 远端写操作均未发生（适配器无写方法，transport 只见 GET/HEAD）。

口径：只读对账；不修改本地正式库、不调远端写接口；复用既有闸门 / 注册表核验
``CLOUD_READ``，不重写 D5/D6 已验收机制；不进入 E2–E4 / F。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pytest

from ncm2.cloud import (
    Capabilities,
    CloudAccessDeniedError,
    CloudBackend,
    CloudConfig,
    CloudMetadataIncompleteError,
    CloudNotFoundError,
    CloudPaginationError,
    CloudRateLimitedError,
    CloudRequestFailedError,
    CloudTimeoutError,
    IsolatedTestAuthorizer,
    PolicyCloudReadAuthorizer,
    TransportResponse,
)
from ncm2.cloud.cloudreve import CloudreveAdapter
from ncm2.cloud.reconcile import (
    LocalItem,
    MatchStatus,
    ReconcileEngine,
    collect_local_inventory,
)
from ncm2.cloud.s3 import S3CompatAdapter
from ncm2.db.database import Database
from ncm2.library.orm import BookFileRow, BookRow
from ncm2.security.mode_registry import ModeRegistry
from ncm2.security.policy import Action, Category, Scope
from ncm2.security.policy_gate import PolicyGate


# ---------------------------------------------------------------- 夹具


class ScriptedTransport:
    """按调用顺序返回脚本响应的内存 mock；记录每次请求方法 / 路径 / 查询 / 头 / 体。"""

    def __init__(self, responses: list[TransportResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def request(
        self,
        method: str,
        path: str,
        *,
        query: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
        body: Optional[bytes] = None,
    ) -> TransportResponse:
        self.calls.append({
            "method": method,
            "path": path,
            "query": dict(query or {}),
            "headers": dict(headers or {}),
            "body": body,
        })
        if not self._responses:
            raise AssertionError("transport 脚本响应已耗尽，未预期的远端请求")
        return self._responses.pop(0)


def _json_response(status: int, payload: Any) -> TransportResponse:
    return TransportResponse(
        status=status,
        headers={"Content-Type": "application/json"},
        body=json.dumps(payload).encode("utf-8"),
    )


def _xml_response(status: int, xml_text: str) -> TransportResponse:
    return TransportResponse(
        status=status,
        headers={"Content-Type": "application/xml"},
        body=xml_text.encode("utf-8"),
    )


def _isolated_auth() -> IsolatedTestAuthorizer:
    """隔离测试豁免授权器；仅隔离测试使用，生产装配不使用该形态。"""
    return IsolatedTestAuthorizer()


def _policy_auth(gate: Any, registry: Any) -> PolicyCloudReadAuthorizer:
    """生产口径授权器：经既有闸门 + 注册表快照核验 CLOUD_READ。"""
    return PolicyCloudReadAuthorizer(gate, registry)


def _config(
    backend: CloudBackend = CloudBackend.CLOUDREVE,
    page_size: int = 100,
) -> CloudConfig:
    return CloudConfig(
        backend=backend,
        endpoint="https://remote.example.test",
        bucket="backup-bucket",
        object_prefix="",
        page_size=page_size,
        credential_ref="isolated-cred-ref",
        capabilities=Capabilities(
            list_objects=True, head_object=True, metadata_hash=False, prefix=True,
        ),
    )


def _seed_book(
    db: Database, *, book_id: str, title: str, author: str,
    source_path: str, sha256: Optional[str], size: Optional[int],
) -> None:
    file_id = f"f-{book_id}"
    with db.session() as s:
        s.add(BookRow(book_id=book_id, title=title, author=author))
        s.add(BookFileRow(
            file_id=file_id, book_id=book_id, source_path=source_path,
            sha256=sha256 or "", size=size or 0,
        ))


def _local_items(db: Database) -> list[LocalItem]:
    return collect_local_inventory(db)


# ------------------------------------------------- A. Cloudreve 列表 / 分页 / 元数据


def test_cloudreve_list_pagination_and_metadata() -> None:
    page1 = _json_response(200, {
        "data": {
            "page": 1, "total": 3,
            "objects": [
                {"id": 1, "name": "甲.txt", "size": 11,
                 "updated_at": "2026-12-23T01:02:03Z"},
                {"id": 2, "name": "乙.txt", "size": 22,
                 "updated_at": 1734925323},
            ],
        },
    })
    page2 = _json_response(200, {
        "data": {
            "page": 2, "total": 3,
            "objects": [
                {"id": 3, "name": "丙.txt", "size": 33,
                 "updated_at": "2026-12-23T03:04:05Z"},
            ],
        },
    })
    transport = ScriptedTransport([page1, page2])
    adapter = CloudreveAdapter(_config(page_size=2), transport, _isolated_auth())

    first = adapter.list_dir("")
    assert len(first.items) == 2
    assert first.truncated is True
    assert first.next_cursor == "2"

    second = adapter.list_dir("", first.next_cursor)
    assert len(second.items) == 1
    assert second.truncated is False

    names = [o.name for o in first.items + second.items]
    assert names == ["甲.txt", "乙.txt", "丙.txt"]
    obj = first.items[0]
    assert obj.key == "甲.txt"
    assert obj.size == 11
    assert isinstance(obj.last_modified, datetime)
    # Cloudreve 目录记录不提供可比对 SHA-256：哈希留空，ETag 不顶替。
    assert obj.fingerprint is None
    assert obj.has_sha256() is False


def test_cloudreve_head_object_metadata() -> None:
    resp = _json_response(200, {"data": {
        "id": 9, "name": "单本.txt", "size": 44,
        "updated_at": "2026-12-23T05:06:07Z", "etag": "\"abc123\"",
    }})
    transport = ScriptedTransport([resp])
    adapter = CloudreveAdapter(_config(), transport, _isolated_auth())
    obj = adapter.head_object("单本.txt")
    assert obj.name == "单本.txt"
    assert obj.size == 44
    assert obj.etag == "\"abc123\""
    assert obj.has_sha256() is False


# ------------------------------------------------- B. S3 列表 / 分页 / 元数据


_S3_PAGE1 = """<?xml version="1.0" encoding="UTF-8"?>
<ListBucketResult>
  <Bucket>backup-bucket</Bucket>
  <Contents><Key>dir/甲.txt</Key><ETag>"d41d8cd98f00b204e9800998ecf8427e"</ETag>
    <Size>11</Size><LastModified>2026-12-23T01:02:03.000Z</LastModified></Contents>
  <Contents><Key>dir/乙.txt</Key><ETag>"9f8b5d3"</ETag>
    <Size>22</Size><LastModified>2026-12-23T02:02:03.000Z</LastModified></Contents>
  <IsTruncated>true</IsTruncated>
  <NextContinuationToken>t2</NextContinuationToken>
</ListBucketResult>"""

_S3_PAGE2 = """<?xml version="1.0" encoding="UTF-8"?>
<ListBucketResult>
  <Bucket>backup-bucket</Bucket>
  <Contents><Key>dir/丙.txt</Key><ETag>"777"</ETag>
    <Size>33</Size><LastModified>2026-12-23T03:04:05.000Z</LastModified></Contents>
  <IsTruncated>false</IsTruncated>
</ListBucketResult>"""


def test_s3_list_pagination_and_metadata() -> None:
    transport = ScriptedTransport([_xml_response(200, _S3_PAGE1),
                                    _xml_response(200, _S3_PAGE2)])
    adapter = S3CompatAdapter(_config(CloudBackend.S3_COMPAT), transport, _isolated_auth())

    first = adapter.list_dir("dir/")
    assert len(first.items) == 2
    assert first.truncated is True
    assert first.next_cursor == "t2"

    second = adapter.list_dir("dir/", first.next_cursor)
    assert len(second.items) == 1
    assert second.truncated is False

    keys = [o.key for o in first.items + second.items]
    assert keys == ["dir/甲.txt", "dir/乙.txt", "dir/丙.txt"]

    obj = first.items[0]
    assert obj.size == 11
    assert obj.etag == "d41d8cd98f00b204e9800998ecf8427e"
    # ETag 即便形似 64 位 hex，算法仍标 etag，不得当作 SHA-256。
    assert obj.fingerprint_algorithm == "etag"
    assert obj.has_sha256() is False


def test_s3_head_object_from_headers() -> None:
    headers = {
        "Content-Length": "44",
        "Last-Modified": "Wed, 23 Dec 2026 05:06:07 GMT",
        "ETag": "\"head-etag\"",
    }
    transport = ScriptedTransport([TransportResponse(
        status=200, headers=headers, body=b"",
    )])
    adapter = S3CompatAdapter(_config(CloudBackend.S3_COMPAT), transport, _isolated_auth())
    obj = adapter.head_object("dir/单本.txt")
    assert obj.size == 44
    assert obj.etag == "head-etag"
    assert obj.has_sha256() is False
    assert isinstance(obj.last_modified, datetime)


# ------------------------------------------------- C. 空目录 vs 请求失败


def test_empty_directory_is_not_an_error() -> None:
    resp = _json_response(200, {"data": {"page": 1, "total": 0, "objects": []}})
    transport = ScriptedTransport([resp])
    adapter = CloudreveAdapter(_config(), transport, _isolated_auth())
    page = adapter.list_dir("empty/")
    assert page.is_empty
    assert page.truncated is False


def test_request_failure_is_not_masked_as_empty_directory() -> None:
    bad = _json_response(200, {"data": "not-an-object"})
    transport = ScriptedTransport([bad])
    adapter = CloudreveAdapter(_config(), transport, _isolated_auth())
    with pytest.raises(CloudRequestFailedError):
        adapter.list_dir("")

    malformed = TransportResponse(
        status=200, headers={}, body=b"{not-json",
    )
    transport2 = ScriptedTransport([malformed])
    adapter2 = CloudreveAdapter(_config(), transport2, _isolated_auth())
    with pytest.raises(CloudRequestFailedError):
        adapter2.list_dir("")


# ------------------------------------------------- D. 无权 vs 不存在


def test_access_denied_distinct_from_not_found() -> None:
    denied = _json_response(403, {"message": "forbidden"})
    transport = ScriptedTransport([denied])
    adapter = CloudreveAdapter(_config(), transport, _isolated_auth())
    with pytest.raises(CloudAccessDeniedError) as exc:
        adapter.head_object("locked.txt")
    assert not isinstance(exc.value, CloudNotFoundError)

    not_found = _json_response(404, {"message": "missing"})
    transport2 = ScriptedTransport([not_found])
    adapter2 = CloudreveAdapter(_config(), transport2, _isolated_auth())
    with pytest.raises(CloudNotFoundError):
        adapter2.head_object("missing.txt")


def test_s3_access_denied_and_not_found() -> None:
    denied = TransportResponse(status=403, headers={}, body=b"")
    transport = ScriptedTransport([denied])
    adapter = S3CompatAdapter(_config(CloudBackend.S3_COMPAT), transport, _isolated_auth())
    with pytest.raises(CloudAccessDeniedError):
        adapter.head_object("locked.txt")

    missing = TransportResponse(status=404, headers={}, body=b"")
    transport2 = ScriptedTransport([missing])
    adapter2 = S3CompatAdapter(_config(CloudBackend.S3_COMPAT), transport2, _isolated_auth())
    with pytest.raises(CloudNotFoundError):
        adapter2.head_object("missing.txt")


# ------------------------------------------------- E. 哈希缺失 / ETag ≠ SHA-256


def test_cloudreve_record_without_hash_is_not_sha256() -> None:
    resp = _json_response(200, {"data": {"page": 1, "total": 1, "objects": [
        {"name": "books/no-hash.txt", "size": 9,
         "updated_at": "2026-12-23T01:02:03Z", "etag": "\"x\""},
    ]}})
    adapter = CloudreveAdapter(_config(), ScriptedTransport([resp]), _isolated_auth())
    obj = adapter.list_dir("").items[0]
    assert obj.fingerprint is None
    assert obj.has_sha256() is False
    assert obj.etag == "\"x\""


def test_s3_etag_like_hex_is_not_treated_as_sha256() -> None:
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<ListBucketResult>
  <Contents><Key>dir/hex.txt</Key>
    <ETag>"d41d8cd98f00b204e9800998ecf8427e"</ETag>
    <Size>7</Size><LastModified>2026-12-23T01:02:03.000Z</LastModified></Contents>
  <IsTruncated>false</IsTruncated>
</ListBucketResult>"""
    adapter = S3CompatAdapter(
        _config(CloudBackend.S3_COMPAT), ScriptedTransport([_xml_response(200, xml)]),
        _isolated_auth(),
    )
    obj = adapter.list_dir().items[0]
    assert obj.fingerprint_algorithm == "etag"
    assert obj.has_sha256() is False


def test_object_missing_name_is_metadata_incomplete() -> None:
    resp = _json_response(200, {"data": {"page": 1, "total": 1, "objects": [
        {"size": 5},
    ]}})
    adapter = CloudreveAdapter(_config(), ScriptedTransport([resp]), _isolated_auth())
    with pytest.raises(CloudMetadataIncompleteError):
        adapter.list_dir("")


# ------------------------------------------------- G. 分页中断与恢复


def test_cloudreve_truncated_without_cursor_is_pagination_error() -> None:
    resp = _json_response(200, {"data": {
        "has_more": True, "next_cursor": None,
        "objects": [{"name": "a.txt", "size": 1,
                     "updated_at": "2026-12-23T01:02:03Z"}],
    }})
    adapter = CloudreveAdapter(_config(), ScriptedTransport([resp]), _isolated_auth())
    with pytest.raises(CloudPaginationError):
        adapter.list_dir("")


def test_s3_truncated_without_token_is_pagination_error() -> None:
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<ListBucketResult>
  <Contents><Key>dir/a.txt</Key><Size>1</Size>
    <LastModified>2026-12-23T01:02:03.000Z</LastModified></Contents>
  <IsTruncated>true</IsTruncated>
</ListBucketResult>"""
    adapter = S3CompatAdapter(
        _config(CloudBackend.S3_COMPAT), ScriptedTransport([_xml_response(200, xml)]),
        _isolated_auth(),
    )
    with pytest.raises(CloudPaginationError):
        adapter.list_dir("")


# ------------------------------------------------- I. 超时 / 限流 / 畸形响应


class _TimeoutTransport:
    def request(self, method, path, *, query=None, headers=None, body=None):
        raise TimeoutError("connection timed out")


def test_transport_timeout_classified_as_timeout() -> None:
    adapter = CloudreveAdapter(_config(), _TimeoutTransport(), _isolated_auth())
    with pytest.raises(CloudTimeoutError):
        adapter.list_dir("")


def test_rate_limited_429_is_distinct_from_missing() -> None:
    transport = ScriptedTransport([TransportResponse(status=429, headers={}, body=b"")])
    adapter = CloudreveAdapter(_config(), transport, _isolated_auth())
    with pytest.raises(CloudRateLimitedError):
        adapter.head_object("x.txt")


def test_malformed_s3_xml_is_request_failed_not_empty() -> None:
    transport = ScriptedTransport([TransportResponse(
        status=200, headers={}, body=b"<not-well-formed",
    )])
    adapter = S3CompatAdapter(_config(CloudBackend.S3_COMPAT), transport, _isolated_auth())
    with pytest.raises(CloudRequestFailedError):
        adapter.list_dir("")


# ------------------------------------------------- 权限核验（复用既有闸门 / 注册表）


def _seed_reconcile_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    _seed_book(db, book_id="b1", title="已匹配", author="甲",
               source_path="books/matched.txt", sha256="a" * 64, size=11)
    _seed_book(db, book_id="b2", title="远端缺", author="乙",
               source_path="books/remote_missing.txt", sha256="b" * 64, size=22)
    _seed_book(db, book_id="b3", title="身份不一致", author="丙",
               source_path="books/identity_mismatch.txt", sha256="c" * 64, size=33)
    _seed_book(db, book_id="b4", title="元数据不全", author="丁",
               source_path="books/incomplete.txt", sha256="", size=44)
    _seed_book(db, book_id="b5", title="冲突", author="戊",
               source_path="books/conflict.txt", sha256="f" * 64, size=66)
    return db


def _remote_directory_payload() -> dict[str, Any]:
    return {"data": {"total": 6, "page": 1, "objects": [
        {"name": "books/matched.txt", "size": 11, "sha256": "a" * 64,
         "updated_at": "2026-12-23T01:02:03Z"},
        {"name": "books/identity_mismatch.txt", "size": 33, "sha256": "d" * 64,
         "updated_at": "2026-12-23T01:02:03Z"},
        {"name": "books/incomplete.txt", "size": 44,
         "updated_at": "2026-12-23T01:02:03Z"},
        {"name": "books/local_missing.txt", "size": 55, "sha256": "e" * 64,
         "updated_at": "2026-12-23T01:02:03Z"},
        {"name": "books/conflict.txt", "size": 66, "sha256": "f" * 64,
         "updated_at": "2026-12-23T01:02:03Z"},
        {"name": "books/conflict.txt", "size": 67, "sha256": "g" * 64,
         "updated_at": "2026-12-23T01:02:03Z"},
    ]}}


def test_reconcile_seven_statuses_with_basis(tmp_path: Path) -> None:
    db = _seed_reconcile_db(tmp_path)
    transport = ScriptedTransport([_json_response(200, _remote_directory_payload())])
    adapter = CloudreveAdapter(_config(), transport, _isolated_auth())
    engine = ReconcileEngine(adapter, isolated_test=True)

    report = engine.reconcile(collect_local_inventory(db))

    assert report.count(MatchStatus.MATCHED) == 1
    assert report.count(MatchStatus.REMOTE_MISSING) == 1
    assert report.count(MatchStatus.IDENTITY_MISMATCH) == 1
    assert report.count(MatchStatus.INCOMPLETE_METADATA) == 1
    assert report.count(MatchStatus.IDENTITY_CONFLICT) == 1
    assert report.count(MatchStatus.LOCAL_MISSING) == 1
    assert report.count(MatchStatus.REMOTE_READ_FAILED) == 0
    assert report.incomplete is False
    # 每条结论都带判定依据，不只输出匹配 / 不匹配。
    for item in report.items:
        assert item.basis and item.detail


def test_remote_read_failure_is_not_remote_missing(tmp_path: Path) -> None:
    db = _seed_reconcile_db(tmp_path)
    transport = ScriptedTransport([TransportResponse(
        status=500, headers={}, body=b"",
    )])
    adapter = CloudreveAdapter(_config(), transport, _isolated_auth())
    engine = ReconcileEngine(adapter, isolated_test=True)

    report = engine.reconcile(collect_local_inventory(db))
    assert report.incomplete is True
    assert report.count(MatchStatus.REMOTE_READ_FAILED) == 5
    assert report.count(MatchStatus.REMOTE_MISSING) == 0
    for item in report.items:
        assert item.status is MatchStatus.REMOTE_READ_FAILED
        assert "request_failed" in item.detail["error_kind"]


def test_gate_denies_cloud_read_and_skips_adapter(tmp_path: Path) -> None:
    """OFFICE 模式 CLOUD_READ 受控拒绝：授权端口拒绝，底层 transport 调用为零。"""
    db = _seed_reconcile_db(tmp_path)
    transport = ScriptedTransport([])
    registry = ModeRegistry("office", "rw", available=True)
    gate = PolicyGate(registry)
    adapter = CloudreveAdapter(_config(), transport, _policy_auth(gate, registry))
    engine = ReconcileEngine(adapter)

    with pytest.raises(CloudAccessDeniedError):
        engine.reconcile(collect_local_inventory(db))
    assert transport.calls == []  # 拒绝时未发起任何远端请求


def test_registry_unavailable_denies_and_skips_adapter(tmp_path: Path) -> None:
    """权威上下文不可用：授权端口拒绝，底层 transport 调用为零。"""
    db = _seed_reconcile_db(tmp_path)
    transport = ScriptedTransport([])
    registry = ModeRegistry(None, "", available=False)
    gate = PolicyGate(registry)
    adapter = CloudreveAdapter(_config(), transport, _policy_auth(gate, registry))
    engine = ReconcileEngine(adapter)

    with pytest.raises(CloudAccessDeniedError):
        engine.reconcile(collect_local_inventory(db))
    assert transport.calls == []


def test_production_missing_trusted_source_denies(tmp_path: Path) -> None:
    """生产缺闸门 / 注册表：授权器构造期 fail-closed，不会触达适配器或 transport。"""
    db = _seed_reconcile_db(tmp_path)
    transport = ScriptedTransport([])
    with pytest.raises(CloudAccessDeniedError):
        _policy_auth(None, None)
    assert transport.calls == []


def test_home_context_allows_readonly_reconcile(tmp_path: Path) -> None:
    """HOME 模式放行 CLOUD_READ：授权端口通过，远端只读请求到达 transport。"""
    db = _seed_reconcile_db(tmp_path)
    transport = ScriptedTransport([_json_response(200, _remote_directory_payload())])
    registry = ModeRegistry("home", "rw", available=True)
    gate = PolicyGate(registry)
    adapter = CloudreveAdapter(_config(), transport, _policy_auth(gate, registry))
    engine = ReconcileEngine(adapter)

    report = engine.reconcile(collect_local_inventory(db))
    assert report.backend == "cloudreve"
    assert report.incomplete is False


# ------------------------------------------------- K. 本地库无写入


def _db_snapshot(db: Database) -> tuple[int, int, list[tuple[str, str, int]]]:
    with db.session() as s:
        books = s.query(BookRow).count()
        files = s.query(BookFileRow).count()
        rows = [(f.source_path, f.sha256, f.size) for f in s.query(BookFileRow).all()]
    return books, files, rows


def test_reconcile_does_not_write_local_db(tmp_path: Path) -> None:
    db = _seed_reconcile_db(tmp_path)
    before = _db_snapshot(db)

    transport = ScriptedTransport([_json_response(200, {"data": {
        "total": 0, "page": 1, "objects": [],
    }})])
    adapter = CloudreveAdapter(_config(), transport, _isolated_auth())
    ReconcileEngine(adapter, isolated_test=True).reconcile(collect_local_inventory(db))

    after = _db_snapshot(db)
    assert before == after


# ------------------------------------------------- L. 远端写操作均未发生


def test_s4_paused_backend_rejected_at_construction() -> None:
    paused = CloudConfig(
        backend=CloudBackend.S4_PAUSED, endpoint="https://paused.example.test",
        capabilities=Capabilities(),
    )
    with pytest.raises(CloudRequestFailedError, match="暂停"):
        CloudreveAdapter(paused, ScriptedTransport([]), _isolated_auth())
    with pytest.raises(CloudRequestFailedError, match="暂停"):
        S3CompatAdapter(paused, ScriptedTransport([]), _isolated_auth())


def test_adapters_expose_no_write_methods() -> None:
    forbidden = ("upload", "delete", "put", "copy", "move", "multipart",
                 "download", "overwrite", "rename")
    for cls in (CloudreveAdapter, S3CompatAdapter):
        public = [m for m in dir(cls) if not m.startswith("_")]
        for method in public:
            assert not any(t in method.lower() for t in forbidden), method


def test_transport_sees_only_read_methods(tmp_path: Path) -> None:
    db = _seed_reconcile_db(tmp_path)
    transport = ScriptedTransport([_json_response(200, _remote_directory_payload())])
    adapter = CloudreveAdapter(_config(), transport, _isolated_auth())
    ReconcileEngine(adapter, isolated_test=True).reconcile(collect_local_inventory(db))

    assert transport.calls, "至少应发起一次只读请求"
    for call in transport.calls:
        assert call["method"] in ("GET", "HEAD"), call["method"]


# ------------------------------------------------- J. 日志脱敏


def test_error_message_never_carries_credential() -> None:
    class _LeakyTransport:
        def request(self, method, path, *, query=None, headers=None, body=None):
            raise RuntimeError("boom")

    cfg = CloudConfig(
        backend=CloudBackend.CLOUDREVE, endpoint="https://remote.example.test",
        credential_ref="plain-secret-abc123",
        capabilities=Capabilities(list_objects=True, head_object=True),
    )
    adapter = CloudreveAdapter(cfg, _LeakyTransport(), _isolated_auth())
    try:
        adapter.list_dir("")
        pytest.fail("应抛出 CloudError")
    except CloudRequestFailedError as exc:
        text = str(exc)
        assert "plain-secret-abc123" not in text
        assert "Bearer" not in text

