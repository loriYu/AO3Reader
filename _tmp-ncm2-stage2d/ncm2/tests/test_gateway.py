"""M4 LocalFileGateway 测试：受控读写/复制/改名、越界拒绝、未装配拒绝直调副作用。

受保护副作用的合法成功路径经统一执行入口验证（见 test_entry_point.py）；
本文件只覆盖适配器自身的只读 / 可逆能力与未装配 / 无凭证直调拒绝边界。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.core.hash_service import HashService
from ncm2.core.local_gateway import GatewayError, LocalFileGateway
from ncm2.core.path_guard import PathGuard, PathGuardError
from ncm2.security import AdapterNotAssembledError, NoPermitError


@pytest.fixture()
def gw(tmp_path: Path):
    # 业务直接实例化的适配器处于未装配状态（构造函数不提供装配开关）。
    guard = PathGuard([tmp_path])
    hs = HashService()
    return LocalFileGateway(guard, hs), tmp_path


def test_write_and_read_bytes(gw: tuple[LocalFileGateway, Path]):
    g, root = gw
    p = g.write_bytes(root / "a.bin", b"hello ncm2")
    assert g.read_bytes(p) == b"hello ncm2"


def test_write_and_read_text(gw: tuple[LocalFileGateway, Path]):
    g, root = gw
    g.write_text(root / "a.txt", "正文内容")
    assert g.read_text(root / "a.txt") == "正文内容"


def test_hash_file_matches(gw: tuple[LocalFileGateway, Path]):
    g, root = gw
    p = g.write_bytes(root / "h.bin", b"abc")
    assert g.hash_file(p) == HashService.hash_bytes(b"abc")


def test_copy(gw: tuple[LocalFileGateway, Path]):
    g, root = gw
    src = g.write_bytes(root / "src.bin", b"data")
    dst = g.copy(src, root / "dst.bin")
    assert dst.read_bytes() == b"data"


def test_rename(gw: tuple[LocalFileGateway, Path]):
    g, root = gw
    src = g.write_bytes(root / "old.bin", b"x")
    dst = g.rename(src, root / "new.bin")
    assert dst.exists()
    assert not src.exists()


def test_outside_root_write_rejected(gw: tuple[LocalFileGateway, Path], tmp_path: Path):
    g, root = gw
    outside = tmp_path.parent / "ncm2_evil.bin"
    with pytest.raises(PathGuardError):
        g.write_bytes(outside, b"x")


def test_delete_unassembled_rejects(gw: tuple[LocalFileGateway, Path]):
    g, root = gw
    p = g.write_bytes(root / "del.bin", b"x")
    # 未装配适配器：即便不提供凭证，也先在装配闸门拒绝。
    with pytest.raises(AdapterNotAssembledError):
        g.delete(p, None)
    assert p.exists()


def test_overwrite_unassembled_rejects(gw: tuple[LocalFileGateway, Path]):
    g, root = gw
    target = g.write_bytes(root / "t.bin", b"old")
    staged = g.write_bytes(root / "s.bin", b"new")
    with pytest.raises(AdapterNotAssembledError):
        g.overwrite_replace(target, staged, None)
    assert target.read_bytes() == b"old"


def test_assembled_adapter_without_ticket_rejects(tmp_path: Path):
    """拿到入口装配后的适配器，绕过入口直接调用且无执行凭证 → 拒绝。"""
    guard = PathGuard([tmp_path])
    hs = HashService()
    from ncm2.security.issuer import PermitIssuer
    from ncm2.security.sec_context import SecurityContext
    from ncm2.security.entry_point import ProtectedOperationEntry

    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    entry = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage", isolated_test=True)
    g = entry._gateway
    p = g.write_bytes(tmp_path / "x.bin", b"x")
    with pytest.raises(NoPermitError):
        g.delete(p, None)
    assert p.exists()
