"""D6-C 生产签发链可信代际接线核验。

口径（R4 §4.1 / §4.3，D6-C 收口）：
- 经唯一可信编排入口 ``GrantedTaskService`` 真实工作流
  ``register_request → confirm_and_enqueue`` 签发授权，核验签发记录
  ``snapshot_json`` 绑定当前可信 ``ModeRegistry`` 代际；版本来自注册表可信
  快照，不是 UI / 请求参数 / 测试代码自造。
- 生产形态（非隔离）缺少可信模式来源时 fail-closed 拒绝签发，不得省略代际
  取得可执行的 ISSUED 授权；隔离测试形态显式豁免，保留既有兼容口径。
- 隔离临时库 / 隔离目录，不接真实云盘、不写正式库、不触碰缤纷云；不重做
  ConfirmService / D5 ONCE 模型 / D6-A / D6-B。

本文件为非 UI 进程；不与 Qt / PySide6 用例同进程混跑（挂账项 7）。
"""

from __future__ import annotations

import json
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
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.mode_registry import ModeRegistry
from ncm2.tasks import (
    GrantedTaskService,
    GrantTaskError,
    TaskRepository,
    TaskScheduler,
)

BID1 = "a10000000000000000000000000001"


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


@pytest.fixture()
def chain(tmp_path: Path):
    """生产形态全链路：注册表桥接安全上下文 + 授权 / 审计 / 凭证服务 + 编排入口。"""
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
    repo = TaskRepository(db)
    scheduler = TaskScheduler(repo, entry=entry)
    grant_tasks = GrantedTaskService(
        repo, grants, scheduler=scheduler, mode_registry=registry,
    )

    yield {
        "paths": paths, "db": db, "grants": grants, "audit": audit,
        "confirms": confirms, "registry": registry, "entry": entry,
        "repo": repo, "scheduler": scheduler, "grant_tasks": grant_tasks,
    }
    db.close()


# --------------------------------------------------------------------- 辅助

def _snapshot_version(record: object) -> str | None:
    pack = json.loads((record.snapshot_json or "").strip() or "{}")
    return pack.get("mode_version")


def _target(chain: dict, name: str, data: bytes = b"old") -> Path:
    target = chain["paths"].library / name
    target.write_bytes(data)
    return target


def _register(chain: dict, *, task_id: str, book_id: str, target_path: str,
               action: Action = Action.LOCAL_DESTRUCTIVE):
    """经编排入口登记授权请求（REQUESTED → PENDING_CONFIRM），不签发。"""
    objects = [GrantObject(book_id=book_id)]
    task, pending = chain["grant_tasks"].register_request(
        task_type="meta-edit", name=task_id, params={"book_id": book_id},
        action=action, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=target_path,
        mode=Mode.HOME,
    )
    return task, pending


def _issue(chain: dict, *, task_id: str, book_id: str, target_path: str,
           action: Action = Action.LOCAL_DESTRUCTIVE):
    """完整工作流：登记 → 确认签发，返回签发后的授权记录。"""
    _task, pending = _register(
        chain, task_id=task_id, book_id=book_id, target_path=target_path,
        action=action,
    )
    chain["grant_tasks"].confirm_and_enqueue(pending.grant_id)
    return chain["grants"].get(pending.grant_id)


def _binding(chain: dict, record):
    task = chain["repo"].get(record.task_id)
    return chain["grant_tasks"].resolve_binding(
        task, object_provider=lambda _t: [GrantObject(book_id=BID1)],
    )


def _confirm(chain: dict, record):
    return chain["confirms"].issue(
        grant_id=record.grant_id, task_id=record.task_id,
        action=Action(record.action), scope=Scope(record.scope),
        objects=list(record.objects), preview_digest=record.preview_digest,
        target_drive=record.target_drive, target_path=record.target_path,
    )


def _confirm_state(chain: dict, credential_id: str) -> tuple[str, int]:
    with chain["db"].session() as s:
        row = s.get(ConfirmCredentialRow, credential_id)
        return row.status, row.uses_remaining


def _started_intent_exists(chain: dict, task_id: str) -> bool:
    with chain["db"].session() as s:
        rows = list(s.query(AuditIntentRow).filter_by(task_id=task_id))
    return any(r.status in ("started", "recorded") for r in rows)


# ======================================================================
# 一、真实生产工作流签发绑定可信代际
# ======================================================================

def test_workflow_issue_binds_trusted_version(chain):
    """经 GrantedTaskService 工作流签发：快照包写入当前注册表可信代际。"""
    assert chain["registry"].current_version() == 0
    record = _issue(chain, task_id="t-wf-v0", book_id=BID1, target_path="t-wf-v0.txt")

    assert record.status == "issued"
    assert _snapshot_version(record) == "0"

    task = chain["repo"].get(record.task_id)
    assert task.status == "queued"


