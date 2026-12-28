"""导入来源路径策略：读 / 写守卫分离后的来源读取复核。

职责口径（本批方案 A：原位引用，只读访问用户明确选择的本机普通文件 / 文件夹）：

- ``strict``（默认 / 生产口径）：来源仍须落在既有守卫根与来源根内，行为与改造前一致；
- ``wide``（隔离试用形态）：来源允许用户在本机普通目录自选，但必须通过下列复核——
  非法字符 / NUL、UNC / 设备命名空间、DOS 保留设备名、排除根（正式 / 生产目录）、
  重解析点（软链 / junction / 其他）；归一化后逃逸到排除目录即拒绝。

边界：
- 本模块只做路径判定与身份快照，不执行任何写 / 删 / 移动 / 替换副作用；
- 写入目标、解压产物、临时目录、归档副本仍由既有 PathGuard 与临时目录作用域守卫，
  来源放宽不改变任何写侧门禁；
- 下游已登记记录的只读回读（预览 / 完结扫描）走 :meth:`resolve_read`，与来源受理同口径
  排除正式 / 生产根与重解析点。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from ...core.path_guard import (
    PathGuard,
    PathGuardError,
    is_reparse_point,
)
from .models import REJECT_ACCESS_DENIED, REJECT_PATH_BLOCKED

_ILLEGAL_CHARS = '<>:"|?*'
#: DOS 保留设备名（大小写不敏感，允许带扩展名形式）。
_RESERVED_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
})


class SourcePolicyError(RuntimeError):
    """来源路径复核失败；``kind`` 对应 ingest 拒绝分类。"""

    def __init__(self, reason: str, kind: str = REJECT_PATH_BLOCKED) -> None:
        super().__init__(reason)
        self.kind = kind


@dataclass(frozen=True)
class SourceSnapshot:
    """来源身份快照（inode / mtime / size / 重解析标记），供读取前 TOCTOU 复核。"""

    resolved: Path
    exists: bool
    inode: int | None
    mtime_ns: int | None
    size: int | None
    nlink: int | None
    is_reparse: bool


def _is_reserved_name(component: str) -> bool:
    stem = component.split(".", 1)[0].upper()
    return stem in _RESERVED_NAMES


def _within(child: Path, root: Path) -> bool:
    return child == root or root in child.parents


def _illegal(raw: str) -> str | None:
    if raw == "" or raw.strip() == "":
        return "路径为空"
    if "\x00" in raw:
        return "路径含 NUL 字节"
    # 盘符（如 C:）上的冒号合法，剥离后再检查分量内非法字符。
    p = Path(raw)
    body = raw[len(p.drive):] if p.drive else raw
    for ch in _ILLEGAL_CHARS:
        if ch in body:
            return f"路径含非法字符 {ch!r}: {raw}"
    return ""


class SourcePolicy:
    """来源读取复核策略。"""

    def __init__(
        self,
        mode: str,
        *,
        guard: PathGuard | None = None,
        source_root: Path | None = None,
        excluded_roots: Iterable[str | Path] = (),
    ) -> None:
        self._mode = mode
        self._guard = guard
        self._source_root = Path(source_root).resolve(strict=False) if source_root else None
        self._excluded = tuple(
            Path(root).expanduser().resolve(strict=False) for root in excluded_roots
        )

    # ---- 来源受理 ----

    def resolve_source(self, raw: str | Path) -> Path:
        """复核并规范化来源路径；不通过即抛 :class:`SourcePolicyError`。"""
        text = str(raw)
        bad = _illegal(text)
        if bad:
            raise SourcePolicyError(bad)

        p = Path(text).expanduser()
        # 原始路径分量即软链 / junction：先拒绝，不跟随到解析目标。
        if is_reparse_point(p):
            raise SourcePolicyError(f"拒绝符号链接 / junction / 重解析点: {p}")
        # UNC / 设备命名空间：``\\server\share``、``\\?\``、``\\.\``。
        norm = str(p)
        if norm.startswith("\\\\") or norm.startswith("//"):
            raise SourcePolicyError(f"UNC / 网络路径不予受理: {norm}")
        if norm.startswith("\\\\?") or norm.startswith("\\\\."):
            raise SourcePolicyError(f"设备命名空间路径不予受理: {norm}")

        # 逐分量拒绝 DOS 保留设备名。
        for part in p.parts:
            if _is_reserved_name(part):
                raise SourcePolicyError(f"路径含保留设备名 {part!r}: {norm}")

        resolved = p.resolve(strict=False)

        # 排除根：正式库目录 / 生产数据根，解析后落在其内即 fail-closed。
        for root in self._excluded:
            if _within(resolved, root):
                raise SourcePolicyError(
                    f"路径落在受保护正式目录内，不予受理: {resolved}"
                )

        # 重解析点逐级扫描：任一分量为软链 / junction 即拒绝，不跟随。
        self._reject_reparse(resolved)

        if self._mode == "strict":
            if self._guard is not None:
                resolved = self._guard.resolve(p)
            if self._source_root is not None and not _within(resolved, self._source_root):
                raise SourcePolicyError(
                    "来源根目录之外：入库只受理 Library 资料目录"
                )
        return resolved

    # ---- 下游已登记记录的只读回读 ----

    def resolve_read(self, path: str | Path) -> Path:
        """已登记来源路径的只读复核（预览 / 扫描）。

        strict 口径仍走既有守卫根；wide 口径排除正式 / 生产根与重解析点即可回读，
        不重新要求落在试用根内。
        """
        if self._mode == "strict":
            if self._guard is not None:
                return self._guard.resolve(path)
            return Path(path).resolve(strict=False)

        text = str(path)
        bad = _illegal(text)
        if bad:
            raise SourcePolicyError(bad)
        p = Path(text).expanduser()
        if is_reparse_point(p):
            raise SourcePolicyError(f"拒绝符号链接 / junction / 重解析点: {p}")
        resolved = p.resolve(strict=False)
        for root in self._excluded:
            if _within(resolved, root):
                raise SourcePolicyError(
                    f"路径落在受保护正式目录内，不予回读: {resolved}"
                )
        self._reject_reparse(resolved)
        return resolved

    # ---- 身份快照 / TOCTOU 复核 ----

    def snapshot(self, path: Path) -> SourceSnapshot:
        if not path.exists():
            return SourceSnapshot(
                resolved=path, exists=False, inode=None, mtime_ns=None,
                size=None, nlink=None, is_reparse=False,
            )
        st = path.stat()
        return SourceSnapshot(
            resolved=path, exists=True,
            inode=st.st_ino, mtime_ns=st.st_mtime_ns, size=st.st_size,
            nlink=st.st_nlink, is_reparse=is_reparse_point(path),
        )

    def verify(self, path: Path, snap: SourceSnapshot) -> None:
        """读取前复核身份：文件被替换 / 改身份即拒绝，不接受无检查替换。"""
        if not snap.exists:
            raise SourcePolicyError(
                "来源文件在检查后消失", kind=REJECT_ACCESS_DENIED,
            )
        try:
            st = path.stat()
        except OSError as exc:
            raise SourcePolicyError(
                f"来源文件读取前复核失败: {exc}", kind=REJECT_ACCESS_DENIED,
            ) from exc
        if (
            st.st_ino != snap.inode
            or st.st_mtime_ns != snap.mtime_ns
            or st.st_size != snap.size
            or is_reparse_point(path)
        ):
            raise SourcePolicyError(
                "来源文件在检查后被替换或修改，本次不予受理",
                kind=REJECT_ACCESS_DENIED,
            )

    # ---- 内部 ----

    def _reject_reparse(self, resolved: Path) -> None:
        cur = resolved
        chain: list[Path] = [cur]
        while cur.parent != cur:
            chain.append(cur.parent)
            cur = cur.parent
        for part in chain:
            if is_reparse_point(part):
                raise SourcePolicyError(
                    f"拒绝符号链接 / junction / 重解析点: {part}"
                )
