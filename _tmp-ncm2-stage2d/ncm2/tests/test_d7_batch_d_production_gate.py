"""D7 批次 D · 生产权限闸门接线（第一轮）生产形态测试。

本批目标：把已验收的 D5/D6 安全机制接入真实生产装配链，验证装配出的
执行入口 / 授权编排 / 准入闸门 / 安全上下文共享同一可信 ``ModeRegistry``，
生产形态 fail-closed，矩阵规则经装配闸门生效，切换失效与恢复重检已接线，
且受保护写入口不存在生产直写绕过。

与既有测试的分工：
- 闸门矩阵 / 例外硬约束 / ro-rw 门槛的独立断言见 ``test_policy_gate.py``；
- 入口审计缺失阻断、高风险凭证防重放、模式版本并发竞争的底层断言见
  ``test_d6_entry_audit_gate.py`` / ``test_d6_c_workflow_version.py`` /
  ``test_d6_mode_switch.py``；
- 本文件只验证**生产装配路径被真实使用**：装配对象的共享关系、注入关系、
  生产形态标识、装配期 fail-closed、以及装配后规则是否真正生效。

口径：全程 ``tmp_path`` 隔离库 / 隔离目录；不连云盘、不写正式库、不执行真实
上传 / 下载 / 删除 / 覆盖 / 迁移；不进入批次 E1–E4 / F。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from ncm2.config import Ncm2Paths
from ncm2.context import AppContext
from ncm2.library.ingest.handler import build_import_handler
from ncm2.library.writer import LibraryWriter
from ncm2.security import (
    Action,
    Category,
    GrantModeMismatchError,
    GrantObject,
    Mode,
    Outcome,
    Scope,
    SigningMaterial,
    TestPersistentSigningStore,
    Source,
)
from ncm2.security.permit import OperationKind
from ncm2.security.policy_gate import (
    CODE_CONTEXT_UNAVAILABLE,
    CODE_DEFAULT_DENY,
    CODE_READONLY_INSUFFICIENT,
    CODE_UNKNOWN_MODE,
)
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


class _BrokenDB:
    """三档持久化均不可用的占位库：审计 / 授权落库失败用于验证阻断。"""

    def session(self):
        raise RuntimeError("隔离占位库：持久化不可用")


def _issue_local(grant_tasks: GrantedTaskService, grant_service: Any,
                 book_id: str, action: Action = Action.METADATA_WRITE) -> Any:
    """经唯一可信编排入口登记 → 确认签发一条本地授权，返回授权记录。"""
    objects = [GrantObject(book_id=book_id)]
    _task, pending = grant_tasks.register_request(
        task_type="meta-edit", name="prod-gate", params={"book_id": book_id},
        action=action, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=book_id,
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)
    return grant_service.get(pending.grant_id)


@pytest.fixture()
def prod(tmp_path: Path):
    """按生产装配顺序（复刻 ``Ncm2Application``）装配，不进入 Qt 事件循环。"""
    ctx = AppContext(paths=_paths(tmp_path), signing_store=TestPersistentSigningStore(SigningMaterial.generate()))
    db = ctx.attach_database()
    ctx.attach_grant_service(db)
    registry = ctx.attach_mode_registry(Mode.OFFICE.value, "rw", available=True, isolated_test=True)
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
    yield {
        "ctx": ctx, "db": db, "registry": registry, "audit": audit,
        "gate": gate, "entry": entry, "grant_service": grant_service,
        "repo": repo, "grant_tasks": grant_tasks,
        "mode_switch": mode_switch, "recheck": recheck, "paths": _paths(tmp_path),
    }
    ctx.close()


# ---------------------------------------------------------------- 装配共享

def test_assembly_shares_single_registry(prod: dict):
    """① 正常生产上下文读取：执行入口 / 闸门 / 编排任务服务共享同一注册表。"""
    entry = prod["entry"]
    gate = prod["gate"]
    gt = prod["grant_tasks"]
    registry = prod["registry"]

    assert entry._mode_registry is registry
    assert gate._provider is registry
    assert gt._mode_registry is registry
    assert entry._audit_service is prod["audit"]
    assert entry._confirm_service is not None

    snap = registry.snapshot()
    assert snap.mode == Mode.OFFICE.value
    assert snap.authorization == "rw"
    assert snap.available is True
    assert snap.mode_version == 0
    # 安全上下文与注册表同源：current() 读注册表快照，不读固定占位二元组。
    mode, authorization = entry._context.current()
    assert (mode, authorization) == (Mode.OFFICE.value, "rw")


def test_production_assembly_is_not_isolated(prod: dict):
    """生产形态标识：旧当场凭证链关闭，编排服务非隔离豁免。"""
    assert prod["entry"].legacy_chain_allowed is False
    assert prod["grant_tasks"]._isolated_test is False


def test_production_assembly_requires_registry(tmp_path: Path):
    """④ fail-closed：生产装配缺可信注册表，装配期拒绝，不留可放行入口。"""
    ctx = AppContext(paths=_paths(tmp_path), signing_store=TestPersistentSigningStore(SigningMaterial.generate()))
    db = ctx.attach_database()
    ctx.attach_grant_service(db)
    ctx.attach_audit_service(db)
    ctx.attach_confirm_service(db)
    with pytest.raises(RuntimeError, match="注册表"):
        ctx.attach_protected_entry(db)
    ctx.close()


def test_production_assembly_requires_audit(tmp_path: Path):
    """⑤ fail-closed：生产装配缺审计服务，装配期拒绝可落副作用入口。"""
    ctx = AppContext(paths=_paths(tmp_path), signing_store=TestPersistentSigningStore(SigningMaterial.generate()))
    db = ctx.attach_database()
    ctx.attach_grant_service(db)
    ctx.attach_mode_registry(Mode.OFFICE.value, "rw", isolated_test=True)
    with pytest.raises(RuntimeError, match="审计服务"):
        ctx.attach_protected_entry(db)
    ctx.close()


# ------------------------------------------------------------ 上下文缺失 / 不可信

def test_context_unavailable_blocks_write_decision(prod: dict):
    """② 上下文缺失（available=False）：闸门写动作保守拒绝，不回退默认居家放行。"""
    prod["registry"].set_available(False)
    decision = prod["gate"].decide(
        action=Action.METADATA_WRITE, category=Category.LOCAL,
        scope=Scope.SINGLE, source=Source.CONFIRMED, object_count=1,
    )
    assert not decision.allowed
    assert decision.reason_code == CODE_CONTEXT_UNAVAILABLE


def test_unknown_mode_is_rejected_not_fallback_home(prod: dict):
    """③ 来源不可信：非法模式无法经注册表注入；闸门对未知模式保守拒绝。"""
    # 注册表拒绝非法模式切换（不静默归一）。
    with pytest.raises(ValueError):
        prod["registry"].switch_to("local", "rw")
    # 闸门直接面对未知模式快照时同样拒绝（与 LocalModeProvider 非法口径一致）。
    from ncm2.security import LocalModeProvider

    gate = prod["gate"]
    gate._provider = LocalModeProvider("local", "rw", available=True)
    decision = gate.decide(action=Action.METADATA_WRITE)
    assert not decision.allowed
    assert decision.reason_code == CODE_UNKNOWN_MODE


def test_ro_authorization_blocks_write(prod: dict):
    """只读授权等级下写动作被门槛拒绝，不因模式允许就放行。"""
    prod["registry"].switch_to(Mode.HOME.value, "ro")
    decision = prod["gate"].decide(
        action=Action.METADATA_WRITE, category=Category.LOCAL,
        scope=Scope.SINGLE, source=Source.CONFIRMED, object_count=1,
    )
    assert not decision.allowed
    assert decision.reason_code == CODE_READONLY_INSUFFICIENT


# ------------------------------------------------------------ 模式规则经闸门生效

def test_office_local_write_admitted(prod: dict):
    """⑤ 办公模式本地事务：本地元数据写经准入闸门放行。"""
    decision = prod["gate"].decide(
        action=Action.METADATA_WRITE, category=Category.LOCAL,
        scope=Scope.SINGLE, source=Source.CONFIRMED, object_count=1,
    )
    assert decision.allowed
    assert decision.mode == Mode.OFFICE.value


def test_office_cloud_upload_default_denied(prod: dict):
    """⑥ 办公模式云端操作默认关闭：无例外授权发起上传，准入拒绝。"""
    decision = prod["gate"].decide(
        action=Action.CLOUD_UPLOAD, category=Category.CLOUD,
        scope=Scope.SINGLE, source=Source.DEFAULT, object_count=1,
    )
    assert not decision.allowed
    assert decision.reason_code == CODE_DEFAULT_DENY


def test_office_exception_binding_validated(prod: dict):
    """⑦ 例外授权逐项绑定对象 / 动作 / 范围 / 明细数量。"""
    gate = prod["gate"]
    # 白名单动作 + SELECTED + 上限内 + 明细非空：例外准入通过。
    ok = gate.decide(
        action=Action.CLOUD_UPLOAD, category=Category.CLOUD,
        scope=Scope.SELECTED, source=Source.EXCEPTION, object_count=19,
    )
    assert ok.allowed

    # ALL 范围禁止。
    assert not gate.decide(
        action=Action.CLOUD_UPLOAD, category=Category.CLOUD,
        scope=Scope.ALL, source=Source.EXCEPTION, object_count=19,
    ).allowed
    # 超对象上限拒绝。
    assert not gate.decide(
        action=Action.CLOUD_UPLOAD, category=Category.CLOUD,
        scope=Scope.SELECTED, source=Source.EXCEPTION, object_count=21,
    ).allowed
    # 明细为空拒绝。
    assert not gate.decide(
        action=Action.CLOUD_UPLOAD, category=Category.CLOUD,
        scope=Scope.SELECTED, source=Source.EXCEPTION, object_count=0,
    ).allowed
    # SINGLE 恰需 1 个对象。
    assert not gate.decide(
        action=Action.CLOUD_UPLOAD, category=Category.CLOUD,
        scope=Scope.SINGLE, source=Source.EXCEPTION, object_count=3,
    ).allowed
    # 例外白名单仅 CLOUD_UPLOAD；其他云端动作不开放。
    assert not gate.decide(
        action=Action.CLOUD_DELETE, category=Category.CLOUD,
        scope=Scope.SELECTED, source=Source.EXCEPTION, object_count=3,
    ).allowed


def test_home_still_requires_persisted_grant(prod: dict):
    """⑧ 居家模式仍是常规操作模式：闸门放行 ≠ 执行层放行，仍须持久化授权绑定。"""
    prod["registry"].switch_to(Mode.HOME.value, "rw")
    # 闸门层 HOME 写动作准入允许。
    admitted = prod["gate"].decide(
        action=Action.METADATA_WRITE, category=Category.LOCAL,
        scope=Scope.SINGLE, source=Source.CONFIRMED, object_count=1,
    )
    assert admitted.allowed

    # 执行层：生产形态无持久化绑定 / 当场凭证，写副作用拒绝，零落盘。
    target = prod["paths"].library / "home-no-binding.txt"
    res = prod["entry"].execute(
        None, OperationKind.WRITE, target, {"data": b"x"},
    )
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


def test_high_risk_requires_confirmation(prod: dict):
    """⑨ 高风险不可逆动作：生产形态无一次性确认凭证拒绝（执行层兜底）。"""
    prod["registry"].switch_to(Mode.HOME.value, "rw")
    target = prod["paths"].library / "high-risk.txt"
    target.write_bytes(b"old")
    res = prod["entry"].execute(
        None, OperationKind.DESTRUCTIVE, target, {"action": "delete"},
    )
    assert res.outcome is Outcome.DENIED
    assert target.exists(), "高风险动作无确认凭证不得产生删除副作用"


# ------------------------------------------------------------ 切换失效 / 恢复重检

def test_switch_invalidates_old_grant(prod: dict):
    """⑩ 模式切换后旧授权失效：代际 / 模式不符核验拒绝，记录转 EXPIRED。"""
    record = _issue_local(prod["grant_tasks"], prod["grant_service"], "book-1")
    assert record.status == "issued"

    # 切换到居家模式：注册表代际递增，旧例外授权经切换服务失效。
    prod["mode_switch"].switch_to(Mode.HOME.value, "rw")

    with pytest.raises(GrantModeMismatchError):
        prod["grant_service"].verify(
            record.grant_id, task_id=record.task_id,
            objects=list(record.objects), action=record.action,
            scope=record.scope, target_drive=record.target_drive,
            target_path=record.target_path, param_digest=record.param_digest,
            preview_digest=record.preview_digest,
            expected_mode=Mode.HOME.value,
            expected_mode_version=str(prod["registry"].current_version()),
        )
    assert prod["grant_service"].get(record.grant_id).status == "expired"


def test_recovery_recheck_wired_and_idempotent(prod: dict):
    """⑫ 崩溃恢复重检服务已接线：启动重检可跑且幂等，不重放副作用。"""
    report_first = prod["recheck"].reconcile_unfinished()
    report_second = prod["recheck"].reconcile_unfinished()
    assert report_first.conclusions() == report_second.conclusions()


def test_audit_failure_blocks_production_write(tmp_path: Path):
    """⑬ 审计三档不可用：生产装配入口写副作用阻断（执行层 fail-closed）。"""
    ctx = AppContext(paths=_paths(tmp_path), signing_store=TestPersistentSigningStore(SigningMaterial.generate()))
    db = ctx.attach_database()
    ctx.attach_grant_service(db)
    ctx.attach_mode_registry(Mode.OFFICE.value, "rw", isolated_test=True)
    audit = ctx.attach_audit_service(_BrokenDB())
    ctx.attach_confirm_service(db)
    entry = ctx.attach_protected_entry(db)

    target = tmp_path / "audit-broken.txt"
    res = entry.execute(None, OperationKind.WRITE, target, {"data": b"x"})
    assert res.outcome is Outcome.DENIED
    assert not target.exists()
    assert audit is not None
    ctx.close()


# ------------------------------------------------------------ 写入口无生产绕过

def test_import_handler_production_fail_closed(prod: dict):
    """⑭ 入库写入口：生产注入可信编排服务即 fail-closed，不在无绑定下执行。"""
    handler = build_import_handler(None, prod["repo"], grant_tasks=prod["grant_tasks"])
    fake_task = type("T", (), {"task_id": "t-import", "params_json": "{}"})()
    with pytest.raises(GrantTaskError, match="可信绑定"):
        handler(fake_task, None)


def test_writer_production_legacy_disabled(prod: dict):
    """⑭ 元数据写编排：生产形态旧当场凭证链关闭，不凭绑定为空回退直写。"""
    writer = LibraryWriter(prod["db"], prod["entry"], prod["grant_service"])
    assert prod["entry"].legacy_chain_allowed is False
    # writer 能力读取入口显式标识，不自行推断隔离形态。
    assert writer._legacy_allowed() is False


def test_production_grant_task_requires_trusted_source(tmp_path: Path):
    """④ 生产形态编排服务缺注册表：登记后确认签发 fail-closed，不落 ISSUED。"""
    ctx = AppContext(paths=_paths(tmp_path), signing_store=TestPersistentSigningStore(SigningMaterial.generate()))
    db = ctx.attach_database()
    ctx.attach_grant_service(db)
    grant_service = ctx.get("grant_service")
    repo = TaskRepository(db)
    prod_tasks = GrantedTaskService(repo, grant_service, isolated_test=False)

    _task, pending = prod_tasks.register_request(
        task_type="meta-edit", name="no-registry", params={"book_id": "b1"},
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=[GrantObject(book_id="b1")], target_drive="local", target_path="b1",
    )
    with pytest.raises(GrantTaskError):
        prod_tasks.confirm_and_enqueue(pending.grant_id)
    assert grant_service.get(pending.grant_id).status != "issued"
    ctx.close()
