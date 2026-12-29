"""批次 D · D4 执行入口持久化授权接线定向测试（隔离环境，不连真实云盘）。

覆盖复核 R-1/R-2/R-3 落地口径：
- 注入真实 ``GrantService``（隔离临时库）的执行入口，写 / 副作用必须携带持久化授权
  绑定；核验 / 占用失败一律 ``DENIED``，适配器无副作用；
- Action↔OperationKind 单一映射：多对一保留原始 Action，未开放云端动作拒绝；
- 合法授权记录仅能占用一次；已消费 / 过期 / 对象漂移 / 动作不符 / 目标漂移 /
  跨任务 / 摘要漂移拒绝；只读不占写授权记录；并发至多一次成功。

口径：全部使用 ``tmp_path`` 隔离库与隔离目录；不写正式库 / 正式资料目录；不接真实
云盘。内存当场凭证（``Permit``）仍由入口签发，持久化记录是其上游核验闸门（R-2）。
"""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.security import (
    Action,
    AuditService,
    AuthorizationBinding,
    ConfirmService,
    GrantObject,
    GrantService,
    Mode,
    OperationKind,
    Outcome,
    Scope,
    SecurityContext,
    Source,
)
from ncm2.security.action_mapping import ACTION_TO_KIND, map_action
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.security.issuer import PermitIssuer


