"""批次 D · D3.1c 授权服务启动恢复接线装配路径测试。

复核缺口：D3.1b 核查确认生产启动链未实例化 ``GrantService``、未调用
``recover_after_restart()``。本批接通：数据库装配后先实例化授权服务并完成
重启失效，恢复成功后再挂受控槽位、开放授权入口；恢复失败失败关闭。

口径：
- 走完整 ``create_application()`` / ``Ncm2Application`` 装配链，不直接调用
  ``recover_after_restart()`` 代替装配路径；
- 授权侧恢复与 M6 ``TaskRecovery`` 职责分离；本批不接入 M5b/M6 执行层授权
  复核（归 D4/D5），不连真实云盘；
- 全部使用 ``tmp_path`` 隔离库，不写正式库 / 正式资料目录；
- T01–T38 仍为待实施测试，本文件用例不代表 T 系列已通过。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _obj(book_id: str = "b1"):
    from ncm2.security import GrantObject
    return GrantObject(book_id=book_id, object_hash="h1", size=10, version_snapshot="v1")


def _issue(svc: Any, book_id: str, task_id: str) -> Any:
    """同一服务实例内签发一条 ISSUED 授权。"""
    from ncm2.security import Action, Mode, Scope, Source
    objs = [_obj(book_id)]
    rec = svc.submit_request(
        mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED,
        source=Source.EXCEPTION, objects=objs, task_id=task_id,
        target_drive="cloud", target_path="/upload", params={"k": 1},
    )
    rec = svc.finalize_preview(rec.grant_id, objects=objs, params={"k": 1},
                                snapshot_json='{"version":1}')
    return svc.confirm(rec.grant_id)


def _consume(svc: Any, rec: Any) -> None:
    svc.consume(
        rec.grant_id, task_id=rec.task_id, objects=list(rec.objects),
        action=rec.action, scope=rec.scope, target_drive=rec.target_drive,
        target_path=rec.target_path, param_digest=rec.param_digest,
        preview_digest=rec.preview_digest,
    )


def _seed_grants(db_path: Path) -> tuple[str, str]:
    """前置实例：落一条 ISSUED、一条 CONSUMED 授权后关闭连接。"""
    from ncm2.db.database import Database
    from ncm2.security import GrantService
    db = Database(db_path)
    db.create_all()
    svc = GrantService(db)
    issued = _issue(svc, "b1", "task-issued")
    consumed = _issue(svc, "b2", "task-consumed")
    _consume(svc, consumed)
    db.close()
    return issued.grant_id, consumed.grant_id


def test_full_assembly_expires_unconsumed_and_keeps_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """完整装配路径：ISSUED 重启失效转 EXPIRED；CONSUMED 终态保持。"""
    from ncm2.library import orm
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")
    db_path = tmp_path / "Database" / "ncm2.db"
    issued_id, consumed_id = _seed_grants(db_path)

    from main import create_application

    app = create_application([])
    try:
        svc = app.context.get("grant_service")
        assert svc is not None  # 恢复成功后槽位才开放

        issued = svc.get(issued_id)
        assert issued.status == orm.GRANT_STATUS_EXPIRED
        assert issued.uses_remaining == 0

        consumed = svc.get(consumed_id)
        assert consumed.status == orm.GRANT_STATUS_CONSUMED
        assert consumed.uses_remaining == 0
        assert consumed.consumed_at is not None
    finally:
        app.close()


def test_grant_slot_not_published_before_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """恢复动作完成前槽位不可取用；recover 成功后才挂载到受控槽位。"""
    from ncm2.context import AppContext
    from ncm2.security import GrantService
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")
    ctx = AppContext(isolated_test=True)
    try:
        db = ctx.attach_database()
        state: dict[str, bool] = {}
        original_recover = GrantService.recover_after_restart

        def spy_recover(self, *, now=None) -> int:
            # recover 执行期间：attach 尚未发生，槽位为空。
            state["during_recovery_slot"] = ctx.get("grant_service") is None
            return original_recover(self, now=now)

        monkeypatch.setattr(GrantService, "recover_after_restart", spy_recover)
        state["before_slot"] = ctx.get("grant_service") is None
        ctx.attach_grant_service(db)
        state["after_slot"] = ctx.get("grant_service") is not None
    finally:
        ctx.close()

    assert state["before_slot"] is True
    assert state["during_recovery_slot"] is True
    assert state["after_slot"] is True


def test_recovery_failure_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """恢复失败时启动失败关闭：装配中断，授权槽位未开放。"""
    from ncm2.context import AppContext
    from ncm2.security import GrantService
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")
    db_path = tmp_path / "Database" / "ncm2.db"
    _seed_grants(db_path)

    def boom(self, *, now=None) -> int:
        raise RuntimeError("模拟启动恢复失败")

    monkeypatch.setattr(GrantService, "recover_after_restart", boom)

    from main import create_application

    with pytest.raises(RuntimeError, match="模拟启动恢复失败"):
        create_application([])

    # 干净上下文复刻装配：恢复抛错后槽位未挂载，不留可用授权服务。
    ctx = AppContext(isolated_test=True)
    try:
        db = ctx.attach_database()
        with pytest.raises(RuntimeError, match="模拟启动恢复失败"):
            ctx.attach_grant_service(db)
        assert ctx.get("grant_service") is None
    finally:
        ctx.close()


def test_second_assembly_is_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """重复启动恢复幂等：第二次装配不报错，终态不回退、不产生错误状态变化。"""
    from ncm2.library import orm
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")
    db_path = tmp_path / "Database" / "ncm2.db"
    issued_id, consumed_id = _seed_grants(db_path)

    from main import create_application

    first = create_application([])
    first.close()

    second = create_application([])
    try:
        svc = second.context.get("grant_service")
        assert svc is not None
        assert svc.get(issued_id).status == orm.GRANT_STATUS_EXPIRED
        assert svc.get(consumed_id).status == orm.GRANT_STATUS_CONSUMED
    finally:
        second.close()


def test_grant_slot_is_controlled_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """grant_service 为受控槽位；未知槽位仍拒绝注册 / 取用。"""
    from ncm2.context import AppContext
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")
    ctx = AppContext()
    assert "grant_service" in ctx.slots()
    with pytest.raises(KeyError):
        ctx.attach("not_a_slot", object())
    with pytest.raises(KeyError):
        ctx.get("not_a_slot")
    ctx.close()
