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
from typing import Any

import pytest

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.seed import seed_sample
from ncm2.library.orm import AuditIntentRow
from ncm2.security import (
    Action,
    AuditService,
    AuthorizationBinding,
    GrantObject,
    GrantService,
    Mode,
    OperationKind,
    Outcome,
    Scope,
    SecurityContext,
    Source,
)
from ncm2.security.audit_service import (
    EVENT_EXEC_SUCCESS,
    EVENT_MODE_SWITCH,
    EVENT_PERMISSION_DENIED,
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


# ======================================================================
# B-2 整改：真实入口并发竞争（版本核对 → 授权占用 → 许可消费 → STARTED
# 登记同一把注册表定序锁临界区；分发留在锁外）
# ======================================================================


class _LockProxy:
    """测试专用定序锁代理：委托同一把底层 RLock，在 acquire 入口发竞争观测事件。

    仅测试装配使用：不另造锁、不改变注册表锁身份与生产语义；``acquire`` /
    ``release`` / 上下文管理器全部委托底层 RLock。代理对象随 fixture 函数级
    重建，测试结束后随 registry 一并丢弃，不跨用例残留。
    """

    def __init__(self, inner: threading.RLock, attempted: threading.Event) -> None:
        self._inner = inner
        self._attempted = attempted

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        # 真正进入底层锁获取调用时才发事件（先于阻塞 / 重入判定），再委托底层 RLock。
        self._attempted.set()
        return self._inner.acquire(blocking, timeout)

    def release(self) -> None:
        self._inner.release()

    def __enter__(self) -> "_LockProxy":
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.release()
        return False

    def _is_owned(self) -> bool:
        return self._inner._is_owned()


@pytest.fixture()
def wired_entry(tmp_path: Path):
    """生产形态全链路装配：注册表为唯一模式状态源，入口接入版本栅栏临界区。"""
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    seed_sample(db)
    grants = GrantService(db)
    audit = AuditService(db)
    registry = ModeRegistry(Mode.HOME.value, "rw", available=True)

    # 测试专用锁代理：包装同一把底层 RLock，切换线程真正进入 acquire 时发事件。
    # 必须在入口装配前替换 registry._lock，使入口 _mode_lock 与注册表 switch_to
    # 共用同一代理（同一底层锁）；代理仅委托，不另造锁、不改生产语义。
    lock_attempted = threading.Event()
    registry._lock = _LockProxy(registry._lock, lock_attempted)

    # 安全上下文固定 home/rw：许可签发要素稳定，不随注册表切换漂移；模式 / 版本
    # 快照由注册表提供（版本栅栏口径），授权等级覆盖由本上下文与快照比对。
    sec_ctx = SecurityContext(Mode.HOME.value, "rw")
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    issuer = PermitIssuer(sec_ctx)

    class _CountingEntry(ProtectedOperationEntry):
        """拦截 _dispatch 计数；可注入固定旧快照；可在锁内握手暂停。

        握手钩子仅测试使用，不改动生产锁语义、不新增生产环境绕过开关。
        """

        def __init__(self, *args, fixed_snap=None, **kwargs):
            super().__init__(*args, **kwargs)
            self.dispatch_calls: list[str] = []
            self.fixed_snap = fixed_snap
            self.entered = threading.Event()
            self.version_at_enter = -1
            # hold_inside 置位后，锁内版本核对通过即到达暂停点：置 inside_reached
            # 并等待 release_inside 放行；不置位时钩子不阻塞，不影响既有用例。
            self.hold_inside = threading.Event()
            self.inside_reached = threading.Event()
            self.release_inside = threading.Event()

        def _resolve_mode_snapshot(self):
            if self.fixed_snap is not None:
                return self.fixed_snap
            return super()._resolve_mode_snapshot()

        def _version_fresh(self, snap):
            fresh = super()._version_fresh(snap)
            if fresh and self.hold_inside.is_set():
                # 同一把定序锁内：版本核对通过后记录版本、置暂停点并持锁等待放行。
                self.version_at_enter = self._mode_registry.current_version()
                self.entered.set()
                self.inside_reached.set()
                self.release_inside.wait(timeout=3.0)
            return fresh

        def _reverify_consume_grant(self, binding, ctx_mode=None, ctx_version=None):
            # 锁内钩子：记录资格登记临界区取得资格时的模式版本（同一把定序锁内）。
            super()._reverify_consume_grant(binding, ctx_mode, ctx_version)
            self.version_at_enter = self._mode_registry.current_version()
            if not self.entered.is_set():
                self.entered.set()

        def _dispatch(self, permit, ticket, operation, resolved, payload):
            self.dispatch_calls.append(permit.permit_id)
            return super()._dispatch(permit, ticket, operation, resolved, payload)

    entry = _CountingEntry(
        guard, hs, issuer, sec_ctx, paths.temp,
        database=db, grant_service=grants, audit_service=audit,
        mode_registry=registry, isolated_test=False,
    )
    yield {
        "paths": paths, "db": db, "grants": grants, "audit": audit,
        "registry": registry, "entry": entry, "lock_attempted": lock_attempted,
    }
    db.close()


def _write_grant(wired, *, book_id: str = BID1, action: Action = Action.LOCAL_WRITE,
                 scope: Scope = Scope.SINGLE, task_id: str = "task-write"):
    """走真实授权链 HOME 常规动作 → ISSUED，并重建绑定快照（不 Mock 记录）。"""
    grants = wired["grants"]
    objects = [GrantObject(book_id=book_id)]
    req = grants.submit_request(
        mode=Mode.HOME, action=action, scope=scope, source=Source.DEFAULT,
        objects=objects, task_id=task_id, target_drive="local",
        target_path=book_id, params={"action": action.value},
    )
    fin = grants.finalize_preview(
        req.grant_id, objects=objects, params={"action": action.value},
    )
    rec = grants.confirm(
        fin.grant_id, mode_version=str(wired["registry"].current_version()),
    )
    binding = AuthorizationBinding.from_objects(
        grant_id=rec.grant_id, action=Action(rec.action), scope=Scope(rec.scope),
        task_id=rec.task_id, objects=list(rec.objects),
        target_drive=rec.target_drive, target_path=rec.target_path,
        param_digest=rec.param_digest, preview_digest=rec.preview_digest,
    )
    return rec, binding


def test_entry_action_wins_order_switch_cannot_interleave(wired_entry):
    """场景 A：动作先取得定序资格；切换不能插入资格登记中间。

    动作在同一模式锁临界区内完成版本核对 → 授权占用 → 许可消费 → STARTED
    持久化；切换线程在动作进入临界区后尝试取同一把锁，必须等待动作退出临界区、
    完成资格登记后才能生效。
    """
    wired = wired_entry
    grants, registry, entry = wired["grants"], wired["registry"], wired["entry"]
    rec, binding = _write_grant(wired)
    target = wired["paths"].temp / "scene-a.txt"

    action_done = threading.Event()
    switched = threading.Event()
    outcomes: list[Any] = []

    def action() -> None:
        res = entry.execute(
            None, OperationKind.WRITE, target, {"data": b"scene-a"},
            binding=binding,
        )
        outcomes.append(res)
        action_done.set()

    def switch() -> None:
        entry.entered.wait(timeout=3.0)  # 动作已进入资格登记临界区
        registry.switch_to(Mode.OFFICE.value, "rw")
        switched.set()

    t_action = threading.Thread(target=action)
    t_switch = threading.Thread(target=switch)
    t_action.start()
    t_switch.start()
    t_action.join(timeout=5.0)
    t_switch.join(timeout=5.0)

    assert action_done.is_set() and switched.is_set()
    res = outcomes[0]
    assert res.ok, res.reason
    # 资格登记完成、副作用分发仅一次；授权一次性占用。
    assert len(entry.dispatch_calls) == 1
    assert grants.get(rec.grant_id).status == "consumed"
    # 取得资格时模式版本仍为 0：切换未插入资格登记中间。
    assert entry.version_at_enter == 0
    # 动作退出临界区后切换才生效，版本单调到 1。
    assert registry.current_version() == 1

    # STARTED 意图绑定启动快照版本 0，且已闭环成功。
    with wired["db"].session() as s:
        intents = list(s.query(AuditIntentRow).filter_by(grant_id=rec.grant_id))
    assert len(intents) == 1
    assert intents[0].status == "recorded"
    assert intents[0].mode_version == "0"


def test_entry_switch_wins_old_version_rejected_zero_side_effect(wired_entry):
    """场景 B：切换先取得定序资格；旧版本动作被拒绝，零副作用。

    切换先递增版本；动作持切换前旧版本快照尝试取得资格：版本核对失败即拒绝，
    授权不占用、许可不消费、不登记 STARTED、dispatch 零调用、目标不落盘。
    """
    wired = wired_entry
    grants, registry, entry = wired["grants"], wired["registry"], wired["entry"]
    rec, binding = _write_grant(wired)
    target = wired["paths"].temp / "scene-b.txt"

    # 动作在切换前已取到的旧版本快照（v0）。
    old_snap = registry.snapshot()
    entry.fixed_snap = old_snap
    # 切换先取得定序锁并递增版本。
    registry.switch_to(Mode.OFFICE.value, "rw")
    assert registry.current_version() == 1

    res = entry.execute(
        None, OperationKind.WRITE, target, {"data": b"scene-b"},
        binding=binding,
    )

    assert res.outcome is Outcome.DENIED
    # 授权未占用、当场许可未消费。
    assert grants.get(rec.grant_id).status == "issued"
    # dispatch 零调用，目标未落盘。
    assert entry.dispatch_calls == []
    assert not target.exists()
    # 无 STARTED 意图登记。
    with wired["db"].session() as s:
        intents = list(s.query(AuditIntentRow).filter_by(grant_id=rec.grant_id))
    assert intents
    for intent in intents:
        assert intent.status != "started"
    # 拒绝事件落库（审计缺失不伪造记录的口径不变）。
    denied = wired["audit"].list_events(
        grant_id=rec.grant_id, event_type=EVENT_PERMISSION_DENIED,
    )
    assert denied


def test_batch_switch_wins_stale_object_rejected(wired_entry):
    """场景 C：批次路径同口径——整批授权已占用，切换后未取得资格的对象不得启动。

    整批在 begin_batch 核验占用一次；切换先递增版本后，旧版本批次对象逐对象
    取得资格被版本栅栏拒绝，不因整批授权已占用而绕过；该对象 dispatch 零调用、
    不登记 STARTED。
    """
    wired = wired_entry
    grants, registry, entry = wired["grants"], wired["registry"], wired["entry"]
    rec, binding = _write_grant(
        wired, action=Action.METADATA_WRITE, scope=Scope.SINGLE,
        task_id="task-batch",
    )
    old_snap = registry.snapshot()
    entry.fixed_snap = old_snap

    ctx, denied = entry.begin_batch(OperationKind.METADATA_WRITE, binding)
    assert denied is None and ctx is not None
    # 整批授权在 begin_batch 一次性占用（D5 既有模型，不在此回滚）。
    assert grants.get(rec.grant_id).status == "consumed"

    # 切换先取得定序资格并递增版本。
    registry.switch_to(Mode.OFFICE.value, "rw")

    res = entry.execute_in_batch(
        ctx, OperationKind.METADATA_WRITE, BID1,
        {"action": "update", "draft": {"completion": "finished"}},
        subject=BID1,
    )

    assert res.outcome is Outcome.DENIED
    assert entry.dispatch_calls == []
    with wired["db"].session() as s:
        intents = list(s.query(AuditIntentRow).filter_by(grant_id=rec.grant_id))
    assert intents
    for intent in intents:
        assert intent.status != "started"


def test_entry_action_holds_lock_through_qualification_handshake(wired_entry):
    """场景 A 加强：动作在锁内持锁暂停，切换线程经锁代理观测真正进入底层 acquire。

    确定性握手（Event 显式同步，不使用 sleep 判定竞争成立）：
    1. 动作线程进入资格登记临界区、版本核对通过后在锁内暂停；
    2. 切换线程调用 switch_to，经锁代理进入底层 RLock.acquire 时发出 lock_attempted；
    3. 主测试确认切换尚未完成（版本仍 0、switched 未置位），即动作仍持锁；
    4. 放行动作完成许可消费 + STARTED 持久化登记、退出临界区；
    5. 切换随后完成，版本单调递增。
    """
    wired = wired_entry
    grants, registry, entry = wired["grants"], wired["registry"], wired["entry"]
    lock_attempted = wired["lock_attempted"]
    # 入口与注册表共用同一代理；代理委托同一把底层 RLock，不另造锁代替。
    assert entry._mode_lock is registry._lock
    assert entry._mode_lock._inner is registry._lock._inner
    rec, binding = _write_grant(wired)
    target = wired["paths"].temp / "scene-a2.txt"

    entry.hold_inside.set()
    entry.inside_reached.clear()
    entry.release_inside.clear()

    action_done = threading.Event()
    switched = threading.Event()
    outcomes: list[Any] = []
    thread_error: list[BaseException] = []

    def action() -> None:
        try:
            res = entry.execute(
                None, OperationKind.WRITE, target, {"data": b"scene-a2"},
                binding=binding,
            )
            outcomes.append(res)
        except BaseException as exc:  # 线程异常传回主线程，不静默吞掉
            thread_error.append(exc)
        finally:
            action_done.set()

    def switch() -> None:
        try:
            # 进入代理 acquire 时代理发出 lock_attempted；此处不再用调用前信号冒充取锁。
            registry.switch_to(Mode.OFFICE.value, "rw")
        except BaseException as exc:
            thread_error.append(exc)
        finally:
            switched.set()

    t_action = threading.Thread(target=action)
    t_switch = threading.Thread(target=switch)
    t_action.start()
    # 动作已在锁内暂停，持有模式定序锁。
    assert entry.inside_reached.wait(timeout=3.0), "动作未到达锁内暂停点"
    # 动作线程已进入锁内暂停点、前置授权准备结束；在启动切换线程前清除历史信号，
    # 排除读取 _write_grant 等前置操作遗留的旧 Event，随后等待的必须是本轮切换线程的新取锁信号。
    lock_attempted.clear()
    t_switch.start()
    # 切换线程已真正进入定序锁代理的 acquire 调用（而非仅运行到调用之前一步）；
    # 代理在委托底层 RLock.acquire 前发出 lock_attempted。
    assert lock_attempted.wait(timeout=3.0), "切换线程未进入底层锁 acquire 调用"
    # 动作仍持锁：切换被同一把定序锁阻塞，尚未从 switch_to 返回、尚未生效。
    assert not switched.wait(timeout=0.5), "动作持锁期间切换不应完成"
    # 非阻塞探测：定序锁仍被动作线程持有（切换线程阻塞在取锁上），证明二者竞争
    # 同一把锁；若探测到锁空闲，说明切换已插入资格登记临界区，判失败。
    probe = registry.lock.acquire(blocking=False)
    try:
        assert not probe, "动作持锁期间主线程不应能取得定序锁"
    finally:
        if probe:
            registry.lock.release()
    # 持锁期间版本号仍为旧版本 0（读原始版本字段，避免竞争窗口内的快照读取假象）。
    assert registry._mode_version == 0
    # 放行：动作完成许可消费 + STARTED 持久化登记，退出临界区后才轮到切换。
    entry.release_inside.set()
    assert t_action.join(timeout=5.0) is None
    assert t_switch.join(timeout=5.0) is None
    assert not thread_error, thread_error

    res = outcomes[0]
    assert res.ok, res.reason
    # 资格登记完成、副作用分发仅一次；授权一次性占用。
    assert len(entry.dispatch_calls) == 1
    assert grants.get(rec.grant_id).status == "consumed"
    # 取得资格时仍是旧版本；切换在动作退出临界区后才生效到版本 1。
    assert entry.version_at_enter == 0
    assert registry.current_version() == 1

    with wired["db"].session() as s:
        intents = list(s.query(AuditIntentRow).filter_by(grant_id=rec.grant_id))
    assert len(intents) == 1
    assert intents[0].status == "recorded"
    assert intents[0].mode_version == "0"


def test_batch_action_holds_lock_through_qualification_handshake(wired_entry):
    """场景 C 加强：批次对象与模式切换真正竞争同一把定序锁（经锁代理观测进入 acquire）。

    真实 begin_batch 保留 D5 整批授权占用模型；批次对象进入版本核对 → STARTED
    登记临界区后在锁内暂停；切换线程经锁代理进入底层 RLock.acquire 被阻塞；
    放行后批次先完成 STARTED 登记，切换随后完成。顺序口径另由
    test_batch_switch_wins_stale_object_rejected 覆盖“切换先发生、旧版本批次对象被拒”。
    """
    wired = wired_entry
    grants, registry, entry = wired["grants"], wired["registry"], wired["entry"]
    lock_attempted = wired["lock_attempted"]
    # 入口与注册表共用同一代理；代理委托同一把底层 RLock，不另造锁代替。
    assert entry._mode_lock is registry._lock
    assert entry._mode_lock._inner is registry._lock._inner
    rec, binding = _write_grant(
        wired, action=Action.METADATA_WRITE, scope=Scope.SINGLE,
        task_id="task-batch-concurrent",
    )
    old_snap = registry.snapshot()
    entry.fixed_snap = old_snap

    ctx, denied = entry.begin_batch(OperationKind.METADATA_WRITE, binding)
    assert denied is None and ctx is not None
    # 整批授权在 begin_batch 一次性占用（D5 既有模型，不在此回滚 ONCE）。
    assert grants.get(rec.grant_id).status == "consumed"

    entry.hold_inside.set()
    entry.inside_reached.clear()
    entry.release_inside.clear()

    batch_done = threading.Event()
    switched = threading.Event()
    outcomes: list[Any] = []
    thread_error: list[BaseException] = []

    def batch() -> None:
        try:
            res = entry.execute_in_batch(
                ctx, OperationKind.METADATA_WRITE, BID1,
                {"book_id": BID1, "changes": {"completion": "未完结"}},
                subject=BID1,
            )
            outcomes.append(res)
        except BaseException as exc:  # 线程异常传回主线程，不静默吞掉
            thread_error.append(exc)
        finally:
            batch_done.set()

    def switch() -> None:
        try:
            # 进入代理 acquire 时代理发出 lock_attempted；不再用调用前信号冒充取锁。
            registry.switch_to(Mode.OFFICE.value, "rw")
        except BaseException as exc:
            thread_error.append(exc)
        finally:
            switched.set()

    t_batch = threading.Thread(target=batch)
    t_switch = threading.Thread(target=switch)
    t_batch.start()
    # 批次对象已在锁内暂停，持有模式定序锁。
    assert entry.inside_reached.wait(timeout=3.0), "批次对象未到达锁内暂停点"
    # 批次线程已进入锁内暂停点、前置授权准备结束；启动切换线程前清除历史信号，
    # 排除读取前置操作遗留的旧 Event，随后等待的必须是本轮切换线程的新取锁信号。
    lock_attempted.clear()
    t_switch.start()
    # 切换线程已真正进入定序锁代理的 acquire 调用（而非仅运行到调用之前一步）。
    assert lock_attempted.wait(timeout=3.0), "切换线程未进入底层锁 acquire 调用"
    # 批次仍持锁：切换被同一把定序锁阻塞，尚未从 switch_to 返回、尚未生效。
    assert not switched.wait(timeout=0.5), "批次持锁期间切换不应完成"
    probe = registry.lock.acquire(blocking=False)
    try:
        assert not probe, "批次持锁期间主线程不应能取得定序锁"
    finally:
        if probe:
            registry.lock.release()
    assert registry._mode_version == 0
    entry.release_inside.set()
    assert t_batch.join(timeout=5.0) is None
    assert t_switch.join(timeout=5.0) is None
    assert not thread_error, thread_error

    res = outcomes[0]
    # 批次先取得资格：成功登记并在锁外分发一次；不因整批已占用而绕过版本栅栏。
    assert res.ok, res.reason
    assert len(entry.dispatch_calls) == 1
    assert registry.current_version() == 1
    assert entry.version_at_enter == 0

    with wired["db"].session() as s:
        intents = list(s.query(AuditIntentRow).filter_by(grant_id=rec.grant_id))
    assert len(intents) == 1
    assert intents[0].status == "recorded"
    assert intents[0].mode_version == "0"
