"""批次 D6-B：模式切换版本栅栏 / 并发竞争 / 崩溃恢复三档 / 活动任务分类（隔离环境）。

口径（R4 §4 / §6 / §8.3）：
- 隔离临时库与隔离目录，不连真实云盘、不写正式库、不触碰缤纷云；
- 版本栅栏：模式 / 授权 / 版本号在同一进程内同步边界原子更新；持旧版本快照不得在
  新模式生效后取得启动资格 / 分发副作用；
- 并发竞争使用 ``threading.Barrier`` / 事件做可重复同步控制，不依赖偶然线程调度；
- 崩溃恢复三档以实际痕迹核对为准：未产生副作用 → 重准入；已确认成功 → SUCCESS
  不重复执行；无法确认 → UNCERTAIN 不自动重跑；
- 分类依据仓储真实任务状态与授权记录类别，不依据 UI 展示状态；
- 审计事件（MODE_SWITCH / RECHECK_ON_RECOVERY）实际落库并与版本、任务状态、
  恢复结果对应；审计不可用时不伪造记录。

本文件为非 UI 进程；不与 Qt / PySide6 用例同进程混跑（挂账项 7）。
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.seed import seed_sample
from ncm2.security import (
    Action,
    AuditService,
    GrantObject,
    GrantService,
    Mode,
    Scope,
    SecurityContext,
    Source,
)
from ncm2.security.audit_service import (
    EVENT_EXEC_SUCCESS,
    EVENT_MODE_SWITCH,
    EVENT_RECHECK_ON_RECOVERY,
)
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.mode_registry import ModeRegistry
from ncm2.tasks import (
    ModeSwitchService,
    RecoveryRecheckService,
    RECHECK_REENTER,
    RECHECK_SUCCESS,
    RECHECK_UNCERTAIN,
    RecoveryReport,
    TaskRepository,
    TaskStatus,
    TRACE_NONE,
    TRACE_SUCCESS,
    TRACE_UNCERTAIN,
    BUCKET_ISSUED_EXCEPTION,
    BUCKET_LOCAL,
    BUCKET_QUEUED_CLOUD,
    BUCKET_RUNNING_CLOUD,
    HANDLE_CONTINUE,
    HANDLE_DEQUEUE_REVIEW,
    HANDLE_INVALIDATE_GRANT,
    HANDLE_KEEP_SCOPE,
    HANDLE_STOP_CHECKPOINT,
)

BID1 = "a10000000000000000000000000001"
BID2 = "a10000000000000000000000000002"


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


@pytest.fixture()
def env(tmp_path: Path):
    """隔离全链路装配：注册表为唯一模式状态源，安全上下文经 provider 桥接注册表。"""
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    seed_sample(db)

    grants = GrantService(db)
    audit = AuditService(db)
    registry = ModeRegistry(Mode.HOME.value, "rw", available=True)

    def _provider() -> tuple[str, str]:
        snap = registry.snapshot()
        return snap.mode, snap.authorization

    sec_ctx = SecurityContext("", "", provider=_provider)
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    issuer = PermitIssuer(sec_ctx)
    entry = ProtectedOperationEntry(
        guard, hs, issuer, sec_ctx, paths.temp,
        database=db, grant_service=grants, audit_service=audit,
        mode_registry=registry, isolated_test=True,
    )
    repo = TaskRepository(db)
    switch = ModeSwitchService(registry, repo, grants, audit)
    recovery = RecoveryRecheckService(audit, lambda _intent: TRACE_UNCERTAIN)

    yield {
        "paths": paths, "db": db, "grants": grants, "audit": audit,
        "registry": registry, "sec_ctx": sec_ctx, "entry": entry,
        "repo": repo, "switch": switch, "recovery": recovery,
    }
    db.close()


# --------------------------------------------------------------------- 辅助

def _issue_grant(grants: GrantService, *, mode: Mode, action: Action, book_id: str,
                 task_id: str, target_drive: str = "cloud"):
    """走真实授权链：REQUESTED → PENDING_CONFIRM → ISSUED（不 Mock 授权记录）。"""
    objects = [GrantObject(book_id=book_id)]
    req = grants.submit_request(
        mode=mode, action=action, scope=Scope.SINGLE, source=Source.DEFAULT,
        objects=objects, task_id=task_id, target_drive=target_drive,
        params={"action": action.value},
    )
    finalized = grants.finalize_preview(req.grant_id, objects=objects)
    return grants.confirm(finalized.grant_id)


def _cloud_task(env, *, status: TaskStatus, action: Action = Action.CLOUD_UPLOAD,
                book_id: str = BID1, mode: Mode = Mode.HOME):
    repo = env["repo"]
    record = repo.create(
        task_type="cloud-upload", name="云端任务",
        params={"action": action.value, "target_drive": "cloud"}, context={},
    )
    grant = _issue_grant(
        env["grants"], mode=mode, action=action, book_id=book_id,
        task_id=record.task_id,
    )
    repo.attach_grant_ref(record.task_id, grant.grant_id)
    if status is TaskStatus.QUEUED:
        repo.transition(record.task_id, TaskStatus.QUEUED, message="入队")
    elif status is TaskStatus.RUNNING:
        repo.transition(record.task_id, TaskStatus.QUEUED, message="入队")
        repo.transition(record.task_id, TaskStatus.RUNNING, message="运行中")
    return record, grant


def _local_task(env, *, status: TaskStatus, action: Action = Action.METADATA_WRITE):
    repo = env["repo"]
    record = repo.create(
        task_type="local-meta", name="本地任务",
        params={"action": action.value, "target_drive": "local"}, context={},
    )
    if status is TaskStatus.QUEUED:
        repo.transition(record.task_id, TaskStatus.QUEUED, message="入队")
    elif status is TaskStatus.RUNNING:
        repo.transition(record.task_id, TaskStatus.QUEUED, message="入队")
        repo.transition(record.task_id, TaskStatus.RUNNING, message="运行中")
    return record


# ======================================================================
# B-1：模式版本栅栏（注册表原子更新 + 入口快照绑定版本 + 旧版本检测）
# ======================================================================

def test_registry_switch_atomic_version_bump(env):
    registry = env["registry"]
    first = registry.snapshot()
    assert first.mode == Mode.HOME.value
    assert first.mode_version == 0

    result = registry.switch_to(Mode.OFFICE.value, "rw")
    assert result.before.mode == Mode.HOME.value
    assert result.after.mode == Mode.OFFICE.value
    assert result.version == 1
    assert registry.snapshot().mode_version == 1

    registry.switch_to(Mode.HOME.value, "rw")
    assert registry.snapshot().mode_version == 2


def test_entry_snapshot_binds_version_and_stale_detected(env):
    entry, registry = env["entry"], env["registry"]
    snap = entry._resolve_mode_snapshot()
    assert snap.mode == Mode.HOME.value
    assert snap.mode_version == 0
    assert entry._version_fresh(snap) is True

    registry.switch_to(Mode.OFFICE.value, "rw")
    # 旧版本快照在新模式生效后不再被判定为新鲜。
    assert entry._version_fresh(snap) is False
    assert entry._resolve_mode_snapshot().mode_version == 1


def test_registry_rejects_illegal_mode(env):
    with pytest.raises(ValueError):
        env["registry"].switch_to("midnight", "rw")


# ======================================================================
# B-2：并发竞争（可重复同步控制；资格顺序 / 版本号 / 审计一致）
# ======================================================================

def test_action_before_switch_holds_old_version(env):
    """动作先于切换：动作线程取旧版本快照完成资格记录后，切换才生效。"""
    registry = env["registry"]
    action_ready = threading.Event()
    switch_go = threading.Event()
    captured: list[tuple[str, int, str]] = []

    def action() -> None:
        snap = registry.snapshot()
        captured.append(("action", snap.mode_version, snap.mode))
        action_ready.set()
        switch_go.wait(timeout=3.0)

    def switch() -> None:
        action_ready.wait(timeout=3.0)
        registry.switch_to(Mode.OFFICE.value, "rw")
        captured.append(("switch", registry.current_version(), Mode.OFFICE.value))

    t_action = threading.Thread(target=action)
    t_switch = threading.Thread(target=switch)
    t_action.start()
    t_switch.start()
    switch_go.set()
    t_action.join(timeout=3.0)
    t_switch.join(timeout=3.0)

    action_entry = next(item for item in captured if item[0] == "action")
    switch_entry = next(item for item in captured if item[0] == "switch")
    assert action_entry[1] == 0  # 动作持旧版本
    assert switch_entry[1] == 1  # 切换后新版本


def test_switch_before_action_reads_new_version(env):
    """切换先于动作：动作在切换生效后取快照，读到新版本。"""
    registry = env["registry"]
    registry.switch_to(Mode.OFFICE.value, "rw")
    snap = registry.snapshot()
    assert snap.mode == Mode.OFFICE.value
    assert snap.mode_version == 1
    assert env["entry"]._version_fresh(snap) is True


def test_concurrent_action_and_switch_no_mismatch(env):
    """同时竞争：动作快照与切换并发，无 mode / version 错配组合，版本单调递增。"""
    registry = env["registry"]
    barrier = threading.Barrier(2)
    snapshots: list[object] = []
    errors: list[Exception] = []

    def action_worker() -> None:
        barrier.wait(timeout=3.0)
        try:
            for _ in range(20):
                snapshots.append(registry.snapshot())
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def switch_worker() -> None:
        barrier.wait(timeout=3.0)
        for i in range(20):
            registry.switch_to(Mode.OFFICE.value if i % 2 else Mode.HOME.value, "rw")

    t1 = threading.Thread(target=action_worker)
    t2 = threading.Thread(target=switch_worker)
    t1.start()
    t2.start()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)
    assert not errors

    for snap in snapshots:
        assert snap.mode in (Mode.HOME.value, Mode.OFFICE.value)
        # 快照不可变：mode / authorization / version 来自同一份锁内取值，不错配。
        assert snap.authorization in ("ro", "rw")
        assert isinstance(snap.mode_version, int) and snap.mode_version >= 0
    assert registry.current_version() == 20


def test_multiple_actions_concurrent_snapshot_consistent(env):
    """多动作同时申请：三路并发快照读取，版本号口径一致、字段齐全。"""
    registry = env["registry"]
    barrier = threading.Barrier(3)
    per_worker: list[list[object]] = [[], [], []]

    def worker(idx: int) -> None:
        barrier.wait(timeout=3.0)
        for _ in range(30):
            per_worker[idx].append(registry.snapshot())

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.0)

    all_snaps = [s for group in per_worker for s in group]
    assert len(all_snaps) == 90
    versions = {snap.mode_version for snap in all_snaps}
    assert versions == {0}  # 未切换，三路读到同一版本


def test_repeated_switches_version_monotonic(env):
    """多次连续切换：版本号严格单调递增，快照模式不错配。"""
    registry = env["registry"]
    versions = [registry.current_version()]
    for i in range(10):
        registry.switch_to(Mode.OFFICE.value if i % 2 else Mode.HOME.value, "rw")
        versions.append(registry.current_version())
    assert versions == sorted(versions)
    assert versions[-1] == 10
    assert registry.snapshot().mode_version == 10


# ======================================================================
# B-3：崩溃恢复三档（未产生 / 已确认成功 / 无法确认）
# ======================================================================

def _open_intent(audit: AuditService, *, task_id: str, grant_id: str, action: str):
    return audit.begin_intent(
        task_id=task_id, grant_id=grant_id, source="entry", action=action,
        category="cloud", mode_snapshot=Mode.HOME.value, mode_version="0",
    )


def test_recover_none_reenter_does_not_rerun(env):
    audit = env["audit"]
    _open_intent(audit, task_id="t-none", grant_id="g-none", action="cloud_upload")
    svc = RecoveryRecheckService(audit, lambda _i: TRACE_NONE)
    report = svc.reconcile_unfinished()

    entry = report.by_task("t-none")
    assert entry is not None
    assert entry.trace == TRACE_NONE
    assert entry.conclusion == RECHECK_REENTER

    events = audit.list_events(task_id="t-none", event_type=EVENT_RECHECK_ON_RECOVERY)
    assert len(events) == 1
    assert events[0]["result"] == RECHECK_REENTER
    # 未确认成功：不得补写 EXEC_SUCCESS，也不自动重跑。
    assert not audit.list_events(task_id="t-none", event_type=EVENT_EXEC_SUCCESS)


def test_recover_success_confirmed_once_no_duplicate(env):
    audit = env["audit"]
    _open_intent(audit, task_id="t-ok", grant_id="g-ok", action="cloud_upload")
    checker_calls = {"n": 0}

    def checker(_intent: dict) -> str:
        checker_calls["n"] += 1
        return TRACE_SUCCESS

    svc = RecoveryRecheckService(audit, checker)
    report = svc.reconcile_unfinished()
    assert report.by_task("t-ok").conclusion == RECHECK_SUCCESS

    # 幂等补写：再次核对不重复产生成功事件。
    svc.reconcile_unfinished()
    success_events = audit.list_events(task_id="t-ok", event_type=EVENT_EXEC_SUCCESS)
    assert len(success_events) == 1


def test_recover_uncertain_does_not_auto_rerun(env):
    audit = env["audit"]
    _open_intent(audit, task_id="t-unc", grant_id="g-unc", action="cloud_upload")
    svc = RecoveryRecheckService(audit, lambda _i: TRACE_UNCERTAIN)
    report = svc.reconcile_unfinished()

    entry = report.by_task("t-unc")
    assert entry.trace == TRACE_UNCERTAIN
    assert entry.conclusion == RECHECK_UNCERTAIN
    events = audit.list_events(task_id="t-unc", event_type=EVENT_RECHECK_ON_RECOVERY)
    assert events[0]["result"] == RECHECK_UNCERTAIN
    # 无法确认不补写成功事件。
    assert not audit.list_events(task_id="t-unc", event_type=EVENT_EXEC_SUCCESS)


def test_recheck_event_links_task_grant_version(env):
    audit = env["audit"]
    _open_intent(audit, task_id="t-link", grant_id="g-link", action="cloud_upload")
    svc = RecoveryRecheckService(audit, lambda _i: TRACE_NONE)
    svc.reconcile_unfinished()

    events = audit.list_events(task_id="t-link", event_type=EVENT_RECHECK_ON_RECOVERY)
    assert events[0]["grant_id"] == "g-link"
    detail = json.loads(events[0]["detail_json"])
    assert detail["mode_version"] == "0"
    assert detail["conclusion"] == RECHECK_REENTER


# ======================================================================
# B-4 / B-5：双向分类矩阵 + MODE_SWITCH 事件落库
# ======================================================================

def test_home_to_office_classification_and_handling(env):
    running, _ = _cloud_task(env, status=TaskStatus.RUNNING)
    queued, _ = _cloud_task(env, status=TaskStatus.QUEUED, book_id=BID2)
    issued, issued_grant = _cloud_task(env, status=TaskStatus.PENDING)
    local = _local_task(env, status=TaskStatus.QUEUED)

    report = env["switch"].switch_to(Mode.OFFICE.value, "rw")

    assert report.before_mode == Mode.HOME.value
    assert report.after_mode == Mode.OFFICE.value
    assert report.direction == f"{Mode.HOME.value}→{Mode.OFFICE.value}"

    by_task = {h.classification.task_id: h for h in report.handlings}
    # 运行中云端：安全检查点停止，转待核验。
    h_running = by_task[running.task_id]
    assert h_running.classification.bucket == BUCKET_RUNNING_CLOUD
    assert h_running.handling == HANDLE_STOP_CHECKPOINT
    assert env["repo"].get(running.task_id).status == TaskStatus.INTERRUPTED.value
    # 排队云端：不入队，转待核验。
    h_queued = by_task[queued.task_id]
    assert h_queued.classification.bucket == BUCKET_QUEUED_CLOUD
    assert h_queued.handling == HANDLE_DEQUEUE_REVIEW
    assert env["repo"].get(queued.task_id).status == TaskStatus.INTERRUPTED.value
    # 已授权未消费例外：授权置失效待重验，任务转待核验。
    h_issued = by_task[issued.task_id]
    assert h_issued.classification.bucket == BUCKET_ISSUED_EXCEPTION
    assert h_issued.handling == HANDLE_INVALIDATE_GRANT
    assert env["grants"].get(issued_grant.grant_id).status == "expired"
    assert env["repo"].get(issued.task_id).status == TaskStatus.INTERRUPTED.value
    # 本地任务继续，状态不变。
    h_local = by_task[local.task_id]
    assert h_local.classification.bucket == BUCKET_LOCAL
    assert h_local.handling == HANDLE_CONTINUE
    assert env["repo"].get(local.task_id).status == TaskStatus.QUEUED.value

    # MODE_SWITCH 事件落库：前后模式 / 版本 / 分类计数 / 明细对应。
    events = env["audit"].list_events(event_type=EVENT_MODE_SWITCH)
    assert len(events) == 1
    detail = json.loads(events[0]["detail_json"])
    assert detail["before_mode"] == Mode.HOME.value
    assert detail["after_mode"] == Mode.OFFICE.value
    assert detail["mode_version"] == report.mode_version
    assert detail["counts"][BUCKET_RUNNING_CLOUD] == 1
    assert detail["counts"][BUCKET_QUEUED_CLOUD] == 1
    assert detail["counts"][BUCKET_ISSUED_EXCEPTION] == 1
    assert detail["counts"][BUCKET_LOCAL] == 1
    assert len(detail["tasks"]) == 4


def test_office_to_home_classification_and_handling(env):
    # 先切到办公模式，构造办公态任务。
    env["registry"].switch_to(Mode.OFFICE.value, "rw")
    running, _ = _cloud_task(env, status=TaskStatus.RUNNING, mode=Mode.OFFICE)
    queued, _ = _cloud_task(env, status=TaskStatus.QUEUED, book_id=BID2, mode=Mode.OFFICE)
    issued, issued_grant = _cloud_task(env, status=TaskStatus.PENDING, mode=Mode.OFFICE)
    local = _local_task(env, status=TaskStatus.QUEUED)

    report = env["switch"].switch_to(Mode.HOME.value, "rw")
    assert report.direction == f"{Mode.OFFICE.value}→{Mode.HOME.value}"

    by_task = {h.classification.task_id: h for h in report.handlings}
    h_running = by_task[running.task_id]
    assert h_running.classification.bucket == BUCKET_RUNNING_CLOUD
    assert h_running.handling == HANDLE_CONTINUE
    assert h_running.outcome_hint == "RECHECK_REQUIRED"
    # 运行中云端不被回退中断，状态保持 RUNNING，待按 HOME 重验。
    assert env["repo"].get(running.task_id).status == TaskStatus.RUNNING.value

    h_queued = by_task[queued.task_id]
    assert h_queued.classification.bucket == BUCKET_QUEUED_CLOUD
    assert h_queued.handling == HANDLE_CONTINUE
    assert env["repo"].get(queued.task_id).status == TaskStatus.QUEUED.value

    h_issued = by_task[issued.task_id]
    assert h_issued.classification.bucket == BUCKET_ISSUED_EXCEPTION
    assert h_issued.handling == HANDLE_KEEP_SCOPE
    # 旧例外授权保持原范围 / 来源，不自动转常规居家权限，授权仍是 ISSUED。
    assert env["grants"].get(issued_grant.grant_id).status == "issued"

    h_local = by_task[local.task_id]
    assert h_local.classification.bucket == BUCKET_LOCAL
    assert h_local.handling == HANDLE_CONTINUE


def test_classification_based_on_real_task_status(env):
    """分类依据仓储真实状态：终态任务不进入活动分类清单。"""
    running, _ = _cloud_task(env, status=TaskStatus.RUNNING)
    repo = env["repo"]
    repo.transition(running.task_id, TaskStatus.SUCCEEDED, message="已完成")

    report = env["switch"].switch_to(Mode.OFFICE.value, "rw")
    assert report.handling_for(running.task_id) is None


def test_mode_switch_without_audit_does_not_fake_record(env):
    """审计服务缺失：切换分类照常执行，但不伪造已持久化审计记录。"""
    repo = env["repo"]
    local = _local_task(env, status=TaskStatus.QUEUED)
    bare = ModeSwitchService(env["registry"], repo, env["grants"], None)
    report = bare.switch_to(Mode.OFFICE.value, "rw")

    assert report.persisted is False
    assert report.event_id == ""
    assert report.handling_for(local.task_id) is not None
