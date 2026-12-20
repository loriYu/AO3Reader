"""M4 ArchiveStorage / BackupStorage 测试：暂存回读校验、未装配拒绝、占位边界。

安全替换的合法成功路径经统一执行入口验证（见 test_entry_point.py）；
本文件只覆盖暂存 / 回读 / 校验能力与未装配、无凭证直调拒绝边界。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.core.archive_storage import ArchiveError, ArchiveStorage
from ncm2.core.backup_storage import BackupStorage, BackupStoragePlaceholder
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.security import AdapterNotAssembledError, NoPermitError


@pytest.fixture()
def arch(tmp_path: Path):
    guard = PathGuard([tmp_path])
    hs = HashService()
    return ArchiveStorage(guard, hs, tmp_path / "stage"), tmp_path, hs


def test_stage_and_read_back(arch: tuple[ArchiveStorage, Path, HashService]):
    a, _, hs = arch
    staged = a.stage_bytes("entry.bin", b"archive-body")
    assert a.read_back(staged) == b"archive-body"
    assert a.verify(staged) == hs.hash_bytes(b"archive-body")


def test_safe_replace_unassembled_rejects(arch: tuple[ArchiveStorage, Path, HashService]):
    a, root, _ = arch
    target = root / "pkg.zip"
    target.write_bytes(b"old")
    staged = a.stage_bytes("new.bin", b"new")
    with pytest.raises(AdapterNotAssembledError):
        a.safe_replace(target, staged, None)
    assert target.read_bytes() == b"old"


def test_assembled_archive_without_ticket_rejects(tmp_path: Path):
    guard = PathGuard([tmp_path])
    hs = HashService()
    from ncm2.security.entry_point import ProtectedOperationEntry
    from ncm2.security.issuer import PermitIssuer
    from ncm2.security.sec_context import SecurityContext

    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    entry = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage", isolated_test=True)
    a = entry._archive
    target = tmp_path / "pkg.zip"
    target.write_bytes(b"old")
    staged = a.stage_bytes("new.bin", b"new")
    with pytest.raises(NoPermitError):
        a.safe_replace(target, staged, None)
    assert target.read_bytes() == b"old"


def test_backup_placeholder_satisfies_protocol():
    placeholder = BackupStoragePlaceholder()
    assert isinstance(placeholder, BackupStorage)


def test_backup_placeholder_not_implemented():
    placeholder = BackupStoragePlaceholder()
    with pytest.raises(NotImplementedError):
        placeholder.backup("db", {"data": b"x"})
    with pytest.raises(NotImplementedError):
        placeholder.restore({"ref": "db"})
