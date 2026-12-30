"""D7 批次 E2：云端上传 / 补缺编排隔离测试（mock transport + 隔离库 / 临时目录）。

不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不使用真实凭据，不触碰正式资料；全部远端
交互经注入内存 mock 传输。覆盖：

1. 正常上传 → 远端 SHA-256 + 大小核验一致（MATCHED）；
2. 远端指纹 / 大小矛盾 → MISMATCH，不报完成，授权撤销；
3. 远端仅有 ETag（非 SHA-256）→ HASH_UNAVAILABLE，明确"无法内容级验证"；
4. 远端无哈希但大小矛盾 → MISMATCH；
5. 中断恢复：远端已存在且匹配 → recovered_verified；
6. 中断恢复：远端不存在 → FAILED 待重试，不盲目重放；
7. 中断恢复：远端存在但身份不确定 → ABORTED，不自动覆盖；
8. 同一身份重复入队幂等（不新建任务、不重复上传）；
9. 预览后源文件变化 → ABORTED(source_changed)，不用过期快照上传；
10. OFFICE 模式拒绝上传，mock transport 调用次数为零；
11. 权威上下文不可用 → 拒绝，transport 调用次数为零；
12. 生产缺少可信权限来源（gate / registry）→ 装配期 fail-closed；
13. 授权记录缺失 / 已被撤销 → 执行阻断，不触达传输；
14. 审计意图无法持久化 → ABORTED，transport 调用次数为零；
15. 零字节本地文件 size=0 作为有效值保留，不误判元数据缺失；
16. 对账分流：仅 REMOTE_MISSING / IDENTITY_MISMATCH 入队，其余五档排除并记依据；
17. 真实 ``Ncm2Application`` 装配受控上传服务（不开放 UI / 任务中心入口）；
18. 隔离库只新增上传任务留痕，无真实网络访问、无正式资料写入。

口径：复用既有 ``GrantService`` / ``AuditService`` / ``PolicyGate`` / ``ModeRegistry``
与 E1 对账模型，不重写 D5/D6 已验收机制；不进入 E3/E4/F。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pytest
from sqlalchemy import select

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.cloud import (  # noqa: E402
    CloudBackend,
    CloudNotFoundError,
    CloudRequestFailedError,
    GuardedLocalSourceReader,
    UploadResult,
    UploadService,
)
from ncm2.cloud.base import RemoteObject  # noqa: E402
from ncm2.cloud.reconcile import (  # noqa: E402
    LocalItem,
    MatchStatus,
    ReconcileItem,
    ReconcileReport,
)
from ncm2.db.database import Database  # noqa: E402
from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.library.orm import (  # noqa: E402
    VERSION_STATUS_CURRENT,
    BookRow,
    BookVersionRow,
    UploadTaskRow,
)
from ncm2.security import (  # noqa: E402
    Action,
    AuditService,
    GrantService,
    Mode,
    PolicyGate,
    Scope,
    Source,
)
from ncm2.security.grant_service import GrantObject  # noqa: E402
from ncm2.security.mode_registry import ModeRegistry  # noqa: E402


# ---------------------------------------------------------------- 夹具


class MemoryReader:
    """内存本地源读取器：path → bytes；缺失抛 FileNotFoundError（隔离临时数据）。"""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = dict(files)

    def read_bytes(self, source_path: str) -> bytes:
        if source_path not in self.files:
            raise FileNotFoundError(source_path)
        return self.files[source_path]


class MemoryUploadTransport:
    """内存上传 / 读取 mock；记录 put / head 调用，可注入远端现状或故障。

    ``head_override``：返回 ``RemoteObject`` 或 ``None``；不设置则读内存对象表。
    实现方不做授权判定，授权 / 审计在编排服务层完成。
    """

    def __init__(self, *, remote: Optional[dict[str, RemoteObject]] = None) -> None:
        self.objects: dict[str, RemoteObject] = dict(remote or {})
        self.puts: list[dict[str, Any]] = []
        self.heads: list[dict[str, Any]] = []
        self.head_override: Optional[Any] = None
        self.put_fail: Optional[str] = None

    def put_object(
        self,
        backend: Any,
        key: str,
        data: bytes,
        *,
        sha256: str,
        size: int,
        chunk_size: int = 0,
    ) -> UploadResult:
        self.puts.append({"backend": getattr(backend, "value", str(backend)),
                          "key": key, "size": size, "sha256": sha256, "bytes": len(data)})
        if self.put_fail == "rejected":
            return UploadResult(ok=False, status=403, remote_size=None,
                                etag=None, fingerprint="", fingerprint_algorithm="")
        etag = f"etag-{len(data)}-{sha256[:8]}"
        self.objects[key] = RemoteObject(
            backend=getattr(backend, "value", str(backend)),
            key=key, normalized_path=key, name=key.rsplit("/", 1)[-1],
            size=len(data), last_modified=datetime.now(timezone.utc),
            fingerprint=sha256, fingerprint_algorithm="sha256", etag=etag,
            identity_confidence="high",
        )
        return UploadResult(ok=True, status=200, remote_size=len(data), etag=etag,
                            fingerprint=sha256, fingerprint_algorithm="sha256")

    def head_object(self, backend: Any, key: str) -> Optional[RemoteObject]:
        self.heads.append({"backend": getattr(backend, "value", str(backend)), "key": key})
        if self.head_override is not None:
            return self.head_override(key)
        return self.objects.get(key)


def _home_registry() -> ModeRegistry:
    return ModeRegistry(Mode.HOME.value, "rw", available=True)


def _office_registry() -> ModeRegistry:
    return ModeRegistry(Mode.OFFICE.value, "rw", available=True)


def _unavailable_registry() -> ModeRegistry:
    return ModeRegistry(None, "", available=False)


def _make(
    tmp_path: Path,
    registry: ModeRegistry,
    *,
    transports: Optional[dict[str, MemoryUploadTransport]] = None,
    reader: Optional[MemoryReader] = None,
    grant: bool = True,
    audit: bool = True,
) -> tuple[Database, UploadService, Optional[GrantService], Optional[AuditService]]:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    gate = PolicyGate(provider=registry)
    grant_service = GrantService(db) if grant else None
    audit_service = AuditService(db) if audit else None
    svc = UploadService(
        db, gate=gate, registry=registry,
        grant_service=grant_service, audit=audit_service,
        transports=transports, reader=reader, hash_service=HashService(),
    )
    return db, svc, grant_service, audit_service


def _local(
    book_id: str, file_id: str, source_path: str,
    sha256: str, size: Optional[int], *, normalized_path: str = "",
) -> LocalItem:
    return LocalItem(
        book_id=book_id, file_id=file_id,
        normalized_path=normalized_path or source_path,
        title="示例", author="作者", sha256=sha256, size=size,
        source_path=source_path,
    )


def _seed_version(
    db: Database, *, book_id: str, sha256: str, size: int,
    version_id: str = "v-initial",
) -> None:
    """在隔离库 ``book_versions`` 写入一条唯一匹配的当前版本记录（真实 version_id）。

    版本身份取自数据库真实记录，不用路径 / 哈希 / 自造编号冒充；仅隔离测试使用。
    """
    with db.session() as s:
        s.add(BookRow(book_id=book_id))
        s.add(BookVersionRow(
            version_id=version_id, book_id=book_id, source_path="",
            sha256=sha256, size=size, status=VERSION_STATUS_CURRENT, relation="initial",
        ))


def _item(status: MatchStatus, *, local: Optional[LocalItem] = None,
          remote: Optional[RemoteObject] = None, basis: str = "") -> ReconcileItem:
    return ReconcileItem(status=status, basis=basis or status.value, local=local, remote=remote)


def _report(items: list[ReconcileItem], backend: str = "cloudreve") -> ReconcileReport:
    summary: dict[str, int] = {}
    for it in items:
        summary[it.status.value] = summary.get(it.status.value, 0) + 1
    return ReconcileReport(
        items=items, summary=summary, incomplete=False, backend=backend,
        generated_at=datetime.now(timezone.utc),
        local_count=len(items), remote_count=len(items),
    )


def _remote(
    key: str, *, size: int, fingerprint: str = "",
    algorithm: str = "", etag: str = "", confidence: str = "partial",
) -> RemoteObject:
    return RemoteObject(
        backend="cloudreve", key=key, normalized_path=key, name=key.rsplit("/", 1)[-1],
        size=size, last_modified=datetime.now(timezone.utc),
        fingerprint=fingerprint, fingerprint_algorithm=algorithm, etag=etag,
        identity_confidence=confidence,
    )


# ------------------------------------------------- 1. 正常上传 + SHA 核验一致


def test_upload_success_matched(tmp_path: Path) -> None:
    """HOME：入队 → 前置核验 → 授权 → 确认 → 上传 → 远端 SHA/大小核验 MATCHED。"""
    data = "E2 上传核验正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    db, svc, _, audit = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=reader,
    )
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", sha, len(data)),
    )])
    plan = svc.build_plan(report, CloudBackend.CLOUDREVE)
    assert len(plan.eligible) == 1
    view = svc.enqueue(plan.eligible[0])
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)
    view = svc.execute(view.task_id)

    assert view.stage == "completed"
    assert view.verify_state == "matched"
    assert view.local_size == len(data)
    assert len(transport.puts) == 1 and len(transport.heads) == 1
    # 审计意图落库并闭环为 SUCCESS。
    assert view.intent_id
    db.close()


# ------------------------------------------------- 2. 远端指纹 / 大小矛盾 → MISMATCH


def test_upload_remote_mismatch_not_completed(tmp_path: Path) -> None:
    """远端指纹与本地不一致 → 核验 MISMATCH，任务失败、授权撤销，不报完成。"""
    data = "正文内容".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    # head 覆盖：远端存在但指纹是另一个对象。
    transport.head_override = lambda key: _remote(
        key, size=len(data), fingerprint="0" * 64, algorithm="sha256", confidence="high",
    )
    db, svc, grant, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=reader,
    )
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", sha, len(data)),
    )])
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]
    view = svc.enqueue(cand)
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)
    view = svc.execute(view.task_id)

    assert view.stage == "failed"
    assert view.verify_state == "mismatch"
    assert view.error_kind == "verify_mismatch"
    # 上传动作已发生（mock 内 put），但核验未过；授权已被撤销。
    record = grant.get(view.grant_id)
    assert record is not None and record.status == "revoked"
    db.close()


# ------------------------------------------------- 3. 仅 ETag → HASH_UNAVAILABLE


def test_upload_etag_only_is_hash_unavailable(tmp_path: Path) -> None:
    """远端只回 ETag（非 SHA-256）：不当作哈希，大小一致 → HASH_UNAVAILABLE。"""
    data = "只有 ETag 的对象".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    transport.head_override = lambda key: _remote(
        key, size=len(data), fingerprint="", algorithm="etag", etag="abc123",
    )
    db, svc, _, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=reader,
    )
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", sha, len(data)),
    )])
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]
    view = svc.enqueue(cand)
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)
    view = svc.execute(view.task_id)

    assert view.stage == "completed"
    assert view.verify_state == "hash_unavailable"
    # ETag 不得被回填为 SHA-256 指纹。
    assert view.remote_fingerprint == ""
    db.close()


# ------------------------------------------------- 4. 无哈希但大小矛盾 → MISMATCH


def test_upload_size_mismatch_without_hash(tmp_path: Path) -> None:
    """远端无哈希但大小与本地矛盾 → 判 MISMATCH，不报完成。"""
    data = "固定大小正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    transport.head_override = lambda key: _remote(key, size=len(data) + 99, fingerprint="")
    db, svc, _, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=reader,
    )
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", sha, len(data)),
    )])
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]
    view = svc.enqueue(cand)
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)
    view = svc.execute(view.task_id)

    assert view.stage == "failed"
    assert view.verify_state == "mismatch"
    db.close()


# --------------------------------------------- 5–7. 崩溃 / 中断恢复（recover_pending）


def _seed_row(
    db: Database, *, status: str, backend: str, target_path: str,
    sha: str, size: Optional[int], source_path: str,
) -> str:
    from ncm2.library.orm import UploadTaskRow
    task_id = "seed-" + target_path.replace("/", "-")
    with db.session() as s:
        s.add(UploadTaskRow(
            task_id=task_id, idempotency_key="k-" + task_id, backend=backend,
            target_path=target_path, source_path=source_path, book_id="b1", file_id="f1",
            local_sha256=sha, local_size=size, status=status, phase="seed",
            verify_state="unverified",
        ))
        s.flush()
    return task_id


def test_recover_remote_present_matched(tmp_path: Path) -> None:
    """中断后远端已存在且匹配 → recovered_verified 归位 COMPLETED。"""
    data = "恢复场景：远端已在".encode("utf-8")
    sha = HashService.hash_bytes(data)
    remote = _remote("a.txt", size=len(data), fingerprint=sha,
                     algorithm="sha256", confidence="high")
    transport = MemoryUploadTransport(remote={"a.txt": remote})
    db, svc, _, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=MemoryReader({"src/a.txt": data}),
    )
    _seed_row(db, status="uploading", backend="cloudreve", target_path="a.txt",
              sha=sha, size=len(data), source_path="src/a.txt")

    views = svc.recover_pending()
    assert len(views) == 1
    assert views[0].stage == "completed"
    assert views[0].verify_state == "matched"
    assert views[0].phase == "recovered_verified"
    db.close()


def test_recover_remote_absent_keeps_failed(tmp_path: Path) -> None:
    """中断后远端不存在 → FAILED 待重试，不盲目重放或覆盖。"""
    data = "恢复场景：远端不在".encode("utf-8")
    sha = HashService.hash_bytes(data)
    transport = MemoryUploadTransport()
    db, svc, _, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=MemoryReader({"src/a.txt": data}),
    )
    _seed_row(db, status="unknown", backend="cloudreve", target_path="a.txt",
              sha=sha, size=len(data), source_path="src/a.txt")

    views = svc.recover_pending()
    assert views[0].stage == "failed"
    assert views[0].error_kind == "retry_pending"
    db.close()


def test_recover_remote_conflict_aborts_without_overwrite(tmp_path: Path) -> None:
    """远端存在但身份不确定 / 矛盾 → ABORTED 待核验，不自动覆盖。"""
    data = "恢复场景：远端身份冲突".encode("utf-8")
    sha = HashService.hash_bytes(data)
    transport = MemoryUploadTransport()
    transport.head_override = lambda key: _remote(
        key, size=len(data), fingerprint="1" * 64, algorithm="sha256",
    )
    db, svc, _, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=MemoryReader({"src/a.txt": data}),
    )
    _seed_row(db, status="uploading", backend="cloudreve", target_path="a.txt",
              sha=sha, size=len(data), source_path="src/a.txt")

    views = svc.recover_pending()
    assert views[0].stage == "aborted"
    assert views[0].error_kind == "identity_uncertain"
    db.close()


# ------------------------------------------------- 8. 重复入队幂等


def test_enqueue_idempotent_same_identity(tmp_path: Path) -> None:
    """同后端 + 同路径 + 同身份指纹重复入队 → 返回既有任务，不新建。"""
    data = "幂等正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    db, svc, _, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=reader,
    )
    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", sha, len(data)),
    )])
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]

    first = svc.enqueue(cand)
    second = svc.enqueue(cand)
    assert first.task_id == second.task_id

    with db.session() as s:
        rows = s.query(UploadTaskRow).all()
    assert len(rows) == 1
    db.close()


def test_enqueue_same_path_different_identity_is_new_task(tmp_path: Path) -> None:
    """路径相同但身份（哈希 / 大小）不同 → 不算同一任务，允许新建。"""
    a = "版本一".encode("utf-8")
    b = "版本二内容更长".encode("utf-8")
    db, svc, _, _ = _make(tmp_path, _home_registry())
    report_a = _report([_item(
        MatchStatus.REMOTE_MISSING,
        local=_local("b1", "f1", "src/a.txt", HashService.hash_bytes(a), len(a)),
    )])
    report_b = _report([_item(
        MatchStatus.REMOTE_MISSING,
        local=_local("b1", "f1", "src/a.txt", HashService.hash_bytes(b), len(b)),
    )])
    ca = svc.build_plan(report_a, CloudBackend.CLOUDREVE).eligible[0]
    cb = svc.build_plan(report_b, CloudBackend.CLOUDREVE).eligible[0]
    ta = svc.enqueue(ca)
    tb = svc.enqueue(cb)
    assert ta.task_id != tb.task_id
    db.close()


# ------------------------------------------------- 9. 预览后源文件变化


def test_source_changed_after_prepare_aborts(tmp_path: Path) -> None:
    """prepare 固化快照后、execute 前源文件变化 → ABORTED(source_changed)。"""
    data = "原始快照".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    db, svc, _, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=reader,
    )
    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", sha, len(data)),
    )])
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]
    view = svc.enqueue(cand)
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)

    # 预览后源被替换为不同内容。
    reader.files["src/a.txt"] = "被替换后的另一套内容".encode("utf-8")
    view = svc.execute(view.task_id)

    assert view.stage == "aborted"
    assert view.error_kind == "source_changed"
    assert transport.puts == [] and transport.heads == []
    db.close()


# ------------------------------------------------- 10. OFFICE 拒绝，传输零调用


def test_office_upload_denied_zero_transport(tmp_path: Path) -> None:
    """OFFICE 模式 CLOUD_UPLOAD 默认拒绝：gate 阻断，mock transport 调用次数为零。"""
    data = "OFFICE 不应上传".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    db, svc, _, _ = _make(
        tmp_path, _office_registry(),
        transports={"cloudreve": transport}, reader=reader,
    )
    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", sha, len(data)),
    )])
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]
    view = svc.enqueue(cand)
    view = svc.prepare(view.task_id)

    with pytest.raises(Exception):
        svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)

    assert transport.puts == [] and transport.heads == []
    db.close()


# ------------------------------------------------- 11. 上下文不可用，传输零调用


def test_context_unavailable_zero_transport(tmp_path: Path) -> None:
    """权威上下文不可用（available=False）→ 保守拒绝，传输零调用。"""
    data = "上下文缺失".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    db, svc, _, _ = _make(
        tmp_path, _unavailable_registry(),
        transports={"cloudreve": transport}, reader=reader,
    )
    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", sha, len(data)),
    )])
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]
    view = svc.enqueue(cand)
    view = svc.prepare(view.task_id)

    with pytest.raises(Exception):
        svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)

    assert transport.puts == [] and transport.heads == []
    db.close()


# ------------------------------------------------- 12. 缺可信来源装配期 fail-closed


def test_missing_gate_or_registry_fails_closed(tmp_path: Path) -> None:
    """生产缺 gate / registry：构造上传服务即拒绝，不留可放行实例。"""
    db = Database(tmp_path / "n.db")
    db.create_all()
    with pytest.raises(Exception):
        UploadService(db, gate=None, registry=_home_registry())
    with pytest.raises(Exception):
        UploadService(db, gate=PolicyGate(provider=_home_registry()), registry=None)
    db.close()


# ------------------------------------------------- 13. 授权记录缺失 / 撤销 → 阻断


def test_execute_without_grant_blocked(tmp_path: Path) -> None:
    """未授权（无 grant_id）直接执行 → 阻断，不触达传输。"""
    data = "未授权执行".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    db, svc, _, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=reader,
    )
    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", sha, len(data)),
    )])
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]
    view = svc.enqueue(cand)
    view = svc.prepare(view.task_id)

    view = svc.execute(view.task_id)
    assert view.stage == "aborted"
    assert view.error_kind == "grant_missing"
    assert transport.puts == [] and transport.heads == []
    db.close()


# ------------------------------------------------- 14. 审计不可用 → 阻断，传输零调用


def test_audit_unavailable_aborts_zero_transport(tmp_path: Path) -> None:
    """审计意图无法持久化（未装配审计服务）→ ABORTED，不进入执行、传输零调用。"""
    data = "无审计服务".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    db, svc, _, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=reader, audit=False,
    )
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))
    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", sha, len(data)),
    )])
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]
    view = svc.enqueue(cand)
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)

    assert view.stage == "aborted"
    assert view.error_kind == "audit_unavailable"
    assert transport.puts == [] and transport.heads == []
    db.close()


# ------------------------------------------------- 15. 零字节文件 size=0 保留


def test_zero_byte_size_zero_preserved(tmp_path: Path) -> None:
    """零字节文件 size=0 是有效值：不误判元数据缺失，可入队并通过前置核验。"""
    data = b""
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/empty.txt": data})
    transport = MemoryUploadTransport()
    db, svc, _, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=reader,
    )
    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/empty.txt", sha, 0),
    )])
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]
    view = svc.enqueue(cand)
    assert view.local_size == 0  # 不是 None

    view = svc.prepare(view.task_id)
    assert view.stage == "previewed"
    assert view.local_size == 0
    db.close()


def test_size_unknown_is_none_not_zero(tmp_path: Path) -> None:
    """大小未知（None）与零字节（0）区分：None 不得被压成 0。"""
    data = "未知大小源".encode("utf-8")
    sha = HashService.hash_bytes(data)
    db, svc, _, _ = _make(tmp_path, _home_registry())
    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", sha, None),
    )])
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]
    view = svc.enqueue(cand)
    assert view.local_size is None
    db.close()


# ------------------------------------------------- 16. 对账分流（六类以上）


def test_classify_split_by_reconcile_status(tmp_path: Path) -> None:
    """仅 REMOTE_MISSING / IDENTITY_MISMATCH 入队；其余五档排除并记依据。"""
    data = "分流正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    local = _local("b1", "f1", "src/a.txt", sha, len(data))
    other = _remote("a.txt", size=len(data), fingerprint="9" * 64,
                    algorithm="sha256", confidence="high")

    report = _report([
        _item(MatchStatus.REMOTE_MISSING, local=local),
        _item(MatchStatus.IDENTITY_MISMATCH, local=local, remote=other),
        _item(MatchStatus.MATCHED, local=local, remote=other),
        _item(MatchStatus.LOCAL_MISSING, remote=other),
        _item(MatchStatus.INCOMPLETE_METADATA, local=local, remote=other),
        _item(MatchStatus.IDENTITY_CONFLICT, local=local, remote=other),
        _item(MatchStatus.REMOTE_READ_FAILED, local=local),
    ])
    plan = svc_plan = UploadService.build_plan(report, CloudBackend.CLOUDREVE)

    eligible = {c.source_status for c in plan.eligible}
    excluded = {e.source_status for e in plan.excluded}
    assert eligible == {"remote_missing", "identity_mismatch"}
    assert "identity_mismatch" in eligible
    mismatch = next(c for c in plan.eligible if c.needs_overwrite)
    assert mismatch.needs_overwrite is True
    assert excluded == {
        "matched", "local_missing", "incomplete_metadata",
        "identity_conflict", "remote_read_failed",
    }
    # 排除项均带判定依据，不静默丢弃。
    assert all(e.basis for e in plan.excluded)


def test_read_failure_not_misclassified_missing(tmp_path: Path) -> None:
    """远端读取失败不得误判为远端缺失（不进入上传队列）。"""
    sha = HashService.hash_bytes(b"x")
    report = _report([_item(
        MatchStatus.REMOTE_READ_FAILED,
        local=_local("b1", "f1", "src/a.txt", sha, 1),
        basis="远端超时，结果不完整",
    )])
    plan = UploadService.build_plan(report, CloudBackend.CLOUDREVE)
    assert plan.eligible == ()
    assert plan.excluded[0].source_status == "remote_read_failed"
    assert "不得误判为缺失" in plan.excluded[0].basis or "读取失败" in plan.excluded[0].basis


# ------------------------------------------------- 17. 真实应用装配（不开放入口）


def test_upload_service_assembled_in_real_application(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实 ``Ncm2Application`` 启动：受控上传服务已装配，复用同一闸门 / 注册表；
    生产形态不注入真实传输，且不向窗口 / 任务中心暴露云端写入口。"""
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")
    from main import create_application

    app = create_application([])
    try:
        service = app.cloud_upload_service
        assert isinstance(service, UploadService)
        assert app.context.get("cloud_upload_service") is service
        # 复用既有闸门与可信注册表，不另造宽松上下文。
        assert service._gate is app.context.get("policy_gate")
        assert service._registry is app._registry
        # 生产形态：未注入任何真实远端传输；本地读取器接 PathGuard 守卫后的受控根。
        assert service._transports == {}
        assert isinstance(service._reader, GuardedLocalSourceReader)
        # 窗口 / 任务中心不接收上传服务作为写入口。
        assert not hasattr(app.window, "cloud_upload_service")
        # 既有只读服务仍在位，互不替换。
        assert app.context.get("cloud_read_service") is not None
    finally:
        app.scheduler.stop()
        db = app.context.get("db_session")
        if db is not None:
            db.close()


