"""M2 PathGuard 测试：根边界、穿越、非法字符、重解析点、快照。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from ncm2.core.path_guard import PathGuard, PathGuardError


@pytest.fixture()
def workspace(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "library"
    root.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    (root / "note.txt").write_text("ok", encoding="utf-8")
    return root, other


def test_inside_root_passes(workspace: tuple[Path, Path]):
    root, _ = workspace
    guard = PathGuard([root])
    resolved = guard.resolve(root / "note.txt")
    assert resolved.is_absolute()
    assert resolved == (root / "note.txt").resolve()


def test_traversal_rejected(workspace: tuple[Path, Path]):
    root, other = workspace
    guard = PathGuard([root])
    evil = root / ".." / other.name / "note.txt"
    with pytest.raises(PathGuardError):
        guard.resolve(evil)


def test_absolute_outside_rejected(workspace: tuple[Path, Path]):
    root, other = workspace
    guard = PathGuard([root])
    with pytest.raises(PathGuardError):
        guard.resolve(other / "note.txt")


def test_relative_collapse_normalized(workspace: tuple[Path, Path]):
    root, _ = workspace
    guard = PathGuard([root])
    folded = root / "sub" / ".." / "note.txt"
    resolved = guard.resolve(folded)
    assert resolved == (root / "note.txt").resolve()


def test_multi_root_accepts_second_root(workspace: tuple[Path, Path]):
    root, other = workspace
    guard = PathGuard([root, other])
    assert guard.resolve(other / "note.txt") == (other / "note.txt").resolve()


@pytest.mark.parametrize("bad", ["?", "*", "<", ">", '"', "|"])
def test_illegal_characters_rejected(workspace: tuple[Path, Path], bad: str):
    root, _ = workspace
    guard = PathGuard([root])
    with pytest.raises(PathGuardError):
        guard.resolve(root / f"bad{bad}name.txt")


def test_empty_path_rejected(workspace: tuple[Path, Path]):
    root, _ = workspace
    guard = PathGuard([root])
    with pytest.raises(PathGuardError):
        guard.resolve("")


def test_symlink_outside_rejected(workspace: tuple[Path, Path]):
    root, other = workspace
    link = root / "escape.lnk"
    try:
        os.symlink(other / "note.txt", link)
    except OSError as exc:
        pytest.skip(f"当前环境不允许创建符号链接: {exc}")
    guard = PathGuard([root])
    with pytest.raises(PathGuardError):
        guard.resolve(link)


def test_snapshot_existing(workspace: tuple[Path, Path]):
    root, _ = workspace
    guard = PathGuard([root])
    snap = guard.snapshot(root / "note.txt")
    assert snap.exists
    assert snap.size == len("ok")
    assert snap.inode is not None
    assert snap.mtime_ns is not None


def test_snapshot_missing(workspace: tuple[Path, Path]):
    root, _ = workspace
    guard = PathGuard([root])
    snap = guard.snapshot(root / "absent.bin")
    assert not snap.exists
    assert snap.inode is None


def test_no_roots_rejected(tmp_path: Path):
    with pytest.raises(ValueError):
        PathGuard([])
