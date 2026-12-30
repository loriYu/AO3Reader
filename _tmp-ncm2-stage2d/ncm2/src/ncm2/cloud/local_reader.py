"""受控本地源文件读取器（E2 上传补缺）。

职责边界：
- 所有受管源路径先经 ``PathGuard`` 规范化 + 根边界 + 符号链接 / 重解析点逃逸校验，
  再读取字节；越界 / 非法字符 / NUL / 重解析点逃逸一律拒绝；
- 本读取器只做只读读取，不写 / 删 / 替换本地文件；失败 / 超限副本导出由编排服务
  写入受控隔离目录，不经本读取器落源文件；
- 隔离测试可继续注入内存读取器；生产装配接 ``PathGuard`` 守卫后的真实本地根。

诚实边界：本层不持云端凭据、不触达远端；路径守卫逻辑只在 PathGuard 维护一份。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


class GuardedLocalSourceReader:
    """经 ``PathGuard`` 边界校验后读取本地源文件字节的只读读取器。

    Parameters
    ----------
    guard:
        已装配允许根目录的 :class:`~ncm2.core.path_guard.PathGuard`。
    """

    def __init__(self, guard: Any) -> None:
        if guard is None:
            raise ValueError("GuardedLocalSourceReader 需要装配 PathGuard")
        self._guard = guard

    def read_bytes(self, source_path: str) -> bytes:
        """读取源文件全部字节；越界 / 不可读抛 OSError 体系异常。"""
        from ..core.path_guard import PathGuardError

        if not source_path:
            raise FileNotFoundError("本地源路径缺失")
        try:
            resolved = self._guard.resolve(source_path)
        except PathGuardError as exc:
            # 路径越界 / 非法按不可读拒绝，不向远端写入；异常类型对齐服务层捕获口径。
            raise PermissionError(f"本地源路径未通过守卫校验: {exc}") from exc
        path = Path(resolved)
        if not path.is_file():
            raise FileNotFoundError(f"本地源文件不存在: {source_path}")
        try:
            return path.read_bytes()
        except OSError:
            raise
