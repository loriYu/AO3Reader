"""D6-A · 入口审计 fail-closed 边界定向测试（隔离环境，R4 §3.1.1 / §8.2-5/6）。

- 生产形态受保护写在执行前必须装配审计服务；缺失即 fail-closed 拒绝，零写入副作用；
- 隔离测试形态（``isolated_test=True``）保留既有旧链兼容豁免，不强制审计服务；
- 只读查询不占写审计 / 授权，缺服务不拦截（对齐 D4 只读口径）。

全程 ``tmp_path`` 隔离目录，不连接真实云盘、不写正式库。
"""

from __future__ import annotations

from pathlib import Path

from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.security import Outcome, SecurityContext
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.permit import OperationKind


def _bare(root: Path, *, isolated_test: bool, audit=None) -> ProtectedOperationEntry:
    guard = PathGuard([root])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(
        guard, hs, issuer, ctx, root / "stage",
        isolated_test=isolated_test, audit_service=audit,
    )


def test_production_missing_audit_service_blocks_write_zero_side_effect(tmp_path: Path):
    """生产形态未装配审计服务：写 / 副作用 fail-closed，目标不落盘。"""
    entry = _bare(tmp_path, isolated_test=False, audit=None)
    target = tmp_path / "prod-audit-blocked.txt"

    res = entry.execute(None, OperationKind.WRITE, target, {"data": b"x"})

    assert res.outcome is Outcome.DENIED
    assert "审计服务" in res.reason
    assert not target.exists()


def test_isolated_test_exempt_without_audit_service(tmp_path: Path):
    """隔离测试形态：无审计服务保留旧当场凭证链兼容，既有豁免行为不变。"""
    entry = _bare(tmp_path, isolated_test=True, audit=None)
    target = tmp_path / "legacy-audit.txt"
    permit = entry.issue_permit(
        operation=OperationKind.WRITE, subject="book-1",
        target=str(target), scope="library",
    )

    res = entry.execute(permit, OperationKind.WRITE, target, {"data": b"legacy"})
    assert res.ok, res.reason
    assert target.read_bytes() == b"legacy"


def test_production_missing_audit_does_not_block_read_only(tmp_path: Path):
    """只读查询不占写审计：生产缺审计服务仍可只读核验放行。"""
    entry = _bare(tmp_path, isolated_test=False, audit=None)
    target = tmp_path / "read.txt"
    target.write_bytes(b"hello")
    permit = entry.issue_permit(
        operation=OperationKind.READ_ONLY_QUERY, subject="book-1",
        target=str(target), scope="library",
    )

    res = entry.execute(permit, OperationKind.READ_ONLY_QUERY, target)
    assert res.ok
    assert res.payload == b"hello"
