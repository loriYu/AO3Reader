"""测试专用符号链接能力探测接缝（**非生产 API**，仅供 ``tests/`` 引用）。

本模块只被 ``tests/`` 下用例引用，**严禁**被 ``src/`` 生产代码 import。

背景：Windows 普通用户态默认无 ``SeCreateSymbolicLinkPrivilege``，创建符号链接
抛 `OSError: [WinError 1314] 客户端没有所需的特权`。此类失败属于测试前置条件
不具备，必须如实记为 SKIP，不得把尚未执行到守卫断言的用例记为 PASS。

- 当前进程确实具备权限时：真实创建链接，随后用例继续断言守卫拒绝 / 允许行为；
- 特权不足时：`pytest.skip` 并记录 winerror / errno 原因；
- 路径冲突（FileExistsError）等非权限错误不吞，照常上抛。
"""

from __future__ import annotations

import errno
from pathlib import Path

import pytest

#: POSIX 侧能力不足对应的 errno（EPERM / EACCES）。
_SYMLINK_DENIED_ERRNOS = frozenset({errno.EACCES, errno.EPERM})

#: Windows ERROR_PRIVILEGE_NOT_HELD。
_WINERROR_PRIVILEGE_NOT_HELD = 1314


def create_symlink_or_skip(
    link: Path, target: Path, *, target_is_directory: bool = False,
) -> None:
    """在 `link` 处创建指向 `target` 的符号链接；权限不足则 SKIP。

    成功时链接已真实创建，后续守卫 / 快照 / 导入断言照常执行；失败且属特权
不足时 pytest 跳过，不伪造 PASS。其余错误（路径已存在、参数非法等）原样上抛。
    """
    try:
        link.symlink_to(target, target_is_directory=target_is_directory)
    except FileExistsError:
        raise
    except OSError as exc:
        winerror = getattr(exc, "winerror", None)
        if winerror == _WINERROR_PRIVILEGE_NOT_HELD or exc.errno in _SYMLINK_DENIED_ERRNOS:
            pytest.skip(
                f"当前进程不具备创建符号链接的权限 "
                f"(winerror={winerror}, errno={exc.errno}): {exc}"
            )
        raise


__all__ = ["create_symlink_or_skip"]