# ================================================================ R1 定向修复
# 缺口一：零字节 size=0 不得被真值判断短路跳过大小核验；
# 缺口二：版本身份取自 book_versions 真实 version_id，贯通任务留痕与授权绑定。


# ------------------------------------------------- R1-1. 零字节长成非零 → 阻断


def test_zero_byte_grown_to_nonzero_aborts(tmp_path: Path) -> None:
    """快照 size=0、实际源已变为非零字节 → prepare 阻断 source_changed，0 不被压成未知。"""
    empty_sha = HashService.hash_bytes(b"")
    data = "后来补写的非空正文".encode("utf-8")
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    db, svc, _, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=reader,
    )
    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", empty_sha, 0),
    )])
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]
    view = svc.enqueue(cand)
    assert view.local_size == 0
    view = svc.prepare(view.task_id)

    assert view.stage == "aborted"
    assert view.error_kind == "source_changed"
    assert view.local_size == 0
    db.close()


# ------------------------------------------------- R1-2. 版本身份贯通任务 / 授权对象


def test_version_snapshot_bound_from_book_versions(tmp_path: Path) -> None:
    """唯一命中 book_versions 真实 version_id：写入任务留痕并进入授权预览绑定对象。"""
    data = "版本绑定正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    db, svc, grant, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=reader,
    )
    _seed_version(db, book_id="b1", sha256=sha, size=len(data), version_id="v-abc123")

    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", sha, len(data)),
    )])
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]
    view = svc.enqueue(cand)
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)

    assert view.stage != "aborted"
    assert view.grant_id
    assert view.version_snapshot == "v-abc123"
    record = grant.get(view.grant_id)
    assert record is not None
    assert record.objects[0].version_snapshot == "v-abc123"
    db.close()


