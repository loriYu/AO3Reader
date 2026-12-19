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

import pytest

from ncm2.db.database import Database
from ncm2.library import orm
from ncm2.security import (
    Action,
    GrantConsumedError,
    GrantExpiredError,
    GrantIntegrityError,
    GrantInvalidStateError,
    GrantMismatchError,
    GrantObjectLimitError,
    GrantObjectsEmptyError,
    GrantObject,
    GrantRevokedError,
    GrantScopeForbiddenError,
    GrantActionNotAllowedError,
    GrantService,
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
