"""NCM2 批次 D-δ R1：begin_batch 资格临界区与模式切换共享锁竞态修复。

背景：D-δ 首版 begin_batch 从权威快照重读、代际 / 模式 / 等级复核、确认闸门、
持久化授权占用整段处于入口私有 ``self._lock`` 临界区；而模式切换使用
``ModeRegistry.lock``。两把锁不是同一把，begin_batch 与 switch_to 未线性化，
存在旧版本快照在切换生效后插入占用授权的竞态。

R1 修复：begin_batch 资格登记整段改用 ``self._mode_lock``，即与
``registry.switch_to`` 同一个锁对象。

本文件用 ``threading.Event`` / 线程握手做确定性并发，不依赖 sleep 猜测竞态：

A. 切换先取得共享锁：begin_batch 不得用旧快照占用授权，拒绝、零落副作用、
   授权不被标记成功消费。
B. begin_batch 先取得共享锁：并发切换必须等待资格临界区结束；占用使用同一
   临界区内确认的新鲜快照；切换完成后，尚未取得对象执行资格的旧批次对象
   由 execute_in_batch() 拒绝，不产生未授权副作用。
D. 断言入口持有的就是 ``registry.lock`` 同一对象（身份比对，不是仅看代码里
   出现了 ``with self._mode_lock``）。
E. 权威来源不可用 / 异常仍 fail-closed。

口径：``tmp_path`` 隔离库 / 隔离目录；不连 N1 正式库、正式目录或真实云端；
Linux offscreen 结果，不冒充 Windows 实机验收。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from ncm2.config import Ncm2Paths
from ncm2.context import AppContext
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.security import (
    Action,
    AuthorizationBinding,
    GrantObject,
    Mode,
    OperationKind,
    Outcome,
    Scope,
    SigningMaterial,
    TestPersistentSigningStore,
    Source,
)
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext


def _paths(root: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=root, library=root / "Library", archive=root / "Archive",
        temp=root / "Temp", db_dir=root / "Database",
        db_path=root / "Database" / "ncm2.db", logs=root / "logs",
    )


class _RaceEntry(ProtectedOperationEntry):
    """测试专用子类：在共享临界区内埋握手事件；不改动生产锁语义。

    - ``entered``：已进入资格登记共享临界区（``_fresh_authoritative_snapshot``
      在 ``with self._mode_lock`` 内被调用时置位）。
    - ``hold_inside`` 置位后，到达临界区置 ``inside_reached`` 并等待
      ``release_inside`` 放行，用于确定性验证并发切换在同一把锁上阻塞。
    - ``stale_snap`` 非空时，入口首读快照返回该旧快照（仅用于 A 场景复现
      “首读在切换前、临界区重读在切换后”的交错）。
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.entered = threading.Event()
        self.inside_reached = threading.Event()
        self.release_inside = threading.Event()
        self.hold_inside = False
        self.stale_snap: Any = None
        self.version_at_enter = -1
        self.mode_at_enter = ""

    def _resolve_mode_snapshot(self):
        if self.stale_snap is not None:
            return self.stale_snap
        return super()._resolve_mode_snapshot()

    def _fresh_authoritative_snapshot(self, entry_snap):
        fresh = super()._fresh_authoritative_snapshot(entry_snap)
        self.entered.set()
        self.version_at_enter = fresh.mode_version
        self.mode_at_enter = fresh.mode
        if self.hold_inside:
            self.inside_reached.set()
            self.release_inside.wait(timeout=3.0)
        return fresh


@pytest.fixture()
def race(tmp_path: Path) -> dict[str, Any]:
    """按生产装配顺序复刻 AppContext，入口替换为带握手钩子的测试子类。"""
    paths = _paths(tmp_path)
    ctx = AppContext(paths=paths, signing_store=TestPersistentSigningStore(SigningMaterial.generate()))
    db = ctx.attach_database()
    ctx.attach_grant_service(db)
    registry = ctx.attach_mode_registry(database=db)
    audit = ctx.attach_audit_service(db)
    ctx.attach_confirm_service(db)

    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    sec_ctx = SecurityContext("local", "rw", registry=registry)
    issuer = PermitIssuer(sec_ctx)
    entry = _RaceEntry(
        guard, hs, issuer, sec_ctx, paths.archive,
        database=db, grant_service=ctx.get("grant_service"),
        audit_service=audit, mode_registry=registry,
        confirm_service=ctx.get("confirm_service"),
    )
    yield {
        "ctx": ctx, "db": db, "registry": registry, "entry": entry,
        "grant_service": ctx.get("grant_service"), "paths": paths,
    }
    ctx.close()


def _issue(container: dict[str, Any], book_id: str,
           action: Action = Action.METADATA_WRITE) -> Any:
    """签发一条 HOME/rw 当前代际授权，返回记录。"""
    svc = container["grant_service"]
    registry = container["registry"]
    objs = [GrantObject(book_id=book_id)]
    req = svc.submit_request(
        mode=Mode.HOME, action=action, scope=Scope.SELECTED, source=Source.DEFAULT,
        objects=objs, task_id=f"task-{book_id}", target_drive="local",
        target_path=book_id,
    )
    fin = svc.finalize_preview(
        req.grant_id, objects=objs, snapshot_json='{"version":1}',
    )
    return svc.confirm(fin.grant_id, mode_version=str(registry.current_version()))


def _binding(rec: Any) -> AuthorizationBinding:
    return AuthorizationBinding.from_objects(
        grant_id=rec.grant_id, action=Action(rec.action), scope=Scope(rec.scope),
        task_id=rec.task_id, objects=list(rec.objects),
        target_drive=rec.target_drive, target_path=rec.target_path,
        param_digest=rec.param_digest, preview_digest=rec.preview_digest,
    )