@pytest.fixture()
def wired(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = GrantService(db)
    audit = AuditService(db)
    # D6-C：装配确认凭证服务，供高风险不可逆用例持有一次性确认凭证；常规低风险
    # 写路径不要求凭证。
    confirm_svc = ConfirmService(db, audit)
    guard = PathGuard([tmp_path])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    entry = ProtectedOperationEntry(
        guard, hs, issuer, ctx, tmp_path / "stage",
        database=db, grant_service=svc, audit_service=audit,
        confirm_service=confirm_svc,
    )
    yield entry, svc, db, tmp_path
    db.close()


def _obj(book_id: str = "book-1", object_hash: str = "", size: int = 4,
         version_snapshot: str = "v1") -> GrantObject:
    return GrantObject(
        book_id=book_id, file_id="", object_hash=object_hash,
        size=size, version_snapshot=version_snapshot,
    )


def _issue_record(
    svc: GrantService,
    *,
    action: Action = Action.LOCAL_WRITE,
    scope: Scope = Scope.SELECTED,
    task_id: str = "task-1",
    target_drive: str = "local",
    target_path: str = "/local",
    objects: list[GrantObject] | None = None,
    params: dict | None = None,
    expires_at: datetime | None = None,
) -> object:
    objs = objects or [_obj()]
    rec = svc.submit_request(
        mode=Mode.HOME, action=action, scope=scope, source=Source.DEFAULT,
        objects=objs, task_id=task_id, target_drive=target_drive,
        target_path=target_path, params=params, expires_at=expires_at,
    )
    rec = svc.finalize_preview(
        rec.grant_id, objects=objs, params=params, snapshot_json='{"version":1}',
    )
    return svc.confirm(rec.grant_id)


def _binding(rec, **overrides) -> AuthorizationBinding:
    kw = dict(
        grant_id=rec.grant_id,
        action=Action(rec.action),
        scope=Scope(rec.scope),
        task_id=rec.task_id,
        objects=list(rec.objects),
        target_drive=rec.target_drive,
        target_path=rec.target_path,
        param_digest=rec.param_digest,
        preview_digest=rec.preview_digest,
    )
    kw.update(overrides)
    return AuthorizationBinding.from_objects(**kw)


def _permit(entry, operation: OperationKind, target: Path, subject: str = "book-1"):
    return entry.issue_permit(
        operation=operation, subject=subject, target=str(target), scope="library",
    )


def _confirm(entry, rec, action: Action | None = None, objects=None):
    """按授权记录要素签发一张高风险动作一次性确认凭证（与绑定快照对齐）。"""
    return entry._confirm_service.issue(
        grant_id=rec.grant_id,
        task_id=rec.task_id,
        action=action or Action(rec.action),
        scope=Scope(rec.scope),
        objects=objects or list(rec.objects),
        preview_digest=rec.preview_digest,
        target_drive=rec.target_drive,
        target_path=rec.target_path,
    )


# ======================================================================
# 映射完整性（R-1）
# ======================================================================

def test_action_map_covers_all_eleven_actions():
    """11 类 Action 全部在单一映射表内；未知 Action 返回 None。"""
    assert set(ACTION_TO_KIND) == set(Action)
    assert len(ACTION_TO_KIND) == 11
    assert map_action("not-an-action") is None
    assert map_action(None) is None


def test_read_local_and_cloud_read_distinct_by_category():
    """本地 / 云端只读虽都映射 READ_ONLY_QUERY，但类别不同，原始 Action 保留。"""
    assert map_action(Action.READ_LOCAL) is OperationKind.READ_ONLY_QUERY
    assert map_action(Action.CLOUD_READ) is OperationKind.READ_ONLY_QUERY
    # 原始 Action 未被映射层抹掉：记录核验按原始 Action 比对。
    assert Action.READ_LOCAL is not Action.CLOUD_READ


def test_cloud_download_channels_keep_distinct_action():
    """两条下载通道都映射 REMOTE_DOWNLOAD，但原始 Action 分别保留。"""
    assert map_action(Action.CLOUD_DOWNLOAD) is OperationKind.REMOTE_DOWNLOAD
    assert map_action(Action.DOWNLOAD_BAIDU) is OperationKind.REMOTE_DOWNLOAD
    assert Action.CLOUD_DOWNLOAD is not Action.DOWNLOAD_BAIDU


def test_unopened_cloud_actions_map_to_none():
    """未开放云端动作映射 None，分发层保守拒绝。"""
    for action in (Action.CLOUD_UPLOAD, Action.CLOUD_SYNC,
                   Action.CLOUD_MOVE, Action.CLOUD_DELETE):
        assert map_action(action) is None


# ======================================================================
# 持久化授权核验（注入真实 GrantService）
# ======================================================================

def test_legitimate_grant_allows_write_then_consumes(wired):
    """合法记录：首次写入成功，记录占用 CONSUMED；二次执行拒绝。"""
    entry, svc, _db, root = wired
    target = root / "note.txt"
    rec = _issue_record(svc, target_path=str(target))
    binding = _binding(rec)

    permit = _permit(entry, OperationKind.WRITE, target)
    body = "经授权写入".encode("utf-8")
    res = entry.execute(
        permit, OperationKind.WRITE, target, {"data": body}, binding=binding,
    )
    assert res.ok, res.reason
    assert target.read_bytes() == body
    assert svc.get(rec.grant_id).status == "consumed"

    # 同一已消费记录二次执行：拒绝，不重复占用、不产生副作用。
    permit2 = _permit(entry, OperationKind.WRITE, target)
    res2 = entry.execute(
        permit2, OperationKind.WRITE, target, {"data": b"again"}, binding=binding,
    )
    assert res2.outcome is Outcome.DENIED
    assert target.read_bytes() == body


def test_side_effect_without_binding_denied(wired):
    """装配了授权服务的入口，写 / 副作用不带绑定快照：拒绝，文件不落盘。"""
    entry, _svc, _db, root = wired
    target = root / "no-binding.txt"
    permit = _permit(entry, OperationKind.WRITE, target)
    res = entry.execute(permit, OperationKind.WRITE, target, {"data": b"x"})
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


def test_unknown_grant_id_denied(wired):
    """伪造 / 不存在的 grant_id：拒绝，无副作用。"""
    entry, svc, _db, root = wired
    target = root / "forged.txt"
    rec = _issue_record(svc, target_path=str(target))
    binding = _binding(rec, grant_id=uuid.uuid4().hex)
    permit = _permit(entry, OperationKind.WRITE, target)
    res = entry.execute(permit, OperationKind.WRITE, target, {"data": b"x"}, binding=binding)
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


def test_consumed_grant_denied(wired):
    """已消费记录再次执行：拒绝。"""
    entry, svc, _db, root = wired
    target = root / "consumed.txt"
    rec = _issue_record(svc, target_path=str(target))
    # 先在服务层原子占用。
    svc.consume(
        rec.grant_id, task_id=rec.task_id, objects=list(rec.objects),
        action=rec.action, scope=rec.scope, target_drive=rec.target_drive,
        target_path=rec.target_path, param_digest=rec.param_digest,
        preview_digest=rec.preview_digest,
    )
    binding = _binding(rec)
    permit = _permit(entry, OperationKind.WRITE, target)
    res = entry.execute(permit, OperationKind.WRITE, target, {"data": b"x"}, binding=binding)
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


def test_expired_grant_denied(wired):
    """过期记录：拒绝。"""
    entry, svc, _db, root = wired
    target = root / "expired.txt"
    rec = _issue_record(
        svc, target_path=str(target),
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )
    binding = _binding(rec)
    permit = _permit(entry, OperationKind.WRITE, target)
    res = entry.execute(permit, OperationKind.WRITE, target, {"data": b"x"}, binding=binding)
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


def test_object_set_drift_denied(wired):
    """对象集合与记录明细不符：拒绝。"""
    entry, svc, _db, root = wired
    target = root / "obj-drift.txt"
    rec = _issue_record(svc, target_path=str(target), objects=[_obj("book-1")])
    binding = _binding(rec, objects=[_obj("book-OTHER")])
    permit = _permit(entry, OperationKind.WRITE, target)
    res = entry.execute(permit, OperationKind.WRITE, target, {"data": b"x"}, binding=binding)
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


def test_action_mismatch_denied(wired):
    """授权动作与本次分发层不一致：拒绝。"""
    entry, svc, _db, root = wired
    target = root / "action-mismatch.txt"
    rec = _issue_record(svc, action=Action.LOCAL_WRITE, target_path=str(target))
    # 绑定动作改为本地不可逆，但本次按 WRITE 分发：映射 / 动作不符。
    binding = _binding(rec, action=Action.LOCAL_DESTRUCTIVE)
    permit = _permit(entry, OperationKind.WRITE, target)
    res = entry.execute(permit, OperationKind.WRITE, target, {"data": b"x"}, binding=binding)
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


def test_target_drift_denied(wired):
    """目标云盘 / 路径与授权绑定不符：拒绝。"""
    entry, svc, _db, root = wired
    target = root / "target-drift.txt"
    rec = _issue_record(svc, target_path=str(target))
    binding = _binding(rec, target_path="/elsewhere")
    permit = _permit(entry, OperationKind.WRITE, target)
    res = entry.execute(permit, OperationKind.WRITE, target, {"data": b"x"}, binding=binding)
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


def test_cross_task_rejected(wired):
    """授权绑定任务与当前任务不符：拒绝，不跨任务复用。"""
    entry, svc, _db, root = wired
    target = root / "cross-task.txt"
    rec = _issue_record(svc, task_id="task-1", target_path=str(target))
    binding = _binding(rec, task_id="task-OTHER")
    permit = _permit(entry, OperationKind.WRITE, target)
    res = entry.execute(permit, OperationKind.WRITE, target, {"data": b"x"}, binding=binding)
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


def test_param_digest_drift_denied(wired):
    """参数 / 预览摘要被篡改：拒绝。"""
    entry, svc, _db, root = wired
    target = root / "digest.txt"
    rec = _issue_record(svc, target_path=str(target), params={"k": 1})
    binding = _binding(rec, param_digest="0" * 64)
    permit = _permit(entry, OperationKind.WRITE, target)
    res = entry.execute(permit, OperationKind.WRITE, target, {"data": b"x"}, binding=binding)
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


def test_unopened_cloud_action_denied(wired):
    """云端未开放动作：映射 None，入口拒绝，不产生本地副作用。"""
    entry, svc, _db, root = wired
    target = root / "cloud.txt"
    rec = _issue_record(
        svc, action=Action.CLOUD_UPLOAD, target_drive="cloud", target_path="/upload",
    )
    binding = _binding(rec)
    permit = _permit(entry, OperationKind.WRITE, target)
    res = entry.execute(permit, OperationKind.WRITE, target, {"data": b"x"}, binding=binding)
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


def test_read_only_does_not_require_grant(wired):
    """本地只读不占写授权记录；注入服务的入口仍可只读放行。"""
    entry, _svc, _db, root = wired
    target = root / "read.txt"
    target.write_bytes(b"hello")
    permit = _permit(entry, OperationKind.READ_ONLY_QUERY, target)
    res = entry.execute(permit, OperationKind.READ_ONLY_QUERY, target)
    assert res.ok
    assert res.payload == b"hello"


def test_concurrent_side_effect_at_most_one_success(wired):
    """同一合法记录并发执行：至多一次占用成功，第二次拒绝。"""
    entry, svc, _db, root = wired
    target = root / "concurrent.txt"
    rec = _issue_record(svc, target_path=str(target))
    binding = _binding(rec)

    results: list[Outcome] = []
    barrier = threading.Barrier(2)

    def worker() -> None:
        permit = _permit(entry, OperationKind.WRITE, target)
        barrier.wait()
        res = entry.execute(
            permit, OperationKind.WRITE, target, {"data": b"c"}, binding=binding,
        )
        results.append(res.outcome)

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start(); t2.start(); t1.join(); t2.join()

    assert results.count(Outcome.SUCCESS) <= 1
    assert Outcome.DENIED in results


def test_revoked_grant_denied(wired):
    """已撤销记录：入口核验拒绝，不产生副作用。"""
    entry, svc, _db, root = wired
    target = root / "revoked.txt"
    rec = _issue_record(svc, target_path=str(target))
    svc.revoke(rec.grant_id, "测试撤销")
    binding = _binding(rec)
    permit = _permit(entry, OperationKind.WRITE, target)
    res = entry.execute(permit, OperationKind.WRITE, target, {"data": b"x"}, binding=binding)
    assert res.outcome is Outcome.DENIED
    assert not target.exists()


def test_failed_side_effect_keeps_grant_consumed_no_reuse(wired):
    """副作用失败 / 不确定：授权保持 CONSUMED 终态，不回滚、不复用。"""
    entry, svc, _db, root = wired
    target = root / "pkg.zip"
    target.write_bytes(b"old")
    staged = root / "stage" / "s.bin"
    staged.parent.mkdir(parents=True, exist_ok=True)
    staged.write_bytes(b"new")

    class BoomArchive:
        def safe_replace(self, t, staged_path, ticket):
            raise RuntimeError("模拟中断，结果未知")

    entry._archive = BoomArchive()

    rec = _issue_record(
        svc, action=Action.LOCAL_DESTRUCTIVE, target_path=str(target),
    )
    binding = _binding(rec)
    confirm = _confirm(entry, rec)
    permit = _permit(entry, OperationKind.DESTRUCTIVE, target)
    first = entry.execute(
        permit, OperationKind.DESTRUCTIVE, target,
        {"action": "archive_replace", "staged": str(staged)}, binding=binding,
        confirm=confirm,
    )
    assert first.outcome is Outcome.UNCERTAIN
    # 占用已落库：记录 CONSUMED，不因副作用失败而回滚为 ISSUED。
    assert svc.get(rec.grant_id).status == "consumed"

    permit2 = _permit(entry, OperationKind.DESTRUCTIVE, target)
    second = entry.execute(
        permit2, OperationKind.DESTRUCTIVE, target,
        {"action": "archive_replace", "staged": str(staged)}, binding=binding,
    )
    assert second.outcome is Outcome.DENIED


# ======================================================================
# fail-closed：生产模式未装配授权服务（D4 复核整改 2）
# ======================================================================

def _bare_entry(root: Path, *, isolated_test: bool) -> ProtectedOperationEntry:
    """构造未注入 GrantService 的入口；生产默认 / 隔离测试两种形态。"""
    guard = PathGuard([root])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(
        guard, hs, issuer, ctx, root / "stage", isolated_test=isolated_test,
        audit_service=AuditService(),
    )


def test_production_entry_without_grant_service_denies_side_effect(tmp_path: Path):
    """生产模式（默认）未装配授权服务：写 / 副作用 fail-closed 拒绝，

    即便持有入口签发的当场有效凭证也不放行；不退回旧 Permit 路径，适配器无副作用。
    """
    root = tmp_path
    entry = _bare_entry(root, isolated_test=False)
    target = root / "prod-blocked.txt"
    permit = _permit(entry, OperationKind.WRITE, target)
    res = entry.execute(permit, OperationKind.WRITE, target, {"data": b"x"})
    assert res.outcome is Outcome.DENIED
    assert "未装配持久化授权服务" in res.reason
    assert not target.exists()


def test_production_entry_missing_service_read_only_still_allowed(tmp_path: Path):
    """生产缺服务不拦截只读：只读不占写授权记录，旧当场凭证链可核验放行。"""
    root = tmp_path
    entry = _bare_entry(root, isolated_test=False)
    target = root / "read.txt"
    target.write_bytes(b"hello")
    permit = _permit(entry, OperationKind.READ_ONLY_QUERY, target)
    res = entry.execute(permit, OperationKind.READ_ONLY_QUERY, target)
    assert res.ok
    assert res.payload == b"hello"


def test_isolated_test_entry_explicit_legacy_chain(tmp_path: Path):
    """显式隔离测试形态：无服务时保留 M5b 旧当场凭证链（仅隔离测试开放）。"""
    root = tmp_path
    entry = _bare_entry(root, isolated_test=True)
    target = root / "legacy.txt"
    permit = _permit(entry, OperationKind.WRITE, target)
    res = entry.execute(permit, OperationKind.WRITE, target, {"data": b"legacy"})
    assert res.ok, res.reason
    assert target.read_bytes() == b"legacy"


def test_production_assembly_without_grant_service_raises(tmp_path, monkeypatch):
    """装配期 fail-closed：生产装配未先挂载授权服务即拒绝装配入口。"""
    from ncm2.context import AppContext

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    with pytest.raises(RuntimeError, match="授权服务未先挂载"):
        ctx.attach_protected_entry()
    ctx.close()


def test_isolated_assembly_explicit_flag_allows_entry(tmp_path, monkeypatch):
    """隔离装配须显式 ``isolated_test=True``；显式标注后可装配旧链入口。"""
    from ncm2.context import AppContext

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext(isolated_test=True)
    entry = ctx.attach_protected_entry(isolated_test=True)
    assert entry is not None
    ctx.close()
