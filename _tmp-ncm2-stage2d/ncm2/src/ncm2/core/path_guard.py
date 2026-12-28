"""PathGuard：路径规范化、根目录边界与越界检测。

职责口径（r5b 01·本地文件适配层）：
- 路径规范化、根目录边界、路径穿越、符号链接 / 重解析点、合法性与文件系统实际约束；
- 路径守卫逻辑只在 PathGuard 维护一份；
- 本模块只做路径判定，不执行任何文件写 / 删 / 替换副作用。

安全边界：
- 所有受管路径必须落在配置的允许根目录之内；
- `resolve()` 跟随符号链接 / junction 后再做根边界比较，链接指向根外即拒绝；
- 提供 `snapshot()` 记录路径与状态快照，供执行入口在真正副作用前做 TOCTOU 复核
  （检查后路径是否被替换），复核动作归 M4 Gateway / M5b 执行入口。
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

_WIN_REPARSE_POINT = 0x400
_ILLEGAL_CHARS = '<>:"|?*'


class PathGuardError(RuntimeError):
    """路径越界、非法或不可解析。"""


@dataclass(frozen=True)
class PathSnapshot:
    """路径状态快照，用于执行前复核检查后是否发生替换。"""

    resolved: Path
    exists: bool
    inode: int | None
    mtime_ns: int | None
    size: int | None
    is_reparse: bool


def _is_reparse_point(p: Path) -> bool:
    if p.is_symlink():
        return True
    if sys.platform == "win32":
        try:
            attrs = os.lstat(p).st_file_attributes  # type: ignore[attr-defined]
            return bool(attrs & _WIN_REPARSE_POINT)
        except (OSError, AttributeError):
            return False
    return False


def is_reparse_point(p: str | Path) -> bool:
    """公开口径：路径分量是否为符号链接 / junction / 其他重解析点。"""
    return _is_reparse_point(Path(p))


class PathGuard:
    """按允许根目录集合校验路径。"""

    def __init__(self, roots: Iterable[str | Path]) -> None:
        resolved: list[Path] = []
        for root in roots:
            r = Path(root).expanduser().resolve(strict=False)
            if r not in resolved:
                resolved.append(r)
        if not resolved:
            raise ValueError("PathGuard 至少需要一个允许根目录")
        self._roots = tuple(resolved)

    def roots(self) -> tuple[Path, ...]:
        return self._roots

    @staticmethod
    def _check_illegal(p: Path) -> None:
        name = str(p)
        if name == "" or name.strip() == "":
            raise PathGuardError("路径为空")
        if "\x00" in name:
            raise PathGuardError("路径含 NUL 字节")
        # 盘符（如 C:）上的冒号合法，剥离后再检查分量内非法字符。
        body = name[len(p.drive):] if p.drive else name
        for ch in _ILLEGAL_CHARS:
            if ch in body:
                raise PathGuardError(f"路径含非法字符 {ch!r}: {name}")

    def _check_within(self, resolved: Path) -> None:
        for root in self._roots:
            if resolved == root or root in resolved.parents:
                return
        raise PathGuardError(f"路径越出允许根目录: {resolved}（允许: {[str(r) for r in self._roots]}）")

    def _check_reparse_escape(self, resolved: Path) -> None:
        # 逐级扫描：任一级重解析点解析后的目标仍须在根内（整体边界检查已跟随链接，
        # 这里再逐分量确认并标注，避免链接中间件被遗漏）。
        cur = resolved
        chain: list[Path] = [cur]
        while cur.parent != cur:
            chain.append(cur.parent)
            cur = cur.parent
        for part in chain:
            if _is_reparse_point(part):
                target = part.resolve(strict=False)
                self._check_within(target)

    def resolve(self, path: str | Path) -> Path:
        """规范化并校验路径，返回解析后的绝对路径；越界 / 非法即拒绝。"""
        p = Path(path).expanduser()
        self._check_illegal(p)
        resolved = p.resolve(strict=False)
        self._check_within(resolved)
        self._check_reparse_escape(resolved)
        return resolved

    def check(self, path: str | Path) -> Path:
        """`resolve()` 的语义别名。"""
        return self.resolve(path)

    def snapshot(self, path: str | Path) -> PathSnapshot:
        """记录路径状态快照，供执行前 TOCTOU 复核。"""
        resolved = self.resolve(path)
        exists = resolved.exists()
        if exists:
            st = resolved.stat()
            return PathSnapshot(
                resolved=resolved,
                exists=True,
                inode=st.st_ino,
                mtime_ns=st.st_mtime_ns,
                size=st.st_size,
                is_reparse=_is_reparse_point(resolved),
            )
        return PathSnapshot(
            resolved=resolved,
            exists=False,
            inode=None,
            mtime_ns=None,
            size=None,
            is_reparse=False,
        )
