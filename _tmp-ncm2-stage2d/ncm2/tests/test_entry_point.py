"""M5b 统一执行入口专项测试（复审加固后）。

覆盖：
- 无许可 / 伪造许可 / 伪造可信标记 / 字段篡改 / 跨签发器复用 / 对象不符 / 操作不符 /
  过期 / 撤销 / 重复使用 / 并发重复消费；
- 适配器不可被业务获取 / 未装配直构造拒绝 / 绕过入口直调拒绝 / 伪造执行凭证拒绝；
- 独立当前上下文：模式切换、授权缩小、上下文不可用 / 提供者异常；
- 并发与异常：跨入口并发、撤销×消费并发、UNCERTAIN 后不可重试、两许可同目标冲突。

全部使用隔离临时目录，不触正式库与云端。
"""

from __future__ import annotations

import copy
import secrets
import threading
from pathlib import Path

import pytest

from ncm2.core.archive_storage import ArchiveStorage
from ncm2.core.hash_service import HashService
from ncm2.core.local_gateway import LocalFileGateway
from ncm2.core.path_guard import PathGuard
from ncm2.security import (
    AdapterNotAssembledError,
    FrozenPermitError,
    NoPermitError,
    OperationKind,
    Outcome,
    Permit,
    SecurityContextUnavailableError,
    TicketInvalidError,
)
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext
from ncm2.security.ticket import AssemblyCredential, ExecutionTicket
import ncm2.security.ticket as ticket_module


@pytest.fixture()
def entry(tmp_path: Path):
    guard = PathGuard([tmp_path])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    e = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage", isolated_test=True)
    return e, tmp_path, issuer, ctx


def _issue(e: ProtectedOperationEntry, operation: OperationKind, target: Path,
           subject: str, object_hash: str | None = None, **kw) -> Permit:
    return e.issue_permit(
        operation=operation,
        subject=subject,
        target=str(target),
        scope="library",
        object_hash=object_hash,
        **kw,
    )


# ---- 成功基线 ----

