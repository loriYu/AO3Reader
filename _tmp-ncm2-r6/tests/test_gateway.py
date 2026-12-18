"""M4 LocalFileGateway 测试：受控读写/复制/改名、越界拒绝、受保护副作用需许可。"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.core.hash_service import HashService
from ncm2.core.local_gateway import GatewayError, LocalFileGateway
from ncm2.core.path_guard import PathGuard, PathGuardError
from ncm2.security import NoPermitError, OperationKind, Permit
from ncm2.security.issuer import PermitIssuer


@pytest.fixture()
def gw(tmp_path: Path):
    guard = PathGuard([tmp_path])
    hs = HashService()
    return LocalFileGateway(guard, hs, assembled=True), tmp_path


def make_permit(target: Path) -> Permit:
    issuer = PermitIssuer(mode="local", authorization="rw")
    return issuer.issue(
        operation=OperationKind.DESTRUCTIVE,
        subject="book-1",
        target=str(target),
        scope="library",
    )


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


def test_delete_requires_permit(gw: tuple[LocalFileGateway, Path]):
    g, root = gw
    p = g.write_bytes(root / "del.bin", b"x")
    with pytest.raises(NoPermitError):
        g.delete(p, None)
    assert p.exists()


def test_delete_with_permit(gw: tuple[LocalFileGateway, Path]):
    g, root = gw
    p = g.write_bytes(root / "del.bin", b"x")
    g.delete(p, make_permit(p))
    assert not p.exists()


def test_overwrite_replace_requires_permit(gw: tuple[LocalFileGateway, Path]):
    g, root = gw
    target = g.write_bytes(root / "t.bin", b"old")
    staged = g.write_bytes(root / "s.bin", b"new")
    with pytest.raises(NoPermitError):
        g.overwrite_replace(target, staged, None)
    assert target.read_bytes() == b"old"


def test_overwrite_replace_with_permit(gw: tuple[LocalFileGateway, Path]):
    g, root = gw
    target = g.write_bytes(root / "t.bin", b"old")
    staged = g.write_bytes(root / "s.bin", b"new")
    g.overwrite_replace(target, staged, make_permit(target))
    assert target.read_bytes() == b"new"
