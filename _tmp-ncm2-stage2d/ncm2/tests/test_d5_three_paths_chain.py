"""D5 三路径收口：batch-metadata / meta-edit / undo 真实任务链集成测试。

本批整改把三条原先绕过 ``GrantedTaskService`` 的受保护写路径收口到统一可信入口：

- 提交编排（``MainWindow``）：``register_request`` 登记授权 → ``confirm_and_enqueue``
  在确认签发后把 ``grant_id`` 写入任务 ``context_json`` 再入队；
- handler（``MainWindow`` 注册的三类处理器）：执行前经 ``resolve_binding`` 凭当前
  任务记录与库内授权记录重建绑定快照，再把 ``binding`` 传给 writer 写 / 撤销 / 批量；
- 执行入口对 Action / scope / target / 对象集合 / param_digest 逐项核验，通过后内部
  签发当场凭证；失败 / 漂移 / 复用一律 fail-closed，适配器无部分副作用。

口径：真实 ``GrantService`` + 真实任务仓储 / 调度器 + 生产形态执行入口
（``isolated_test=False``），不用 Mock 冒充核心授权链路；``tmp_path`` 隔离库与隔离
目录，不写正式库、不接真实云盘。断言落到隔离库记录 / 操作留痕等真实副作用，
不只检查返回值或调用次数。
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ncm2.config import Ncm2Paths  # noqa: E402
from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.core.path_guard import PathGuard  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library.models import (  # noqa: E402
    CHANGE_OK,
    OP_BATCH_COMPLETION,
)
from ncm2.library.orm import BookRow  # noqa: E402
from ncm2.library.reader import LibraryReader  # noqa: E402
from ncm2.library.seed import seed_sample  # noqa: E402
from ncm2.library.tasks_reader import TaskReader  # noqa: E402
from ncm2.library.writer import LibraryWriter  # noqa: E402
from ncm2.security import (  # noqa: E402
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
from ncm2.security.entry_point import ProtectedOperationEntry  # noqa: E402
from ncm2.security.issuer import PermitIssuer  # noqa: E402
from ncm2.tasks import (  # noqa: E402
    GrantedTaskService,
    GrantTaskError,
    TaskRepository,
    TaskScheduler,
    TaskStatus,
)
from ncm2.tasks.repository import TaskRepository as _Repo  # noqa: E402
from ncm2.ui.main_window import MainWindow  # noqa: E402

BID1 = "a10000000000000000000000000001"
BID2 = "a10000000000000000000000000002"
BID5 = "a10000000000000000000000000005"

# 播种初始基准（负向用例断言无副作用时对照）。
TITLE_BID1 = "河上月色"
COMPLETION_BID2 = "未完结"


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


def _enqueue_raw(repo: TaskRepository, scheduler: TaskScheduler, task_id: str) -> None:
    repo.transition(task_id, TaskStatus.QUEUED, message="测试入队")
    scheduler.enqueue(task_id)


@pytest.fixture()
def app(tmp_path: Path):
    """生产形态全装配：授权服务先挂载，再经 MainWindow 接线三类写路径 handler。"""
    QApplication.instance() or QApplication([])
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
    writer = LibraryWriter(db, entry, grant_service)
    scheduler = TaskScheduler(repo, entry=entry)
    grant_tasks = GrantedTaskService(repo, grant_service, scheduler=scheduler, isolated_test=True)

    reader = LibraryReader(db)
    task_reader = TaskReader(db)
    window = MainWindow(
        reader, task_reader, writer=writer, repo=repo, scheduler=scheduler,
        grant_tasks=grant_tasks,
    )

    scheduler.start()
    yield {
        "paths": paths, "db": db, "grant_service": grant_service, "entry": entry,
        "repo": repo, "writer": writer, "scheduler": scheduler,
        "grant_tasks": grant_tasks, "reader": reader, "window": window,
    }
    scheduler.stop()
    db.close()


def _run_meta_edit(app: dict, book_id: str, draft: dict) -> str:
    """经 MainWindow 编排提交单条编辑并等待成功，返回 task_id。"""
    repo, writer = app["repo"], app["writer"]
    window = app["window"]
    preview = writer.preview_edit(book_id, draft)
    expected = preview.expected_updated_at
    assert window._submit_meta_edit(book_id, draft, expected_updated_at=expected) is True
    task = repo.list(task_type="meta-edit")[0]
    _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    return task.task_id


def _title(db: Database, book_id: str) -> str:
    with db.session() as s:
        return s.get(BookRow, book_id).title


def _completion(db: Database, book_id: str) -> str:
    with db.session() as s:
        return s.get(BookRow, book_id).completion


# ======================================================================
# 正向：三条路径完整任务链真实装配跑通
# ======================================================================

def test_meta_edit_via_window_chain_success(app):
    """单条编辑：提交编排 → 授权确认入队 → 调度 → 重建绑定 → 隔离库写回留痕。"""
    db, repo = app["db"], app["repo"]
    grant_tasks, grant_service, scheduler = app["grant_tasks"], app["grant_service"], app["scheduler"]
    writer, window = app["writer"], app["window"]

    draft = {"title": "三路径·单条定稿"}
    preview = writer.preview_edit(BID1, draft)
    expected = preview.expected_updated_at

    assert window._submit_meta_edit(BID1, draft, expected_updated_at=expected) is True
    task = repo.list(task_type="meta-edit")[0]
    ctx = _Repo.context(task)
    # 句柄由可信入口在确认签发后写入任务上下文，业务层未自行拼装。
    assert ctx["grant_id"]
    assert task.status == TaskStatus.QUEUED.value

    _wait(repo, task.task_id, TaskStatus.SUCCEEDED)

    # 隔离库标题已被真实写回。
    assert _title(db, BID1) == "三路径·单条定稿"
    records = writer.list_records(BID1)
    assert len(records) == 1
    assert records[0].status == "ok"
    assert records[0].task_id == task.task_id

    grant = grant_service.get(ctx["grant_id"])
    assert grant.status == "consumed"
    assert grant.task_id == task.task_id
    assert [o.book_id for o in grant.objects] == [BID1]


def test_undo_via_window_chain_success(app):
    """撤销：先经编辑链留痕，再经撤销链恢复 before 快照，授权一次性占用。"""
    db, repo = app["db"], app["repo"]
    grant_service, scheduler = app["grant_service"], app["scheduler"]
    writer, window = app["writer"], app["window"]

    _run_meta_edit(app, BID1, {"title": "待撤销名"})
    op_id = writer.list_records(BID1)[0].op_id

    assert window._submit_undo(op_id) is True
    task = repo.list(task_type="undo")[0]
    ctx = _Repo.context(task)
    assert ctx["grant_id"]

    _wait(repo, task.task_id, TaskStatus.SUCCEEDED)

    # 资料恢复到修改前的值。
    assert _title(db, BID1) == TITLE_BID1
    original = next(r for r in writer.list_records(BID1) if r.op_id == op_id)
    assert original.undone_at is not None
    undos = [r for r in writer.list_records(BID1) if r.op_type == "undo"]
    assert len(undos) == 1

    grant = grant_service.get(ctx["grant_id"])
    assert grant.status == "consumed"
    assert grant.task_id == task.task_id


def test_batch_via_window_chain_success(app):
    """批量整理：预览白名单 → 提交编排 → 授权确认入队 → 调度 → 逐条经绑定写回。"""
    db, repo = app["db"], app["repo"]
    grant_service, scheduler = app["grant_service"], app["scheduler"]
    writer, window = app["writer"], app["window"]

    op_type = OP_BATCH_COMPLETION
    draft = {"completion": "已完结"}
    preview = writer.preview_batch([BID1, BID2], op_type, draft)
    scope = {e.book_id: e.expected_updated_at for e in preview.entries if e.status == CHANGE_OK}
    ids = list(scope)
    assert BID2 in ids  # BID2 未完结，进入有效写回范围；BID1 已完结判 skipped。

    window._submit_batch(op_type, draft, ids, scope)
    task = repo.list(task_type="batch-metadata")[0]
    ctx = _Repo.context(task)
    assert ctx["grant_id"]

    _wait(repo, task.task_id, TaskStatus.SUCCEEDED)

    for bid in ids:
        assert _completion(db, bid) == "已完结"

    grant = grant_service.get(ctx["grant_id"])
    assert grant.status == "consumed"
    assert sorted(o.book_id for o in grant.objects) == sorted(ids)

    result = repo.result(task.task_id)
    detail = json.loads(result.detail_json)
    assert detail["results"][0]["ok"] is True


# ======================================================================
# 负向：三路径 fail-closed（缺句柄 / 伪造 / 已消费 / 撤销 / 跨任务 /
# 对象漂移 / 参数漂移 / 重复执行），拒绝时无写入副作用。
# ======================================================================

def _register(app: dict, *, task_type: str, book_ids: list[str], params: dict,
              scope: Scope, target_path: str) -> tuple[object, object]:
    grant_tasks = app["grant_tasks"]
    objects = [GrantObject(book_id=b) for b in book_ids]
    return grant_tasks.register_request(
        task_type=task_type, name=f"负向 {task_type}", params=params,
        action=Action.METADATA_WRITE, scope=scope, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=target_path, mode=Mode.HOME,
    )


# ---- meta-edit 负向 ----

def test_meta_edit_missing_grant_ref_denied(app):
    """缺 grant_id：重建绑定拒绝，任务 FAILED，标题无变化。"""
    db, repo, scheduler = app["db"], app["repo"], app["scheduler"]
    params = {"book_id": BID1, "draft": {"title": "不应写入"}, "expected_updated_at": None}
    task = repo.create(task_type="meta-edit", name="缺句柄", params=params)
    _enqueue_raw(repo, scheduler, task.task_id)

    _wait(repo, task.task_id, TaskStatus.FAILED)

    failed = repo.get(task.task_id)
    assert failed.error_code == GrantTaskError.__name__
    assert "授权句柄" in (failed.error_message or "")
    assert _title(db, BID1) == TITLE_BID1


def test_meta_edit_forged_grant_ref_denied(app):
    """伪造 / 替换 grant_id：回库不存在，拒绝，无副作用。"""
    db, repo, scheduler = app["db"], app["repo"], app["scheduler"]
    params = {"book_id": BID1, "draft": {"title": "不应写入"}, "expected_updated_at": None}
    task = repo.create(task_type="meta-edit", name="伪造句柄", params=params)
    repo.attach_grant_ref(task.task_id, uuid.uuid4().hex)
    _enqueue_raw(repo, scheduler, task.task_id)

    _wait(repo, task.task_id, TaskStatus.FAILED)

    failed = repo.get(task.task_id)
    assert failed.error_code == GrantNotFoundError.__name__
    assert _title(db, BID1) == TITLE_BID1


def test_meta_edit_consumed_grant_denied(app):
    """已消费授权再入队：重建绑定拒绝，不产生二次写。"""
    db, repo, grant_service, scheduler = (
        app["db"], app["repo"], app["grant_service"], app["scheduler"],
    )
    params = {"book_id": BID1, "draft": {"title": "已消费后写入"}, "expected_updated_at": None}
    task, pending = _register(
        app, task_type="meta-edit", book_ids=[BID1], params=params,
        scope=Scope.SINGLE, target_path=BID1,
    )
    issued = grant_service.confirm(pending.grant_id)
    grant_service.consume(
        issued.grant_id, task_id=issued.task_id, objects=list(issued.objects),
        action=issued.action, scope=issued.scope, target_drive=issued.target_drive,
        target_path=issued.target_path, param_digest=issued.param_digest,
        preview_digest=issued.preview_digest,
    )
    repo.attach_grant_ref(task.task_id, issued.grant_id)
    _enqueue_raw(repo, scheduler, task.task_id)

    _wait(repo, task.task_id, TaskStatus.FAILED)

    failed = repo.get(task.task_id)
    assert failed.error_code == GrantTaskError.__name__
    assert "不可执行" in (failed.error_message or "")
    assert _title(db, BID1) == TITLE_BID1


def test_meta_edit_revoked_grant_denied(app):
    """已撤销授权：重建绑定拒绝，无副作用。"""
    db, repo, grant_service, scheduler = (
        app["db"], app["repo"], app["grant_service"], app["scheduler"],
    )
    params = {"book_id": BID1, "draft": {"title": "撤销后写入"}, "expected_updated_at": None}
    task, pending = _register(
        app, task_type="meta-edit", book_ids=[BID1], params=params,
        scope=Scope.SINGLE, target_path=BID1,
    )
    issued = grant_service.confirm(pending.grant_id)
    grant_service.revoke(issued.grant_id, "测试撤销")
    repo.attach_grant_ref(task.task_id, issued.grant_id)
    _enqueue_raw(repo, scheduler, task.task_id)

    _wait(repo, task.task_id, TaskStatus.FAILED)

    failed = repo.get(task.task_id)
    assert failed.error_code == GrantTaskError.__name__
    assert _title(db, BID1) == TITLE_BID1


def test_meta_edit_cross_task_binding_rejected(app):
    """授权记录绑任务 A，句柄挪到任务 B：跨任务拒绝，不复用。"""
    db, repo, grant_service, scheduler = (
        app["db"], app["repo"], app["grant_service"], app["scheduler"],
    )
    params = {"book_id": BID1, "draft": {"title": "跨任务写入"}, "expected_updated_at": None}
    task_a, pending = _register(
        app, task_type="meta-edit", book_ids=[BID1], params=params,
        scope=Scope.SINGLE, target_path=BID1,
    )
    issued = grant_service.confirm(pending.grant_id)
    repo.attach_grant_ref(task_a.task_id, issued.grant_id)

    task_b = repo.create(task_type="meta-edit", name="任务 B", params=params)
    repo.attach_grant_ref(task_b.task_id, issued.grant_id)
    _enqueue_raw(repo, scheduler, task_b.task_id)

    _wait(repo, task_b.task_id, TaskStatus.FAILED)

    failed = repo.get(task_b.task_id)
    assert failed.error_code == GrantMismatchError.__name__
    assert _title(db, BID1) == TITLE_BID1


def test_meta_edit_object_set_drift_denied(app):
    """对象集合被替换为另一本：入口核验拒绝，两本书均无副作用。"""
    db, repo, grant_tasks, scheduler = (
        app["db"], app["repo"], app["grant_tasks"], app["scheduler"],
    )
    params = {"book_id": BID1, "draft": {"title": "漂移前"}, "expected_updated_at": None}
    task, pending = _register(
        app, task_type="meta-edit", book_ids=[BID1], params=params,
        scope=Scope.SINGLE, target_path=BID1,
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    # 篡改任务参数：对象指向 BID2。
    drifted = {"book_id": BID2, "draft": {"title": "漂移后·越权"}, "expected_updated_at": None}
    from ncm2.tasks.models import TaskRecord
    with db.session() as s:
        row = s.get(TaskRecord, task.task_id)
        row.params_json = json.dumps(drifted, ensure_ascii=False)

    _wait(repo, task.task_id, TaskStatus.FAILED)

    assert _title(db, BID1) == TITLE_BID1
    assert _title(db, BID2) == "北岸来信"


def test_meta_edit_param_digest_drift_denied(app):
    """参数被篡改导致摘要漂移：入口核验拒绝，无副作用。"""
    db, repo, grant_tasks, scheduler = (
        app["db"], app["repo"], app["grant_tasks"], app["scheduler"],
    )
    params = {"book_id": BID1, "draft": {"title": "参数 v1"}, "expected_updated_at": None, "note": "v1"}
    task, pending = _register(
        app, task_type="meta-edit", book_ids=[BID1], params=params,
        scope=Scope.SINGLE, target_path=BID1,
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    drifted = {"book_id": BID1, "draft": {"title": "参数 v2 篡改"}, "expected_updated_at": None, "note": "v2"}
    from ncm2.tasks.models import TaskRecord
    with db.session() as s:
        row = s.get(TaskRecord, task.task_id)
        row.params_json = json.dumps(drifted, ensure_ascii=False)

    _wait(repo, task.task_id, TaskStatus.FAILED)

    assert _title(db, BID1) == TITLE_BID1


def test_meta_edit_repeated_execution_no_second_write(app):
    """重复执行：第一次成功占用授权后，同句柄第二次入队被拒，不二次写入。"""
    db, repo, grant_service, scheduler = (
        app["db"], app["repo"], app["grant_service"], app["scheduler"],
    )
    writer = app["writer"]

    first_task = _run_meta_edit(app, BID1, {"title": "第一次写入"})
    first_grant_id = _Repo.context(repo.get(first_task))["grant_id"]
    assert _title(db, BID1) == "第一次写入"

    # 复用已消费授权句柄再构造一条任务。
    params = {"book_id": BID1, "draft": {"title": "第二次写入"}, "expected_updated_at": None}
    repeat = repo.create(task_type="meta-edit", name="重复执行", params=params)
    repo.attach_grant_ref(repeat.task_id, first_grant_id)
    _enqueue_raw(repo, scheduler, repeat.task_id)

    _wait(repo, repeat.task_id, TaskStatus.FAILED)

    # 仍为第一次写入值，未被第二次覆盖。
    assert _title(db, BID1) == "第一次写入"
    records = writer.list_records(BID1)
    assert len(records) == 1


# ---- undo 负向 ----

def test_undo_missing_grant_ref_denied(app):
    """撤销缺句柄：重建绑定拒绝，原记录不被撤销。"""
    db, repo, writer, scheduler = app["db"], app["repo"], app["writer"], app["scheduler"]
    _run_meta_edit(app, BID1, {"title": "撤销前留痕"})
    op_id = writer.list_records(BID1)[0].op_id
    params = {"op_id": op_id, "book_id": BID1}
    task = repo.create(task_type="undo", name="撤销缺句柄", params=params)
    _enqueue_raw(repo, scheduler, task.task_id)

    _wait(repo, task.task_id, TaskStatus.FAILED)

    original = next(r for r in writer.list_records(BID1) if r.op_id == op_id)
    assert original.undone_at is None
    assert _title(db, BID1) == "撤销前留痕"


def test_undo_consumed_grant_denied(app):
    """撤销授权已消费：拒绝，记录保持已修改状态。"""
    db, repo, grant_service, writer, scheduler = (
        app["db"], app["repo"], app["grant_service"], app["writer"], app["scheduler"],
    )
    _run_meta_edit(app, BID1, {"title": "撤销前留痕"})
    op_id = writer.list_records(BID1)[0].op_id
    params = {"op_id": op_id, "book_id": BID1}
    task, pending = _register(
        app, task_type="undo", book_ids=[BID1], params=params,
        scope=Scope.SINGLE, target_path=BID1,
    )
    issued = grant_service.confirm(pending.grant_id)
    grant_service.consume(
        issued.grant_id, task_id=issued.task_id, objects=list(issued.objects),
        action=issued.action, scope=issued.scope, target_drive=issued.target_drive,
        target_path=issued.target_path, param_digest=issued.param_digest,
        preview_digest=issued.preview_digest,
    )
    repo.attach_grant_ref(task.task_id, issued.grant_id)
    _enqueue_raw(repo, scheduler, task.task_id)

    _wait(repo, task.task_id, TaskStatus.FAILED)

    original = next(r for r in writer.list_records(BID1) if r.op_id == op_id)
    assert original.undone_at is None


def test_undo_object_set_drift_denied(app):
    """撤销任务参数被改成另一本书：对象核验拒绝，两本书都不被回退。"""
    db, repo, grant_tasks, writer, scheduler = (
        app["db"], app["repo"], app["grant_tasks"], app["writer"], app["scheduler"],
    )
    _run_meta_edit(app, BID1, {"title": "撤销前留痕"})
    op_id = writer.list_records(BID1)[0].op_id
    params = {"op_id": op_id, "book_id": BID1}
    task, pending = _register(
        app, task_type="undo", book_ids=[BID1], params=params,
        scope=Scope.SINGLE, target_path=BID1,
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    drifted = {"op_id": op_id, "book_id": BID2}
    from ncm2.tasks.models import TaskRecord
    with db.session() as s:
        row = s.get(TaskRecord, task.task_id)
        row.params_json = json.dumps(drifted, ensure_ascii=False)

    _wait(repo, task.task_id, TaskStatus.FAILED)

    original = next(r for r in writer.list_records(BID1) if r.op_id == op_id)
    assert original.undone_at is None
    assert _title(db, BID2) == "北岸来信"


def test_undo_repeated_second_undo_rejected(app):
    """重复撤销：首次撤销成功后，第二条撤销任务对同一 op_id 无有效授权，被拒。"""
    db, repo, writer, scheduler = app["db"], app["repo"], app["writer"], app["scheduler"]
    _run_meta_edit(app, BID1, {"title": "待撤销名"})
    op_id = writer.list_records(BID1)[0].op_id

    assert app["window"]._submit_undo(op_id) is True
    first = repo.list(task_type="undo")[0]
    _wait(repo, first.task_id, TaskStatus.SUCCEEDED)

    # 再次发起撤销：记录已撤销，writer 闸门拒绝；不产生第二条撤销留痕。
    records_after = len(writer.list_records(BID1))
    result = writer.undo(op_id)
    assert not result.ok
    assert len(writer.list_records(BID1)) == records_after
    assert _title(db, BID1) == TITLE_BID1


# ---- batch-metadata 负向 ----

def _batch_scope(writer: LibraryWriter) -> tuple[str, dict, list[str], dict[str, str]]:
    op_type = OP_BATCH_COMPLETION
    draft = {"completion": "已完结"}
    preview = writer.preview_batch([BID1, BID2], op_type, draft)
    scope = {e.book_id: e.expected_updated_at for e in preview.entries if e.status == CHANGE_OK}
    return op_type, draft, list(scope), scope


def test_batch_missing_grant_ref_denied(app):
    """批量缺句柄：重建绑定拒绝，白名单条目不被写回。"""
    db, repo, writer, scheduler = app["db"], app["repo"], app["writer"], app["scheduler"]
    op_type, draft, ids, scope = _batch_scope(writer)
    params = {"ids": ids, "op": op_type, "draft": draft, "scope": scope}
    task = repo.create(task_type="batch-metadata", name="批量缺句柄", params=params)
    _enqueue_raw(repo, scheduler, task.task_id)

    _wait(repo, task.task_id, TaskStatus.FAILED)

    failed = repo.get(task.task_id)
    assert failed.error_code == GrantTaskError.__name__
    assert _completion(db, BID2) == COMPLETION_BID2


def test_batch_object_set_drift_denied(app):
    """批量对象集合被替换：入口核验拒绝，漂移目标条目不被写。"""
    db, repo, grant_tasks, writer, scheduler = (
        app["db"], app["repo"], app["grant_tasks"], app["writer"], app["scheduler"],
    )
    op_type, draft, ids, scope = _batch_scope(writer)
    params = {"ids": ids, "op": op_type, "draft": draft, "scope": scope}
    task, pending = _register(
        app, task_type="batch-metadata", book_ids=ids, params=params,
        scope=Scope.SELECTED, target_path=",".join(ids),
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    # 漂移目标选 BID5（未完结→已完结，会产生真实变更），避免命中 writer 空变更早退分支。
    drifted_ids = [BID5]
    drifted_scope = {BID5: scope[BID2]}
    drifted = {"ids": drifted_ids, "op": op_type, "draft": draft, "scope": drifted_scope}
    from ncm2.tasks.models import TaskRecord
    with db.session() as s:
        row = s.get(TaskRecord, task.task_id)
        row.params_json = json.dumps(drifted, ensure_ascii=False)

    _wait(repo, task.task_id, TaskStatus.SUCCEEDED)

    detail = json.loads(repo.result(task.task_id).detail_json)
    assert all(r["ok"] is False for r in detail["results"])
    # 受保护目标 BID2 未被写回；漂移目标 BID5 同样被核验拒绝。
    assert _completion(db, BID2) == COMPLETION_BID2
    assert _completion(db, BID5) == "未完结"


def test_batch_param_drift_denied(app):
    """批量取值 draft 被篡改导致参数摘要漂移：核验拒绝，无写回。"""
    db, repo, grant_tasks, writer, scheduler = (
        app["db"], app["repo"], app["grant_tasks"], app["writer"], app["scheduler"],
    )
    op_type, draft, ids, scope = _batch_scope(writer)
    params = {"ids": ids, "op": op_type, "draft": draft, "scope": scope, "note": "v1"}
    task, pending = _register(
        app, task_type="batch-metadata", book_ids=ids, params=params,
        scope=Scope.SELECTED, target_path=",".join(ids),
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    # 保留真实变更值（已完结），仅篡改备注键触发 param_digest 漂移，避免空变更早退。
    drifted = {"ids": ids, "op": op_type, "draft": draft, "scope": scope, "note": "v2"}
    from ncm2.tasks.models import TaskRecord
    with db.session() as s:
        row = s.get(TaskRecord, task.task_id)
        row.params_json = json.dumps(drifted, ensure_ascii=False)

    _wait(repo, task.task_id, TaskStatus.SUCCEEDED)

    detail = json.loads(repo.result(task.task_id).detail_json)
    assert all(r["ok"] is False for r in detail["results"])
    assert _completion(db, BID2) == COMPLETION_BID2


def test_batch_legacy_missing_scope_rejected(app):
    """历史任务缺少已确认预览白名单：整批拒绝，不调用写回入口。"""
    db, repo, grant_tasks, writer, scheduler = (
        app["db"], app["repo"], app["grant_tasks"], app["writer"], app["scheduler"],
    )
    op_type, draft, ids, _scope = _batch_scope(writer)
    # 故意不写 scope 键：历史参数格式。
    params = {"ids": ids, "op": op_type, "draft": draft}
    task, pending = _register(
        app, task_type="batch-metadata", book_ids=ids, params=params,
        scope=Scope.SELECTED, target_path=",".join(ids),
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    _wait(repo, task.task_id, TaskStatus.SUCCEEDED)

    detail = json.loads(repo.result(task.task_id).detail_json)
    assert all(r["outcome"] == "denied" for r in detail["results"])
    assert _completion(db, BID2) == COMPLETION_BID2
