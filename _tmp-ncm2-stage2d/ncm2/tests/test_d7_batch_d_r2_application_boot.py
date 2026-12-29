"""D7 批次 D · R2-补证：真实 ``Ncm2Application`` 启动集成测试。

复核缺口：R2 新增 13 例使用 ``_assemble()`` 复刻 ``Ncm2Application`` 装配顺序，
并未实际实例化应用。本批直接经 ``main.create_application`` 构造真实
``Ncm2Application``（隔离库 / ``tmp_path`` / ``QT_QPA_PLATFORM=offscreen``，不进入
事件循环、不连云端、不碰正式资料），在真实装配链上核验：

1. 空库首启：注册表为保守不可用态，受保护写被闸门拒绝；
2. 经真实应用的模式切换服务建立权威状态，关闭后二次启动从同一隔离库恢复；
3. 损坏权威状态：真实应用装配失败关闭，不回落默认模式；
4. entry / PolicyGate / GrantedTaskService / SecurityContext 共享同一注册表实例；
5. 缺权威来源时，真实启动路径不能绕过生产装配检查登记可执行任务；
6. 权威状态存储读取异常：真实装配链 fail-closed，不回落宽松默认、不出可执行入口。

口径：只补测试，不重写 D-1 实现；隔离库 / 隔离目录；不执行真实上传 / 下载 /
删除 / 覆盖 / 迁移；不进入批次 E1–E4 / F。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.db.database import Database  # noqa: E402
from ncm2.library import orm  # noqa: E402
from ncm2.security import (  # noqa: E402
    Action,
    Category,
    GrantObject,
    Mode,
    Scope,
    SecurityContextUnavailableError,
    Source,
)
from ncm2.tasks import GrantTaskError  # noqa: E402


def _boot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """经真实入口 ``main.create_application`` 构造应用（不进入事件循环）。"""
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")
    from main import create_application

    return create_application([])


def _seed_corrupted(db_path: Path, mode: str, authorization: str, version: Any) -> None:
    """直接向隔离库写一条损坏的权威模式记录（绕过应用装配，制造失败夹具）。"""
    db = Database(db_path)
    db.create_all()
    with db.session() as s:
        s.add(orm.ModeStateRow(
            key="current", mode=mode, authorization=authorization,
            mode_version=version, updated_at=datetime.now(),
        ))
    db.close()


def _gate_decision(app: Any) -> Any:
    gate = app.context.get("policy_gate")
    return gate.decide(
        action=Action.METADATA_WRITE, category=Category.LOCAL,
        scope=Scope.SINGLE, source=Source.CONFIRMED, object_count=1,
    )


# ---------------------------------------------------------------- 1. 空库首启


def test_boot_empty_db_registry_unavailable_and_writes_denied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    """真实应用空库首启：注册表保守不可用，闸门拒绝本地写，不回落宽松默认。"""
    app = _boot(tmp_path, monkeypatch)
    try:
        snap = app._registry.snapshot()
        assert snap.available is False
        assert snap.mode == ""
        assert snap.authorization == "ro"
        assert snap.mode_version == 0
        # 不允许缺失态被当成宽松默认办公 / 居家。
        assert snap.mode != Mode.OFFICE.value
        assert snap.mode != Mode.HOME.value

        decision = _gate_decision(app)
        assert not decision.allowed
        assert decision.reason_code == "CONTEXT_UNAVAILABLE"
    finally:
        app.close()


# ---------------------------------------------------------------- 2. 重启恢复


def test_boot_switch_persists_then_restart_recovers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    """真实应用切换落盘；关闭后二次启动从同一隔离库恢复模式 / 授权 / 代际。"""
    first = _boot(tmp_path, monkeypatch)
    first.mode_switch.switch_to(Mode.HOME.value, "rw")
    first_snap = first._registry.snapshot()
    assert first_snap.mode == Mode.HOME.value
    assert first_snap.authorization == "rw"
    assert first_snap.mode_version == 1
    first.close()

    # 同一隔离库重新装配（模拟应用重启），不经内存默认初始化。
    second = _boot(tmp_path, monkeypatch)
    try:
        snap = second._registry.snapshot()
        assert snap.mode == Mode.HOME.value
        assert snap.authorization == "rw"
        assert snap.mode_version == 1
        assert second._registry is not first._registry

        from ncm2.security.mode_state_store import ModeStateStore

        store = ModeStateStore(second.context.get("db_session"))
        persisted = store.load()
        assert persisted is not None
        assert persisted.mode == Mode.HOME.value
        assert persisted.authorization == "rw"
        assert persisted.mode_version == 1
    finally:
        second.close()


# ---------------------------------------------------------------- 3. 损坏启动失败关闭


@pytest.mark.parametrize("bad_mode, bad_auth, bad_version", [
    ("local", "rw", 1),       # 非法模式（非 home/office）
    ("office", "admin", 1),   # 非法授权等级
    ("office", "rw", -1),      # 负代际
    ("office", "rw", "x"),     # 代际非整数
])
def test_corrupted_authority_fails_boot_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_mode, bad_auth, bad_version,
):
    """损坏权威记录：真实应用装配抛不可用错误并失败关闭，不回落默认模式。"""
    db_path = tmp_path / "Database" / "ncm2.db"
    _seed_corrupted(db_path, bad_mode, bad_auth, bad_version)

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")
    from main import create_application

    with pytest.raises(SecurityContextUnavailableError):
        create_application([])


# ---------------------------------------------------------------- 4. 共享同一注册表


def test_real_boot_components_share_one_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    """真实启动路径：entry / 闸门 / 编排 / 安全上下文绑定同一注册表实例。"""
    app = _boot(tmp_path, monkeypatch)
    # 先经真实切换建立可用权威状态，再核对各组件与上下文读取同源快照。
    app.mode_switch.switch_to(Mode.HOME.value, "rw")
    try:
        entry = app.context.get("entry")
        gate = app.context.get("policy_gate")
        gt = app.grant_tasks

        assert entry._mode_registry is app._registry
        assert gate._provider is app._registry
        assert gt._mode_registry is app._registry
        assert entry._context._registry is app._registry

        assert entry._context.current()[0] == app._registry.snapshot().mode
    finally:
        app.close()


# ---------------------------------------------------------------- 5. 缺来源不可绕过


def test_missing_authority_source_blocks_register_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    """空库首启缺可信来源：编排登记 fail-closed，不产生任务登记 / 队列副作用。"""
    app = _boot(tmp_path, monkeypatch)
    try:
        objects = [GrantObject(book_id="book-boot")]
        with pytest.raises(GrantTaskError):
            app.grant_tasks.register_request(
                task_type="meta-edit", name="boot", params={"book_id": "book-boot"},
                action=Action.METADATA_WRITE, scope=Scope.SINGLE,
                source=Source.CONFIRMED, objects=objects,
                target_drive="local", target_path="book-boot",
            )
        # 拒绝路径未留下任务登记。
        assert len(app.repo.list()) == 0
    finally:
        app.close()


# ---------------------------------------------------------------- 6. 读取异常失败关闭


def test_boot_authority_state_store_read_error_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    """权威状态存储读取异常：真实装配链失败关闭，不回落默认 / 不出执行入口。

    注入点为 ``ModeStateStore.load`` 类方法；调用发生在
    ``create_application([])`` 真实装配过程中（``app.py`` 可信模式注册表步），
    测试不直接实例化 store、不直接调用 ``load()`` 后断言异常。
    """
    from ncm2.context import AppContext
    from ncm2.security.mode_state_store import ModeStateStore

    calls = {"load": 0}

    def _controlled_read_error(self: ModeStateStore) -> None:
        calls["load"] += 1
        # 模拟权威库读取抛底层异常，按生产 fail-closed 口径收敛为不可用错误。
        raise SecurityContextUnavailableError(
            "权威模式状态不可读: 受控注入：模拟权威库读取异常"
        )

    monkeypatch.setattr(ModeStateStore, "load", _controlled_read_error)

    # 观测后续执行入口装配是否被到达：注册表步中断后应不会触发。
    entry_attached = {"called": False}
    _orig_attach_entry = AppContext.attach_protected_entry

    def _spy_attach_entry(self: AppContext, *args: Any, **kwargs: Any) -> Any:
        entry_attached["called"] = True
        return _orig_attach_entry(self, *args, **kwargs)

    monkeypatch.setattr(AppContext, "attach_protected_entry", _spy_attach_entry)

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")
    from main import create_application

    with pytest.raises(SecurityContextUnavailableError) as exc_info:
        create_application([])

    # 读取异常确由真实装配链在可信模式注册表步触发，非测试直接调用 load。
    assert calls["load"] == 1
    assert "不可读" in str(exc_info.value)
    # 装配在注册表步中断：后续闸门 / 执行入口 / 编排服务均未装配，
    # 未产生可放行的宽松注册表或可执行任务入口（app.py:57–60、79）。
    assert entry_attached["called"] is False
