"""D7 批次 D · R2 定向修复：生产可信模式上下文（D-1）生产形态测试。

本批只解决 D-1：生产模式 / 授权等级 / 模式代际从本地权威持久化来源加载，
缺失 / 损坏 / 不可读 / 版本不一致 fail-closed，不回落 office/rw、home/rw 等
宽松默认；切换成功后权威状态与版本原子落盘，失败不错配；旧授权随切换失效。

测试走**真实生产装配入口**（复刻 ``Ncm2Application`` 装配顺序，隔离库 /
``tmp_path``），不手动拼装单个对象代替生产启动；隔离内存形态仅在显式
``isolated_test=True`` 下使用，不作为生产回退路径。

口径：全程隔离库 / 隔离目录；不连云盘、不写正式库、不执行真实上传 / 下载 /
删除 / 覆盖 / 迁移；不进入批次 E1–E4 / F。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from ncm2.config import Ncm2Paths
from ncm2.context import AppContext
from ncm2.library.ingest.handler import build_import_handler  # noqa: F401  (入口可达性)
from ncm2.security import (
    Action,
    Category,
    GrantModeMismatchError,
    GrantObject,
    Mode,
    Scope,
    SecurityContextUnavailableError,
    SigningMaterial,
    TestPersistentSigningStore,
    Source,
)
from ncm2.security.sec_context import SecurityContext
from ncm2.security.mode_registry import ModeRegistry
from ncm2.security.mode_state_store import ModeStateStore
from ncm2.tasks import (
    GrantedTaskService,
    GrantTaskError,
    ModeSwitchService,
    RecoveryRecheckService,
    TaskRepository,
)


def _paths(root: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=root, library=root / "Library", archive=root / "Archive",
        temp=root / "Temp", db_dir=root / "Database",
        db_path=root / "Database" / "ncm2.db", logs=root / "logs",
    )


def _assemble(root: Path) -> dict[str, Any]:
    """按生产装配顺序复刻 ``Ncm2Application`` 装配（不进入 Qt 事件循环）。

    注册表经生产路径从 ``database`` 接入本地权威持久化后端；空库即权威来源
    缺失态，注册表为保守不可用。
    """
    ctx = AppContext(paths=_paths(root), signing_store=TestPersistentSigningStore(SigningMaterial.generate()))
    db = ctx.attach_database()
    ctx.attach_grant_service(db)
    registry = ctx.attach_mode_registry(database=db)
    audit = ctx.attach_audit_service(db)
    ctx.attach_confirm_service(db)
    gate = ctx.attach_policy_gate()
    entry = ctx.attach_protected_entry(db)
    grant_service = ctx.get("grant_service")
    repo = TaskRepository(db)
    grant_tasks = GrantedTaskService(
        repo, grant_service, scheduler=None,
        mode_registry=registry, isolated_test=False,
    )
    mode_switch = ModeSwitchService(registry, repo, grant_service, audit)
    recheck = RecoveryRecheckService(audit)
    return {
        "ctx": ctx, "db": db, "registry": registry, "audit": audit,
        "gate": gate, "entry": entry, "grant_service": grant_service,
        "repo": repo, "grant_tasks": grant_tasks,
        "mode_switch": mode_switch, "recheck": recheck,
    }


def _force_state(db: Any, mode: str, authorization: str, version: Any) -> None:
    """直接向权威表写入一条指定记录（用于损坏 / 版本不一致夹具）。"""
    from ncm2.library import orm as _orm

    with db.session() as s:
        s.add(_orm.ModeStateRow(
            key="current", mode=mode, authorization=authorization,
            mode_version=version, updated_at=datetime.now(),
        ))


def _issue_local(container: dict[str, Any], book_id: str) -> Any:
    """经唯一可信编排入口登记 → 确认签发一条本地授权，返回授权记录。"""
    objects = [GrantObject(book_id=book_id)]
    _task, pending = container["grant_tasks"].register_request(
        task_type="meta-edit", name="r2-trusted", params={"book_id": book_id},
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=book_id,
    )
    container["grant_tasks"].confirm_and_enqueue(pending.grant_id)
    return container["grant_service"].get(pending.grant_id)


# ---------------------------------------------------------------- 1. 首次缺失


def test_first_startup_missing_source_blocks_protected_write(tmp_path: Path):
    """① 首次启动权威来源缺失：保守不可用，写入口拒绝，不回落 office/rw。"""
    container = _assemble(tmp_path)
    registry = container["registry"]
    snap = registry.snapshot()

    assert snap.available is False
    assert snap.mode == ""
    assert snap.authorization == "ro"
    # 不允许缺失态被当成宽松默认办公 / 居家。
    assert snap.mode != Mode.OFFICE.value
    assert snap.mode != Mode.HOME.value

    decision = container["gate"].decide(
        action=Action.METADATA_WRITE, category=Category.LOCAL,
        scope=Scope.SINGLE, source=Source.CONFIRMED, object_count=1,
    )
    assert not decision.allowed
    assert decision.reason_code == "CONTEXT_UNAVAILABLE"

    # 编排签发在缺可信模式上下文时 fail-closed，不落 ISSUED。
    with pytest.raises(GrantTaskError):
        _issue_local(container, "book-missing")
    container["ctx"].close()


# ---------------------------------------------------------------- 2. 重启恢复


def test_restart_recovers_authoritative_state(tmp_path: Path):
    """② 重启后从权威来源恢复模式 / 授权 / 代际；新旧注册表实例同源持久化。"""
    first = _assemble(tmp_path)
    first["mode_switch"].switch_to(Mode.HOME.value, "rw")
    first_snap = first["registry"].snapshot()
    assert first_snap.mode == Mode.HOME.value
    assert first_snap.authorization == "rw"
    assert first_snap.mode_version == 1
    first["ctx"].close()

    # 同一隔离库重新装配（模拟应用重启），不重新走内存默认初始化。
    second = _assemble(tmp_path)
    snap = second["registry"].snapshot()
    assert snap.mode == Mode.HOME.value
    assert snap.authorization == "rw"
    assert snap.mode_version == 1
    assert second["registry"] is not first["registry"]

    store = ModeStateStore(second["db"])
    persisted = store.load()
    assert persisted is not None
    assert persisted.mode == Mode.HOME.value
    assert persisted.authorization == "rw"
    assert persisted.mode_version == 1
    second["ctx"].close()


# ---------------------------------------------------------------- 3. 伪造不可覆盖


def test_caller_fabricated_mode_cannot_override(tmp_path: Path):
    """③ 调用方伪造 mode/authorization 无法覆盖生产可信注册表快照。"""
    container = _assemble(tmp_path)
    container["mode_switch"].switch_to(Mode.HOME.value, "rw")
    registry = container["registry"]

    # 构造上下文时传入伪造的 office/rw；绑定注册表后 current()/snapshot() 不读取它。
    forged = SecurityContext(
        mode=Mode.OFFICE.value, authorization="rw", registry=registry,
    )
    mode, authorization = forged.current()
    assert (mode, authorization) == (Mode.HOME.value, "rw")
    assert forged.snapshot().mode == Mode.HOME.value

    # 编排登记传入伪造的 OFFICE；固化到授权记录的可信模式仍为注册表 HOME。
    objects = [GrantObject(book_id="book-fabricate")]
    _task, pending = container["grant_tasks"].register_request(
        task_type="meta-edit", name="r2-fake", params={"book_id": "book-fabricate"},
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path="book-fabricate",
        mode=Mode.OFFICE.value,  # 调用方伪造值，应被忽略
    )
    assert pending.mode == Mode.HOME.value
    container["ctx"].close()


# ---------------------------------------------------------------- 4. 损坏 / 不可读 fail-closed


@pytest.mark.parametrize("bad_mode, bad_auth, bad_version", [
    ("local", "rw", 1),        # 非法模式（非 home/office）
    ("office", "admin", 1),    # 非法授权等级
    ("office", "rw", -1),       # 负代际
    ("office", "rw", "x"),      # 代际非整数
])
def test_corrupted_state_fails_closed(tmp_path: Path, bad_mode, bad_auth, bad_version):
    """④ 权威记录损坏 / 版本不一致：装配抛不可用错误，不回落宽松默认。"""
    seed = _assemble(tmp_path)
    _force_state(seed["db"], bad_mode, bad_auth, bad_version)
    seed["ctx"].close()

    ctx = AppContext(paths=_paths(tmp_path), signing_store=TestPersistentSigningStore(SigningMaterial.generate()))
    db = ctx.attach_database()
    ctx.attach_grant_service(db)
    with pytest.raises(SecurityContextUnavailableError):
        ctx.attach_mode_registry(database=db)
    ctx.close()


class _BrokenDB:
    """三档持久化均不可用的占位库：session 抛错用于验证不可读 fail-closed。"""

    def session(self):
        raise RuntimeError("隔离占位库：持久化不可用")


def test_unreadable_state_fails_closed(tmp_path: Path):
    """④ 权威来源不可读（DB 异常）：加载抛不可用错误，不构造可放行注册表。"""
    store = ModeStateStore(_BrokenDB())
    with pytest.raises(SecurityContextUnavailableError):
        store.load()


# ---------------------------------------------------------------- 5. 切换原子落盘


def test_switch_persists_atomically(tmp_path: Path):
    """⑤ 切换成功后内存与权威落盘一致，版本递增；两次切换代际连续。"""
    container = _assemble(tmp_path)
    registry = container["registry"]
    store = ModeStateStore(container["db"])

    container["mode_switch"].switch_to(Mode.OFFICE.value, "rw")
    snap1 = registry.snapshot()
    persisted1 = store.load()
    assert snap1.mode == Mode.OFFICE.value and snap1.authorization == "rw"
    assert snap1.mode_version == 1
    assert persisted1.mode == Mode.OFFICE.value and persisted1.mode_version == 1

    container["mode_switch"].switch_to(Mode.HOME.value, "rw")
    snap2 = registry.snapshot()
    persisted2 = store.load()
    assert snap2.mode == Mode.HOME.value and snap2.authorization == "rw"
    assert snap2.mode_version == 2
    assert persisted2.mode == Mode.HOME.value and persisted2.mode_version == 2
    container["ctx"].close()


# ---------------------------------------------------------------- 6. 失败不错配


def test_switch_failure_keeps_old_snapshot(tmp_path: Path):
    """⑥ 权威落盘失败：保持旧模式 / 旧版本，不出现新旧错配。"""
    container = _assemble(tmp_path)
    container["mode_switch"].switch_to(Mode.OFFICE.value, "rw")
    registry = container["registry"]

    class _FailingStore:
        def load(self):
            return None

        def persist(self, mode, authorization, mode_version):
            raise SecurityContextUnavailableError("模拟权威落盘失败")

    registry._store = _FailingStore()  # noqa: SLF001 - 测试注入失败后端
    with pytest.raises(SecurityContextUnavailableError):
        registry.switch_to(Mode.HOME.value, "rw")

    snap = registry.snapshot()
    assert snap.mode == Mode.OFFICE.value
    assert snap.authorization == "rw"
    assert snap.mode_version == 1
    container["ctx"].close()


# ---------------------------------------------------------------- 7. 旧授权切换后失效


def test_old_grant_invalidated_after_switch(tmp_path: Path):
    """⑦ 切换前签发的旧授权在切换后不得继续执行（模式 / 代际核验拒绝）。"""
    container = _assemble(tmp_path)
    container["mode_switch"].switch_to(Mode.HOME.value, "rw")
    record = _issue_local(container, "book-switch")
    assert record.status == "issued"

    container["mode_switch"].switch_to(Mode.OFFICE.value, "rw")

    with pytest.raises(GrantModeMismatchError):
        container["grant_service"].verify(
            record.grant_id, task_id=record.task_id,
            objects=list(record.objects), action=record.action,
            scope=record.scope, target_drive=record.target_drive,
            target_path=record.target_path, param_digest=record.param_digest,
            preview_digest=record.preview_digest,
            expected_mode=Mode.OFFICE.value,
            expected_mode_version=str(container["registry"].current_version()),
        )
    assert container["grant_service"].get(record.grant_id).status == "expired"
    container["ctx"].close()


# ---------------------------------------------------------------- 8. 同一权威来源


def test_all_components_share_single_authoritative_registry(tmp_path: Path):
    """⑧ 入口 / 闸门 / 编排 / 安全上下文始终使用同一权威注册表实例。"""
    container = _assemble(tmp_path)
    registry = container["registry"]
    # 先经权威切换建立可用状态，再核对各组件与上下文读取同源快照。
    container["mode_switch"].switch_to(Mode.HOME.value, "rw")
    entry = container["entry"]
    gate = container["gate"]
    gt = container["grant_tasks"]

    assert entry._mode_registry is registry
    assert gate._provider is registry
    assert gt._mode_registry is registry
    assert entry._context._registry is registry

    # 同一快照来源：上下文 / 闸门 / 编排读取到同一当前值。
    assert entry._context.current()[0] == registry.snapshot().mode
    container["ctx"].close()


# ---------------------------------------------------------------- 9. 隔离路径不回退


def test_isolated_path_is_explicit_not_fallback(tmp_path: Path):
    """⑨ 生产缺权威来源抛错；隔离内存形态须显式标注，不构成生产回退。"""
    ctx = AppContext(paths=_paths(tmp_path), signing_store=TestPersistentSigningStore(SigningMaterial.generate()))
    db = ctx.attach_database()
    ctx.attach_grant_service(db)
    # 生产形态未提供数据库权威来源：装配期拒绝。
    with pytest.raises(RuntimeError, match="权威模式状态来源"):
        ctx.attach_mode_registry()
    # 显式隔离形态：内存初始值可用，仅用于隔离测试。
    isolated = ctx.attach_mode_registry(
        Mode.OFFICE.value, "rw", isolated_test=True,
    )
    assert isolated.snapshot().mode == Mode.OFFICE.value
    ctx.close()
