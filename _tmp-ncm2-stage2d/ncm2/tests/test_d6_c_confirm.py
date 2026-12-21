"""批次 D6-C：HOME 高风险动作一次性确认凭证（Source.CONFIRMED）防重放定向测试。

口径（R4 §5.2 / §5.3 / §5.5 / §8.4）：
- 隔离临时库与隔离目录，不连真实云盘、不写正式库、不触碰缤纷云；
- 云端删除 / 批量清理 / 覆盖替换等高风险不可逆动作，在副作用前必须持有效一次性
  确认凭证；未确认 / 凭证失败一律 ``DENIED``，零业务副作用；
- 凭证绑定任务 / 授权 / 操作类型 / 范围 / 对象集合摘要 / 预览摘要 / 目标，不跨操作、
  跨对象、跨范围复用；成功消费后二次使用与并发重放拒绝；
- 确认消费与 D5 授权占用分别记账；确认失败不回滚 ONCE / ``max_uses=1``；
- 普通低风险常规写路径不被错误要求二次确认；D5 授权模型 / D6-A 审计门禁 /
  D6-B 版本栅栏不回归。

本文件为非 UI 进程；不与 Qt / PySide6 用例同进程混跑（挂账项 7）。
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.orm import AuditIntentRow, ConfirmCredentialRow
from ncm2.library.seed import seed_sample
from ncm2.security import (
    Action,
    AuditService,
    AuthorizationBinding,
    ConfirmService,
    ConfirmMismatchError,
    GrantObject,
    GrantService,
    Mode,
    OperationKind,
    Outcome,
    Scope,
    SecurityContext,
    Source,
)
from ncm2.security import policy
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.context_provider import normalize_mode
from ncm2.security.mode_registry import ModeRegistry
from ncm2.security.audit_service import EVENT_EXCEPTION_CONFIRM

BID1 = "a10000000000000000000000000001"
BID2 = "a10000000000000000000000000002"
BID5 = "a10000000000000000000000000005"


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


@pytest.fixture()
def env(tmp_path: Path):
    """生产形态全链路装配：注册表桥接安全上下文 + 授权 / 审计 / 确认凭证服务。"""
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    seed_sample(db)

    grants = GrantService(db)
    audit = AuditService(db)
    confirms = ConfirmService(db, audit)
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
        mode_registry=registry, confirm_service=confirms,
    )
    yield {
        "paths": paths, "db": db, "grants": grants, "audit": audit,
        "confirms": confirms, "registry": registry, "entry": entry,
        "guard": guard, "hash": hs, "issuer": issuer, "sec_ctx": sec_ctx,
    }
    db.close()


def _entry_with_registry(env: dict, registry: ModeRegistry) -> ProtectedOperationEntry:
    """按指定注册表重建生产形态入口（复用同一隔离库 / 服务 / 适配器锚点）。"""
    return ProtectedOperationEntry(
        env["guard"], env["hash"], env["issuer"], env["sec_ctx"],
        env["paths"].temp,
        database=env["db"], grant_service=env["grants"], audit_service=env["audit"],
        mode_registry=registry, confirm_service=env["confirms"],
    )


# --------------------------------------------------------------------- 辅助

def _grant(
    env: dict, *, action: Action, book_id: str, task_id: str,
    scope: Scope = Scope.SINGLE, target_drive: str = "local",
    target_path: str = "", objects: list[GrantObject] | None = None,
    params: dict | None = None, mode: Mode = Mode.HOME,
):
    """走真实授权链：REQUESTED → PENDING_CONFIRM → ISSUED（不 Mock 授权记录）。"""
    grants = env["grants"]
    objs = objects or [GrantObject(book_id=book_id)]
    req = grants.submit_request(
        mode=mode, action=action, scope=scope, source=Source.DEFAULT,
        objects=objs, task_id=task_id, target_drive=target_drive,
        target_path=target_path, params=params,
    )
    finalized = grants.finalize_preview(req.grant_id, objects=objs, params=params)
    return grants.confirm(
        finalized.grant_id,
        mode_version=str(env["registry"].current_version()),
    )


def _binding(rec, **overrides) -> AuthorizationBinding:
    kw = dict(
        grant_id=rec.grant_id, action=Action(rec.action), scope=Scope(rec.scope),
        task_id=rec.task_id, objects=list(rec.objects),
        target_drive=rec.target_drive, target_path=rec.target_path,
        param_digest=rec.param_digest, preview_digest=rec.preview_digest,
    )
    kw.update(overrides)
    return AuthorizationBinding.from_objects(**kw)


def _confirm(env: dict, rec, *, action: Action | None = None,
             scope: Scope | None = None, objects: list[GrantObject] | None = None,
             target_path: str | None = None, target_drive: str | None = None):
    """按授权记录要素签发一张一次性确认凭证（可定向篡改某一绑定要素用于负向用例）。"""
    return env["confirms"].issue(
        grant_id=rec.grant_id,
        task_id=rec.task_id,
        action=action or Action(rec.action),
        scope=scope or Scope(rec.scope),
        objects=objects or list(rec.objects),
        preview_digest=rec.preview_digest,
        target_drive=target_drive or rec.target_drive,
        target_path=target_path or rec.target_path,
    )


def _confirm_state(env: dict, credential_id: str) -> tuple[str, int]:
    with env["db"].session() as s:
        row = s.get(ConfirmCredentialRow, credential_id)
        return row.status, row.uses_remaining


def _destructive_target(env: dict, name: str, data: bytes = b"old") -> Path:
    target = env["paths"].library / name
    target.write_bytes(data)
    return target


def _staged(env: dict, name: str, data: bytes = b"new") -> Path:
    staged = env["paths"].temp / name
    staged.write_bytes(data)
    return staged


# ======================================================================
# 一、三类高风险不可逆动作分别需要明确确认；未确认零副作用
# ======================================================================

def test_delete_without_confirm_denied_no_side_effect(env):
    """云端删除形态（本地 DESTRUCTIVE delete）：无确认凭证 → 拒绝，文件保留。"""
    entry = env["entry"]
    target = _destructive_target(env, "delete.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-del", target_path=str(target))
    binding = _binding(rec)

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding)

    assert res.outcome is Outcome.DENIED, res.reason
    assert target.exists(), "未确认删除不得产生副作用"
    # 前置拒绝：授权未被占用，仍为 ISSUED。
    assert env["grants"].get(rec.grant_id).status == "issued"


def test_overwrite_without_confirm_denied_no_side_effect(env):
    """覆盖替换形态（overwrite_replace）：无确认凭证 → 拒绝，旧内容未变。"""
    entry = env["entry"]
    target = _destructive_target(env, "overwrite.txt", b"old-content")
    staged = _staged(env, "overwrite.bin", b"new-content")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-ow", target_path=str(target))
    binding = _binding(rec)

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "overwrite", "staged": str(staged)}, binding=binding)

    assert res.outcome is Outcome.DENIED, res.reason
    assert target.read_bytes() == b"old-content"
    assert env["grants"].get(rec.grant_id).status == "issued"


def test_archive_replace_without_confirm_denied_no_side_effect(env):
    """归档安全替换形态（archive_replace）：无确认凭证 → 拒绝，旧副本保留。"""
    entry = env["entry"]
    target = _destructive_target(env, "archive.txt", b"archived-old")
    staged = _staged(env, "archive.bin", b"archived-new")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-arc", target_path=str(target))
    binding = _binding(rec)

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "archive_replace", "staged": str(staged)}, binding=binding)

    assert res.outcome is Outcome.DENIED, res.reason
    assert target.read_bytes() == b"archived-old"
    assert env["grants"].get(rec.grant_id).status == "issued"


# ======================================================================
# 二、持有效确认凭证：删除 / 覆盖成功，授权与凭证各占用一次
# ======================================================================

def test_confirmed_delete_succeeds_once(env):
    """有效确认凭证：删除成功；授权 CONSUMED、凭证 CONSUMED、副作用只一次。"""
    entry = env["entry"]
    target = _destructive_target(env, "confirmed-del.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-cdel", target_path=str(target))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    assert res.outcome is Outcome.SUCCESS, res.reason
    assert not target.exists(), "确认后删除应落地"
    assert env["grants"].get(rec.grant_id).status == "consumed"
    assert _confirm_state(env, confirm.credential_id) == ("consumed", 0)
    # 确认要素落审计留痕（Source.CONFIRMED），与授权 / 结果分别记账。
    events = env["audit"].list_events(
        grant_id=rec.grant_id, event_type=EVENT_EXCEPTION_CONFIRM,
    )
    assert events and events[0]["grant_id"] == rec.grant_id


def test_confirmed_overwrite_succeeds(env):
    """有效确认凭证：覆盖替换成功，目标内容被暂存内容替换。"""
    entry = env["entry"]
    target = _destructive_target(env, "confirmed-ow.txt", b"old")
    staged = _staged(env, "confirmed-ow.bin", b"replaced")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-cow", target_path=str(target))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "overwrite", "staged": str(staged)},
                        binding=binding, confirm=confirm)

    assert res.outcome is Outcome.SUCCESS, res.reason
    assert target.read_bytes() == b"replaced"
    assert env["grants"].get(rec.grant_id).status == "consumed"
    assert _confirm_state(env, confirm.credential_id) == ("consumed", 0)


# ======================================================================
# 三、凭证绑定不符：动作 / 对象 / 范围不匹配，拒绝且零副作用
# ======================================================================

def test_confirm_action_mismatch_denied(env):
    """凭证绑定另一高风险动作（CLOUD_DELETE），绑定动作 LOCAL_DESTRUCTIVE → 动作不符。"""
    entry = env["entry"]
    target = _destructive_target(env, "action-mismatch.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-am", target_path=str(target))
    binding = _binding(rec)
    # 凭证按另一高风险动作签发；动作要素不与本次绑定一致。
    confirm = _confirm(env, rec, action=Action.CLOUD_DELETE)

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    assert res.outcome is Outcome.DENIED, res.reason
    assert target.exists()
    assert "操作类型" in res.reason
    assert env["grants"].get(rec.grant_id).status == "issued"


def test_confirm_object_mismatch_denied(env):
    """凭证绑定对象 BID1，绑定集合为 BID2 → 对象不符，拒绝跨对象复用。"""
    entry = env["entry"]
    target = _destructive_target(env, "object-mismatch.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-om", target_path=str(target))
    binding = _binding(rec)
    confirm = _confirm(env, rec, objects=[GrantObject(book_id=BID2)])

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    assert res.outcome is Outcome.DENIED, res.reason
    assert target.exists()
    assert "对象" in res.reason
    assert env["grants"].get(rec.grant_id).status == "issued"


def test_confirm_scope_mismatch_denied(env):
    """凭证范围 SINGLE，绑定范围 SELECTED → 范围不符，拒绝跨范围复用。"""
    entry = env["entry"]
    target = _destructive_target(env, "scope-mismatch.txt")
    objects = [GrantObject(book_id=BID1), GrantObject(book_id=BID2)]
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-sm", scope=Scope.SELECTED, objects=objects,
                 target_path=str(target))
    binding = _binding(rec)
    # 凭证按 SINGLE 范围签发，与 SELECTED 绑定不符。
    confirm = _confirm(env, rec, scope=Scope.SINGLE)

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    assert res.outcome is Outcome.DENIED, res.reason
    assert target.exists()
    assert "范围" in res.reason
    assert env["grants"].get(rec.grant_id).status == "issued"


def test_confirm_task_mismatch_denied(env):
    """凭证绑定任务，绑定任务被替换 → 跨任务复用拒绝。"""
    entry = env["entry"]
    target = _destructive_target(env, "task-mismatch.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-task", target_path=str(target))
    binding = _binding(rec, task_id="task-OTHER")
    confirm = _confirm(env, rec)

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    assert res.outcome is Outcome.DENIED, res.reason
    assert target.exists()
    assert "任务" in res.reason
    assert env["grants"].get(rec.grant_id).status == "issued"


def test_confirm_target_mismatch_denied(env):
    """凭证绑定目标路径，绑定目标被替换 → 跨目标复用拒绝。"""
    entry = env["entry"]
    target = _destructive_target(env, "target-mismatch.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-target", target_path=str(target))
    binding = _binding(rec)
    confirm = _confirm(env, rec, target_path="/elsewhere")

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    assert res.outcome is Outcome.DENIED, res.reason
    assert target.exists()
    assert "目标" in res.reason
    assert env["grants"].get(rec.grant_id).status == "issued"


def test_confirm_preview_digest_drift_denied(env):
    """绑定预览摘要与凭证快照漂移 → 拒绝，确认不随预览漂移复用。"""
    entry = env["entry"]
    target = _destructive_target(env, "preview-drift.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-drift", target_path=str(target))
    binding = _binding(rec, preview_digest="drift-preview-digest")
    confirm = _confirm(env, rec)

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    assert res.outcome is Outcome.DENIED, res.reason
    assert target.exists()
    assert "预览" in res.reason
    assert env["grants"].get(rec.grant_id).status == "issued"


def test_confirm_grant_mismatch_denied(env):
    """凭证绑定授权 A，核验传入授权 B → 跨授权复用拒绝（服务级直测凭证绑定分支）。"""
    confirms = env["confirms"]
    target = _destructive_target(env, "grant-mismatch.txt")
    rec_a = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                   task_id="t-gm-a", target_path=str(target))
    rec_b = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID2,
                   task_id="t-gm-b", target_path=str(target))
    confirm = _confirm(env, rec_a)

    with pytest.raises(ConfirmMismatchError):
        confirms.verify_and_consume(
            confirm,
            task_id=rec_a.task_id, grant_id=rec_b.grant_id,
            action=Action(rec_a.action), scope=Scope(rec_a.scope),
            objects=list(rec_a.objects), preview_digest=rec_a.preview_digest,
            target_drive=rec_a.target_drive, target_path=rec_a.target_path,
        )
    # 拒绝未消费凭证，仍为 ISSUED。
    assert _confirm_state(env, confirm.credential_id) == ("issued", 1)


def test_confirm_expired_denied(env):
    """凭证已过有效期 → 拒绝，零副作用。"""
    entry = env["entry"]
    target = _destructive_target(env, "expired.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-exp", target_path=str(target))
    binding = _binding(rec)
    confirms = env["confirms"]
    confirm = confirms.issue(
        grant_id=rec.grant_id, task_id=rec.task_id, action=Action(rec.action),
        scope=Scope(rec.scope), objects=list(rec.objects),
        preview_digest=rec.preview_digest, target_drive=rec.target_drive,
        target_path=rec.target_path, ttl_seconds=-1,
    )

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    assert res.outcome is Outcome.DENIED, res.reason
    assert target.exists()
    assert "过期" in res.reason
    assert env["grants"].get(rec.grant_id).status == "issued"


def test_confirm_foreign_issuer_denied(env):
    """另一确认服务签发的凭证（跨签发器身份）→ 伪造身份拒绝。"""
    entry = env["entry"]
    target = _destructive_target(env, "foreign.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-foreign", target_path=str(target))
    binding = _binding(rec)
    # 独立服务实例持有不同进程内秘密 / 签发身份。
    foreign = ConfirmService(env["db"], env["audit"])
    confirm = foreign.issue(
        grant_id=rec.grant_id, task_id=rec.task_id, action=Action(rec.action),
        scope=Scope(rec.scope), objects=list(rec.objects),
        preview_digest=rec.preview_digest, target_drive=rec.target_drive,
        target_path=rec.target_path,
    )

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    assert res.outcome is Outcome.DENIED, res.reason
    assert target.exists()
    assert "身份" in res.reason
    assert env["grants"].get(rec.grant_id).status == "issued"


def test_confirm_tampered_tag_denied(env):
    """凭证完整性标签被篡改 → 完整性拒绝。"""
    entry = env["entry"]
    target = _destructive_target(env, "tampered.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-tamper", target_path=str(target))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    # 直接改库行完整性标签，模拟字段被篡改 / 重构造。
    with env["db"].session() as s:
        row = s.get(ConfirmCredentialRow, confirm.credential_id)
        row.integrity_tag = "tampered"

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    assert res.outcome is Outcome.DENIED, res.reason
    assert target.exists()
    assert "完整性" in res.reason
    assert env["grants"].get(rec.grant_id).status == "issued"


# ======================================================================
# 四、一次性消费：成功后复用拒绝；并发重复提交至多一次取得资格
# ======================================================================

def test_confirm_reuse_after_consume_denied(env):
    """同一凭证成功消费后第二次提交 → 拒绝；无第二次副作用。"""
    entry = env["entry"]
    target = _destructive_target(env, "reuse.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-reuse", target_path=str(target))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    first = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                          {"action": "delete"}, binding=binding, confirm=confirm)
    assert first.outcome is Outcome.SUCCESS, first.reason

    # 第二次持同一凭证 / 同一绑定：授权已 CONSUMED，前置核验拒绝；凭证亦不可复用。
    second = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                          {"action": "delete"}, binding=binding, confirm=confirm)
    assert second.outcome is Outcome.DENIED, second.reason
    assert not target.exists()
    assert env["grants"].get(rec.grant_id).status == "consumed"
    assert _confirm_state(env, confirm.credential_id) == ("consumed", 0)


def test_concurrent_same_confirm_only_one_wins(env):
    """两线程持同一凭证并发竞争同一删除对象：至多一次成功，另一拒绝，副作用只一次。"""
    entry = env["entry"]
    target = _destructive_target(env, "concurrent.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-conc", target_path=str(target))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    barrier = threading.Barrier(2)
    outcomes: list[Outcome] = []
    errors: list[Exception] = []
    lock = threading.Lock()

    def worker() -> None:
        barrier.wait(timeout=3.0)
        try:
            res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                                {"action": "delete"}, binding=binding, confirm=confirm)
            with lock:
                outcomes.append(res.outcome)
        except Exception as exc:  # noqa: BLE001 - 异常必须传回主线程，不得静默吞掉
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=worker), threading.Thread(target=worker)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.0)

    assert not errors, f"线程异常: {errors}"
    assert outcomes.count(Outcome.SUCCESS) == 1
    assert outcomes.count(Outcome.DENIED) == 1
    assert not target.exists()
    grant = env["grants"].get(rec.grant_id)
    assert grant.status == "consumed" and grant.uses_remaining == 0
    assert _confirm_state(env, confirm.credential_id) == ("consumed", 0)


# ======================================================================
# 五、确认消费成功后 STARTED 登记失败：阻断分发，授权 / 凭证已消费不回滚
# ======================================================================

def test_confirm_consumed_then_started_failure_blocks(env):
    """确认凭证已消费、授权已占用后，STARTED 登记失败 → 阻断副作用，状态留痕。"""
    entry, audit = env["entry"], env["audit"]
    target = _destructive_target(env, "started-fail.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-startfail", target_path=str(target))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    # 模拟 STARTED 在库 / journal 任一载体都未可靠登记成功。
    audit.mark_started = lambda *a, **k: False  # noqa: SLF001

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    assert res.outcome is Outcome.FAILED, res.reason
    # 阻断分发：目标文件未被删除。
    assert target.exists()
    # 授权与确认凭证已在临界区占用，不回滚 D5 ONCE 契约、不复用凭证。
    assert env["grants"].get(rec.grant_id).status == "consumed"
    assert _confirm_state(env, confirm.credential_id) == ("consumed", 0)


# ======================================================================
# 六、普通低风险常规写路径不被错误要求二次确认
# ======================================================================

def test_low_risk_local_write_does_not_require_confirm(env):
    """LOCAL_WRITE（可逆产物写入）不要求确认凭证，无凭证可成功写入。"""
    entry = env["entry"]
    target = env["paths"].library / "low-risk.txt"
    rec = _grant(env, action=Action.LOCAL_WRITE, book_id=BID1,
                 task_id="t-lw", target_path=str(target))
    binding = _binding(rec)

    res = entry.execute(None, OperationKind.WRITE, target,
                        {"data": b"low-risk"}, binding=binding)

    assert res.outcome is Outcome.SUCCESS, res.reason
    assert target.read_bytes() == b"low-risk"
    assert env["grants"].get(rec.grant_id).status == "consumed"


# ======================================================================
# 七、批次路径：整批一次性确认；逐对象不重复消费凭证
# ======================================================================

def test_batch_without_confirm_denied(env):
    """高风险批次无确认凭证：整批 begin_batch 拒绝，不产生写入副作用。"""
    entry = env["entry"]
    objects = [GrantObject(book_id=BID1), GrantObject(book_id=BID2)]
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-batch-nc", scope=Scope.SELECTED, objects=objects,
                 target_path=",".join([BID1, BID2]))
    binding = _binding(rec)

    ctx, denied = entry.begin_batch(OperationKind.DESTRUCTIVE, binding)

    assert ctx is None and denied is not None
    assert denied.outcome is Outcome.DENIED, denied.reason
    assert env["grants"].get(rec.grant_id).status == "issued"


def test_batch_confirmed_consumed_once_no_repeat_per_object(env):
    """高风险批次持凭证：整批核验消费一次；逐对象执行不重复消费确认凭证。"""
    entry = env["entry"]
    objects = [GrantObject(book_id=BID1), GrantObject(book_id=BID2)]
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-batch-c", scope=Scope.SELECTED, objects=objects,
                 target_path=",".join([BID1, BID2]))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    ctx, denied = entry.begin_batch(OperationKind.DESTRUCTIVE, binding, confirm=confirm)

    assert ctx is not None and denied is None, denied.reason
    # 整批授权已占用一次；确认凭证已整批消费一次。
    assert env["grants"].get(rec.grant_id).status == "consumed"
    assert _confirm_state(env, confirm.credential_id) == ("consumed", 0)

    # 批次上下文归属 / 动作一致性保留；逐对象不再要求（也不允许重复消费）凭证。
    assert ctx.binding is binding
    assert ctx.operation is OperationKind.DESTRUCTIVE


# ======================================================================
# 八、模式边界：确认凭证闸门仅 HOME 生效（R4 §5.4 / §8.4 第 1 条 / §2.3 矩阵）
# ======================================================================

def test_high_risk_mode_action_matrix(env):
    """判定表：仅 HOME + 高风险动作进入确认闸门；非 HOME 不扩大 CONFIRMED 要求。"""
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1, task_id="t-matrix")
    binding = _binding(rec)
    entry = env["entry"]
    is_hr = ProtectedOperationEntry._is_high_risk

    # HOME 下两个高风险动作都须持凭证。
    assert is_hr(Mode.HOME.value, binding) is True
    cloud_binding = _binding(rec, action=Action.CLOUD_DELETE)
    assert is_hr(Mode.HOME.value, cloud_binding) is True
    # 低风险可逆写不在集合内。
    write_binding = _binding(rec, action=Action.LOCAL_WRITE)
    assert is_hr(Mode.HOME.value, write_binding) is False

    # OFFICE：LOCAL_DESTRUCTIVE 按 §2.3 矩阵 RESTRICTED 受控、CLOUD_DELETE 禁止；
    # 二者都不套用 HOME 确认凭证闸门。
    assert is_hr(Mode.OFFICE.value, binding) is False
    assert is_hr(Mode.OFFICE.value, cloud_binding) is False
    # 未知 / 空模式保守不进入确认闸门（放行与否由既有授权 / 矩阵核验兜底）。
    assert is_hr(None, binding) is False
    assert is_hr("midnight", binding) is False

    # R4 §2.3 准入矩阵四格（矩阵判定归准入闸门 policy_gate；此处锁定矩阵取值，
    # 执行层确认闸门不跨模式把 OFFICE 受控动作当作 HOME 高风险索要凭证）。
    S = policy.DecisionStatus
    assert policy.matrix_status(Mode.OFFICE, Action.LOCAL_DESTRUCTIVE) is S.RESTRICTED
    assert policy.matrix_status(Mode.OFFICE, Action.CLOUD_DELETE) is S.DENIED
    assert policy.matrix_status(Mode.HOME, Action.LOCAL_DESTRUCTIVE) is S.ALLOWED
    assert policy.matrix_status(Mode.HOME, Action.CLOUD_DELETE) is S.RESTRICTED


def test_office_local_destructive_does_not_require_confirm(env):
    """OFFICE 下 LOCAL_DESTRUCTIVE 不被要求 HOME 确认凭证（矩阵 RESTRICTED 受控口径）。

    准入矩阵在 policy_gate 层判定 RESTRICTED 不放行；执行层确认闸门不得跨模式把
    OFFICE 动作当作 HOME 高风险索要 CONFIRMED 凭证。本用例断言：拒绝原因不是
    “缺少确认凭证”，旧授权 / 确认服务不产生确认占用。
    """
    entry = env["entry"]
    env["registry"].switch_to(Mode.OFFICE.value, "rw")
    target = _destructive_target(env, "office-destructive.txt")
    rec = _grant(
        env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
        task_id="t-office-ld", target_path=str(target), mode=Mode.OFFICE,
    )
    binding = _binding(rec)

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding)

    # 无论既有授权 / 矩阵核验收口到哪一档，都不得因“缺确认凭证”被确认闸门拦截。
    assert "确认凭证" not in res.reason, res.reason


def test_confirm_issued_before_switch_not_reused_after_switch(env):
    """HOME 签发的确认凭证，切 OFFICE 后不得在新模式被当作确认凭证消费。

    确认闸门仅 HOME 生效；切换后旧凭证保持 ISSUED / 未消费，不随切换跨模式复用。
    凭证维度的闭环仅此一处；授权记录模式快照与当前上下文模式的一致性重验属既有
    D5 / D6-B 边界（见台账挂账），本用例不替代该重验，也不把授权占用状态作为断言。
    """
    entry = env["entry"]
    target = _destructive_target(env, "switch-confirm.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-switch-confirm", target_path=str(target))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    # HOME 签发后切换到 OFFICE（版本递增，旧快照代际失效）。
    env["registry"].switch_to(Mode.OFFICE.value, "rw")

    entry.execute(None, OperationKind.DESTRUCTIVE, target,
                  {"action": "delete"}, binding=binding, confirm=confirm)

    # 核心断言：旧确认凭证未被跨模式消费，仍 ISSUED / 剩余 1 次。
    assert _confirm_state(env, confirm.credential_id) == ("issued", 1)


# ======================================================================
# 九、模式切换后授权适用性重验（R4 §4.1 / §4.3）
#
# HOME → OFFICE：已签发未执行的旧 HOME 例外授权不得在 OFFICE 沿用；
# OFFICE → HOME：旧 OFFICE 例外授权不得被自动升级为 HOME 常规授权，原来源 /
# 对象 / 动作 / 范围 / 目标保持签发时不变，须按当前上下文重新准入。
# 核验与重验走真实执行入口（execute / begin_batch），不凭确认凭证是否消费
# 单独推断安全阻断；同时断言执行资格、授权占用、凭证消费与物理副作用。
# ======================================================================


def _started_intent_exists(env: dict, task_id: str) -> bool:
    """是否已为该任务登记 STARTED / 已回写 RECORDED 意图（取得启动资格痕迹）。"""
    with env["db"].session() as s:
        rows = list(s.query(AuditIntentRow).filter_by(task_id=task_id))
    return any(r.status in ("started", "recorded") for r in rows)


def _success_events(env: dict, task_id: str) -> list:
    return [e for e in env["audit"].list_events(task_id=task_id)
            if e["event_type"] == "EXEC_SUCCESS"]


def test_home_to_office_single_old_grant_denied_no_side_effect(env):
    """A. HOME → OFFICE 单对象：旧 HOME 授权在 OFFICE 被拒，零副作用、未取得资格。"""
    entry = env["entry"]
    target = _destructive_target(env, "ho-single.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-ho-single", target_path=str(target))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    # HOME 签发授权 + 确认凭证后切换 OFFICE（版本递增，旧快照代际失效）。
    env["registry"].switch_to(Mode.OFFICE.value, "rw")

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    # 真实执行入口拒绝：旧 HOME 授权不得在 OFFICE 沿用。
    assert res.outcome is Outcome.DENIED, res.reason
    assert "模式" in res.reason, res.reason
    # 物理副作用：目标文件保留，未被删除。
    assert target.exists(), "切换后旧授权不得产生删除副作用"
    # 授权未被占用 / 未消费；模式不符经受控失效路径转 EXPIRED 终态（R4 §4.1 失效待
    # 重验），uses_remaining 仍为 1，不被续跑继承、不自动复活。
    grant = env["grants"].get(rec.grant_id)
    assert grant.status == "expired"
    assert grant.uses_remaining == 1
    # 确认凭证未被跨模式消费。
    assert _confirm_state(env, confirm.credential_id) == ("issued", 1)
    # 未登记 STARTED、未取得执行资格；无成功事件。
    assert not _started_intent_exists(env, "t-ho-single")
    assert _success_events(env, "t-ho-single") == []


def test_home_to_office_batch_old_grant_denied_no_context(env):
    """B. HOME → OFFICE 批次：整批被拒，不取得批次上下文，授权 / 凭证均未消费。"""
    entry = env["entry"]
    objects = [GrantObject(book_id=BID1), GrantObject(book_id=BID2)]
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-ho-batch", scope=Scope.SELECTED, objects=objects,
                 target_path=",".join([BID1, BID2]))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    env["registry"].switch_to(Mode.OFFICE.value, "rw")

    ctx, denied = entry.begin_batch(OperationKind.DESTRUCTIVE, binding, confirm=confirm)

    # 整批拒绝：不返回批次执行上下文。
    assert ctx is None and denied is not None
    assert denied.outcome is Outcome.DENIED, denied.reason
    assert "模式" in denied.reason, denied.reason
    # 整批授权经受控失效路径转 EXPIRED 终态、未占用；确认凭证未消费；不产生对象级副作用。
    grant = env["grants"].get(rec.grant_id)
    assert grant.status == "expired"
    assert grant.uses_remaining == 1
    assert _confirm_state(env, confirm.credential_id) == ("issued", 1)
    assert not _started_intent_exists(env, "t-ho-batch")


def test_office_to_home_old_exception_grant_not_auto_upgraded(env):
    """C. OFFICE → HOME：旧 OFFICE 例外授权不自动升级为 HOME 常规授权，要素不变。"""
    entry = env["entry"]
    target = _destructive_target(env, "oh-single.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-oh-single", target_path=str(target), mode=Mode.OFFICE)
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    # 签发时快照要素（切换前留档）。
    before = env["grants"].get(rec.grant_id)
    before_source, before_action, before_scope = before.source, before.action, before.scope
    before_drive, before_path = before.target_drive, before.target_path
    before_objects = [o.book_id for o in before.objects]
    before_mode = before.mode

    env["registry"].switch_to(Mode.HOME.value, "rw")

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    # 旧 OFFICE 例外授权在 HOME 不得仅凭模式升级沿用；须按当前 HOME 上下文重新准入。
    assert res.outcome is Outcome.DENIED, res.reason
    assert "模式" in res.reason, res.reason
    assert target.exists(), "升级沿用旧授权不得产生删除副作用"
    # 记录要素保持签发时不变：来源 / 动作 / 范围 / 目标 / 对象 / 模式快照均未被改写。
    after = env["grants"].get(rec.grant_id)
    assert after.source == before_source
    assert after.action == before_action
    assert after.scope == before_scope
    assert after.target_drive == before_drive
    assert after.target_path == before_path
    assert [o.book_id for o in after.objects] == before_objects
    assert after.mode == before_mode == Mode.OFFICE.value
    # 模式不符经受控失效路径转 EXPIRED 终态；除状态失效待重验外，签发要素均未改写。
    assert after.status == "expired"
    assert after.uses_remaining == 1
    assert _confirm_state(env, confirm.credential_id) == ("issued", 1)
    assert not _started_intent_exists(env, "t-oh-single")


def test_concurrent_switch_and_single_execution_linearized(env):
    """D1. 单对象：切换与执行并发，唯一线性化；切换后旧授权不得取得资格。"""
    entry = env["entry"]
    target = _destructive_target(env, "conc-switch-single.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-conc-single", target_path=str(target))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    barrier = threading.Barrier(2)
    outcomes: list[Outcome] = []
    errors: list[Exception] = []
    lock = threading.Lock()

    def action_worker() -> None:
        barrier.wait(timeout=3.0)
        try:
            res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                                {"action": "delete"}, binding=binding, confirm=confirm)
            with lock:
                outcomes.append(res.outcome)
        except Exception as exc:  # noqa: BLE001 - 异常传回主线程，不静默吞掉
            with lock:
                errors.append(exc)

    def switch_worker() -> None:
        barrier.wait(timeout=3.0)
        env["registry"].switch_to(Mode.OFFICE.value, "rw")

    t_action = threading.Thread(target=action_worker)
    t_switch = threading.Thread(target=switch_worker)
    t_action.start()
    t_switch.start()
    t_action.join(timeout=5.0)
    t_switch.join(timeout=5.0)

    assert not errors, f"线程异常: {errors}"
    # 至多一次取得执行资格；不存在并发重复成功。
    assert outcomes.count(Outcome.SUCCESS) <= 1
    grant = env["grants"].get(rec.grant_id)
    if Outcome.SUCCESS in outcomes:
        # 动作先取得资格（线性化先于切换）：占用一次，副作用落地一次。
        assert grant.status == "consumed"
        assert grant.uses_remaining == 0
        assert not target.exists()
        assert _confirm_state(env, confirm.credential_id) == ("consumed", 0)
    else:
        # 切换先生效：旧授权受控转 EXPIRED 失效、不占用，文件保留、凭证未消费。
        assert grant.status == "expired"
        assert grant.uses_remaining == 1
        assert target.exists()
        assert _confirm_state(env, confirm.credential_id) == ("issued", 1)


def test_concurrent_switch_and_batch_begin_linearized(env):
    """D2. 批次：切换与 begin_batch 并发，整批至多一次取得占用资格。"""
    entry = env["entry"]
    objects = [GrantObject(book_id=BID1), GrantObject(book_id=BID2)]
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-conc-batch", scope=Scope.SELECTED, objects=objects,
                 target_path=",".join([BID1, BID2]))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    barrier = threading.Barrier(2)
    ctxs: list[bool] = []
    errors: list[Exception] = []
    lock = threading.Lock()

    def action_worker() -> None:
        barrier.wait(timeout=3.0)
        try:
            ctx, denied = entry.begin_batch(OperationKind.DESTRUCTIVE, binding,
                                            confirm=confirm)
            with lock:
                ctxs.append(ctx is not None)
        except Exception as exc:  # noqa: BLE001
            with lock:
                errors.append(exc)

    def switch_worker() -> None:
        barrier.wait(timeout=3.0)
        env["registry"].switch_to(Mode.OFFICE.value, "rw")

    t_action = threading.Thread(target=action_worker)
    t_switch = threading.Thread(target=switch_worker)
    t_action.start()
    t_switch.start()
    t_action.join(timeout=5.0)
    t_switch.join(timeout=5.0)

    assert not errors, f"线程异常: {errors}"
    assert ctxs.count(True) <= 1
    grant = env["grants"].get(rec.grant_id)
    if any(ctxs):
        # 整批先取得资格：占用一次，凭证整批消费一次。
        assert grant.status == "consumed"
        assert grant.uses_remaining == 0
        assert _confirm_state(env, confirm.credential_id) == ("consumed", 0)
    else:
        # 切换先生效：整批授权受控转 EXPIRED 失效、不占用，凭证未消费。
        assert grant.status == "expired"
        assert grant.uses_remaining == 1
        assert _confirm_state(env, confirm.credential_id) == ("issued", 1)


# ======================================================================
# 十、未知 / 空 / 非法模式 fail-closed（问题 A）
#
# 注册表装配的生产形态：当前模式必须可归一到明确 HOME / OFFICE；空串 / None /
# 未知枚举 / 非法串一律拒绝，不把“模式无法识别”当成“无需模式核验”。核验失败
# 不登记 STARTED、不产生 EXEC_SUCCESS、不占用授权、不消费确认凭证。
# ======================================================================


@pytest.mark.parametrize("bad_mode", ["", "bogus", "officex"])
def test_registry_illegal_initial_mode_snapshot_available_but_unrecognized(bad_mode):
    """非法初始模式构造后 available 仍为 True，但快照模式不可归一。"""
    registry = ModeRegistry(bad_mode, "rw", available=True)
    snap = registry.snapshot()
    assert snap.is_available is True
    assert normalize_mode(snap.mode) is None


@pytest.mark.parametrize("bad_mode", ["", "bogus", "officex"])
def test_unrecognized_mode_single_execute_denied_no_side_effect(env, bad_mode):
    """单对象 LOCAL_DESTRUCTIVE：当前模式不可识别 → DENIED，零副作用。"""
    label = bad_mode or "empty"
    target = _destructive_target(env, f"bad-mode-{label}-single.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id=f"t-bad-single-{label}", target_path=str(target))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    bad_registry = ModeRegistry(bad_mode, "rw", available=True)
    entry = _entry_with_registry(env, bad_registry)
    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    assert res.outcome is Outcome.DENIED, res.reason
    assert "无法识别" in res.reason, res.reason
    assert target.exists(), "模式不可识别不得产生删除副作用"
    grant = env["grants"].get(rec.grant_id)
    assert grant.status == "issued"
    assert grant.uses_remaining == 1
    assert _confirm_state(env, confirm.credential_id) == ("issued", 1)
    assert not _started_intent_exists(env, f"t-bad-single-{label}")
    assert _success_events(env, f"t-bad-single-{label}") == []


@pytest.mark.parametrize("bad_mode", ["", "bogus", "officex"])
def test_unrecognized_mode_batch_begin_denied_no_context(env, bad_mode):
    """批次 DESTRUCTIVE：当前模式不可识别 → 拒绝，不返回批次上下文。"""
    label = bad_mode or "empty"
    objects = [GrantObject(book_id=BID1), GrantObject(book_id=BID2)]
    task_id = f"t-bad-batch-{label}"
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id=task_id, scope=Scope.SELECTED, objects=objects,
                 target_path=",".join([BID1, BID2]))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    bad_registry = ModeRegistry(bad_mode, "rw", available=True)
    entry = _entry_with_registry(env, bad_registry)
    ctx, denied = entry.begin_batch(OperationKind.DESTRUCTIVE, binding, confirm=confirm)

    assert ctx is None and denied is not None
    assert denied.outcome is Outcome.DENIED, denied.reason
    assert "无法识别" in denied.reason, denied.reason
    grant = env["grants"].get(rec.grant_id)
    assert grant.status == "issued"
    assert grant.uses_remaining == 1
    assert _confirm_state(env, confirm.credential_id) == ("issued", 1)
    assert not _started_intent_exists(env, task_id)


# ======================================================================
# 十一、模式切换往返后旧授权不得复活（问题 B，R4 §4.1 / §4.3）
#
# HOME → OFFICE → HOME 往返后，旧 HOME 授权的签发模式字符串虽重新相等，但绑定
# 代际已随两次切换递增；核验层按代际拒绝，旧授权 / 旧确认凭证不得自动恢复执行
# 资格，必须重新走 submit_request → finalize_preview → confirm 完整链。
# ======================================================================


def test_roundtrip_home_office_home_single_old_grant_not_revived(env):
    """A. 单对象往返：旧授权 / 旧凭证不得在切回 HOME 后复活。"""
    entry = env["entry"]
    target = _destructive_target(env, "roundtrip-single.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-rt-single", target_path=str(target))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    env["registry"].switch_to(Mode.OFFICE.value, "rw")
    env["registry"].switch_to(Mode.HOME.value, "rw")

    res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                        {"action": "delete"}, binding=binding, confirm=confirm)

    assert res.outcome is Outcome.DENIED, res.reason
    assert target.exists(), "往返后旧授权不得复活产生删除副作用"
    grant = env["grants"].get(rec.grant_id)
    assert grant.status == "expired"
    assert grant.uses_remaining == 1
    assert _confirm_state(env, confirm.credential_id) == ("issued", 1)
    assert not _started_intent_exists(env, "t-rt-single")
    assert _success_events(env, "t-rt-single") == []


def test_roundtrip_home_office_home_batch_not_revived(env):
    """B. 批次往返：整批旧授权 / 旧凭证不得在切回 HOME 后复活。"""
    entry = env["entry"]
    objects = [GrantObject(book_id=BID1), GrantObject(book_id=BID2)]
    task_id = "t-rt-batch"
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id=task_id, scope=Scope.SELECTED, objects=objects,
                 target_path=",".join([BID1, BID2]))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    env["registry"].switch_to(Mode.OFFICE.value, "rw")
    env["registry"].switch_to(Mode.HOME.value, "rw")

    ctx, denied = entry.begin_batch(OperationKind.DESTRUCTIVE, binding, confirm=confirm)

    assert ctx is None and denied is not None
    assert denied.outcome is Outcome.DENIED, denied.reason
    grant = env["grants"].get(rec.grant_id)
    assert grant.status == "expired"
    assert grant.uses_remaining == 1
    assert _confirm_state(env, confirm.credential_id) == ("issued", 1)
    assert not _started_intent_exists(env, task_id)


def test_reapply_after_roundtrip_succeeds_once_old_credential_dead(env):
    """C. 往返后重新申请：新授权 / 新凭证在 HOME 下只消费一次；旧凭证不可复用。"""
    entry = env["entry"]
    target = _destructive_target(env, "roundtrip-reapply.txt")
    old = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-rt-old", target_path=str(target))
    old_binding = _binding(old)
    old_confirm = _confirm(env, old)

    env["registry"].switch_to(Mode.OFFICE.value, "rw")
    env["registry"].switch_to(Mode.HOME.value, "rw")

    # 旧授权 / 旧凭证先被拒，不得复活。
    first = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                           {"action": "delete"}, binding=old_binding, confirm=old_confirm)
    assert first.outcome is Outcome.DENIED, first.reason
    assert target.exists()

    # 重新走完整申请链：新授权 + 新确认凭证，按当前 HOME 代际签发。
    new = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-rt-new", target_path=str(target))
    new_binding = _binding(new)
    new_confirm = _confirm(env, new)

    ok = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                       {"action": "delete"}, binding=new_binding, confirm=new_confirm)
    assert ok.outcome is Outcome.SUCCESS, ok.reason
    assert not target.exists()
    assert env["grants"].get(new.grant_id).status == "consumed"
    assert _confirm_state(env, new_confirm.credential_id) == ("consumed", 0)

    # 旧授权仍失效、旧凭证未被消费；再次复用旧凭证 / 旧授权必须拒绝。
    old_grant = env["grants"].get(old.grant_id)
    assert old_grant.status == "expired"
    assert _confirm_state(env, old_confirm.credential_id) == ("issued", 1)
    reuse = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                          {"action": "delete"}, binding=old_binding, confirm=old_confirm)
    assert reuse.outcome is Outcome.DENIED, reuse.reason


def test_roundtrip_concurrent_single_execution_linearized(env):
    """D1. 单对象往返与执行并发：至多一次取得资格，切换生效后旧授权不取得资格。"""
    entry = env["entry"]
    target = _destructive_target(env, "roundtrip-conc-single.txt")
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-rt-conc-single", target_path=str(target))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    barrier = threading.Barrier(2)
    outcomes: list[Outcome] = []
    errors: list[Exception] = []
    lock = threading.Lock()

    def action_worker() -> None:
        barrier.wait(timeout=3.0)
        try:
            res = entry.execute(None, OperationKind.DESTRUCTIVE, target,
                                {"action": "delete"}, binding=binding, confirm=confirm)
            with lock:
                outcomes.append(res.outcome)
        except Exception as exc:  # noqa: BLE001 - 异常传回主线程，不静默吞掉
            with lock:
                errors.append(exc)

    def switch_worker() -> None:
        barrier.wait(timeout=3.0)
        env["registry"].switch_to(Mode.OFFICE.value, "rw")
        env["registry"].switch_to(Mode.HOME.value, "rw")

    t_action = threading.Thread(target=action_worker)
    t_switch = threading.Thread(target=switch_worker)
    t_action.start()
    t_switch.start()
    t_action.join(timeout=5.0)
    t_switch.join(timeout=5.0)

    assert not errors, f"线程异常: {errors}"
    # 至多一次取得执行资格；不存在并发重复成功。
    assert outcomes.count(Outcome.SUCCESS) <= 1
    if Outcome.SUCCESS not in outcomes:
        # 切换生效后拒绝：文件保留、凭证未消费。
        assert target.exists()
        assert _confirm_state(env, confirm.credential_id) == ("issued", 1)


def test_roundtrip_concurrent_batch_begin_linearized(env):
    """D2. 批次往返与 begin_batch 并发：整批至多一次取得占用资格。"""
    entry = env["entry"]
    objects = [GrantObject(book_id=BID1), GrantObject(book_id=BID2)]
    rec = _grant(env, action=Action.LOCAL_DESTRUCTIVE, book_id=BID1,
                 task_id="t-rt-conc-batch", scope=Scope.SELECTED, objects=objects,
                 target_path=",".join([BID1, BID2]))
    binding = _binding(rec)
    confirm = _confirm(env, rec)

    barrier = threading.Barrier(2)
    ctxs: list[bool] = []
    errors: list[Exception] = []
    lock = threading.Lock()

    def action_worker() -> None:
        barrier.wait(timeout=3.0)
        try:
            ctx, denied = entry.begin_batch(OperationKind.DESTRUCTIVE, binding,
                                            confirm=confirm)
            with lock:
                ctxs.append(ctx is not None)
        except Exception as exc:  # noqa: BLE001
            with lock:
                errors.append(exc)

    def switch_worker() -> None:
        barrier.wait(timeout=3.0)
        env["registry"].switch_to(Mode.OFFICE.value, "rw")
        env["registry"].switch_to(Mode.HOME.value, "rw")

    t_action = threading.Thread(target=action_worker)
    t_switch = threading.Thread(target=switch_worker)
    t_action.start()
    t_switch.start()
    t_action.join(timeout=5.0)
    t_switch.join(timeout=5.0)

    assert not errors, f"线程异常: {errors}"
    assert ctxs.count(True) <= 1
    if not any(ctxs):
        assert _confirm_state(env, confirm.credential_id) == ("issued", 1)
