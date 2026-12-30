"""NCM2 · UV-7B · Windows NTFS FileFallback 独占 ACL 定向测试（仅真实 Windows 实机）。

口径：
- 全部夹具只使用 ``tmp_path`` 下新建的隔离秘密文件；不打开真实 trial DB、
  ``ncm2_signing.bin``、N1 正式库、既有隔离库或云端。
- 本文件只在 ``win32`` 执行；非 Windows 一律 skip，不冒充通过。
- happy path 用真实 NTFS 文件 + 真实 DACL 读写；越权 / 继承放开 / 身份不符 / 读不到
  等反例均由 advapi32 真实构造，不以 mock 作为 ACL 最终证据。
- 单用户机器无法切换到另一主体身份 ``open`` 文件；"不可信主体无法读取/修改"的证据
  来自 DACL 枚举：除所有者 + Administrators 外不得出现持访问权的允许 ACE。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from ncm2.security.signing import (
    FileFallbackSigningStore,
    SigningStoreUnavailableError,
)
from ncm2.security.win_acl import (
    WinBuiltinUsersSid,
    WinLocalSystemSid,
    WinWorldSid,
    WindowsAclError,
    add_well_known_allowed_ace,
    assert_windows_owner_exclusive_acl,
    unprotect_dacl,
    well_known_sid,
)

_win_only = pytest.mark.skipif(
    sys.platform != "win32", reason="需真实 Windows NTFS ACL 实机验收",
)

FILE_GENERIC_READ = 0x120089
FILE_GENERIC_WRITE = 0x120116


@_win_only
def test_file_fallback_writes_and_passes_acl(tmp_path: Path) -> None:
    """正常隔离目录：写入收紧 ACL 后复查通过，二次读取材料一致。"""
    path = tmp_path / "signing.json"
    first = FileFallbackSigningStore(path, enabled=True).load()
    # 复查：DACL 满足当前用户 + Administrators 独占边界。
    assert_windows_owner_exclusive_acl(str(path))
    second = FileFallbackSigningStore(path, enabled=True).load()
    assert second == first


@_win_only
def test_acl_rejects_everyone_allowed_read(tmp_path: Path) -> None:
    """反例：给 Everyone 追加允许读 ACE → 复查必须拒绝。"""
    path = tmp_path / "signing.json"
    FileFallbackSigningStore(path, enabled=True).load()
    add_well_known_allowed_ace(str(path), WinWorldSid, FILE_GENERIC_READ)
    with pytest.raises(WindowsAclError):
        assert_windows_owner_exclusive_acl(str(path))


@_win_only
def test_acl_rejects_users_allowed_write(tmp_path: Path) -> None:
    """反例：给内置 Users 组追加允许写 ACE → 复查必须拒绝。"""
    path = tmp_path / "signing.json"
    FileFallbackSigningStore(path, enabled=True).load()
    add_well_known_allowed_ace(str(path), WinBuiltinUsersSid, FILE_GENERIC_WRITE)
    with pytest.raises(WindowsAclError):
        assert_windows_owner_exclusive_acl(str(path))


@_win_only
def test_acl_rejects_unprotected_inheritance(tmp_path: Path) -> None:
    """反例：解除 DACL 继承保护，父目录 ACE 可继承下来 → 复查必须拒绝。"""
    path = tmp_path / "signing.json"
    FileFallbackSigningStore(path, enabled=True).load()
    unprotect_dacl(str(path))
    with pytest.raises(WindowsAclError):
        assert_windows_owner_exclusive_acl(str(path))


@_win_only
def test_acl_rejects_missing_path(tmp_path: Path) -> None:
    """反例：文件不存在 / ACL 读不到 → fail-closed，不视为安全。"""
    missing = tmp_path / "nope.json"
    with pytest.raises(WindowsAclError):
        assert_windows_owner_exclusive_acl(str(missing))


@_win_only
def test_acl_rejects_mismatched_owner_identity(tmp_path: Path) -> None:
    """接缝反例：注入与文件所有者不符的身份（本地 System）→ 身份不确定拒绝。"""
    path = tmp_path / "signing.json"
    FileFallbackSigningStore(path, enabled=True).load()
    system_sid = well_known_sid(WinLocalSystemSid)
    with pytest.raises(WindowsAclError):
        assert_windows_owner_exclusive_acl(str(path), current_sid=system_sid)


@_win_only
def test_acl_rejects_after_external_modification(tmp_path: Path) -> None:
    """反例：ACL 被外部改成非独占后，再次复查必须拒绝（不能只在写入时检查一次）。"""
    path = tmp_path / "signing.json"
    FileFallbackSigningStore(path, enabled=True).load()
    # 外部修改：Everyone 允许读。
    add_well_known_allowed_ace(str(path), WinWorldSid, FILE_GENERIC_READ)
    with pytest.raises(SigningStoreUnavailableError):
        FileFallbackSigningStore(path, enabled=True).load()
