"""批次 D · D3 受控例外授权服务定向测试（隔离环境，不连真实云盘）。

覆盖设计稿授权模型：状态机、对象 / 动作 / 范围 / 快照绑定、一次性原子消费、
并发拒绝、失效 / 撤销 / 漂移、完整性校验、重启失效。

口径：
- 本批只落地授权记录与占用状态；M5b 执行层要素复核归 D4，M6 重验归 D5，
  审计落库归 D6；下列断言只针对授权服务自身行为；
- T01–T38 仍为实施阶段待执行测试，本文件用例不代表 T 系列已通过；
- 全部使用 tmp_path 隔离库，不写正式库 / 正式资料目录。
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from ncm2.db.database import Database
from ncm2.library import orm
from ncm2.security import (
    Action,
    GrantConsumedError,
    GrantExpiredError,
    GrantIntegrityError,
    GrantInvalidStateError,
    GrantLifecycleNotSupportedError,
    GrantMismatchError,
    GrantObjectLimitError,
    GrantObjectsEmptyError,
    GrantObject,
    GrantRevokedError,
    GrantScopeForbiddenError,
    GrantActionNotAllowedError,
    GrantService,
    GrantUsesInvalidError,
    Mode,
    Scope,
    Source,
)


@pytest.fixture
def service(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = GrantService(db)
    yield svc
    db.close()


def _obj(book_id: str = "b1", object_hash: str = "h1", size: int = 10,
         version: str = "v1", file_id: str = "") -> GrantObject:
    return GrantObject(
        book_id=book_id, file_id=file_id, object_hash=object_hash,
        size=size, version_snapshot=version,
    )


def _issue(
    svc: GrantService,
    *,
    mode: Mode | str = Mode.OFFICE,
    action: Action | str = Action.CLOUD_UPLOAD,
    scope: Scope | str = Scope.SELECTED,
    source: Source | str = Source.EXCEPTION,
    objects: list[GrantObject] | None = None,
    task_id: str = "task-1",
    target_drive: str = "cloud",
    target_path: str = "/upload",
    params: dict | None = None,
    expires_at: datetime | None = None,
) -> object:
    objs = objects or [_obj()]
    rec = svc.submit_request(
        mode=mode, action=action, scope=scope, source=source, objects=objs,
        task_id=task_id, target_drive=target_drive, target_path=target_path,
        params=params, expires_at=expires_at,
    )
    rec = svc.finalize_preview(rec.grant_id, objects=objs, params=params,
                               snapshot_json='{"version":1}')
    return svc.confirm(rec.grant_id)


def _verify_kwargs(rec, **overrides) -> dict:
    kwargs = dict(
        task_id=rec.task_id,
        objects=list(rec.objects),
        action=rec.action,
        scope=rec.scope,
        target_drive=rec.target_drive,
        target_path=rec.target_path,
        param_digest=rec.param_digest,
        preview_digest=rec.preview_digest,
    )
    kwargs.update(overrides)
    return kwargs


# ======================================================================
# 状态机与正常一次性占用
# ======================================================================

def test_request_to_issued_flow_binds_objects_and_digests(service):
    """REQUESTED → PENDING_CONFIRM → ISSUED；对象明细与摘要落库。"""
    objs = [_obj("b1", "h1", 10, "v1"), _obj("b2", "h2", 20, "v2")]
    req = service.submit_request(
        mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED,
        source=Source.EXCEPTION, objects=objs, task_id="task-1",
        target_drive="cloud", target_path="/upload", params={"k": 1},
    )
    assert req.status == orm.GRANT_STATUS_REQUESTED
    assert len(req.objects) == 2

    pending = service.finalize_preview(req.grant_id, objects=objs, params={"k": 1})
    assert pending.status == orm.GRANT_STATUS_PENDING_CONFIRM
    assert pending.preview_digest
    assert pending.param_digest

    issued = service.confirm(pending.grant_id)
    assert issued.status == orm.GRANT_STATUS_ISSUED
    assert issued.uses_remaining == 1
    assert issued.issued_at is not None
    assert issued.confirmed_at is not None


def test_consume_once_sets_consumed_terminal(service):
    """占用后 CONSUMED、uses_remaining=0、写 consumed_at；无 EXECUTED 态。"""
    rec = _issue(service)
    consumed = service.consume(rec.grant_id, **_verify_kwargs(rec))
    assert consumed.status == orm.GRANT_STATUS_CONSUMED
    assert consumed.uses_remaining == 0
    assert consumed.consumed_at is not None
    assert consumed.status != "executed"
    assert orm.GRANT_STATUS_CONSUMED in orm.GRANT_TERMINAL_STATUSES


def test_second_consume_after_consumed_rejected(service):
    """CONSUMED 永久终态：第二次占用拒绝，状态不被改写。"""
    rec = _issue(service)
    service.consume(rec.grant_id, **_verify_kwargs(rec))
    with pytest.raises(GrantConsumedError):
        service.consume(rec.grant_id, **_verify_kwargs(rec))
    again = service.get(rec.grant_id)
    assert again.status == orm.GRANT_STATUS_CONSUMED
    assert again.uses_remaining == 0


def test_verify_before_consume_passes(service):
    """未占用 ISSUED 授权核验通过（只读，不占用）。"""
    rec = _issue(service)
    verified = service.verify(rec.grant_id, **_verify_kwargs(rec))
    assert verified.status == orm.GRANT_STATUS_ISSUED
    assert verified.uses_remaining == 1


def test_verify_rejects_non_issued_state(service):
    """REQUESTED / PENDING_CONFIRM 未签发，不可执行核验。"""
    objs = [_obj()]
    req = service.submit_request(
        mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE,
        source=Source.EXCEPTION, objects=objs, task_id="t",
    )
    with pytest.raises(GrantInvalidStateError):
        service.verify(req.grant_id, **_verify_kwargs(req))

    pending = service.finalize_preview(req.grant_id, objects=objs)
    with pytest.raises(GrantInvalidStateError):
        service.verify(pending.grant_id, **_verify_kwargs(pending))


# ======================================================================
# 例外硬约束（服务层签发前校验，§4.1）
# ======================================================================

def test_office_exception_all_scope_rejected(service):
    """OFFICE 例外禁止 ALL 范围（T30 服务层兜底）。"""
    with pytest.raises(GrantScopeForbiddenError):
        service.submit_request(
            mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.ALL,
            source=Source.EXCEPTION, objects=[_obj()], task_id="t",
        )


@pytest.mark.parametrize("action", [
    Action.CLOUD_MOVE, Action.CLOUD_DOWNLOAD, Action.DOWNLOAD_BAIDU,
    Action.CLOUD_SYNC, Action.CLOUD_DELETE,
])
def test_office_exception_non_upload_action_rejected(service, action):
    """第一版例外白名单仅 CLOUD_UPLOAD。"""
    with pytest.raises(GrantActionNotAllowedError):
        service.submit_request(
            mode=Mode.OFFICE, action=action, scope=Scope.SELECTED,
            source=Source.EXCEPTION, objects=[_obj()], task_id="t",
        )


def test_office_exception_selected_over_limit_rejected(service):
    """SELECTED 超出对象上限（默认 20）拒绝签发（T31）。"""
    objs = [_obj(f"b{i}") for i in range(21)]
    with pytest.raises(GrantObjectLimitError):
        service.submit_request(
            mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED,
            source=Source.EXCEPTION, objects=objs, task_id="t",
        )


def test_exception_objects_empty_rejected(service):
    """SINGLE / SELECTED 明细必须非空。"""
    with pytest.raises(GrantObjectsEmptyError):
        service.submit_request(
            mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED,
            source=Source.EXCEPTION, objects=[], task_id="t",
        )


def test_single_scope_requires_exactly_one_object(service):
    """SINGLE 范围绑定 2 个对象拒绝。"""
    with pytest.raises(GrantScopeForbiddenError):
        service.submit_request(
            mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE,
            source=Source.EXCEPTION, objects=[_obj("b1"), _obj("b2")], task_id="t",
        )


def test_single_scope_one_object_ok(service):
    """SINGLE + 1 对象可走完整签发链路。"""
    rec = _issue(service, scope=Scope.SINGLE, objects=[_obj()])
    assert rec.status == orm.GRANT_STATUS_ISSUED
    assert len(rec.objects) == 1


# ======================================================================
# 绑定要素核验（§7.2）：任一不符即 MISMATCH / 拒绝
# ======================================================================

def test_verify_object_set_mismatch_rejected(service):
    rec = _issue(service)
    other = [_obj("b-other")]
    with pytest.raises(GrantMismatchError):
        service.verify(rec.grant_id, **_verify_kwargs(rec, objects=other))


def test_verify_object_hash_mismatch_rejected(service):
    rec = _issue(service)
    tampered = [_obj(object_hash="tampered")]
    with pytest.raises(GrantMismatchError):
        service.verify(rec.grant_id, **_verify_kwargs(rec, objects=tampered))


def test_verify_object_version_mismatch_rejected(service):
    rec = _issue(service)
    changed = [_obj(version="v99")]
    with pytest.raises(GrantMismatchError):
        service.verify(rec.grant_id, **_verify_kwargs(rec, objects=changed))


def test_verify_action_mismatch_rejected(service):
    rec = _issue(service)
    with pytest.raises(GrantMismatchError):
        service.verify(rec.grant_id, **_verify_kwargs(rec, action=Action.CLOUD_DELETE))


def test_verify_scope_mismatch_rejected(service):
    rec = _issue(service)
    with pytest.raises(GrantMismatchError):
        service.verify(rec.grant_id, **_verify_kwargs(rec, scope=Scope.SINGLE))


def test_verify_target_drive_mismatch_rejected(service):
    rec = _issue(service)
    with pytest.raises(GrantMismatchError):
        service.verify(rec.grant_id, **_verify_kwargs(rec, target_drive="other-cloud"))


def test_verify_target_path_mismatch_rejected(service):
    rec = _issue(service)
    with pytest.raises(GrantMismatchError):
        service.verify(rec.grant_id, **_verify_kwargs(rec, target_path="/other/path"))


def test_verify_param_digest_mismatch_rejected(service):
    rec = _issue(service, params={"k": 1})
    with pytest.raises(GrantMismatchError):
        service.verify(rec.grant_id, **_verify_kwargs(rec, param_digest="deadbeef"))


def test_verify_preview_digest_mismatch_rejected(service):
    rec = _issue(service)
    with pytest.raises(GrantMismatchError):
        service.verify(rec.grant_id, **_verify_kwargs(rec, preview_digest="deadbeef"))


def test_verify_task_id_mismatch_rejected(service):
    """授权不跨任务复用。"""
    rec = _issue(service)
    with pytest.raises(GrantMismatchError):
        service.verify(rec.grant_id, **_verify_kwargs(rec, task_id="other-task"))


# ======================================================================
# 失效 / 撤销 / 漂移 / 拒绝
# ======================================================================

def test_expired_grant_rejected(service):
    past = datetime.now(timezone.utc) - timedelta(seconds=1)
    rec = _issue(service, expires_at=past)
    with pytest.raises(GrantExpiredError):
        service.verify(rec.grant_id, **_verify_kwargs(rec))
    # 显式失效动作可把授权落为 EXPIRED 终态。
    service.expire(rec.grant_id, "超过有效期")
    assert service.get(rec.grant_id).status == orm.GRANT_STATUS_EXPIRED


def test_revoked_grant_rejected(service):
    rec = _issue(service)
    service.revoke(rec.grant_id, "用户撤销")
    with pytest.raises(GrantRevokedError):
        service.verify(rec.grant_id, **_verify_kwargs(rec))
    assert service.get(rec.grant_id).status == orm.GRANT_STATUS_REVOKED


def test_terminal_grant_cannot_be_rewritten(service):
    """终态授权不可再转换。"""
    rec = _issue(service)
    service.revoke(rec.grant_id, "撤销")
    with pytest.raises(GrantInvalidStateError):
        service.revoke(rec.grant_id, "再次撤销")
    with pytest.raises(GrantInvalidStateError):
        service.mark_mismatch(rec.grant_id, "漂移")


def test_mismatch_terminal_blocks_verify(service):
    rec = _issue(service)
    service.mark_mismatch(rec.grant_id, "对象哈希漂移")
    with pytest.raises(GrantMismatchError):
        service.verify(rec.grant_id, **_verify_kwargs(rec))


def test_reject_is_terminal(service):
    rec = _issue(service)
    service.reject(rec.grant_id, "核验不通过")
    with pytest.raises(GrantInvalidStateError):
        service.confirm(rec.grant_id)


# ======================================================================
# 完整性校验
# ======================================================================

def test_tampered_record_blocked_by_integrity_tag(service):
    """直接改库对象明细后，完整性摘要不符即拒绝（防进程内重构造 / 篡改）。"""
    from sqlalchemy import select

    rec = _issue(service)
    with service._db.session() as s:
        row = s.scalars(
            select(orm.AuthGrantObjectRow)
            .where(orm.AuthGrantObjectRow.grant_id == rec.grant_id)
        ).first()
        row.object_hash = "hacked"
    with pytest.raises(GrantIntegrityError):
        service.verify(rec.grant_id, **_verify_kwargs(rec))


def test_cross_service_integrity_rejected(tmp_path: Path):
    """另一签发器（不同 secret / issuer_ref）不可核验本服务签发的授权。"""
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc_a = GrantService(db)
    rec = _issue(svc_a)
    svc_b = GrantService(db)  # 独立 secret / issuer_ref
    with pytest.raises(GrantIntegrityError):
        svc_b.verify(rec.grant_id, **_verify_kwargs(rec))
    db.close()


# ======================================================================
# 重启恢复（§5.6.1 / §7.4）
# ======================================================================

def test_recover_after_restart_expires_unconsumed(service):
    """未消费 ISSUED / PENDING_CONFIRM 重启后转 EXPIRED；已 CONSUMED 保持终态。"""
    issued = _issue(service)
    consumed = _issue(service, objects=[_obj("b9")])
    service.consume(consumed.grant_id, **_verify_kwargs(consumed))

    objs = [_obj("b8")]
    pending = service.submit_request(
        mode=Mode.HOME, action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED,
        source=Source.DEFAULT, objects=objs, task_id="t",
    )
    pending = service.finalize_preview(pending.grant_id, objects=objs)

    expired = service.recover_after_restart()
    assert expired == 2
    assert service.get(issued.grant_id).status == orm.GRANT_STATUS_EXPIRED
    assert service.get(pending.grant_id).status == orm.GRANT_STATUS_EXPIRED
    assert service.get(consumed.grant_id).status == orm.GRANT_STATUS_CONSUMED


def test_restart_expired_grant_cannot_be_consumed(service):
    rec = _issue(service)
    service.recover_after_restart()
    with pytest.raises(GrantExpiredError):
        service.consume(rec.grant_id, **_verify_kwargs(rec))


def test_consumed_grant_not_reused_after_restart(service):
    rec = _issue(service)
    service.consume(rec.grant_id, **_verify_kwargs(rec))
    service.recover_after_restart()
    again = service.get(rec.grant_id)
    assert again.status == orm.GRANT_STATUS_CONSUMED
    with pytest.raises(GrantConsumedError):
        service.consume(rec.grant_id, **_verify_kwargs(rec))


# ======================================================================
# 并发重复消费
# ======================================================================

def test_concurrent_consume_at_most_one_success(service):
    """并发第二次消费拒绝；至多一个占用成功。"""
    rec = _issue(service)
    kwargs = _verify_kwargs(rec)
    results: list[bool] = []
    errors: list[Exception] = []
    barrier = threading.Barrier(2)

    def worker():
        barrier.wait()
        try:
            service.consume(rec.grant_id, **kwargs)
            results.append(True)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start(); t2.start(); t1.join(); t2.join()

    assert len(results) == 1
    assert len(errors) == 1
    assert isinstance(errors[0], GrantConsumedError)
    assert service.get(rec.grant_id).status == orm.GRANT_STATUS_CONSUMED


# ======================================================================
# 状态分离：授权侧无成功态
# ======================================================================

def test_grant_state_has_no_executed_status(service):
    """授权状态集合不含 EXECUTED；占用成功不记授权侧成功。"""
    rec = _issue(service)
    service.consume(rec.grant_id, **_verify_kwargs(rec))
    assert "executed" not in orm.GRANT_TERMINAL_STATUSES
    assert service.get(rec.grant_id).status != "executed"


# ======================================================================
# HOME 常规通道
# ======================================================================

def test_home_default_upload_request_ok(service):
    """HOME 常规批量上传请求可走完签发链路（D3 仅授权模型，不接执行层）。"""
    objs = [_obj("b1"), _obj("b2")]
    rec = service.submit_request(
        mode=Mode.HOME, action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED,
        source=Source.DEFAULT, objects=objs, task_id="t",
    )
    rec = service.finalize_preview(rec.grant_id, objects=objs)
    rec = service.confirm(rec.grant_id)
    assert rec.status == orm.GRANT_STATUS_ISSUED


def test_home_all_scope_does_not_require_objects(service):
    """HOME 常规 ALL 范围不展开对象明细，不强制非空。"""
    rec = service.submit_request(
        mode=Mode.HOME, action=Action.CLOUD_UPLOAD, scope=Scope.ALL,
        source=Source.DEFAULT, objects=[], task_id="t",
    )
    assert rec.status == orm.GRANT_STATUS_REQUESTED


def test_preview_digest_changes_when_objects_change(service):
    """预览固化时对象集合变化，预览摘要随之刷新（不在确认时沿用旧预览）。"""
    objs = [_obj("b1")]
    req = service.submit_request(
        mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE,
        source=Source.EXCEPTION, objects=objs, task_id="t",
    )
    p1 = service.finalize_preview(req.grant_id, objects=objs)
    p2 = service.finalize_preview(req.grant_id, objects=[_obj("b2")])
    assert p1.preview_digest != p2.preview_digest


# ======================================================================
# P0-1：生命周期 / 允许次数硬约束（写入前拒绝，不留伪支持）
# ======================================================================

@pytest.mark.parametrize("lifecycle", ["task", "ttl", "TASK", "TTL", "once-ish", None, ""])
def test_exception_non_once_lifecycle_rejected(service, lifecycle):
    """OFFICE 例外仅 ONCE；其他生命周期写入前拒绝。"""
    with pytest.raises(GrantLifecycleNotSupportedError):
        service.submit_request(
            mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE,
            source=Source.EXCEPTION, objects=[_obj()], task_id="t",
            lifecycle=lifecycle,
        )
    assert service.list_grants() == []


@pytest.mark.parametrize("max_uses", [0, -1, 2, 3, 1.5, True, False])
def test_exception_invalid_max_uses_rejected(service, max_uses):
    """次数 0 / 负数 / 多次 / 非整数 / 布尔均写入前拒绝。"""
    with pytest.raises(GrantUsesInvalidError):
        service.submit_request(
            mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE,
            source=Source.EXCEPTION, objects=[_obj()], task_id="t",
            max_uses=max_uses,
        )
    assert service.list_grants() == []


def test_home_default_channel_rejects_non_once_and_multi_use(service):
    """HOME 常规通道本批同样只支持单次；非 ONCE / 多次不留伪支持。"""
    with pytest.raises(GrantLifecycleNotSupportedError):
        service.submit_request(
            mode=Mode.HOME, action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED,
            source=Source.DEFAULT, objects=[_obj("b1"), _obj("b2")], task_id="t",
            lifecycle="ttl",
        )
    with pytest.raises(GrantUsesInvalidError):
        service.submit_request(
            mode=Mode.HOME, action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED,
            source=Source.DEFAULT, objects=[_obj("b1"), _obj("b2")], task_id="t",
            max_uses=2,
        )
    assert service.list_grants() == []


def test_once_single_use_normal_request_ok(service):
    """正向：ONCE + max_uses=1 可正常登记。"""
    rec = service.submit_request(
        mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE,
        source=Source.EXCEPTION, objects=[_obj()], task_id="t",
        lifecycle="once", max_uses=1,
    )
    assert rec.lifecycle == "once"
    assert rec.max_uses == 1
    assert rec.uses_remaining == 1


# ======================================================================
# P0-2：数据库级原子消费（条件更新 + 影响行数，跨实例竞争至多一个成功）
# ======================================================================

def test_two_independent_services_compete_at_most_one(tmp_path: Path):
    """两个独立 GrantService 实例（独立 RLock / 独立内存状态）消费同一授权，至多一个成功。

    同一隔离 Database 注入两个 Service 实例（共享 secret / issuer_ref），各自持有
    独立进程内锁；先由一个实例占用成功，再由另一独立实例消费必须被拒。
    并发线程竞争由 test_concurrent_consume_at_most_one_success 覆盖，本用例验证
    跨实例视图下的占用唯一性与最终库状态；跨签发器复用由
    test_cross_service_integrity_rejected 覆盖。
    """
    path = tmp_path / "ncm2.db"
    db_a = Database(path)
    db_a.create_all()
    svc_a = GrantService(db_a)
    rec = _issue(svc_a)

    # 独立 Service 实例、独立 RLock，与 svc_a 共享同一服务身份。
    svc_b = GrantService(db_a, secret=svc_a._secret, issuer_ref=svc_a.issuer_id)

    kwargs = _verify_kwargs(rec)
    # 第一个实例占用成功。
    svc_a.consume(rec.grant_id, **kwargs)
    # 第二个独立实例再次消费必须拒绝（已占用 / 并发竞争）。
    with pytest.raises(GrantConsumedError):
        svc_b.consume(rec.grant_id, **kwargs)

    final = svc_a.get(rec.grant_id)
    assert final.status == orm.GRANT_STATUS_CONSUMED
    assert final.uses_remaining == 0
    assert final.consumed_at is not None
    db_a.close()


def test_two_independent_services_true_concurrent_consume(tmp_path: Path):
    """两个独立 GrantService 实例，Barrier 同步真正并发消费同一授权。

    与 ``test_two_independent_services_compete_at_most_one``（顺序调用）不同，本用例：
    - 同一隔离 SQLite 文件、同一隔离 ``Database`` 入口；
    - 两个 ``GrantService`` 实例共享同一 secret / issuer_ref（完整性身份一致），
      各自持有独立进程内 ``RLock`` 与独立内存状态；每次 ``consume`` 取用独立
      ``Session``（数据库条件更新 + 影响行数保证至多一个成功）；
    - Barrier(2) 同步两线程，同时执行同一 grant_id 的 ``consume``；
    - 断言恰好一个成功、另一个明确拒绝；非预期异常（含 SQLite ``OperationalError``）
      单独归类，不被捕获后统一算作授权消费失败。

    终态：库内仅一条授权记录，状态 CONSUMED、``uses_remaining=0``、``consumed_at`` 非空。

    边界（设计 / 实现限制）：当前 ``Database`` 为 NullPool + WAL，既有 B5 调度线程与
    主线程并发会话是历史脆弱点；同进程内再开第二个独立 ``Database`` engine 指向同一
    文件会在全量叠加时触发既有底层连接 abort（见补证报告 P0-2 边界）。因此本用例
    以共享隔离库、双 Service 实例 + 独立会话实现；跨独立引擎 / 跨进程竞争归后续
    数据库层专题，本轮【未验证】。
    """
    path = tmp_path / "ncm2.db"
    db = Database(path)
    db.create_all()
    svc_a = GrantService(db)
    svc_b = GrantService(db, secret=svc_a._secret, issuer_ref=svc_a.issuer_id)

    rec = _issue(svc_a)
    kwargs = _verify_kwargs(rec)

    barrier = threading.Barrier(2)
    success: list[object] = []
    denied: list[Exception] = []
    unexpected: list[Exception] = []

    def worker(svc: GrantService) -> None:
        try:
            barrier.wait()
            svc.consume(rec.grant_id, **kwargs)
            success.append(svc)
        except GrantConsumedError as exc:
            # 预期内：授权已被另一实例占用 / 并发竞争失败。
            denied.append(exc)
        except Exception as exc:  # noqa: BLE001 —— 非预期异常单独归类，禁止吞掉后算拒绝
            unexpected.append(exc)

    t1 = threading.Thread(target=worker, args=(svc_a,))
    t2 = threading.Thread(target=worker, args=(svc_b,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    # 回收并发线程可能残留的底层 DBAPI 连接对象，避免延迟到后续 B5 调度线程踩踏。
    import gc
    gc.collect()

    # 不得把 SQLite 锁竞争异常 / 屏障异常当作正常授权拒绝。
    assert not unexpected, [repr(e) for e in unexpected]
    assert len(success) == 1, f"成功数应为 1，实际 {len(success)}"
    assert len(denied) == 1, f"拒绝数应为 1，实际 {len(denied)}"
    assert isinstance(denied[0], GrantConsumedError)

    final = svc_a.get(rec.grant_id)
    assert final.status == orm.GRANT_STATUS_CONSUMED
    assert final.uses_remaining == 0
    assert final.consumed_at is not None
    # 库内授权记录唯一，无半消费 / 重复占用痕迹。
    assert len(svc_a.list_grants()) == 1
    db.close()


def test_consume_final_db_state_unique_and_correct(service):
    """竞争结束后数据库最终状态唯一且正确：CONSUMED / 0 次 / 占用时间非空。"""
    rec = _issue(service)
    service.consume(rec.grant_id, **_verify_kwargs(rec))
    final = service.get(rec.grant_id)
    assert final.status == orm.GRANT_STATUS_CONSUMED
    assert final.uses_remaining == 0
    assert final.max_uses == 1
    assert final.consumed_at is not None
    # 已消费记录不可再被任一通道占用
    with pytest.raises(GrantConsumedError):
        service.consume(rec.grant_id, **_verify_kwargs(rec))


def test_bindings_mismatch_does_not_toggle_consumer(service):
    """绑定核验不通过不触发占用：授权保持 ISSUED，未被置 CONSUMED。"""
    rec = _issue(service)
    with pytest.raises(GrantMismatchError):
        service.consume(rec.grant_id, **_verify_kwargs(rec, objects=[_obj("b-other")]))
    untouched = service.get(rec.grant_id)
    assert untouched.status == orm.GRANT_STATUS_ISSUED
    assert untouched.uses_remaining == 1
    assert untouched.consumed_at is None


# ======================================================================
# P0-3：完整性字段篡改负向测试（A/B 类字段纳入 HMAC 载荷）
# ======================================================================

def _tamper_row(service: GrantService, grant_id: str, **fields: Any) -> None:
    with service._db.session() as s:
        row = s.get(orm.AuthGrantRow, grant_id)
        for key, value in fields.items():
            setattr(row, key, value)


@pytest.mark.parametrize("field,value", [
    ("expires_at", datetime(2999, 1, 1, tzinfo=timezone.utc)),   # 延长有效期
    ("uses_remaining", 2),                                       # 次数被恢复 / 放大
    ("snapshot_json", '{"version":999}'),                        # 快照包被改
    ("preview_digest", "deadbeef" * 8),                           # 预览摘要被改
    ("param_digest", "cafebeef" * 8),                             # 参数摘要被改
    ("status", "revoked"),                                        # 受控状态被回退
    ("issued_at", datetime(2000, 1, 1, tzinfo=timezone.utc)),    # 签发时间被改
    ("consumed_at", datetime(2020, 1, 1, tzinfo=timezone.utc)),  # 占用时间被补写
])
def test_protected_field_tampered_rejected(service, field, value):
    """A/B 类受保护字段被直接改库后，完整性校验拒绝。"""
    rec = _issue(service)
    _tamper_row(service, rec.grant_id, **{field: value})
    with pytest.raises(GrantIntegrityError):
        service.verify(rec.grant_id, **_verify_kwargs(rec))


def test_object_set_removed_blocked_by_integrity(service):
    """对象明细集合被删除一项，对象摘要不符 → 完整性拒绝。"""
    rec = _issue(service)
    with service._db.session() as s:
        row = s.scalars(
            select(orm.AuthGrantObjectRow)
            .where(orm.AuthGrantObjectRow.grant_id == rec.grant_id)
        ).first()
        s.delete(row)
    with pytest.raises(GrantIntegrityError):
        service.verify(rec.grant_id, **_verify_kwargs(rec))


def test_expires_at_not_extendable_after_issue(service):
    """签发后普通调用方不得延长有效期：篡改 expires_at 先被完整性拒绝。"""
    rec = _issue(service)
    far_future = datetime(2999, 1, 1, tzinfo=timezone.utc)
    _tamper_row(service, rec.grant_id, expires_at=far_future)
    with pytest.raises(GrantIntegrityError):
        service.verify(rec.grant_id, **_verify_kwargs(rec))


def test_uses_remaining_not_restorable(service):
    """占用次数不能经普通更新恢复：已消费记录 uses_remaining 被改回后拒绝。"""
    rec = _issue(service)
    service.consume(rec.grant_id, **_verify_kwargs(rec))
    _tamper_row(service, rec.grant_id, uses_remaining=1)
    with pytest.raises(GrantIntegrityError):
        service.verify(rec.grant_id, **_verify_kwargs(rec))


# ======================================================================
# P0-4：重启恢复状态矩阵（未消费一次性授权一律失效，终态保持）
# ======================================================================

def _seed_status(service: GrantService, status: str) -> str:
    """造一条指定授权状态的记录，返回 grant_id。"""
    objs = [_obj(f"b-{status}")]
    if status == orm.GRANT_STATUS_REQUESTED:
        rec = service.submit_request(
            mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE,
            source=Source.EXCEPTION, objects=objs, task_id="t",
        )
        return rec.grant_id
    if status == orm.GRANT_STATUS_PENDING_CONFIRM:
        rec = service.submit_request(
            mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE,
            source=Source.EXCEPTION, objects=objs, task_id="t",
        )
        rec = service.finalize_preview(rec.grant_id, objects=objs)
        return rec.grant_id

    rec = _issue(service, objects=objs)
    if status == orm.GRANT_STATUS_ISSUED:
        return rec.grant_id
    if status == orm.GRANT_STATUS_CONSUMED:
        service.consume(rec.grant_id, **_verify_kwargs(rec))
        return rec.grant_id
    if status == orm.GRANT_STATUS_REJECTED:
        service.reject(rec.grant_id, "核验不通过")
        return rec.grant_id
    if status == orm.GRANT_STATUS_REVOKED:
        service.revoke(rec.grant_id, "用户撤销")
        return rec.grant_id
    if status == orm.GRANT_STATUS_EXPIRED:
        service.expire(rec.grant_id, "超过有效期")
        return rec.grant_id
    if status == orm.GRANT_STATUS_MISMATCH:
        service.mark_mismatch(rec.grant_id, "快照漂移")
        return rec.grant_id
    raise AssertionError(f"未知状态: {status}")


def test_recover_matrix_invalidates_unconsumed_keeps_terminal(service):
    """八状态重启矩阵：未消费三态转 EXPIRED；五个终态保持不变。"""
    all_statuses = [
        orm.GRANT_STATUS_REQUESTED,
        orm.GRANT_STATUS_PENDING_CONFIRM,
        orm.GRANT_STATUS_ISSUED,
        orm.GRANT_STATUS_CONSUMED,
        orm.GRANT_STATUS_REJECTED,
        orm.GRANT_STATUS_REVOKED,
        orm.GRANT_STATUS_EXPIRED,
        orm.GRANT_STATUS_MISMATCH,
    ]
    ids = {st: _seed_status(service, st) for st in all_statuses}

    invalidated = service.recover_after_restart()
    # REQUESTED / PENDING_CONFIRM / ISSUED 共 3 条转失效
    assert invalidated == 3

    expected = {
        orm.GRANT_STATUS_REQUESTED: orm.GRANT_STATUS_EXPIRED,
        orm.GRANT_STATUS_PENDING_CONFIRM: orm.GRANT_STATUS_EXPIRED,
        orm.GRANT_STATUS_ISSUED: orm.GRANT_STATUS_EXPIRED,
        orm.GRANT_STATUS_CONSUMED: orm.GRANT_STATUS_CONSUMED,
        orm.GRANT_STATUS_REJECTED: orm.GRANT_STATUS_REJECTED,
        orm.GRANT_STATUS_REVOKED: orm.GRANT_STATUS_REVOKED,
        orm.GRANT_STATUS_EXPIRED: orm.GRANT_STATUS_EXPIRED,
        orm.GRANT_STATUS_MISMATCH: orm.GRANT_STATUS_MISMATCH,
    }
    for before, after in expected.items():
        assert service.get(ids[before]).status == after, f"{before} 重启后状态不符"


def test_recovered_unconsumed_grants_not_executable(service):
    """重启失效后的旧授权不可再被核验 / 占用，不恢复为可执行状态。"""
    issued = _issue(service)
    pending = service.submit_request(
        mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE,
        source=Source.EXCEPTION, objects=[_obj("bx")], task_id="t",
    )
    service.finalize_preview(pending.grant_id, objects=[_obj("bx")])

    service.recover_after_restart()

    with pytest.raises(GrantExpiredError):
        service.verify(issued.grant_id, **_verify_kwargs(issued))
    with pytest.raises(GrantExpiredError):
        service.consume(issued.grant_id, **_verify_kwargs(issued))
    # 旧请求 / 预览不得再被确认签发
    with pytest.raises(GrantInvalidStateError):
        service.confirm(pending.grant_id)


# ======================================================================
# D3.1d · OI-1：未知枚举要素负向（写入前拒绝，不留可用记录）
# ======================================================================

@pytest.mark.parametrize("field,bad_value", [
    ("mode", "not_a_mode"),
    ("action", "not_an_action"),
    ("scope", "not_a_scope"),
    ("source", "not_a_source"),
])
def test_unknown_enum_rejected_before_write(service, field, bad_value):
    """未知 mode/action/scope/source 写入前抛授权错误，不落任何可用授权记录。"""
    kwargs = dict(
        mode=Mode.HOME, action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED,
        source=Source.DEFAULT, objects=[_obj("b1")], task_id="t",
    )
    kwargs[field] = bad_value
    with pytest.raises(GrantInvalidStateError):
        service.submit_request(**kwargs)
    # 校验发生在数据库 Session 打开之前：库内无任何授权记录。
    assert service.list_grants() == []


# ======================================================================
# D3.1d · OI-2：confirm 完整性负向（篡改后直接确认，拒绝签发，不置 ISSUED）
# ======================================================================

def test_confirm_rejects_tampered_pending_before_issue(service):
    """受保护字段被改后，直接 confirm 应被完整性校验拒绝；状态保持 PENDING_CONFIRM。

    不走 verify() 代替：篡改后直接调用 confirm()，确认前先做完整性校验，
    不一致时不得签发 ISSUED，库内状态不得被推进。
    """
    objs = [_obj()]
    req = service.submit_request(
        mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE,
        source=Source.EXCEPTION, objects=objs, task_id="t",
    )
    pending = service.finalize_preview(req.grant_id, objects=objs)
    assert pending.status == orm.GRANT_STATUS_PENDING_CONFIRM

    # 隔离库内直接篡改受保护绑定字段（不经 verify 路径）。
    _tamper_row(service, pending.grant_id, target_path="/tampered-path")

    with pytest.raises(GrantIntegrityError):
        service.confirm(pending.grant_id)

    after = service.get(pending.grant_id)
    assert after.status == orm.GRANT_STATUS_PENDING_CONFIRM
    assert after.status != orm.GRANT_STATUS_ISSUED


# ======================================================================
# D3.1d · OI-3：A 类载荷字段参数化篡改（mode/source/target_path/task_id/max_uses）
# ======================================================================

@pytest.mark.parametrize("column,bad_value", [
    ("mode_snapshot", "home"),      # mode 字段
    ("source", "confirmed"),         # source 字段
    ("target_path", "/other/path"),  # target_path 字段
    ("task_id", "other-task"),       # task_id 字段
    ("max_uses", 5),                 # max_uses 字段
])
def test_a_class_field_tampered_rejected(service, column, bad_value):
    """尚未单独覆盖的 A 类载荷字段被直接改库后，完整性校验拒绝。"""
    rec = _issue(service)
    _tamper_row(service, rec.grant_id, **{column: bad_value})
    with pytest.raises(GrantIntegrityError):
        service.verify(rec.grant_id, **_verify_kwargs(rec))