# ======================================================================
# 二、往返后旧授权不复活（编排层签发的授权同样受代际约束）
# ======================================================================

def test_workflow_roundtrip_old_grant_not_revived(chain):
    """HOME→OFFICE→HOME 往返：编排层签发的旧授权不得凭字符串相等复活。"""
    target = _target(chain, "wf-rt.txt")
    record = _issue(
        chain, task_id="t-wf-rt", book_id=BID1, target_path=str(target),
    )
    binding = _binding(chain, record)
    confirm = _confirm(chain, record)

    chain["registry"].switch_to(Mode.OFFICE.value, "rw")
    chain["registry"].switch_to(Mode.HOME.value, "rw")

    res = chain["entry"].execute(
        None, OperationKind.DESTRUCTIVE, target,
        {"action": "delete"}, binding=binding, confirm=confirm,
    )
    assert res.outcome is Outcome.DENIED, res.reason
    assert target.exists(), "往返后旧授权不得复活产生删除副作用"

    grant = chain["grants"].get(record.grant_id)
    assert grant.status == "expired"
    assert grant.uses_remaining == 1
    assert _confirm_state(chain, confirm.credential_id) == ("issued", 1)
    assert not _started_intent_exists(chain, record.task_id)


# ======================================================================
# 三、生产形态缺少可信模式来源 → 拒绝签发（不得省略代际放行）
# ======================================================================

def test_production_missing_registry_rejects_issue(chain):
    """生产形态（isolated_test=False）未装配注册表：确认签发 fail-closed。"""
    prod_tasks = GrantedTaskService(chain["repo"], chain["grants"], isolated_test=False)
    _task, pending = _register(
        chain, task_id="t-wf-prod", book_id=BID1, target_path=BID1,
        action=Action.METADATA_WRITE,
    )

    with pytest.raises(GrantTaskError):
        prod_tasks.confirm_and_enqueue(pending.grant_id)

    grant = chain["grants"].get(pending.grant_id)
    assert grant.status != "issued", "缺可信来源不得签发可执行 ISSUED 授权"
    task = chain["repo"].get(_task.task_id)
    assert task.status != "queued"


def test_cannot_omit_version_for_executable_grant(chain):
    """省略代际（生产形态不绑定版本）不可取得可执行授权。"""
    prod_tasks = GrantedTaskService(chain["repo"], chain["grants"], isolated_test=False)
    _task, pending = prod_tasks.register_request(
        task_type="meta-edit", name="t-wf-omit", params={"book_id": BID1},
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=[GrantObject(book_id=BID1)], target_drive="local",
        target_path=BID1, mode=Mode.HOME,
    )

    with pytest.raises(GrantTaskError):
        prod_tasks.confirm_and_enqueue(pending.grant_id)

    grant = chain["grants"].get(pending.grant_id)
    assert grant.status != "issued"
    assert _snapshot_version(grant) is None


# ======================================================================
# 四、往返后重新申请，按当前可信代际正常执行一次
# ======================================================================

def test_reapply_after_roundtrip_executes_once(chain):
    """往返后重新走完整申请链：新授权按当前代际签发并只执行一次；旧授权仍失效。"""
    target = _target(chain, "wf-reapply.txt")
    old = _issue(chain, task_id="t-wf-old", book_id=BID1, target_path=str(target))
    old_binding = _binding(chain, old)
    old_confirm = _confirm(chain, old)

    chain["registry"].switch_to(Mode.OFFICE.value, "rw")
    chain["registry"].switch_to(Mode.HOME.value, "rw")

    # 旧授权先被拒，受控转失效待重验。
    first = chain["entry"].execute(
        None, OperationKind.DESTRUCTIVE, target,
        {"action": "delete"}, binding=old_binding, confirm=old_confirm,
    )
    assert first.outcome is Outcome.DENIED, first.reason
    assert target.exists()

    # 重新走完整工作流：新授权按当前 HOME 代际（2）签发。
    new = _issue(chain, task_id="t-wf-new", book_id=BID1, target_path=str(target))
    assert _snapshot_version(new) == "2"
    new_binding = _binding(chain, new)
    new_confirm = _confirm(chain, new)

    ok = chain["entry"].execute(
        None, OperationKind.DESTRUCTIVE, target,
        {"action": "delete"}, binding=new_binding, confirm=new_confirm,
    )
    assert ok.outcome is Outcome.SUCCESS, ok.reason
    assert not target.exists()
    assert chain["grants"].get(new.grant_id).status == "consumed"
    assert _confirm_state(chain, new_confirm.credential_id) == ("consumed", 0)

    # 旧授权仍失效、旧凭证未消费。
    assert chain["grants"].get(old.grant_id).status == "expired"
    assert _confirm_state(chain, old_confirm.credential_id) == ("issued", 1)