# ------------------------------------------------- R1-3. 零条版本记录 → 授权前 fail-closed


def test_version_unresolved_zero_records_aborts_before_grant(tmp_path: Path) -> None:
    """book_versions 无匹配版本 → 授权前阻断，不提交授权请求，传输零调用。"""
    data = "无版本记录".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    db, svc, grant, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=reader,
    )
    # 故意不 seed 任何 book_versions 记录。
    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", sha, len(data)),
    )])
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]
    view = svc.enqueue(cand)
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)

    assert view.stage == "aborted"
    assert view.error_kind == "version_unresolved"
    assert view.grant_id == ""
    assert transport.puts == [] and transport.heads == []
    db.close()


# ------------------------------------------------- R1-4. 执行前版本身份变化 → 阻断


def test_version_changed_before_execution_aborts(tmp_path: Path) -> None:
    """授权后、执行前 book_versions 版本身份改变 → ABORTED(version_changed)，需重新授权。"""
    data = "授权后换版本".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    db, svc, _, _ = _make(
        tmp_path, _home_registry(),
        transports={"cloudreve": transport}, reader=reader,
    )
    _seed_version(db, book_id="b1", sha256=sha, size=len(data), version_id="v-old")

    report = _report([_item(
        MatchStatus.REMOTE_MISSING, local=_local("b1", "f1", "src/a.txt", sha, len(data)),
    )])
    cand = svc.build_plan(report, CloudBackend.CLOUDREVE).eligible[0]
    view = svc.enqueue(cand)
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)

    # 授权后：版本记录被替换为另一版本身份（同内容新 version_id）。
    with db.session() as s:
        for row in s.scalars(
            select(BookVersionRow).where(BookVersionRow.book_id == "b1")
        ).all():
            row.version_id = "v-new"

    view = svc.execute(view.task_id)
    assert view.stage == "aborted"
    assert view.error_kind == "version_changed"
    assert transport.puts == [] and transport.heads == []
    db.close()


