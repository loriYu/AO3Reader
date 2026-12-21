"""批次 D · D5 任务链持久化授权集成测试（隔离环境，不连真实云盘）。

覆盖 D5 闭环口径：

- 唯一可信任务提交入口：``register_request`` 登记意图与对象 → ``confirm_and_enqueue``
  在授权 ``confirm`` 成功后把 ``grant_id`` 写入任务 ``context_json``，再转队列；
- handler 不自行拼装授权上下文，执行前经 ``GrantedTaskService.resolve_binding`` 凭当前
  任务记录与库内授权记录重建绑定快照；
- 执行入口对持久化记录的 Action / scope / target / 对象集合 / param_digest /
  preview_digest 逐项核验，通过后内部签发当场凭证，副作用落隔离库；
- 任务链层 fail-closed：缺句柄 / 伪造 / 已消费 / 撤销 / 过期 / 跨任务 / 对象集合漂移 /
  参数摘要漂移一律拒绝，适配器无副作用；业务调用方不能自行拼装或替换句柄、对象集合、
  参数摘要与授权上下文；失败任务重启不自动重放。

口径：真实 ``GrantService`` + 真实任务仓储 / 调度器 + 生产形态执行入口
（``isolated_test=False``），不用 Mock 冒充真机链路；``tmp_path`` 隔离库与隔离目录，
不写正式库、不接真实云盘。
"""

from __future__ import annotations

import inspect
import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.archive_service import ArchiveService, build_archive_handler
from ncm2.library.orm import ARCHIVE_STATUS_VERIFIED, BookRow
from ncm2.library.seed import seed_sample
from ncm2.library.writer import LibraryWriter
from ncm2.security import (
    Action,
    AuditService,
    GrantMismatchError,
    GrantNotFoundError,
    GrantObject,
    GrantService,
    Mode,
    Scope,
    SecurityContext,
    Source,
)
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.tasks import (
    GrantedTaskService,
    GrantRefConflictError,
    GrantTaskError,
    TaskRepository,
    TaskScheduler,
    TaskStatus,
)
from ncm2.tasks.models import TaskRecord

BID1 = "a10000000000000000000000000001"
BID2 = "a10000000000000000000000000002"

