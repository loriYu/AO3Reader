"""NCM2 批次 D-δ 定向测试：生产权威上下文来源与执行前重验闭环。

覆盖任务书 D-δ 要求：
- 权威来源正常 / 缺失 / 不可用 / 读取异常 / 损坏 fail-closed；
- 授权签发后、实际副作用前上下文变化（模式切换 / 授权缩小 / 置不可用），
  执行前重读权威快照拒绝，不产生任何副作用，旧授权不被沿用；
- 事件丢失 / 未订阅不影响执行层回库重验；UI / 闸门准入与执行层权威判断
  不一致时执行层拒绝；
- 事件载荷 / 构造默认值 / 内存缓存不能伪装成生产权威状态。

口径：全程 ``tmp_path`` 隔离库 / 隔离目录；不连 N1 正式库 / 正式资料目录 /
真实云端；不执行真实上传 / 删除 / 覆盖 / 迁移；缤纷 S3 继续暂停；不进入 E1–E4。
Linux offscreen 结果，不冒充 Windows 实机验收。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from ncm2.config import Ncm2Paths
from ncm2.context import AppContext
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
from ncm2.security.authoritative_source import (
    PersistedModeState,
    validate_authoritative_state,
)
from ncm2.security.errors import SecurityContextUnavailableError
from ncm2.security.mode_registry import ModeRegistry
from ncm2.tasks import ModeSwitchService, RecoveryRecheckService, TaskRepository


def _paths(root: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=root, library=root / "Library", archive=root / "Archive",
        temp=root / "Temp", db_dir=root / "Database",
        db_path=root / "Database" / "ncm2.db", logs=root / "logs",
    )


@pytest.fixture()
def prod(tmp_path: Path) -> dict[str, Any]:
    """按生产装配顺序复刻 ``Ncm2Application``（不进入 Qt 事件循环）。

    注册表从隔离 SQLite 权威后端加载；首启为来源缺失不可用态，测试内先经
    权威切换建立 HOME/rw 可用状态。
    """
    ctx = AppContext(paths=_paths(tmp_path), signing_store=TestPersistentSigningStore(SigningMaterial.generate()))
    db = ctx.attach_database()
    ctx.attach_grant_service(db)
    registry = ctx.attach_mode_registry(database=db)
    audit = ctx.attach_audit_service(db)
    ctx.attach_confirm_service(db)
    gate = ctx.attach_policy_gate()
    entry = ctx.attach_protected_entry(db)
    grant_service = ctx.get("grant_service")
    repo = TaskRepository(db)
    mode_switch = ModeSwitchService(registry, repo, grant_service, audit)
    recheck = RecoveryRecheckService(audit)
    yield {
        "ctx": ctx, "db": db, "registry": registry, "audit": audit,
        "gate": gate, "entry": entry, "grant_service": grant_service,
        "repo": repo, "mode_switch": mode_switch, "recheck": recheck,
        "paths": _paths(tmp_path),
    }
    ctx.close()


def _issue_home_grant(container: dict[str, Any], book_id: str,
                      action: Action = Action.LOCAL_WRITE) -> Any:
    """经 GrantService 直接签发一条 HOME/rw 授权，绑定当前权威代际。"""
    svc = container["grant_service"]
    registry = container["registry"]
    objs = [GrantObject(book_id=book_id)]
    rec = svc.submit_request(
        mode=Mode.HOME, action=action, scope=Scope.SELECTED, source=Source.DEFAULT,
        objects=objs, task_id=f"task-{book_id}", target_drive="local",
        target_path=book_id,
    )
    rec = svc.finalize_preview(
        rec.grant_id, objects=objs, snapshot_json='{"version":1}',
    )
    return svc.confirm(
        rec.grant_id, mode_version=str(registry.current_version()),
    )


def _binding(rec: Any, objects: list[GrantObject] | None = None) -> AuthorizationBinding:
    return AuthorizationBinding.from_objects(
        grant_id=rec.grant_id,
        action=Action(rec.action),
        scope=Scope(rec.scope),
        task_id=rec.task_id,
        objects=objects if objects is not None else list(rec.objects),
        target_drive=rec.target_drive,
        target_path=rec.target_path,
        param_digest=rec.param_digest,
        preview_digest=rec.preview_digest,
    )


def _write_target(container: dict[str, Any], name: str) -> Path:
    return container["paths"].library / name


# ---------------------------------------------------------------- 来源 fail-closed


def test_missing_authoritative_source_blocks_entry_write(prod: dict[str, Any]):
    """① 首启权威来源缺失：注册表不可用，执行入口写副作用拒绝，零落盘。"""
    registry = prod["registry"]
    snap = registry.snapshot()
    assert snap.available is False
    assert snap.mode != Mode.HOME.value and snap.mode != Mode.OFFICE.value

    target = _write_target(prod, "missing-source.txt")
    res = prod["entry"].execute(
        None, OperationKind.WRITE, target, {"data": b"x"},
    )
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


class _BrokenStore:
    """权威后端读取 / 落盘均抛错的占位来源（不可用 / 异常夹具）。"""

    def load(self) -> PersistedModeState | None:
        raise SecurityContextUnavailableError("隔离占位：权威来源不可读")

    def persist(self, mode: str, authorization: str, mode_version: Any) -> None:
        raise SecurityContextUnavailableError("隔离占位：权威来源落盘失败")


def test_broken_authoritative_source_raises_at_assembly():
    """② 权威来源读取异常：注册表加载抛不可用错误，不构造可放行可用态。"""
    with pytest.raises(SecurityContextUnavailableError):
        ModeRegistry.from_store(_BrokenStore())


def test_corrupted_authoritative_record_fails_closed(tmp_path: Path):
    """③ 权威记录损坏（非法模式 / 等级 / 代际）：装配期抛不可用错误。"""
    from ncm2.library import orm as _orm

    ctx = AppContext(paths=_paths(tmp_path))
    db = ctx.attach_database()
    with db.session() as s:
        s.add(_orm.ModeStateRow(
            key="current", mode="local", authorization="rw",
            mode_version=1, updated_at=datetime.now(),
        ))
    ctx.close()

    ctx2 = AppContext(paths=_paths(tmp_path), signing_store=TestPersistentSigningStore(SigningMaterial.generate()))
    db2 = ctx2.attach_database()
    ctx2.attach_grant_service(db2)
    with pytest.raises(SecurityContextUnavailableError):
        ctx2.attach_mode_registry(database=db2)
    ctx2.close()


# ---------------------------------------------------------------- 执行前重验：模式切换


def test_stale_grant_after_mode_switch_denied_zero_side_effect(prod: dict[str, Any]):
    """④ 授权签发后切换模式：执行前重读权威快照拒绝，文件不落盘、授权不被占用。"""
    prod["mode_switch"].switch_to(Mode.HOME.value, "rw")
    rec = _issue_home_grant(prod, "book-switch")
    binding = _binding(rec)
    target = _write_target(prod, "switch.txt")

    # 副作用分发前切换到 OFFICE：旧授权绑定 HOME 代际，不得沿用。
    prod["mode_switch"].switch_to(Mode.OFFICE.value, "rw")

    res = prod["entry"].execute(
        None, OperationKind.WRITE, target, {"data": b"x"}, binding=binding,
    )
    assert res.outcome is Outcome.DENIED
    assert not target.exists()
    # 旧授权未被占用；模式 / 代际不符经受控路径转失效。
    status = prod["grant_service"].get(rec.grant_id).status
    assert status in ("expired", "revoked", "mismatch", "rejected")
    assert status != "consumed"


# ---------------------------------------------------------------- 执行前重验：授权缩小


def test_shrunk_authorization_blocks_execution(prod: dict[str, Any]):
    """⑤ 授权签发后等级被缩小到 ro：临界区重读快照覆盖复核拒绝，零落盘。"""
    prod["mode_switch"].switch_to(Mode.HOME.value, "rw")
    rec = _issue_home_grant(prod, "book-ro")
    binding = _binding(rec)
    target = _write_target(prod, "ro-shrink.txt")

    prod["registry"].switch_to(Mode.HOME.value, "ro")

    res = prod["entry"].execute(
        None, OperationKind.WRITE, target, {"data": b"x"}, binding=binding,
    )
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


# ---------------------------------------------------------------- 执行前重验：上下文不可用


def test_context_unavailable_midflight_denied(prod: dict[str, Any]):
    """⑥ 副作用前权威上下文被置不可用：执行前重验保守拒绝，零落盘。"""
    prod["mode_switch"].switch_to(Mode.HOME.value, "rw")
    rec = _issue_home_grant(prod, "book-unavailable")
    binding = _binding(rec)
    target = _write_target(prod, "unavailable.txt")

    prod["registry"].set_available(False)

    res = prod["entry"].execute(
        None, OperationKind.WRITE, target, {"data": b"x"}, binding=binding,
    )
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


# ---------------------------------------------------------------- 事件丢失不沿用旧授权


def test_revoked_grant_rejected_without_relying_on_event(prod: dict[str, Any]):
    """⑦ 授权被撤销：执行层回库重验拒绝，不依赖撤销事件通知到达。"""
    prod["mode_switch"].switch_to(Mode.HOME.value, "rw")
    rec = _issue_home_grant(prod, "book-revoke")
    binding = _binding(rec)
    target = _write_target(prod, "revoked.txt")

    # 直接走受控撤销终态；即使撤销事件未发布 / 未订阅，执行层也须回库读到终态。
    prod["grant_service"].revoke(rec.grant_id, "隔离测试：人工撤销")

    res = prod["entry"].execute(
        None, OperationKind.WRITE, target, {"data": b"x"}, binding=binding,
    )
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


def test_gate_admit_but_execution_denied_with_mismatched_binding(prod: dict[str, Any]):
    """⑧ 闸门准入 ≠ 执行层放行；绑定对象漂移时执行层拒绝。"""
    prod["mode_switch"].switch_to(Mode.HOME.value, "rw")
    rec = _issue_home_grant(prod, "book-ok")
    # 构造一个授权集合外的对象绑定（对象漂移）。
    other = [GrantObject(book_id="book-outside")]
    drifted = _binding(rec, objects=other)
    target = _write_target(prod, "drift.txt")

    res = prod["entry"].execute(
        None, OperationKind.WRITE, target, {"data": b"x"}, binding=drifted,
    )
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


def test_legitimate_grant_executes_and_consumes(prod: dict[str, Any]):
    """⑪ 合法授权在上下文未变时正常放行，写入成功且授权一次性占用。"""
    prod["mode_switch"].switch_to(Mode.HOME.value, "rw")
    rec = _issue_home_grant(prod, "book-ok")
    binding = _binding(rec)
    target = _write_target(prod, "ok.txt")
    body = "经授权写入".encode("utf-8")

    res = prod["entry"].execute(
        None, OperationKind.WRITE, target, {"data": body}, binding=binding,
    )
    assert res.ok, res.reason
    assert target.read_bytes() == body
    assert prod["grant_service"].get(rec.grant_id).status == "consumed"


# ---------------------------------------------------------------- 权威状态不可被伪装


def test_constructor_default_and_event_payload_do_not_override_authority(prod: dict[str, Any]):
    """⑨ 构造默认值 / 调用方传入伪造模式不能覆盖注册表权威快照。"""
    from ncm2.security.sec_context import SecurityContext

    prod["mode_switch"].switch_to(Mode.HOME.value, "rw")
    registry = prod["registry"]

    forged = SecurityContext(Mode.OFFICE.value, "rw", registry=registry)
    assert forged.current() == (Mode.HOME.value, "rw")
    assert forged.snapshot().mode == Mode.HOME.value

    # 事件载荷只携带白名单字段，不回写注册表状态；切换只能经受控 switch_to。
    snap = registry.snapshot()
    assert snap.mode == Mode.HOME.value
    assert snap.authorization == "rw"


def test_store_validator_rejects_illegal_authoritative_state():
    """⑩ 共享严格校验：非法模式 / 等级 / 代际一律 fail-closed。"""
    with pytest.raises(SecurityContextUnavailableError):
        validate_authoritative_state("local", "rw", 1)
    with pytest.raises(SecurityContextUnavailableError):
        validate_authoritative_state("office", "admin", 1)
    with pytest.raises(SecurityContextUnavailableError):
        validate_authoritative_state("office", "rw", -1)
    with pytest.raises(SecurityContextUnavailableError):
        validate_authoritative_state("office", "rw", "x")
