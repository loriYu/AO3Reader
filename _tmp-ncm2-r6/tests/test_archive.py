"""M4 ArchiveStorage / BackupStorage 测试：暂存回读校验、安全替换、占位边界。"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.core.archive_storage import ArchiveError, ArchiveStorage
from ncm2.core.backup_storage import BackupStorage, BackupStoragePlaceholder
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.security import NoPermitError, OperationKind, Permit
from ncm2.security.issuer import PermitIssuer


@pytest.fixture()
def arch(tmp_path: Path):
    guard = PathGuard([tmp_path])
    hs = HashService()
    return ArchiveStorage(guard, hs, tmp_path / "stage", assembled=True), tmp_path, hs


def make_permit(target: Path) -> Permit:
    issuer = PermitIssuer(mode="local", authorization="rw")
    return issuer.issue(
        operation=OperationKind.DESTRUCTIVE,
        subject="book-1",
        target=str(target),
        scope="library",
    )


def test_stage_and_read_back(arch: tuple[ArchiveStorage, Path, HashService]):
    a, _, hs = arch
    staged = a.stage_bytes("entry.bin", b"archive-body")
    assert a.read_back(staged) == b"archive-body"
    assert a.verify(staged) == hs.hash_bytes(b"archive-body")


def test_safe_replace_requires_permit(arch: tuple[ArchiveStorage, Path, HashService]):
    a, root, _ = arch
    target = root / "pkg.zip"
    target.write_bytes(b"old")
    staged = a.stage_bytes("new.bin", b"new")
    with pytest.raises(NoPermitError):
        a.safe_replace(target, staged, None)
    assert target.read_bytes() == b"old"


def test_safe_replace_with_permit(arch: tuple[ArchiveStorage, Path, HashService]):
    a, root, _ = arch
    target = root / "pkg.zip"
    target.write_bytes(b"old")
    staged = a.stage_bytes("new.bin", b"new")
    a.safe_replace(target, staged, make_permit(target))
    assert target.read_bytes() == b"new"


def test_backup_placeholder_satisfies_protocol():
    placeholder = BackupStoragePlaceholder()
    assert isinstance(placeholder, BackupStorage)


def test_backup_placeholder_not_implemented():
    placeholder = BackupStoragePlaceholder()
    with pytest.raises(NotImplementedError):
        placeholder.backup("db", {"data": b"x"})
    with pytest.raises(NotImplementedError):
        placeholder.restore({"ref": "db"})