SRC_TASKS = Path(__file__).resolve().parent.parent / "src" / "ncm2" / "tasks"


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _wait(repo: TaskRepository, task_id: str, status: TaskStatus,
          timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = repo.get(task_id)
        if current.status == status.value:
            return
        time.sleep(0.01)
    current = repo.get(task_id)
    raise AssertionError(
        f"任务 {task_id} 未进入 {status.value}；实际={current.status} "
        f"error={current.error_code}: {current.error_message}"
    )


def _put_source(paths: Ncm2Paths, bid: str, text: str) -> Path:
    p = paths.library / f"{bid}.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))
    return p


@pytest.fixture()
def chain(tmp_path: Path):
    """生产形态全链路装配：授权服务先挂载，再注入执行入口与任务可信入口。"""
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    seed_sample(db)

    grant_service = GrantService(db)
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    sec_ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(sec_ctx)
    # 生产形态：注入真实授权服务，不显式隔离测试标记；旧当场凭证链不作为生产放行。
    entry = ProtectedOperationEntry(
        guard, hs, issuer, sec_ctx, paths.temp,
        database=db, grant_service=grant_service, audit_service=AuditService(db),
    )

    repo = TaskRepository(db)
    archive_svc = ArchiveService(db, entry, paths, grant_service)
    writer = LibraryWriter(db, entry, grant_service)
    scheduler = TaskScheduler(repo, entry=entry)
    grant_tasks = GrantedTaskService(repo, grant_service, scheduler=scheduler, isolated_test=True)

    scheduler.register(
        "archive-books", build_archive_handler(archive_svc, repo, grant_tasks),
    )

    def meta_handler(task: object, entry_arg: object) -> dict[str, object]:
        params = TaskRepository.params(task)  # type: ignore[arg-type]
        book_id = str(params["book_id"])
        binding = grant_tasks.resolve_binding(
            task,  # type: ignore[arg-type]
            object_provider=lambda _t: [GrantObject(book_id=book_id)],
        )
        res = writer.apply_edit(
            book_id, params["draft"], task_id=task.task_id,  # type: ignore[attr-defined]
            binding=binding,
        )
        if not res.ok:
            raise PermissionError(res.reason)
        return {"summary": f"元数据写回 {book_id}"}

    scheduler.register("meta-edit", meta_handler)

    yield {
        "paths": paths, "db": db, "grant_service": grant_service, "entry": entry,
        "repo": repo, "archive_svc": archive_svc, "writer": writer,
        "scheduler": scheduler, "grant_tasks": grant_tasks,
    }
    scheduler.stop()
    db.close()


# ======================================================================
# 正向：完整任务链真实装配跑通
# ======================================================================

def test_archive_full_chain_success(chain):
    """归档链路：提交 → 确认 → 句柄落库 → 调度 → 重建绑定 → 核验占用 → 副本落盘。"""
    paths, db = chain["paths"], chain["db"]
    repo, grant_tasks, grant_service = chain["repo"], chain["grant_tasks"], chain["grant_service"]
    archive_svc, scheduler = chain["archive_svc"], chain["scheduler"]

    source = _put_source(paths, BID1, "D5 归档链路正文")
    params = {"ids": [BID1], "source_paths": {BID1: str(source)}}
    objects = [GrantObject(book_id=BID1)]

    task, pending = grant_tasks.register_request(
        task_type="archive-books", name="D5 归档链路", params=params,
        action=Action.LOCAL_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=str(source), mode=Mode.HOME,
    )
    # confirm 成功后句柄才落 context_json，再转队列。
    queued = grant_tasks.confirm_and_enqueue(pending.grant_id)

    # 入队前：句柄已由可信入口写入任务上下文，业务层未自行拼装。
    ctx = TaskRepository.context(queued)
    assert ctx["grant_id"] == pending.grant_id
    assert queued.status == TaskStatus.QUEUED.value

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    result = repo.result(task.task_id)
    assert result.outcome == "success"
    assert "成功 1/1" in result.summary

    # 授权记录一次性占用：ISSUED → CONSUMED，不被复用。
    record = grant_service.get(pending.grant_id)
    assert record.status == "consumed"
    assert record.task_id == task.task_id
    assert [o.book_id for o in record.objects] == [BID1]

    # 副本真实落盘且留痕 verified。
    entries = archive_svc.list_entries(BID1)
    assert len(entries) == 1
    assert entries[0].status == ARCHIVE_STATUS_VERIFIED
    assert Path(entries[0].archive_path).exists()

    # 任务结果明细与绑定对象一致。
    detail = json.loads(result.detail_json)
    assert detail["results"][0]["book_id"] == BID1
    assert detail["results"][0]["ok"] is True


def test_metadata_edit_full_chain_success(chain):
    """元数据写链路：提交 → 确认 → 调度 → 重建绑定 → 隔离库写回留痕。"""
    db, repo = chain["db"], chain["repo"]
    grant_tasks, grant_service, scheduler = chain["grant_tasks"], chain["grant_service"], chain["scheduler"]

    draft = {"title": "河上月色·D5 定稿"}
    params = {"book_id": BID1, "draft": draft}
    objects = [GrantObject(book_id=BID1)]

    task, pending = grant_tasks.register_request(
        task_type="meta-edit", name="D5 元数据写", params=params,
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=BID1, mode=Mode.HOME,
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    # 隔离库标题已被真实写回。
    with db.session() as s:
        assert s.get(BookRow, BID1).title == "河上月色·D5 定稿"

    record = grant_service.get(pending.grant_id)
    assert record.status == "consumed"
    ctx = TaskRepository.context(repo.get(task.task_id))
    assert ctx["grant_id"] == pending.grant_id

    # 操作记录经任务链落库，task_id 与任务绑定。
    writer = chain["writer"]
    op_records = writer.list_records(BID1)
    assert len(op_records) == 1
    assert op_records[0].task_id == task.task_id
    assert op_records[0].status == "ok"


# ======================================================================
# 任务链层 fail-closed
# ======================================================================

def _enqueue_raw(repo: TaskRepository, scheduler: TaskScheduler, task_id: str) -> None:
    repo.transition(task_id, TaskStatus.QUEUED, message="测试入队")
    scheduler.enqueue(task_id)


def test_missing_grant_ref_denied(chain):
    """任务上下文缺 grant_id：重建绑定拒绝，任务 FAILED，无归档副本。"""
    paths, repo = chain["paths"], chain["repo"]
    archive_svc, scheduler = chain["archive_svc"], chain["scheduler"]
    source = _put_source(paths, BID1, "缺句柄正文")
    params = {"ids": [BID1], "source_paths": {BID1: str(source)}}

    task = repo.create(task_type="archive-books", name="缺句柄", params=params)
    _enqueue_raw(repo, scheduler, task.task_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.FAILED)
    finally:
        scheduler.stop()

    failed = repo.get(task.task_id)
    assert failed.error_code == GrantTaskError.__name__
    assert "授权句柄" in (failed.error_message or "")
    assert archive_svc.list_entries(BID1) == []


def test_forged_grant_ref_denied(chain):
    """业务自造 / 伪造 grant_id：回库不存在，拒绝，无副作用。"""
    paths, repo = chain["paths"], chain["repo"]
    archive_svc, scheduler = chain["archive_svc"], chain["scheduler"]
    source = _put_source(paths, BID1, "伪造句柄正文")
    params = {"ids": [BID1], "source_paths": {BID1: str(source)}}

    task = repo.create(task_type="archive-books", name="伪造句柄", params=params)
    # 模拟业务自行把一个不存在的句柄塞进任务上下文。
    repo.attach_grant_ref(task.task_id, uuid.uuid4().hex)
    _enqueue_raw(repo, scheduler, task.task_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.FAILED)
    finally:
        scheduler.stop()

    failed = repo.get(task.task_id)
    assert failed.error_code == GrantNotFoundError.__name__
    assert archive_svc.list_entries(BID1) == []


def test_consumed_grant_denied_in_chain(chain):
    """已消费记录再进入任务链：重建绑定拒绝，不产生副作用。"""
    paths, repo = chain["paths"], chain["repo"]
    grant_tasks, grant_service = chain["grant_tasks"], chain["grant_service"]
    archive_svc, scheduler = chain["archive_svc"], chain["scheduler"]

    source = _put_source(paths, BID1, "已消费正文")
    params = {"ids": [BID1], "source_paths": {BID1: str(source)}}
    objects = [GrantObject(book_id=BID1)]

    task, pending = grant_tasks.register_request(
        task_type="archive-books", name="已消费", params=params,
        action=Action.LOCAL_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=str(source), mode=Mode.HOME,
    )
    issued = grant_service.confirm(pending.grant_id)
    # 入队前记录已被占用。
    grant_service.consume(
        issued.grant_id, task_id=issued.task_id, objects=list(issued.objects),
        action=issued.action, scope=issued.scope, target_drive=issued.target_drive,
        target_path=issued.target_path, param_digest=issued.param_digest,
        preview_digest=issued.preview_digest,
    )
    repo.attach_grant_ref(task.task_id, issued.grant_id)
    _enqueue_raw(repo, scheduler, task.task_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.FAILED)
    finally:
        scheduler.stop()

    failed = repo.get(task.task_id)
    assert failed.error_code == GrantTaskError.__name__
    assert "不可执行" in (failed.error_message or "")
    assert archive_svc.list_entries(BID1) == []


def test_revoked_grant_denied_in_chain(chain):
    """已撤销记录：重建绑定拒绝，无副作用。"""
    paths, repo = chain["paths"], chain["repo"]
    grant_tasks, grant_service = chain["grant_tasks"], chain["grant_service"]
    archive_svc, scheduler = chain["archive_svc"], chain["scheduler"]

    source = _put_source(paths, BID1, "已撤销正文")
    params = {"ids": [BID1], "source_paths": {BID1: str(source)}}
    objects = [GrantObject(book_id=BID1)]

    task, pending = grant_tasks.register_request(
        task_type="archive-books", name="已撤销", params=params,
        action=Action.LOCAL_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=str(source), mode=Mode.HOME,
    )
    issued = grant_service.confirm(pending.grant_id)
    grant_service.revoke(issued.grant_id, "测试撤销")
    repo.attach_grant_ref(task.task_id, issued.grant_id)
    _enqueue_raw(repo, scheduler, task.task_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.FAILED)
    finally:
        scheduler.stop()

    failed = repo.get(task.task_id)
    assert failed.error_code == GrantTaskError.__name__
    assert archive_svc.list_entries(BID1) == []


def test_expired_grant_denied_in_chain(chain):
    """过期记录：入口核验拒绝，条目 denied，副本不落盘。"""
    paths, repo = chain["paths"], chain["repo"]
    grant_tasks, grant_service = chain["grant_tasks"], chain["grant_service"]
    archive_svc, scheduler = chain["archive_svc"], chain["scheduler"]

    source = _put_source(paths, BID1, "过期正文")
    params = {"ids": [BID1], "source_paths": {BID1: str(source)}}
    objects = [GrantObject(book_id=BID1)]

    task, pending = grant_tasks.register_request(
        task_type="archive-books", name="已过期", params=params,
        action=Action.LOCAL_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=str(source), mode=Mode.HOME,
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )
    issued = grant_service.confirm(pending.grant_id)
    repo.attach_grant_ref(task.task_id, issued.grant_id)
    _enqueue_raw(repo, scheduler, task.task_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    detail = json.loads(repo.result(task.task_id).detail_json)
    assert detail["results"][0]["ok"] is False
    assert detail["results"][0]["outcome"] == "denied"
    assert archive_svc.list_entries(BID1) == []


def test_cross_task_binding_rejected(chain):
    """授权记录绑任务 A，句柄被挪到任务 B：跨任务拒绝，不复用。"""
    paths, repo = chain["paths"], chain["repo"]
    grant_tasks, grant_service = chain["grant_tasks"], chain["grant_service"]
    archive_svc, scheduler = chain["archive_svc"], chain["scheduler"]

    source = _put_source(paths, BID1, "跨任务正文")
    params = {"ids": [BID1], "source_paths": {BID1: str(source)}}
    objects = [GrantObject(book_id=BID1)]

    task_a, pending = grant_tasks.register_request(
        task_type="archive-books", name="任务 A", params=params,
        action=Action.LOCAL_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=str(source), mode=Mode.HOME,
    )
    issued = grant_service.confirm(pending.grant_id)
    repo.attach_grant_ref(task_a.task_id, issued.grant_id)

    # 任务 B 复用 A 的句柄。
    task_b = repo.create(task_type="archive-books", name="任务 B", params=params)
    repo.attach_grant_ref(task_b.task_id, issued.grant_id)
    _enqueue_raw(repo, scheduler, task_b.task_id)

    scheduler.start()
    try:
        _wait(repo, task_b.task_id, TaskStatus.FAILED)
    finally:
        scheduler.stop()

    failed = repo.get(task_b.task_id)
    assert failed.error_code == GrantMismatchError.__name__
    assert archive_svc.list_entries(BID1) == []


def test_object_set_drift_denied(chain):
    """对象集合被替换为另一本：入口核验拒绝，无副本落盘。"""
    paths, repo = chain["paths"], chain["repo"]
    grant_tasks, grant_service = chain["grant_tasks"], chain["grant_service"]
    archive_svc, scheduler = chain["archive_svc"], chain["scheduler"]

    source1 = _put_source(paths, BID1, "漂移前正文")
    source2 = _put_source(paths, BID2, "漂移后正文")
    params = {"ids": [BID1], "source_paths": {BID1: str(source1)}}
    objects = [GrantObject(book_id=BID1)]

    task, pending = grant_tasks.register_request(
        task_type="archive-books", name="对象漂移", params=params,
        action=Action.LOCAL_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=str(source1), mode=Mode.HOME,
    )
    issued = grant_service.confirm(pending.grant_id)
    repo.attach_grant_ref(task.task_id, issued.grant_id)

    # 篡改任务参数：对象集合指向 BID2。
    drifted = {"ids": [BID2], "source_paths": {BID2: str(source2)}}
    with chain["db"].session() as s:
        row = s.get(TaskRecord, task.task_id)
        row.params_json = json.dumps(drifted, ensure_ascii=False)
    _enqueue_raw(repo, scheduler, task.task_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    detail = json.loads(repo.result(task.task_id).detail_json)
    assert detail["results"][0]["ok"] is False
    assert archive_svc.list_entries(BID1) == []
    assert archive_svc.list_entries(BID2) == []


def test_param_digest_drift_denied(chain):
    """任务参数被篡改导致摘要漂移：入口核验拒绝。"""
    paths, repo = chain["paths"], chain["repo"]
    grant_tasks, grant_service = chain["grant_tasks"], chain["grant_service"]
    archive_svc, scheduler = chain["archive_svc"], chain["scheduler"]

    source = _put_source(paths, BID1, "参数漂移正文")
    params = {"ids": [BID1], "source_paths": {BID1: str(source)}, "note": "v1"}
    objects = [GrantObject(book_id=BID1)]

    task, pending = grant_tasks.register_request(
        task_type="archive-books", name="参数漂移", params=params,
        action=Action.LOCAL_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=str(source), mode=Mode.HOME,
    )
    issued = grant_service.confirm(pending.grant_id)
    repo.attach_grant_ref(task.task_id, issued.grant_id)

    drifted = {"ids": [BID1], "source_paths": {BID1: str(source)}, "note": "v2-tampered"}
    with chain["db"].session() as s:
        row = s.get(TaskRecord, task.task_id)
        row.params_json = json.dumps(drifted, ensure_ascii=False)
    _enqueue_raw(repo, scheduler, task.task_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    detail = json.loads(repo.result(task.task_id).detail_json)
    assert detail["results"][0]["ok"] is False
    assert archive_svc.list_entries(BID1) == []


def test_grant_ref_conflict_blocks_replace(chain):
    """任务已绑句柄后，第二次绑定被拒绝：禁止覆盖 / 替换授权上下文。"""
    paths, repo = chain["paths"], chain["repo"]
    grant_tasks = chain["grant_tasks"]
    source = _put_source(paths, BID1, "句柄冲突正文")
    params = {"ids": [BID1], "source_paths": {BID1: str(source)}}
    objects = [GrantObject(book_id=BID1)]

    task, pending = grant_tasks.register_request(
        task_type="archive-books", name="句柄冲突", params=params,
        action=Action.LOCAL_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=str(source), mode=Mode.HOME,
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    with pytest.raises(GrantRefConflictError):
        repo.attach_grant_ref(task.task_id, uuid.uuid4().hex)


def test_business_cannot_self_assemble_binding(chain):
    """重建绑定入口只接收任务记录与对象提供者，不暴露句柄 / 摘要拼装参数。"""
    sig = inspect.signature(GrantedTaskService.resolve_binding)
    params = list(sig.parameters)
    # 不允许业务传入 grant_id / objects / param_digest / preview_digest 自行拼装。
    forbidden = {"grant_id", "objects", "param_digest", "preview_digest", "action", "scope"}
    assert forbidden.isdisjoint(params)
    # 对象身份由业务装配侧的对象提供者按当前任务数据解析，服务侧只回库比对。
    assert "object_provider" in params


def test_failed_task_not_replayed_after_restart(chain):
    """失败任务重启后保持待核验，不自动重新入队。"""
    paths, repo = chain["paths"], chain["repo"]
    scheduler = chain["scheduler"]
    source = _put_source(paths, BID1, "重启不重放正文")
    params = {"ids": [BID1], "source_paths": {BID1: str(source)}}

    task = repo.create(task_type="archive-books", name="失败待核验", params=params)
    _enqueue_raw(repo, scheduler, task.task_id)
    scheduler.start()
    _wait(repo, task.task_id, TaskStatus.FAILED)
    scheduler.stop()

    # 模拟重启：重建调度器与恢复流程，不自动重放 FAILED 任务。
    from ncm2.tasks import TaskRecovery

    recovery = TaskRecovery(repo)
    recovery.reconcile_on_start()
    loaded = scheduler.restore_pending()
    assert loaded == 0
    assert repo.get(task.task_id).status == TaskStatus.FAILED.value


def test_task_center_does_not_depend_on_adapters():
    """静态约束：tasks 包不导入底层适配器或装配凭证，业务层无法经任务中心直连副作用。"""
    blocked = {"LocalFileGateway", "ArchiveStorage", "AssemblyCredential", "ExecutionTicket"}
    for py in SRC_TASKS.rglob("*.py"):
        text = py.read_text(encoding="utf-8")
        for token in blocked:
            assert token not in text, f"{py.name} 引用了受保护装配类型 {token}"
