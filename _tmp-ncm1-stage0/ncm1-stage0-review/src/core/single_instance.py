"""阶段 0 · 单实例 Mutex 骨架（隔离实现）。

职责：程序启动期通过操作系统原子互斥体保证单实例；第二实例直接拒绝启动。

设计口径（对应方案 §9.2-9.5）：
- Windows 采用命名 Mutex（``CreateMutexW``），不使用普通进程扫描；
- Mutex 名称按用户会话隔离（``Local\\`` 前缀），不含秘密信息；
- 进程异常退出后，Mutex 句柄由操作系统回收释放；
- 取得 ``WAIT_ABANDONED`` 或检测到遗留占位，**不代表旧任务可直接恢复**：
  旧任务能否恢复必须先核查远端状态（见方案 §7.2.1 / T-INT-19）；
- 非 Windows 平台退化为占位实现：阶段 0 不承诺跨进程强一致保护。

本骨架只承担启动期单实例判断，不承载业务上传锁。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

MUTEX_NAME = "Local\\NCM_SingleInstance_NCM"

# WaitForSingleObject 返回值
_WAIT_OBJECT_0 = 0x0
_WAIT_TIMEOUT = 0x102
_WAIT_ABANDONED = 0x80


class SingleInstanceError(Exception):
    pass


class SingleInstance:
    """Windows 命名 Mutex 单实例；其他平台为退化占位。"""

    def __init__(self, name: str = MUTEX_NAME):
        self.name = name
        self._handle: int | None = None
        self._second = False
        self.abandoned = False
        self._win = sys.platform == "win32"

    # ---------- Windows 实现 ----------
    def _acquire_windows(self) -> bool:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CreateMutexW.argtypes = (
            ctypes.c_void_p,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        )
        kernel32.GetLastError.restype = wintypes.DWORD

        self._handle = kernel32.CreateMutexW(None, False, self.name)
        last_error = kernel32.GetLastError()
        # ERROR_ALREADY_EXISTS == 183
        if last_error == 183:
            self._second = True
            # 第二实例不持有句柄：立即关闭，避免残留引用计数。
            if self._handle:
                ctypes.windll.kernel32.CloseHandle(self._handle)
                self._handle = None
            return False

        # 等待一次以探测 abandoned 状态；不长期持有等待句柄。
        wait = kernel32.WaitForSingleObject(self._handle, 0)
        if wait == _WAIT_ABANDONED:
            # 上一持有者异常退出遗留：标记 abandoned，不视为旧任务可直接恢复。
            self.abandoned = True
            kernel32.ReleaseMutex(self._handle)
        elif wait in (_WAIT_OBJECT_0, _WAIT_TIMEOUT):
            pass
        return True

    # ---------- 退化占位（非 Windows） ----------
    def _acquire_placeholder(self) -> bool:
        # 阶段 0 不实现跨进程文件锁；占位仅保证接口可用。
        placeholder = Path(os.environ.get("TEMP", "/tmp")) / "ncm_single_instance.lock"
        if placeholder.exists():
            self._second = True
            return False
        placeholder.write_text("stage0-placeholder", encoding="utf-8")
        self._placeholder = placeholder
        return True

    def acquire(self) -> bool:
        """获取单实例锁。返回 True=本实例；False=已有实例在运行（第二实例）。"""
        if self._win:
            return self._acquire_windows()
        return self._acquire_placeholder()

    @property
    def is_second_instance(self) -> bool:
        return self._second

    def release(self) -> None:
        """释放锁；异常退出路径由 OS 回收 Mutex 句柄。"""
        if self._win and self._handle is not None:
            import ctypes

            ctypes.windll.kernel32.CloseHandle(self._handle)
            self._handle = None
        placeholder = getattr(self, "_placeholder", None)
        if placeholder is not None:
            try:
                Path(placeholder).unlink(missing_ok=True)
            except OSError:
                pass
            self._placeholder = None