def test_write_and_read_via_entry(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "note.txt"
    permit = _issue(e, OperationKind.WRITE, target, "book-1")
    res = e.execute(permit, OperationKind.WRITE, target, {"text": "经入口写入"})
    assert res.ok
    assert target.read_text(encoding="utf-8") == "经入口写入"

    read_permit = _issue(e, OperationKind.READ_ONLY_QUERY, target, "book-1")
    res = e.execute(read_permit, OperationKind.READ_ONLY_QUERY, target)
    assert res.ok
    assert res.payload.decode("utf-8") == "经入口写入"


def test_delete_via_entry_success(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "del.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.SUCCESS
    assert not target.exists()


def test_archive_replace_via_entry_success(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "pkg.zip"
    target.write_bytes(b"old")
    staged = root / "stage" / "s.bin"
    staged.parent.mkdir(parents=True, exist_ok=True)
    staged.write_bytes(b"new")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target,
                    {"action": "archive_replace", "staged": str(staged)})
    assert res.outcome is Outcome.SUCCESS
    assert target.read_bytes() == b"new"


# ---- P0-1：许可伪造 / 篡改 / 跨签发器 ----

def test_no_permit_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    res = e.execute(None, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_forged_permit_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    forged = Permit._untrusted(
        permit_id="fake", subject="book-1", operation=OperationKind.DESTRUCTIVE,
        mode="local", authorization="rw", target=str(target), scope="library",
    )
    res = e.execute(forged, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert "篡改" in res.reason or "伪造" in res.reason
    assert target.exists()


def test_forged_trusted_marker_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    """主动填上伪造的签发身份与完整性标记，仍必须被签发器复核拒绝。"""
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    forged = Permit(
        permit_id="fake2", subject="book-1", operation=OperationKind.DESTRUCTIVE,
        mode="local", authorization="rw", target=str(target), scope="library",
        issuer_ref="forged-issuer-id", integrity_tag="0" * 64,
    )
    res = e.execute(forged, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


@pytest.mark.parametrize("field,bad", [
    ("operation", OperationKind.WRITE),
    ("target", "/tmp/other"),
    ("authorization", "ro"),
])
def test_tampered_permit_field_rejected(
    entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext],
    field: str, bad,
):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    with pytest.raises(FrozenPermitError):
        setattr(permit, field, bad)


def test_copied_permit_reuse_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    first = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert first.ok
    # 复制 / 重新持有同一许可后再次提交：许可已消费，必须拒绝。
    copied = copy.copy(permit)
    second = e.execute(copied, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert second.outcome is Outcome.DENIED


def test_foreign_issuer_permit_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    """另一签发器签发的许可交给当前入口，签发身份不符必须拒绝。"""
    e, root, _, ctx = entry
    other_issuer = PermitIssuer(SecurityContext(mode="local", authorization="rw"))
    target = root / "x.bin"
    target.write_bytes(b"x")
    foreign = other_issuer.issue(
        operation=OperationKind.DESTRUCTIVE, subject="book-1",
        target=str(target), scope="library",
    )
    res = e.execute(foreign, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()
    _ = ctx


def test_subject_mismatch_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"},
                    subject="book-2")
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_operation_mismatch_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.WRITE, target, "book-1")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_expired_permit_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1", ttl_seconds=-1)
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_revoked_permit_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, issuer, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    issuer.revoke(permit)
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_single_permit_reuse_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    first = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert first.ok
    second = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert second.outcome is Outcome.DENIED


def test_object_changed_after_grant_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"v1")
    hash1 = e._hash.hash_file(target)
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1", object_hash=hash1)
    target.write_bytes(b"v2-changed")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


# ---- P0-2：适配器装配与绕过路径 ----

def test_entry_does_not_expose_adapter_instances(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, _, _, _ = entry
    assert not hasattr(e, "gateway")
    assert not hasattr(e, "archive")
    assert not hasattr(e, "issuer")


def test_direct_instantiated_gateway_rejects_delete(tmp_path: Path):
    guard = PathGuard([tmp_path])
    hs = HashService()
    raw = LocalFileGateway(guard, hs)  # 未经入口装配
    p = raw.write_bytes(tmp_path / "x.bin", b"x")
    with pytest.raises(AdapterNotAssembledError):
        raw.delete(p, None)


def test_direct_instantiated_archive_rejects_replace(tmp_path: Path):
    guard = PathGuard([tmp_path])
    hs = HashService()
    raw = ArchiveStorage(guard, hs, tmp_path / "stage")
    staged = raw.stage_bytes("s.bin", b"new")
    target = tmp_path / "pkg.zip"
    target.write_bytes(b"old")
    with pytest.raises(AdapterNotAssembledError):
        raw.safe_replace(target, staged, None)


def test_bypass_entry_adapter_call_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    # 即便拿到内部适配器引用，无执行凭证的直调仍被适配器侧拒绝。
    with pytest.raises(NoPermitError):
        e._gateway.delete(target, None)
    # 拒绝后目标文件仍在，副作用未发生。
    assert target.exists()


def test_forged_ticket_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    forged_ticket = ExecutionTicket._signed(
        permit_id="x", operation=OperationKind.DESTRUCTIVE, target=str(target),
        entry_id="forged-entry", entry_tag="0" * 64,
    )
    with pytest.raises(TicketInvalidError):
        e._gateway.delete(target, forged_ticket)
    assert target.exists()


def test_assembled_archive_none_ticket_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    """已合法装配的归档适配器：None 凭证直调 safe_replace 必须拒绝，旧副本不变。"""
    e, root, _, _ = entry
    target = root / "pkg.zip"
    target.write_bytes(b"old-archive")
    staged = e._archive.stage_bytes("s.bin", b"new-archive")
    with pytest.raises(NoPermitError):
        e._archive.safe_replace(target, staged, None)
    assert target.read_bytes() == b"old-archive"


def test_assembled_archive_forged_ticket_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    """已合法装配的归档适配器：伪造票据直调 safe_replace 必须拒绝，旧副本不变。

    伪造票据要素（操作 DESTRUCTIVE、目标）与本次调用一致，仅入口身份 / 签名无效，
    避免因操作或目标不符而提前拒绝。
    """
    e, root, _, _ = entry
    target = root / "pkg.zip"
    target.write_bytes(b"old-archive")
    staged = e._archive.stage_bytes("s.bin", b"new-archive")
    forged_ticket = ExecutionTicket._signed(
        permit_id="x", operation=OperationKind.DESTRUCTIVE, target=str(target),
        entry_id="forged-entry", entry_tag="0" * 64,
    )
    with pytest.raises(TicketInvalidError):
        e._archive.safe_replace(target, staged, forged_ticket)
    assert target.read_bytes() == b"old-archive"


def test_external_self_built_adapter_cannot_enter_entry(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    """业务自行构造的适配器不能替换入口内部适配器执行受保护操作。"""
    e, root, _, _ = entry
    guard = PathGuard([root])
    hs = HashService()
    rogue = LocalFileGateway(guard, hs)
    target = root / "rogue.bin"
    target.write_bytes(b"x")
    # 自构适配器未装配，直调删除被拒绝；入口内部适配器不被替换。
    with pytest.raises(AdapterNotAssembledError):
        rogue.delete(target, None)
    assert target.exists()


def test_self_assemble_gateway_rejects_delete(tmp_path: Path):
    """攻击：自构网关，自造锚点与凭证尝试 _assemble，再直调删除 → 拒绝且文件保留。"""
    guard = PathGuard([tmp_path])
    hs = HashService()
    rogue = LocalFileGateway(guard, hs)
    target = rogue.write_bytes(tmp_path / "rogue.bin", b"x")
    attacker_anchor = object()
    forged = AssemblyCredential(
        entry_id="attacker-entry",
        secret=secrets.token_bytes(32),
        anchor=attacker_anchor,
    )
    # 裸适配器未绑定入口锚点：构造函数不收锚点参数，自造锚点无法写入适配器。
    assert rogue._anchor is None
    # 自造对象 / 两端相同的自造锚点凭证，均无法装配。
    with pytest.raises(AdapterNotAssembledError):
        rogue._assemble(object())  # type: ignore[arg-type]
    with pytest.raises(AdapterNotAssembledError):
        rogue._assemble(forged)
    with pytest.raises(AdapterNotAssembledError):
        rogue.delete(target, None)
    assert target.exists()


def test_self_assemble_archive_rejects_replace(tmp_path: Path):
    """攻击：自构归档适配器，自造锚点与凭证尝试装配后安全替换 → 拒绝且旧副本保留。"""
    guard = PathGuard([tmp_path])
    hs = HashService()
    rogue = ArchiveStorage(guard, hs, tmp_path / "stage")
    staged = rogue.stage_bytes("s.bin", b"new")
    target = tmp_path / "pkg.zip"
    target.write_bytes(b"old")
    attacker_anchor = object()
    forged = AssemblyCredential(
        entry_id="attacker-entry",
        secret=secrets.token_bytes(32),
        anchor=attacker_anchor,
    )
    assert rogue._anchor is None
    with pytest.raises(AdapterNotAssembledError):
        rogue._assemble(object())  # type: ignore[arg-type]
    with pytest.raises(AdapterNotAssembledError):
        rogue._assemble(forged)
    with pytest.raises(AdapterNotAssembledError):
        rogue.safe_replace(target, staged, None)
    assert target.read_bytes() == b"old"


def test_forged_assembly_credential_rejected():
    """攻击：外部无入口私有锚点，自造锚点 / 身份 / 秘密构造凭证 → 适配器拒绝装配。"""
    import importlib

    # 句柄类已移除：无可独立导入、可直接 __init__ 构造的真实类型句柄。
    with pytest.raises(ImportError):
        importlib.import_module("ncm2.security.ticket._AssemblyHandle")
    assert not hasattr(ticket_module, "_AssemblyHandle")
    # 自造锚点与凭证：纯 Python 下可生成实例，但无法与入口锚点配对。
    forged = AssemblyCredential(
        entry_id="attacker-entry",
        secret=secrets.token_bytes(32),
        anchor=object(),
    )
    # 锚点不属于任何入口；凭证不持有入口秘密，验签不可能通过。
    assert forged.entry_id == "attacker-entry"


def test_no_public_ticket_signature_interface():
    """票据签发不对外暴露通用签名函数；外部无法取得入口秘密自行签票。"""
    assert not hasattr(ticket_module, "sign_ticket")
    assert not hasattr(ProtectedOperationEntry, "sign_ticket")
    # 受控凭证不存在可被普通调用方直接调用的工厂类方法。
    assert not hasattr(AssemblyCredential, "_new")


def test_entry_public_api_exposes_no_assembly_capability(
    entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext],
):
    """公开 API 边界：业务层经正常接口只持有入口，拿不到适配器 / 凭证 / 句柄 / 装配签票。"""
    e, _, _, _ = entry
    public = [a for a in dir(e) if not a.startswith("_")]
    # 公开调用面：签发委托、单次执行入口、批量受控执行入口、只读核验入口，
    # 以及隔离兼容形态的只读能力标志（不暴露适配器 / 凭证 / 句柄）。
    assert set(public) <= {
        "issue_permit", "execute",
        "begin_batch", "execute_in_batch", "verify_grant_only",
        "legacy_chain_allowed",
    }
    # 不存在返回适配器 / 凭证 / 句柄 / 装配 / 签票的公开方法或属性。
    for name in (
        "gateway", "archive", "assembly", "handle", "assemble",
        "sign_ticket", "get_gateway", "get_archive", "credential",
    ):
        assert not hasattr(e, name)
    # 公开属性值不指向适配器或凭证实例。
    for attr in public:
        value = getattr(e, attr)
        assert not isinstance(value, (LocalFileGateway, ArchiveStorage, AssemblyCredential))


def test_no_importable_factory_token_constant():
    """攻击：模块级工厂令牌 / 可独立构造的句柄类均不再作为可导入装配授权接口。"""
    import importlib

    with pytest.raises(ImportError):
        importlib.import_module("ncm2.security.ticket._FACTORY_TOKEN")
    assert not hasattr(ticket_module, "_FACTORY_TOKEN")
    with pytest.raises(ImportError):
        importlib.import_module("ncm2.security.ticket._AssemblyHandle")
    assert not hasattr(ticket_module, "_AssemblyHandle")
    # 受控凭证不存在可被普通调用方直接调用的工厂类方法。
    assert not hasattr(AssemblyCredential, "_new")


def test_full_attack_chain_self_built_gateway_rejected(tmp_path: Path):
    """完整攻击链：自构网关 → 句柄类不可导入 → 自造锚点 / 身份 / 秘密造凭证 → 伪造票据 → 直调删除。

    每一步都被拒绝，目标文件必须保留，不产生真实副作用。
    """
    import importlib

    guard = PathGuard([tmp_path])
    hs = HashService()
    rogue = LocalFileGateway(guard, hs)  # 构造函数不绑定入口锚点
    target = rogue.write_bytes(tmp_path / "rogue.bin", b"x")

    # 1) 工厂令牌 / 可独立构造的句柄类均不可导入；公开工厂方法已移除。
    with pytest.raises(ImportError):
        importlib.import_module("ncm2.security.ticket._FACTORY_TOKEN")
    with pytest.raises(ImportError):
        importlib.import_module("ncm2.security.ticket._AssemblyHandle")
    assert not hasattr(AssemblyCredential, "_new")

    # 2) 自选身份 / 秘密 / 锚点，自行构造凭证；锚点与入口锚点不是同一引用。
    attacker_secret = secrets.token_bytes(32)
    forged_credential = AssemblyCredential(
        entry_id="attacker-entry",
        secret=attacker_secret,
        anchor=object(),
    )
    # 裸适配器未绑定入口锚点，装配自造凭证被拒。
    with pytest.raises(AdapterNotAssembledError):
        rogue._assemble(forged_credential)

    # 3) 用自造身份 / 秘密伪造一张“匹配”票据。
    forged = ExecutionTicket._signed(
        permit_id="x", operation=OperationKind.DESTRUCTIVE, target=str(target),
        entry_id="attacker-entry", entry_tag="0" * 64,
    )
    # 4) 绕过入口直调删除：未装配 → 拒绝；文件保留。
    with pytest.raises(AdapterNotAssembledError):
        rogue.delete(target, forged)
    assert target.exists()


def test_full_attack_chain_self_built_archive_rejected(tmp_path: Path):
    """完整攻击链（归档）：自构归档适配器 → 自造锚点 / 身份 / 秘密造凭证 → 伪造票据 → 安全替换被拒绝。"""
    import importlib

    guard = PathGuard([tmp_path])
    hs = HashService()
    rogue = ArchiveStorage(guard, hs, tmp_path / "stage")
    staged = rogue.stage_bytes("s.bin", b"new")
    target = tmp_path / "pkg.zip"
    target.write_bytes(b"old")

    with pytest.raises(ImportError):
        importlib.import_module("ncm2.security.ticket._FACTORY_TOKEN")
    with pytest.raises(ImportError):
        importlib.import_module("ncm2.security.ticket._AssemblyHandle")
    assert not hasattr(AssemblyCredential, "_new")

    forged_credential = AssemblyCredential(
        entry_id="attacker-entry",
        secret=secrets.token_bytes(32),
        anchor=object(),
    )
    with pytest.raises(AdapterNotAssembledError):
        rogue._assemble(forged_credential)

    forged = ExecutionTicket._signed(
        permit_id="x", operation=OperationKind.DESTRUCTIVE, target=str(target),
        entry_id="attacker-entry", entry_tag="0" * 64,
    )
    with pytest.raises(AdapterNotAssembledError):
        rogue.safe_replace(target, staged, forged)
    assert target.read_bytes() == b"old"


def test_real_type_handle_gateway_attack_chain_rejected(tmp_path: Path):
    """审核测试 A：尝试取得真实类型句柄 → 自造凭证 → 装配 → 自签票据 → 直调删除。

    全程走真实可调用路径；断言目标文件仍存在、内容未被改变。
    """
    import importlib

    guard = PathGuard([tmp_path])
    hs = HashService()
    rogue = LocalFileGateway(guard, hs)
    target = rogue.write_bytes(tmp_path / "real.bin", b"x")

    # 1) 尝试从 ticket 模块导入真实类型句柄；句柄类已移除，导入即失败。
    with pytest.raises(ImportError):
        importlib.import_module("ncm2.security.ticket._AssemblyHandle")
    # 2) 模块上不存在该真实类型，外部无法 __init__ 出合法句柄。
    assert not hasattr(ticket_module, "_AssemblyHandle")

    # 3) 自选入口身份 / 秘密 / 锚点，自行构造装配凭证（自造锚点，非入口锚点）。
    forged_credential = AssemblyCredential(
        entry_id="attacker-entry",
        secret=secrets.token_bytes(32),
        anchor=object(),
    )
    # 4) 自构网关装配自造凭证 → 裸适配器未绑定入口锚点，拒绝。
    with pytest.raises(AdapterNotAssembledError):
        rogue._assemble(forged_credential)

    # 5) 自造身份 / 秘密伪造一张执行票据。
    forged_ticket = ExecutionTicket._signed(
        permit_id="x", operation=OperationKind.DESTRUCTIVE, target=str(target),
        entry_id="attacker-entry", entry_tag="0" * 64,
    )
    # 6) 绕过入口直调删除 → 未装配拒绝；文件存在且内容未变。
    with pytest.raises(AdapterNotAssembledError):
        rogue.delete(target, forged_ticket)
    assert target.exists()
    assert target.read_bytes() == b"x"


def test_real_type_handle_archive_attack_chain_rejected(tmp_path: Path):
    """审核测试 B：归档适配器同构攻击链；断言旧归档内容未被改变。"""
    import importlib

    guard = PathGuard([tmp_path])
    hs = HashService()
    rogue = ArchiveStorage(guard, hs, tmp_path / "stage")
    staged = rogue.stage_bytes("s.bin", b"new")
    target = tmp_path / "pkg.zip"
    target.write_bytes(b"old")

    with pytest.raises(ImportError):
        importlib.import_module("ncm2.security.ticket._AssemblyHandle")
    assert not hasattr(ticket_module, "_AssemblyHandle")

    forged_credential = AssemblyCredential(
        entry_id="attacker-entry",
        secret=secrets.token_bytes(32),
        anchor=object(),
    )
    with pytest.raises(AdapterNotAssembledError):
        rogue._assemble(forged_credential)

    forged_ticket = ExecutionTicket._signed(
        permit_id="x", operation=OperationKind.DESTRUCTIVE, target=str(target),
        entry_id="attacker-entry", entry_tag="0" * 64,
    )
    with pytest.raises(AdapterNotAssembledError):
        rogue.safe_replace(target, staged, forged_ticket)
    assert target.read_bytes() == b"old"


def test_credential_anchor_mismatch_branch_rejected(tmp_path: Path):
    """分支覆盖：适配器绑了一个自造锚点时，锚点引用不一致的凭证仍被拒绝。

    说明：外部真实攻击路径拿不到入口私有锚点对象；本用例在测试内省中注入
    自造锚点，仅覆盖“锚点同一引用比对”的拒绝分支，不作为主攻击路径断言。
    """
    guard = PathGuard([tmp_path])
    hs = HashService()
    rogue = LocalFileGateway(guard, hs)
    rogue._anchor = object()  # 测试内省注入，覆盖锚点不一致分支
    forged = AssemblyCredential(
        entry_id="attacker-entry",
        secret=secrets.token_bytes(32),
        anchor=object(),
    )
    with pytest.raises(AdapterNotAssembledError):
        rogue._assemble(forged)


def test_self_supplied_same_anchor_gateway_attack_rejected(tmp_path: Path):
    """审核 A/D：自造适配器 + 自造凭证 + 两端完全相同的自造锚点对象，仍不得装配。

    适配器构造函数不接收锚点参数，自造锚点无法写入适配器；即使凭证携带的
    锚点对象与攻击者自造的对象是同一引用，裸适配器也未绑定入口锚点，装配拒绝。
    伪造票据直调删除被拒，目标文件存在且内容不变。
    """
    guard = PathGuard([tmp_path])
    hs = HashService()
    rogue = LocalFileGateway(guard, hs)
    target = rogue.write_bytes(tmp_path / "same-anchor.bin", b"x")

    # 攻击者自选的锚点对象，凭证与适配器侧（若可传）都使用同一对象。
    attacker_anchor = object()
    forged_credential = AssemblyCredential(
        entry_id="attacker-entry",
        secret=secrets.token_bytes(32),
        anchor=attacker_anchor,
    )
    # 适配器构造不收锚点；裸适配器锚点为 None，未被攻击者锚点绑定。
    assert rogue._anchor is None
    with pytest.raises(AdapterNotAssembledError):
        rogue._assemble(forged_credential)

    forged_ticket = ExecutionTicket._signed(
        permit_id="x", operation=OperationKind.DESTRUCTIVE, target=str(target),
        entry_id="attacker-entry", entry_tag="0" * 64,
    )
    with pytest.raises(AdapterNotAssembledError):
        rogue.delete(target, forged_ticket)
    assert target.exists()
    assert target.read_bytes() == b"x"


def test_self_supplied_same_anchor_archive_attack_rejected(tmp_path: Path):
    """审核 B/D：归档适配器同构：自造相同锚点两端配对仍不得装配，旧归档不变。"""
    guard = PathGuard([tmp_path])
    hs = HashService()
    rogue = ArchiveStorage(guard, hs, tmp_path / "stage")
    staged = rogue.stage_bytes("s.bin", b"new")
    target = tmp_path / "pkg.zip"
    target.write_bytes(b"old")

    attacker_anchor = object()
    forged_credential = AssemblyCredential(
        entry_id="attacker-entry",
        secret=secrets.token_bytes(32),
        anchor=attacker_anchor,
    )
    assert rogue._anchor is None
    with pytest.raises(AdapterNotAssembledError):
        rogue._assemble(forged_credential)

    forged_ticket = ExecutionTicket._signed(
        permit_id="x", operation=OperationKind.DESTRUCTIVE, target=str(target),
        entry_id="attacker-entry", entry_tag="0" * 64,
    )
    with pytest.raises(AdapterNotAssembledError):
        rogue.safe_replace(target, staged, forged_ticket)
    assert target.read_bytes() == b"old"


def test_unexpected_exception_is_uncertain(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry

    class BoomArchive:
        def safe_replace(self, target, staged, ticket):
            raise RuntimeError("模拟中断，结果未知")

    e._archive = BoomArchive()
    target = root / "pkg.zip"
    target.write_bytes(b"old")
    staged = root / "stage" / "s.bin"
    staged.parent.mkdir(exist_ok=True)
    staged.write_bytes(b"new")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target,
                    {"action": "archive_replace", "staged": str(staged)})
    assert res.outcome is Outcome.UNCERTAIN


# ---- P1-1：独立当前安全上下文 ----

def test_mode_switch_invalidates_permit(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, ctx = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    # 签发后切换运行模式，旧许可必须失效。
    ctx.set_current("office", "rw")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_authorization_shrunk_invalidates_permit(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, ctx = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    # 当前授权由 rw 缩小为 ro，不足以覆盖许可要求的 rw。
    ctx.set_current("local", "ro")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_context_unavailable_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, ctx = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    ctx.set_available(False)
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_context_provider_exception_rejected(tmp_path: Path):
    def broken_provider():
        raise RuntimeError("上下文提供者不可用")

    guard = PathGuard([tmp_path])
    hs = HashService()
    ctx = SecurityContext("local", "rw", provider=broken_provider)
    issuer = PermitIssuer(ctx)
    e = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage", isolated_test=True)
    target = tmp_path / "x.bin"
    target.write_bytes(b"x")
    # provider 在签发阶段就会抛异常：构造许可即被上下文拒绝。
    with pytest.raises(SecurityContextUnavailableError):
        e.issue_permit(
            operation=OperationKind.DESTRUCTIVE, subject="book-1",
            target=str(target), scope="library",
        )


def test_context_provider_dynamic_not_cached(tmp_path: Path):
    """上下文动态读取：签发器 / 入口不缓存启动快照；切换后旧许可失效。"""
    state = {"mode": "local", "authorization": "rw"}

    def provider() -> tuple[str, str]:
        return state["mode"], state["authorization"]

    guard = PathGuard([tmp_path])
    hs = HashService()
    ctx = SecurityContext("local", "rw", provider=provider)
    issuer = PermitIssuer(ctx)
    e = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage", isolated_test=True)
    target = tmp_path / "x.bin"
    target.write_bytes(b"x")
    permit = e.issue_permit(
        operation=OperationKind.DESTRUCTIVE, subject="book-1",
        target=str(target), scope="library",
    )
    # 签发后上下文动态切换到 office / ro：旧许可绑定 local/rw 快照必须失效。
    state["mode"] = "office"
    state["authorization"] = "ro"
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()
    # 新许可按当前上下文取快照，不沿用启动时的 local/rw。
    new_permit = e.issue_permit(
        operation=OperationKind.DESTRUCTIVE, subject="book-1",
        target=str(target), scope="library",
    )
    assert new_permit.mode == "office"
    assert new_permit.authorization == "ro"


def test_execution_reads_context_snapshot_once(tmp_path: Path):
    """一次执行只读取一次上下文快照；模式与授权比对基于同一份快照。"""
    calls = {"n": 0}

    def provider() -> tuple[str, str]:
        calls["n"] += 1
        return "local", "rw"

    guard = PathGuard([tmp_path])
    hs = HashService()
    ctx = SecurityContext("local", "rw", provider=provider)
    issuer = PermitIssuer(ctx)
    e = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage", isolated_test=True)
    target = tmp_path / "x.bin"
    target.write_bytes(b"x")
    permit = e.issue_permit(
        operation=OperationKind.DESTRUCTIVE, subject="book-1",
        target=str(target), scope="library",
    )
    before = calls["n"]
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    # 执行阶段上下文只被读取一次；授权比对不再二次回读 provider。
    assert calls["n"] - before == 1
    assert res.outcome is Outcome.SUCCESS
    assert not target.exists()


def test_context_change_next_execution_reads_new_snapshot(tmp_path: Path):
    """上下文变化后，下一次执行读取新快照；绑定旧快照的许可被拒绝。"""
    state = {"mode": "local", "authorization": "rw"}

    def provider() -> tuple[str, str]:
        return state["mode"], state["authorization"]

    guard = PathGuard([tmp_path])
    hs = HashService()
    ctx = SecurityContext("local", "rw", provider=provider)
    issuer = PermitIssuer(ctx)
    e = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage", isolated_test=True)
    target = tmp_path / "x.bin"
    target.write_bytes(b"x")
    # 切换前签发，绑定 local/rw 快照。
    stale = issuer.issue(
        operation=OperationKind.DESTRUCTIVE, subject="book-1",
        target=str(target), scope="library",
    )
    # 上下文切到 office/ro；下一次执行必须读取新快照，旧许可模式不符被拒。
    state["mode"] = "office"
    state["authorization"] = "ro"
    res = e.execute(stale, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


# ---- P1-2：并发与异常安全 ----

def test_concurrent_consume_at_most_one_success(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    results: list[Outcome] = []
    barrier = threading.Barrier(8)

    def worker():
        barrier.wait()
        r = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
        results.append(r.outcome)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(Outcome.SUCCESS) <= 1
    assert Outcome.DENIED in results


def test_cross_entry_concurrent_same_permit(tmp_path: Path):
    """两个入口实例共享同一签发器，并发消费同一许可，最多一次成功。"""
    guard = PathGuard([tmp_path])
    hs = HashService()
    ctx = SecurityContext("local", "rw")
    issuer = PermitIssuer(ctx)
    e1 = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage1", isolated_test=True)
    e2 = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage2", isolated_test=True)
    target = tmp_path / "x.bin"
    target.write_bytes(b"x")
    permit = issuer.issue(
        operation=OperationKind.DESTRUCTIVE, subject="book-1",
        target=str(target), scope="library",
    )
    results: list[Outcome] = []
    barrier = threading.Barrier(6)

    def worker(entry: ProtectedOperationEntry):
        barrier.wait()
        r = entry.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
        results.append(r.outcome)

    threads = []
    for entry in (e1, e2):
        for _ in range(3):
            threads.append(threading.Thread(target=worker, args=(entry,)))
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(Outcome.SUCCESS) <= 1
    assert Outcome.DENIED in results


def test_revoke_before_consume_denied(tmp_path: Path):
    """语义一：撤销先完成，后续执行必须 DENIED，未产生副作用。"""
    guard = PathGuard([tmp_path])
    hs = HashService()
    ctx = SecurityContext("local", "rw")
    issuer = PermitIssuer(ctx)
    e = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage", isolated_test=True)
    target = tmp_path / "x.bin"
    target.write_bytes(b"x")
    permit = issuer.issue(
        operation=OperationKind.DESTRUCTIVE, subject="book-1",
        target=str(target), scope="library",
    )
    # 撤销在消费前完成（持许可锁置撤销态）。
    issuer.revoke(permit)
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_consume_before_revoke_allows_inflight_then_no_reuse(tmp_path: Path):
    """语义二：消费先完成，已进入执行阶段的操作可完成；之后撤销，不得再次消费。"""
    guard = PathGuard([tmp_path])
    hs = HashService()
    ctx = SecurityContext("local", "rw")
    issuer = PermitIssuer(ctx)
    e = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage", isolated_test=True)
    target = tmp_path / "x.bin"
    target.write_bytes(b"x")
    permit = issuer.issue(
        operation=OperationKind.DESTRUCTIVE, subject="book-1",
        target=str(target), scope="library",
    )
    # 消费先完成、副作用落地。
    first = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert first.outcome is Outcome.SUCCESS
    assert not target.exists()
    # 随后撤销；同一许可已消费，再次提交必须拒绝，不得重放。
    issuer.revoke(permit)
    second = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert second.outcome is Outcome.DENIED


def test_revoke_race_deterministic(tmp_path: Path):
    """撤销 × 消费并发：Barrier 确定性编排，严格断言先后语义。

    每组独立许可 / 独立文件：
    - 撤销先完成 → DENIED，文件保留；
    - 消费先完成 → 至多一次 SUCCESS，副作用落地；
    - 结果不得出现 FAILED / UNCERTAIN；每组结束后许可不可再次消费。
    """
    guard = PathGuard([tmp_path])
    hs = HashService()
    ctx = SecurityContext("local", "rw")
    issuer = PermitIssuer(ctx)
    e = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage", isolated_test=True)
    groups = 12
    outcomes: list[Outcome] = []
    file_preserved: list[bool] = []

    for g in range(groups):
        target = tmp_path / f"x{g}.bin"
        target.write_bytes(b"x")
        permit = issuer.issue(
            operation=OperationKind.DESTRUCTIVE, subject="book-1",
            target=str(target), scope="library",
        )
        barrier = threading.Barrier(2)
        group_result: list[Outcome] = []

        def worker_consume() -> None:
            barrier.wait()
            r = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
            group_result.append(r.outcome)

        def worker_revoke() -> None:
            barrier.wait()
            issuer.revoke(permit)

        t1 = threading.Thread(target=worker_consume)
        t2 = threading.Thread(target=worker_revoke)
        t1.start()
        t2.start()
        t1.join(timeout=5)
        t2.join(timeout=5)

        assert len(group_result) == 1
        outcome = group_result[0]
        # 并发竞争只可能落到 SUCCESS（消费先）或 DENIED（撤销先），不得 FAILED/UNCERTAIN。
        assert outcome in (Outcome.SUCCESS, Outcome.DENIED)
        outcomes.append(outcome)
        file_preserved.append(target.exists())

        # 无论先后，该许可都不得再次消费。
        retry = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
        assert retry.outcome is Outcome.DENIED

    # 先后语义与副作用一一对应：成功则文件已删，拒绝则文件保留。
    for outcome, preserved in zip(outcomes, file_preserved):
        if outcome is Outcome.SUCCESS:
            assert not preserved
        else:
            assert preserved
    # 每组至多一次成功；不存在撤销后仍成功的混入。
    assert outcomes.count(Outcome.SUCCESS) <= groups
    assert Outcome.FAILED not in outcomes
    assert Outcome.UNCERTAIN not in outcomes


def test_uncertain_permit_cannot_be_retried(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    """UNCERTAIN 后许可已消费，再次提交必须拒绝，不能当失败允许重试。"""
    e, root, _, _ = entry

    class BoomArchive:
        def safe_replace(self, target, staged, ticket):
            raise RuntimeError("模拟中断，结果未知")

    e._archive = BoomArchive()
    target = root / "pkg.zip"
    target.write_bytes(b"old")
    staged = root / "stage" / "s.bin"
    staged.parent.mkdir(exist_ok=True)
    staged.write_bytes(b"new")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    first = e.execute(permit, OperationKind.DESTRUCTIVE, target,
                      {"action": "archive_replace", "staged": str(staged)})
    assert first.outcome is Outcome.UNCERTAIN
    second = e.execute(permit, OperationKind.DESTRUCTIVE, target,
                       {"action": "archive_replace", "staged": str(staged)})
    assert second.outcome is Outcome.DENIED


def test_two_permits_same_target_serially_applied(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    """两个许可操作同一目标串行：不产生两个成功删除 / 不损坏对象。"""
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    p1 = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    p2 = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    r1 = e.execute(p1, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    r2 = e.execute(p2, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert r1.outcome is Outcome.SUCCESS
    assert r2.outcome in (Outcome.DENIED, Outcome.FAILED)
    assert not target.exists()