# ------------------------------------------------- R1-5. 不同 version_id 不视为同一授权对象


def test_distinct_version_ids_are_distinct_grant_objects() -> None:
    """授权对象绑定指纹纳入 version_snapshot：同书同哈希同大小、不同版本 → 不相等。"""
    base = dict(book_id="b1", file_id="f1", object_hash="9" * 64, size=10)
    old = GrantObject(version_snapshot="v-1", **base)
    new = GrantObject(version_snapshot="v-2", **base)
    same = GrantObject(version_snapshot="v-1", **base)
    assert GrantService._objects_equal([old], [new]) is False
    assert GrantService._objects_equal([old], [same]) is True


# ------------------------------------------------- R1-6. 解析器：多条 / 字段缺失 fail-closed


def test_resolve_version_id_multiple_and_missing_fail_closed(tmp_path: Path) -> None:
    """版本解析：零条、多条、book_id/哈希缺失、大小未知 → 均返回 None，不猜测任选。"""
    db, svc, _, _ = _make(tmp_path, _home_registry())

    with db.session() as s:
        # 零条匹配。
        assert UploadService._resolve_version_id(
            s, book_id="b1", sha256="x", size=1,
        ) is None
        # 字段缺失 / 大小未知。
        assert UploadService._resolve_version_id(
            s, book_id="", sha256="x", size=1,
        ) is None
        assert UploadService._resolve_version_id(
            s, book_id="b1", sha256="", size=1,
        ) is None
        assert UploadService._resolve_version_id(
            s, book_id="b1", sha256="x", size=None,
        ) is None

    # 多条命中：防御性 fail-closed（唯一约束兜底之外的代码层断言）。
    class _FakeScalar:
        def all(self) -> list[Any]:
            return [object(), object()]

    class _FakeSession:
        def scalars(self, *_a: Any, **_k: Any) -> _FakeScalar:
            return _FakeScalar()

    assert UploadService._resolve_version_id(
        _FakeSession(), book_id="b1", sha256="x", size=1,
    ) is None
    db.close()
