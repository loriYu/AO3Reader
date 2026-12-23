"""D7 批次 F · F 批次最终集成验收跨模块隔离测试。

在同一隔离库 / 临时目录 / 虚构资料 / 内存 Mock 云端内串联 F1–F5 既有服务，
只编排既有实现，不新增业务功能：

- F1 本地入库（books / book_files / book_versions + Library）；
- F2 权限 / 任务调度 / 授权消费 / 审计执行链；
- F3 云端 Mock 上传核验、远端异常失败与恢复状态；
- F4 任务幂等键、终态不重放；
- F5 本地快照备份覆盖集成后数据库与 Library，恢复后身份 / 清单 / 审计边界一致。

断言以数据库实际持久化结果与文件系统最终状态为准，不只检查返回值。
不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不持真实凭据，不操作正式资料。
本文件为隔离 Mock 演练，不代表真实云端链路已验证。
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pytest
from sqlalchemy import select

from ncm2.cloud import CloudBackend, DeleteService, UploadService
from ncm2.cloud.base import RemoteObject
from ncm2.cloud.reconcile import LocalItem, MatchStatus, ReconcileItem, ReconcileReport
from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.core.snapshot_backup import LocalSnapshotBackup
from ncm2.db.database import Database
from ncm2.library.archive_service import ArchiveService, build_archive_handler
from ncm2.library.ingest import IngestService, build_import_handler
from ncm2.library.orm import (
    AuditIntentRow,
    AuthGrantRow,
    BookFileRow,
    BookRow,
    BookVersionRow,
    DeleteTaskRow,
    UploadTaskRow,
    VERSION_STATUS_CURRENT,
)
from ncm2.library.seed import seed_sample
from ncm2.library.writer import LibraryWriter
from ncm2.security import (
    Action,
    AuditService,
    ConfirmService,
    GrantObject,
    GrantService,
    Mode,
    PolicyGate,
    Scope,
    SecurityContext,
    Source,
)
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.mode_registry import ModeRegistry
from ncm2.tasks import (
    GrantedTaskService,
    TaskRepository,
    TaskRecovery,
    TaskScheduler,
    TaskStatus,
)

BID1 = "a10000000000000000000000000001"
BODY = ("集成验收正文段落，铺陈情节与人物对话。" * 20).encode("utf-8")
TERMINAL = {TaskStatus.SUCCEEDED.value, TaskStatus.FAILED.value,
            TaskStatus.INTERRUPTED.value, TaskStatus.CANCELLED.value}


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


# ---------------------------------------------------------------- Mock 云端

class MemoryReader:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = dict(files)

    def read_bytes(self, source_path: str) -> bytes:
        if source_path not in self.files:
            raise FileNotFoundError(source_path)
        return self.files[source_path]


class MemoryCloudTransport:
    """内存远端对象表；记录 put / head / delete 调用，支持异常注入。"""

    def __init__(self) -> None:
        self.objects: dict[str, RemoteObject] = {}
        self.puts: list[dict[str, Any]] = []
        self.heads: list[dict[str, Any]] = []
        self.deletes: list[dict[str, Any]] = []
        self.head_override: Optional[Any] = None
        self.put_override: Optional[Any] = None

    def put_object(self, backend: Any, key: str, data: bytes, *,
                   sha256: str, size: int, chunk_size: int = 0) -> Any:
        from ncm2.cloud import UploadResult
        if self.put_override is not None:
            return self.put_override(key, data)
        self.puts.append({"key": key, "size": size, "sha256": sha256})
        etag = f"etag-{len(data)}-{sha256[:8]}"
        self.objects[key] = RemoteObject(
            backend=getattr(backend, "value", str(backend)), key=key,
            normalized_path=key, name=key.rsplit("/", 1)[-1], size=len(data),
            last_modified=datetime.now(timezone.utc), fingerprint=sha256,
            fingerprint_algorithm="sha256", etag=etag, identity_confidence="high",
        )
        return UploadResult(ok=True, status=200, remote_size=len(data), etag=etag,
                            fingerprint=sha256, fingerprint_algorithm="sha256")

    def head_object(self, backend: Any, key: str) -> Optional[RemoteObject]:
        self.heads.append({"key": key})
        if self.head_override is not None:
            return self.head_override(key)
        return self.objects.get(key)

    def delete_object(self, backend: Any, key: str, *,
                      fingerprint: str, size: Optional[int], etag: str = "") -> Any:
        from ncm2.cloud import DeleteResult
        self.deletes.append({"key": key, "fingerprint": fingerprint, "size": size})
        self.objects.pop(key, None)
        return DeleteResult(
            ok=True, status=200, outcome="deleted",
            remote_size=size, etag=etag, fingerprint=fingerprint,
            fingerprint_algorithm="sha256" if fingerprint else "",
        )


def _report_missing(local: LocalItem) -> ReconcileReport:
    item = ReconcileItem(status=MatchStatus.REMOTE_MISSING, basis="mock", local=local)
    return ReconcileReport(
        items=[item], summary={MatchStatus.REMOTE_MISSING.value: 1},
        incomplete=False, backend="cloudreve", generated_at=datetime.now(timezone.utc),
        local_count=1, remote_count=0,
    )


# ---------------------------------------------------------------- 集成夹具

@pytest.fixture()
def integrated(tmp_path: Path):
    """单库全链装配：F1 入库 + F2 授权 / 调度 / 审计 + F3 上传 + F4 幂等 / 归档 + F5 快照。"""
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()

    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    audit = AuditService(db)
    grant_service = GrantService(db)
    entry = ProtectedOperationEntry(
        guard, hs, issuer, ctx, paths.temp,
        database=db, grant_service=grant_service, audit_service=audit,
    )
    repo = TaskRepository(db)
    scheduler = TaskScheduler(repo, entry=entry, max_concurrent=2)
    grant_tasks = GrantedTaskService(repo, grant_service, scheduler=scheduler,
                                      isolated_test=True)

    ingest = IngestService(db, guard, paths, hash_service=hs)
    writer = LibraryWriter(db, entry, grant_service)
    archive_svc = ArchiveService(db, entry, paths, grant_service)

    registry = ModeRegistry(Mode.HOME.value, "rw", available=True)
    gate = PolicyGate(provider=registry)
    transport = MemoryCloudTransport()
    reader = MemoryReader({})
    upload = UploadService(
        db, gate=gate, registry=registry, grant_service=grant_service,
        audit=audit, transports={"cloudreve": transport}, reader=reader,
        hash_service=hs,
    )
    confirm_service = ConfirmService(db, audit)
    delete = DeleteService(
        db, gate=gate, registry=registry, grant_service=grant_service,
        confirm_service=confirm_service, audit=audit, transports={"cloudreve": transport},
    )
    snapshot = LocalSnapshotBackup(paths, db, guard, hs, audit=audit)

    scheduler.register("import-books", build_import_handler(ingest, repo, grant_tasks=None))

    def meta_handler(task: Any, _entry: Any) -> dict[str, object]:
        params = TaskRepository.params(task)
        book_id = str(params["book_id"])
        binding = grant_tasks.resolve_binding(
            task, object_provider=lambda _t: [GrantObject(book_id=book_id)])
        res = writer.apply_edit(book_id, params["draft"], task_id=task.task_id,
                                binding=binding)
        if not res.ok:
            raise PermissionError(res.reason)
        return {"summary": f"元数据写回 {book_id}"}

    scheduler.register("meta-edit", meta_handler)
    archive_handler = build_archive_handler(archive_svc, repo, grant_tasks)
    scheduler.register("archive-a", archive_handler)
    scheduler.register("archive-b", archive_handler)

    yield {
        "paths": paths, "db": db, "guard": guard, "hs": hs, "audit": audit,
        "grant_service": grant_service, "entry": entry, "repo": repo,
        "scheduler": scheduler, "grant_tasks": grant_tasks, "ingest": ingest,
        "writer": writer, "archive_svc": archive_svc, "registry": registry,
        "transport": transport, "reader": reader, "upload": upload, "delete": delete,
        "snapshot": snapshot,
    }
    scheduler.stop()
    db.close()


def _reopen(paths: Ncm2Paths) -> Database:
    db = Database(paths.db_path)
    db.create_all()
    return db


def _wait_terminal(repo: TaskRepository, task_id: str, expected: TaskStatus,
                   timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cur = repo.get(task_id)
        if cur.status in TERMINAL:
            assert cur.status == expected.value, f"终态={cur.status}，期望={expected.value}"
            return
        time.sleep(0.01)
    raise AssertionError(f"任务 {task_id} 未进入终态；实际={repo.get(task_id).status}")


def _lib_inventory(paths: Ncm2Paths) -> dict[str, dict[str, Any]]:
    digest = HashService()
    out: dict[str, dict[str, Any]] = {}
    root = paths.library
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = {
                "size": p.stat().st_size, "sha256": digest.hash_file(p)}
    return out


def _count(db: Database, model: type) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


# ---------------------------------------------------------------- 用例 1
# F1 入库产生的本地数据被 F5 快照正确接管；恢复后书籍身份 / 文件清单回到入库时点。

def test_integration_f1_ingest_then_f5_snapshot_restore_identity(integrated):
    paths, ingest, snapshot = integrated["paths"], integrated["ingest"], integrated["snapshot"]

    first = paths.library / "林晚照-河上月色.txt"
    first.write_bytes(BODY + "全文完".encode("utf-8"))
    report = ingest.import_paths([str(paths.library)])
    assert report.ingested == 1

    db = integrated["db"]
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1
    assert _count(db, BookVersionRow) == 1
    books_before = _lib_inventory(paths)
    with db.session() as s:
        book = s.scalars(select(BookRow)).first()
        file_row = s.scalars(select(BookFileRow)).first()
        version = s.scalars(select(BookVersionRow)).first()
        identity = {"book_id": book.book_id, "title": book.title, "author": book.author}
        file_ref = {"file_id": file_row.file_id, "sha256": file_row.sha256,
                    "size": file_row.size}
        version_ref = {"version_id": version.version_id, "sha256": version.sha256,
                       "status": version.status}

    rec = snapshot.backup(label="入库时点快照")

    # 变更当前库：再入库第二本，当前 DB 与 Library 均偏离快照时点。
    second = paths.library / "沈既明-北岸来信.txt"
    second.write_bytes(BODY + "第二本独有段落。".encode("utf-8"))
    report2 = ingest.import_paths([str(paths.library)])
    assert report2.ingested == 1
    assert _count(db, BookRow) == 2
    assert len(_lib_inventory(paths)) == 2

    # 恢复到入库时点快照。
    snapshot.restore(rec["backup_id"])

    reopened = _reopen(paths)
    try:
        assert _count(reopened, BookRow) == 1
        assert _count(reopened, BookFileRow) == 1
        assert _count(reopened, BookVersionRow) == 1
        with reopened.session() as s:
            rb = s.scalars(select(BookRow)).first()
            rf = s.scalars(select(BookFileRow)).first()
            rv = s.scalars(select(BookVersionRow)).first()
        assert {"book_id": rb.book_id, "title": rb.title, "author": rb.author} == identity
        assert {"file_id": rf.file_id, "sha256": rf.sha256, "size": rf.size} == file_ref
        assert {"version_id": rv.version_id, "sha256": rv.sha256,
                "status": rv.status} == version_ref
        # Library 清单逐文件 rel / size / SHA-256 与入库时点一致，第二本不残留。
        assert _lib_inventory(paths) == books_before
    finally:
        reopened.close()



# ---------------------------------------------------------------- 用例 2
# F2 授权链执行成功后，授权 / 任务 / 审计记录被 F5 快照覆盖；恢复后审计边界不变。

def test_integration_f2_authorized_edit_persists_into_f5_snapshot(integrated):
    paths, db, repo = integrated["paths"], integrated["db"], integrated["repo"]
    grant_tasks, grant_service, scheduler = (
        integrated["grant_tasks"], integrated["grant_service"], integrated["scheduler"])
    audit, snapshot = integrated["audit"], integrated["snapshot"]
    seed_sample(db)

    draft = {"title": "集成验收定稿标题"}
    task, pending = grant_tasks.register_request(
        task_type="meta-edit", name="集成授权写回",
        params={"book_id": BID1, "draft": draft},
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=[GrantObject(book_id=BID1)], target_drive="local", target_path=BID1,
        mode=Mode.HOME,
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    scheduler.start()
    try:
        _wait_terminal(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    result = repo.result(task.task_id)
    assert result.outcome == "success"
    record = grant_service.get(pending.grant_id)
    assert record.status == "consumed"
    assert record.task_id == task.task_id

    events = audit.list_events(task_id=task.task_id)
    assert [e["event_type"] for e in events if e["event_type"] == "EXEC_SUCCESS"]
    with db.session() as s:
        intent = s.scalars(select(AuditIntentRow).where(
            AuditIntentRow.task_id == task.task_id)).first()
        assert intent.outcome == "success"
        assert intent.status == "recorded"
        assert intent.audit_state == "recorded"
        assert s.get(BookRow, BID1).title == "集成验收定稿标题"
    grant_count = _count(db, AuthGrantRow)

    rec = snapshot.backup(label="授权执行后快照")

    # 变更当前库：标题被后续改动覆盖；快照时点之前的授权 / 审计不应被这次变更抹掉。
    with db.session() as s:
        s.get(BookRow, BID1).title = "恢复后不应保留的偏离标题"

    snapshot.restore(rec["backup_id"])

    reopened = _reopen(paths)
    try:
        # 授权记录随快照回退；恢复动作自身审计意图不计入快照时点口径。
        assert _count(reopened, AuthGrantRow) == grant_count
        with reopened.session() as s:
            rb = s.get(BookRow, BID1)
            assert rb.title == "集成验收定稿标题"
            ri = s.scalars(select(AuditIntentRow).where(
                AuditIntentRow.task_id == task.task_id)).first()
            assert ri is not None
            assert ri.outcome == "success"
            assert ri.status == "recorded"
            grant = s.scalars(select(AuthGrantRow).where(
                AuthGrantRow.grant_id == pending.grant_id)).first()
            assert grant.status == "consumed"
        reopened_events = audit.list_events(task_id=task.task_id)
        assert any(e["event_type"] == "EXEC_SUCCESS" for e in reopened_events)
    finally:
        reopened.close()


# ---------------------------------------------------------------- 用例 3
# F3 上传核验 MATCHED → F4 同身份幂等单行 → F5 快照覆盖 upload_tasks。

def test_integration_f3_upload_f4_idempotent_f5_snapshot_upload_tasks(integrated):
    paths, db = integrated["paths"], integrated["db"]
    upload, snapshot = integrated["upload"], integrated["snapshot"]
    reader, transport = integrated["reader"], integrated["transport"]

    data = "集成验收上传正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader.files["src/a.txt"] = data
    with db.session() as s:
        s.add(BookRow(book_id="b1"))
        s.add(BookVersionRow(
            version_id="v-initial", book_id="b1", source_path="src/a.txt",
            sha256=sha, size=len(data), status=VERSION_STATUS_CURRENT, relation="initial",
        ))

    local = LocalItem(
        book_id="b1", file_id="f1", normalized_path="src/a.txt",
        title="集成上传", author="作者", sha256=sha, size=len(data), source_path="src/a.txt",
    )
    report = _report_missing(local)
    plan = upload.build_plan(report, CloudBackend.CLOUDREVE)
    view = upload.enqueue(plan.eligible[0])
    view = upload.prepare(view.task_id)
    view = upload.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = upload.confirm_task(view.task_id)
    view = upload.execute(view.task_id)

    assert view.stage == "completed"
    assert view.verify_state == "matched"
    with db.session() as s:
        first = s.scalars(select(UploadTaskRow)).all()
    assert len(first) == 1
    task_id = first[0].task_id

    # F4 幂等：同身份再次入队返回既有任务，不新建第二行、不重复 put。
    plan2 = upload.build_plan(_report_missing(local), CloudBackend.CLOUDREVE)
    view2 = upload.enqueue(plan2.eligible[0])
    assert view2.task_id == task_id
    with db.session() as s:
        rows = s.scalars(select(UploadTaskRow)).all()
    assert len(rows) == 1
    assert len(transport.puts) == 1

    rec = snapshot.backup(label="上传完成快照")

    # 变更当前库：第二本上传任务入队，当前库偏离快照时点。
    local2 = LocalItem(
        book_id="b2", file_id="f2", normalized_path="src/b.txt",
        title="偏离上传", author="作者", sha256="x" * 64, size=len(data), source_path="src/b.txt",
    )
    plan3 = upload.build_plan(_report_missing(local2), CloudBackend.CLOUDREVE)
    upload.enqueue(plan3.eligible[0])
    with db.session() as s:
        assert len(s.scalars(select(UploadTaskRow)).all()) == 2

    snapshot.restore(rec["backup_id"])

    reopened = _reopen(paths)
    try:
        with reopened.session() as s:
            rows = s.scalars(select(UploadTaskRow)).all()
        assert len(rows) == 1
        assert rows[0].status == "completed"
        assert rows[0].verify_state == "matched"
        assert rows[0].local_sha256 == sha
        assert rows[0].local_size == len(data)
        assert rows[0].task_id == task_id
    finally:
        reopened.close()


# ---------------------------------------------------------------- 用例 4
# F3 远端 head 异常 → 任务 FAILED / 授权 revoked / 审计失败；F4 恢复不盲目重放；
# F5 快照保留失败态，不被改成成功。

def test_integration_f3_remote_failure_f4_no_replay_f5_snapshot_failed_state(integrated):
    paths, db = integrated["paths"], integrated["db"]
    upload, snapshot = integrated["upload"], integrated["snapshot"]
    reader, transport = integrated["reader"], integrated["transport"]

    data = "集成验收远端失败正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader.files["src/a.txt"] = data

    def _boom(_key: str) -> Optional[RemoteObject]:
        raise OSError("simulated remote head failure")

    transport.head_override = _boom
    with db.session() as s:
        s.add(BookRow(book_id="b1"))
        s.add(BookVersionRow(
            version_id="v-initial", book_id="b1", source_path="src/a.txt",
            sha256=sha, size=len(data), status=VERSION_STATUS_CURRENT, relation="initial",
        ))

    local = LocalItem(
        book_id="b1", file_id="f1", normalized_path="src/a.txt",
        title="失败演练", author="作者", sha256=sha, size=len(data), source_path="src/a.txt",
    )
    plan = upload.build_plan(_report_missing(local), CloudBackend.CLOUDREVE)
    view = upload.enqueue(plan.eligible[0])
    view = upload.prepare(view.task_id)
    view = upload.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = upload.confirm_task(view.task_id)

    with pytest.raises(OSError):
        upload.execute(view.task_id)

    with db.session() as s:
        row = s.scalars(select(UploadTaskRow)).first()
        grant = s.get(AuthGrantRow, row.grant_id)
        intent = s.scalars(select(AuditIntentRow).where(
            AuditIntentRow.task_id == row.task_id)).first()

    assert row.status == "failed"
    assert row.verify_state == "unverified"
    assert row.error_kind == "transport_error"
    assert grant.status == "revoked"
    assert grant.consumed_at is None
    assert intent is not None and intent.outcome == "failed"
    assert len(transport.puts) == 1
    assert len(transport.heads) == 1

    # F4 恢复：head 仍异常 → 落 retry_pending 待核验，不产生第二次 put。
    puts_before = len(transport.puts)
    views = upload.recover_pending()
    assert len(views) == 1
    assert views[0].stage == "failed"
    assert views[0].error_kind == "retry_pending"
    assert len(transport.puts) == puts_before

    rec = snapshot.backup(label="失败态快照")
    snapshot.restore(rec["backup_id"])

    reopened = _reopen(paths)
    try:
        with reopened.session() as s:
            row2 = s.scalars(select(UploadTaskRow)).first()
            grant2 = s.get(AuthGrantRow, row2.grant_id)
            intent2 = s.scalars(select(AuditIntentRow).where(
                AuditIntentRow.task_id == row2.task_id)).first()
        # 快照保留失败态：任务未被改成成功，授权仍回收，意图仍为失败闭环。
        assert row2.status == "failed"
        assert row2.verify_state == "unverified"
        assert grant2.status == "revoked"
        assert intent2.outcome == "failed"
    finally:
        reopened.close()


# ---------------------------------------------------------------- 用例 5
# F2 审计 STARTED 持久化失败：经真实调度器执行 → FAILED、零副作用、授权 ONCE 占用；
# F4 重启 reconcile 不盲目重放；无 EXEC_SUCCESS。

def test_integration_f2_audit_started_failure_f4_no_replay(integrated):
    paths, db, repo = integrated["paths"], integrated["db"], integrated["repo"]
    grant_tasks, grant_service, scheduler = (
        integrated["grant_tasks"], integrated["grant_service"], integrated["scheduler"])
    audit, snapshot = integrated["audit"], integrated["snapshot"]
    seed_sample(db)

    task, pending = grant_tasks.register_request(
        task_type="meta-edit", name="审计失败阻断(调度器)",
        params={"book_id": BID1, "draft": {"title": "阻断标题"}},
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=[GrantObject(book_id=BID1)], target_drive="local", target_path=BID1,
        mode=Mode.HOME,
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    # 模拟 STARTED 在库 / journal 任一载体都未可靠登记成功（调度器执行前注入）。
    orig_mark_started = audit.mark_started
    audit.mark_started = lambda *a, **k: False  # noqa: SLF001

    scheduler.start()
    try:
        _wait_terminal(repo, task.task_id, TaskStatus.FAILED)
    finally:
        scheduler.stop()
        audit.mark_started = orig_mark_started  # 恢复后再做快照备份，避免污染其 STARTED。

    final = repo.get(task.task_id)
    assert final.status == TaskStatus.FAILED.value

    # 零副作用：目标资料未被改写。
    with db.session() as s:
        assert s.get(BookRow, BID1).title != "阻断标题"

    # 授权按 ONCE 契约终态占用：登记临界区先占用，STARTED 失败不回滚单次资格。
    record = grant_service.get(pending.grant_id)
    assert record.status == "consumed"
    assert record.uses_remaining == 0
    assert record.consumed_at is not None
    assert record.task_id == task.task_id

    with db.session() as s:
        rows = list(s.query(AuditIntentRow).filter_by(task_id=task.task_id))
    assert rows and rows[0].outcome == "failed"
    events = audit.list_events(task_id=task.task_id)
    assert not [e for e in events if e["event_type"] == "EXEC_SUCCESS"]
    assert any(e["event_type"] == "EXEC_FAILURE" and e.get("result") == "failed" for e in events)

    # F4 重启恢复：终态失败任务不自动重新入队（不确定任务不重放）。
    TaskRecovery(repo).reconcile_on_start()
    loaded = scheduler.restore_pending()
    assert loaded == 0
    assert repo.get(task.task_id).status in TERMINAL

    # F5 快照保留失败意图与失败任务态。
    rec = snapshot.backup(label="审计失败态快照")
    snapshot.restore(rec["backup_id"])
    reopened = _reopen(paths)
    try:
        with reopened.session() as s:
            intent = s.scalars(select(AuditIntentRow).where(
                AuditIntentRow.task_id == task.task_id)).first()
        assert intent.outcome == "failed"
    finally:
        reopened.close()


# ---------------------------------------------------------------- 用例 6
# F1 同文件重复入库幂等（不重复写 books / files / versions）；失败任务终态不自动重放。

def test_integration_f1_repeat_ingest_idempotent_f4_failed_task_not_replayed(integrated):
    paths, db, repo = integrated["paths"], integrated["db"], integrated["repo"]
    ingest, scheduler = integrated["ingest"], integrated["scheduler"]

    first = paths.library / "林晚照-河上月色.txt"
    first.write_bytes(BODY + "重复入库".encode("utf-8"))

    report1 = ingest.import_paths([str(paths.library)])
    assert report1.ingested == 1
    with db.session() as s:
        n_book = len(s.scalars(select(BookRow)).all())
        n_file = len(s.scalars(select(BookFileRow)).all())
        n_version = len(s.scalars(select(BookVersionRow)).all())

    # 同文件再次入库：路径级幂等跳过，不新增书籍 / 文件 / 版本。
    report2 = ingest.import_paths([str(paths.library)])
    with db.session() as s:
        assert len(s.scalars(select(BookRow)).all()) == n_book
        assert len(s.scalars(select(BookFileRow)).all()) == n_file
        assert len(s.scalars(select(BookVersionRow)).all()) == n_version

    # 失败探针任务：handler 抛错 → 终态 FAILED，重启恢复不自动重新入队。
    def _boom(task: Any, _entry: Any) -> dict[str, object]:
        raise RuntimeError("simulated handler failure")

    scheduler.register("probe-fail", _boom)
    task = repo.create(task_type="probe-fail", name="失败探针", params={})
    repo.transition(task.task_id, TaskStatus.QUEUED, message="入队")
    scheduler.enqueue(task.task_id)

    scheduler.start()
    try:
        _wait_terminal(repo, task.task_id, TaskStatus.FAILED)
    finally:
        scheduler.stop()

    TaskRecovery(repo).reconcile_on_start()
    assert scheduler.restore_pending() == 0
    assert repo.get(task.task_id).status in TERMINAL
