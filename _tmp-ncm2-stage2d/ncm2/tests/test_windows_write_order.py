"""NCM2 · UV-7B · Windows FileFallback 写入时序接缝测试（仅 win32）。

R4 时序口径：CREATE_NEW 空文件 → 创建句柄存活期内 ACL 收紧 + 复核 → 复核通过后才
写秘密信封 → 关闭句柄。本文件用 monkeypatch 替换 signing 命名空间内的 win_acl 接缝，
只断言调用顺序与次数，不触碰真实 signing.bin / 正式库；非 Windows 一律 skip。

安全断言：
- ACL 未通过前，秘密写入函数调用次数必须为 0；
- ACL 通过后才发生秘密写入；
- ACL 收紧 / 复核失败、写入失败都 fail-closed，不返回可信 SigningMaterial；
- 句柄在 ACL 阶段与秘密写入期间保持存活，失败时被释放。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

import ncm2.security.signing as signing_mod
from ncm2.security.signing import (
    FileFallbackSigningStore,
    SigningStoreUnavailableError,
)
from ncm2.security.win_acl import WindowsAclError

_win_only = pytest.mark.skipif(
    sys.platform != "win32", reason="win32 写入时序接缝，POSIX 路径由 test_uv7b 覆盖",
)


def _patch_win32(monkeypatch, tmp_path, *, acl_ok: bool, write_ok: bool):
    """替换 signing 命名空间内的 win_acl 接缝，返回调用顺序与计数。"""
    order: list[str] = []
    calls = {"open": 0, "acl": 0, "write": 0, "close": 0}
    fake_handle = 42

    def fake_open(path: str):
        order.append("open")
        calls["open"] += 1
        return fake_handle

    def fake_acl(handle: int):
        order.append("acl")
        calls["acl"] += 1
        if not acl_ok:
            raise WindowsAclError("模拟 ACL 未满足独占边界（含兜底后仍不满足）")

    def fake_write(handle: int, data: bytes):
        order.append("write")
        calls["write"] += 1
        if not write_ok:
            raise WindowsAclError("模拟秘密写入失败")

    def fake_close(handle: int):
        order.append("close")
        calls["close"] += 1

    monkeypatch.setattr(signing_mod, "open_exclusive_secret_file", fake_open)
    monkeypatch.setattr(
        signing_mod, "verify_or_restrict_exclusive_acl_handle", fake_acl
    )
    monkeypatch.setattr(signing_mod, "write_secret_file", fake_write)
    monkeypatch.setattr(signing_mod, "close_secret_file", fake_close)
    monkeypatch.setattr(signing_mod, "discard_partial_file", lambda path: None)
    return order, calls


@_win_only
def test_write_happens_only_after_acl_ok(monkeypatch, tmp_path: Path) -> None:
    """ACL 通过后才写秘密；调用顺序 open → acl → write → close。"""
    order, calls = _patch_win32(monkeypatch, tmp_path, acl_ok=True, write_ok=True)
    path = tmp_path / "signing.json"
    material = FileFallbackSigningStore(path, enabled=True).load()
    assert material is not None
    assert order == ["open", "acl", "write", "close"]
    assert calls["write"] == 1
    assert calls["acl"] == 1
    assert calls["close"] == 1


@_win_only
def test_no_secret_write_when_acl_rejected(monkeypatch, tmp_path: Path) -> None:
    """ACL 未通过时，秘密写入调用次数为 0；顺序止步于 acl 后 close。"""
    order, calls = _patch_win32(monkeypatch, tmp_path, acl_ok=False, write_ok=True)
    path = tmp_path / "signing.json"
    with pytest.raises(SigningStoreUnavailableError):
        FileFallbackSigningStore(path, enabled=True).load()
    assert calls["write"] == 0
    assert "write" not in order
    assert order == ["open", "acl", "close"]
    assert calls["acl"] == 1


@_win_only
def test_reject_when_acl_restrict_still_fails(monkeypatch, tmp_path: Path) -> None:
    """兜底收紧后 ACL 仍不满足时，拒绝且不写秘密（不返回材料）。"""
    order, calls = _patch_win32(monkeypatch, tmp_path, acl_ok=False, write_ok=True)
    path = tmp_path / "signing.json"
    with pytest.raises(SigningStoreUnavailableError):
        FileFallbackSigningStore(path, enabled=True).load()
    assert calls["write"] == 0
    assert "write" not in order


@_win_only
def test_write_failure_does_not_return_material(monkeypatch, tmp_path: Path) -> None:
    """ACL 已通过但写入失败：抛错，不返回可信 SigningMaterial。"""
    order, calls = _patch_win32(monkeypatch, tmp_path, acl_ok=True, write_ok=False)
    path = tmp_path / "signing.json"
    with pytest.raises(SigningStoreUnavailableError):
        FileFallbackSigningStore(path, enabled=True).load()
    # ACL 阶段已完成，写入阶段失败；句柄被释放。
    assert order == ["open", "acl", "write", "close"]
    assert calls["close"] == 1


@_win_only
def test_handle_closed_when_acl_rejected(monkeypatch, tmp_path: Path) -> None:
    """ACL 失败时句柄必须被释放（close 被调用），不泄漏半成品句柄。"""
    order, calls = _patch_win32(monkeypatch, tmp_path, acl_ok=False, write_ok=True)
    path = tmp_path / "signing.json"
    with pytest.raises(SigningStoreUnavailableError):
        FileFallbackSigningStore(path, enabled=True).load()
    assert calls["close"] == 1


@_win_only
def test_create_file_uses_no_share_mode(monkeypatch, tmp_path: Path) -> None:
    """创建阶段 CreateFileW share mode 必须为 0（不共享）：ACL 收紧与复核完成前，
    禁止其他进程打开、修改或删除该空文件。其余 OpenExisting 夹具不在本断言范围。
    """
    import ncm2.security.win_acl as win_acl_mod

    real_kernel = win_acl_mod._kernel32()
    captured: list[dict] = []

    class _FakeKernel:
        def __init__(self, real: object) -> None:
            self._real = real

        def CreateFileW(self, path, access, share, sa, disp, flags, tmpl):
            captured.append(
                {"access": access, "share": share, "sa": sa, "disp": disp}
            )
            return self._real.CreateFileW(path, access, share, sa, disp, flags, tmpl)

        def __getattr__(self, name: str):
            return getattr(self._real, name)

    monkeypatch.setattr(win_acl_mod, "_KERNEL32", _FakeKernel(real_kernel))

    path = tmp_path / "signing.json"
    FileFallbackSigningStore(path, enabled=True).load()

    creates = [c for c in captured if c["disp"] == win_acl_mod.CREATE_NEW]
    assert len(creates) == 1, f"预期 1 次 CREATE_NEW，实际 {len(creates)}"
    assert creates[0]["share"] == win_acl_mod.FILE_SHARE_NONE == 0