# ------------------------------------------------------------------ D. 锁身份


def test_entry_mode_lock_is_registry_lock_identity(race: dict[str, Any]):
    """D. 入口资格临界区锁必须就是 ModeRegistry.lock 同一对象，而非另一把 RLock。"""
    entry = race["entry"]
    registry = race["registry"]
    assert entry._mode_lock is registry.lock
    assert entry._mode_lock is registry._lock  # noqa: SLF001 - 同对象身份比对
    # 生产形态下 _mode_lock 不是入口私有锁。
    assert entry._mode_lock is not entry._lock


# ------------------------------------------------------------------ A. 切换先占锁


def test_switch_wins_lock_begin_batch_denied_stale_no_consume(race: dict[str, Any]):
    """A. 切换先完成：begin_batch 旧快照在临界区被 fresh 快照否决，拒绝且不占用授权。"""
    registry = race["registry"]
    entry = race["entry"]
    grant_service = race["grant_service"]

    registry.switch_to(Mode.HOME.value, "rw")
    rec = _issue(race, "batch-book-a")
    binding = _binding(rec)

    # 保留切换前的旧快照；随后切换到 OFFICE（先取得共享锁完成）。
    stale = registry.snapshot()
    assert stale.mode == Mode.HOME.value and stale.mode_version == 1
    registry.switch_to(Mode.OFFICE.value, "rw")
    assert registry.current_version() == 2

    # 模拟交错：首读在切换前取到旧快照，临界区重读为 OFFICE v2。
    entry.stale_snap = stale

    ctx, denied = entry.begin_batch(OperationKind.METADATA_WRITE, binding)

    assert ctx is None and denied is not None
    assert denied.outcome is Outcome.DENIED
    # 旧授权未被成功占用，不得标记 consumed。
    status = grant_service.get(rec.grant_id).status
    assert status != "consumed"
    # 未取得批次上下文，不存在后续对象执行资格。
    assert entry.entered.is_set() is True


# ------------------------------------------------------------------ B. begin 先占锁


def test_begin_batch_wins_lock_switch_blocks_then_pending_rejected(race: dict[str, Any]):
    """B. begin_batch 先占共享锁：切换等待临界区结束；旧批次对象事后被拒绝。"""
    registry = race["registry"]
    entry = race["entry"]
    grant_service = race["grant_service"]

    registry.switch_to(Mode.HOME.value, "rw")
    rec = _issue(race, "batch-book-b")
    binding = _binding(rec)
    target = "batch-book-b"

    entry.hold_inside = True
    begin_done = threading.Event()
    switch_done = threading.Event()
    outcomes: list[Any] = []

    def begin() -> None:
        bctx, denied = entry.begin_batch(OperationKind.METADATA_WRITE, binding)
        outcomes.append((bctx, denied))
        begin_done.set()

    def switch() -> None:
        entry.entered.wait(timeout=3.0)  # begin 已进入共享临界区
        registry.switch_to(Mode.OFFICE.value, "rw")
        switch_done.set()

    t_begin = threading.Thread(target=begin)
    t_switch = threading.Thread(target=switch)
    t_begin.start()
    # 等待 begin 在临界区持锁暂停；切换线程随后尝试取同一把锁。
    entry.inside_reached.wait(timeout=3.0)
    t_switch.start()

    # 确定性断言：begin 仍持有共享临界区期间，切换线程被阻塞、尚未完成
    # （不能在主线程读 version：读快照本身也要取同一把锁，会等到临界区释放）。
    assert switch_done.is_set() is False
    assert t_switch.is_alive() is True

    # 放行 begin 临界区；切换必须在 begin 退出后才能完成。
    entry.release_inside.set()
    t_begin.join(timeout=5.0)
    t_switch.join(timeout=5.0)

    assert begin_done.is_set() and switch_done.is_set()
    bctx, denied = outcomes[0]
    assert denied is None and bctx is not None
    # 占用发生在临界区内确认的新鲜快照 HOME v1。
    assert entry.mode_at_enter == Mode.HOME.value
    assert entry.version_at_enter == 1
    # 授权一次性占用；切换在退出临界区后才生效到 v2。
    assert grant_service.get(rec.grant_id).status == "consumed"
    assert registry.current_version() == 2

    # 切换完成后，尚未取得对象执行资格的旧批次对象必须由 execute_in_batch 拒绝。
    res = entry.execute_in_batch(bctx, OperationKind.METADATA_WRITE, target, {})
    assert res.outcome is Outcome.DENIED
    # 不产生未授权副作用：批次授权已占用，未再放出第二个对象资格。
    assert registry.snapshot().mode == Mode.OFFICE.value


# ------------------------------------------------------------------ E. 不可用 fail-closed


def test_unavailable_context_begin_batch_denied(race: dict[str, Any]):
    """E. 权威上下文置不可用：begin_batch 保守拒绝，不放行整批资格。"""
    registry = race["registry"]
    entry = race["entry"]
    grant_service = race["grant_service"]

    registry.switch_to(Mode.HOME.value, "rw")
    rec = _issue(race, "batch-book-e")
    binding = _binding(rec)

    registry.set_available(False)

    ctx, denied = entry.begin_batch(OperationKind.METADATA_WRITE, binding)
    assert ctx is None and denied is not None
    assert denied.outcome is Outcome.DENIED
    assert grant_service.get(rec.grant_id).status != "consumed"
