"""阶段 0 · 单实例 Mutex 骨架（隔离实现）。

职责：程序启动期通过操作系统原子互斥体保证单实例；第二实例直接拒绝启动。

所有权模型（Windows）：
- Mutex 所有权属于**线程**，不是进程；获取与释放必须发生在同一线程；
- acquire 成功后记录持有线程标识；release 前校验线程归属，跨线程不得释放；
- ``WaitForSingleObject`` 严格分支：成功持有 / 取得 abandoned 所有权 / 失败关闭 /
  超时不算成功；任何无法确认当前线程持有 Mutex 的状态都不允许进入业务流程。

设计口径（对应方案 §9.2-9.5）：
- Windows 采用命名 Mutex（``CreateMutexW``），不使用普通进程扫描；
- Mutex 名称按用户会话隔离（``Local\\`` 前缀），不含秘密信息；
- 进程异常退出后，Mutex 句柄由操作系统回收释放；
- 取得 ``WAIT_ABANDONED`` 只标记状态，**不代表旧任务可直接恢复**：
  旧任务能否恢复必须先核查本地状态与远端状态（见方案 §7.2.1 / T-INT-19）；
- 非 Windows 平台退化为占位实现：阶段 0 不承诺跨进程强一致保护。

本骨架只承担启动期单实例判断，不承载业务上传锁。
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

MUTEX_NAME = "Local\\NCM_SingleInstance_NCM"

# WaitForSingleObject 返回值
_WAIT_OBJECT_0 = 0x0
_WAIT_TIMEOUT = 0x102
_WAIT_ABANDONED = 0x80
_WAIT_FAILED = 0xFFFFFFFF

_ERROR_ALREADY_EXISTS = 183


class SingleInstanceError(Exception):
    """单实例锁系统级失败：无法确认当前线程持有 Mutex，禁止继续进入业务流程。"""


class SingleInstance:
    """Windows 命名 Mutex 单实例；其他平台为退化占位。"""

    def __init__(self, name: str = MUTEX_NAME, wait_ms: int = 0):
        self.name = name
        # 等待超时（毫秒）。0=启动期快速判断：已存在即判第二实例拒绝；
        # 大于 0=保留已存在句柄进入等待，用于复现/验证 abandoned 所有权移交。
        self.wait_ms = wait_ms
        self._handle: int | None = None
        self._second = False
        self.abandoned = False
        self._owner_tid: int | None = None
        self.last_error: str | None = None
        self._placeholder: Path | None = None
        # 释放状态机：fresh=未获取；held=持有；released=正常释放；
        # release_failed=释放失败（所有权释放未被内核确认，不冒充已释放）。
        self._release_state = "fresh"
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
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel32.ReleaseMutex.restype = wintypes.BOOL
        kernel32.ReleaseMutex.argtypes = (wintypes.HANDLE,)
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel32.GetLastError.restype = wintypes.DWORD

        invalid_handle = ctypes.c_void_p(-1).value
        handle = kernel32.CreateMutexW(None, False, self.name)
        last_error = kernel32.GetLastError()

        # 句柄有效性：NULL 或 INVALID_HANDLE_VALUE 均为创建失败，失败关闭。
        if not handle or handle == invalid_handle:
            self.last_error = f"CreateMutexW 失败，句柄无效：last_error={last_error}"
            if handle:
                kernel32.CloseHandle(handle)
            self._handle = None
            self._owner_tid = None
            raise SingleInstanceError(self.last_error)

        already_exists = last_error == _ERROR_ALREADY_EXISTS

        # 快速判断模式（wait_ms=0）：已有实例运行，第二实例不持有句柄，
        # 立即关闭，不留残留引用，启动期不排队等待。
        if already_exists and self.wait_ms == 0:
            self._second = True
            kernel32.CloseHandle(handle)
            self._handle = None
            self._owner_tid = None
            return False

        wait = kernel32.WaitForSingleObject(handle, self.wait_ms)
        if wait == _WAIT_OBJECT_0:
            pass
        elif wait == _WAIT_ABANDONED:
            # 旧持有者异常终止：当前线程已取得所有权。保留所有权，不预释放，
            # 不授权自动恢复旧任务；正常退出时再由持有线程释放。
            self.abandoned = True
        elif wait == _WAIT_TIMEOUT:
            kernel32.CloseHandle(handle)
            if already_exists:
                # 等待窗口内另一实例仍持锁：判第二实例，失败关闭不留句柄。
                self._second = True
                self._handle = None
                self._owner_tid = None
                return False
            self.last_error = "WaitForSingleObject 超时：未取得 Mutex 所有权"
            raise SingleInstanceError(self.last_error)
        elif wait == _WAIT_FAILED:
            kernel32.CloseHandle(handle)
            self.last_error = (
                f"WaitForSingleObject 失败：last_error={kernel32.GetLastError()}"
            )
            raise SingleInstanceError(self.last_error)
        else:
            kernel32.CloseHandle(handle)
            self.last_error = f"WaitForSingleObject 未预期返回值：0x{wait:08X}"
            raise SingleInstanceError(self.last_error)

        self._handle = handle
        self._owner_tid = threading.get_ident()
        self._release_state = "held"
        return True

    def _release_windows(self) -> None:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        kernel32.ReleaseMutex.restype = wintypes.BOOL
        kernel32.ReleaseMutex.argtypes = (wintypes.HANDLE,)
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

        # 幂等：未持有句柄直接早退。
        if self._handle is None:
            return

        current_tid = threading.get_ident()
        # 所有权属于线程：跨线程不得释放，也不假装释放成功。
        if self._owner_tid is not None and current_tid != self._owner_tid:
            self.last_error = (
                f"跨线程释放被拒绝：所有者线程 tid={self._owner_tid}，"
                f"当前 tid={current_tid}；未调用 ReleaseMutex，所有权仍归所有者线程"
            )
            return

        previously_failed = self._release_state == "release_failed"
        released = kernel32.ReleaseMutex(self._handle)
        if not released:
            # ReleaseMutex 失败：所有权释放未被内核确认。保留句柄与线程标识作为
            # 诊断依据，不关闭仍可能涉及所有权的句柄，也不清理成正常释放状态。
            # 既有失败错误不被重复 release 静默覆盖；重试仍失败则保持失败态。
            if not previously_failed:
                err = kernel32.GetLastError()
                self.last_error = (
                    f"ReleaseMutex 失败：last_error={err}；所有权释放未被内核确认，"
                    "句柄保留待诊断，未冒充已释放"
                )
            self._release_state = "release_failed"
            return

        # ReleaseMutex 成功后才关闭句柄，并校验 CloseHandle 返回值。
        closed = kernel32.CloseHandle(self._handle)
        if not closed:
            if not previously_failed:
                err = kernel32.GetLastError()
                self.last_error = (
                    f"CloseHandle 失败：last_error={err}；句柄可能仍有效，未二次关闭"
                )
            self._release_state = "release_failed"
            return

        # 仅正常释放路径才清理为已释放状态。
        self._handle = None
        self._owner_tid = None
        self._second = False
        self.abandoned = False
        self._release_state = "released"

    # ---------- 退化占位（非 Windows） ----------
    def _acquire_placeholder(self) -> bool:
        placeholder = Path(os.environ.get("TEMP", "/tmp")) / "ncm_single_instance.lock"
        if placeholder.exists():
            self._second = True
            return False
        placeholder.write_text("stage0-placeholder", encoding="utf-8")
        self._placeholder = placeholder
        self._owner_tid = threading.get_ident()
        self._release_state = "held"
        return True

    def acquire(self) -> bool:
        """获取单实例锁。

        :return: True=本实例持锁；False=已有实例运行（第二实例）。
        :raises SingleInstanceError: 系统级失败（句柄无效 / 等待失败 / 超时 /
            未预期返回值），无法确认当前线程持有 Mutex，禁止进入业务流程。
        """
        self.last_error = None
        self._release_state = "fresh"
        if self._win:
            return self._acquire_windows()
        return self._acquire_placeholder()

    @property
    def is_second_instance(self) -> bool:
        return self._second

    @property
    def owns_mutex(self) -> bool:
        """当前实例是否持有锁（Windows 句柄或占位文件）。

        释放失败时句柄保留，仍视为持有/所有权未确认释放。
        """
        return self._handle is not None or self._placeholder is not None

    @property
    def release_state(self) -> str:
        """释放状态：fresh / held / released / release_failed。"""
        return self._release_state

    @property
    def release_failed(self) -> bool:
        """释放是否失败（所有权释放未被内核确认，不能当作已正常释放）。"""
        return self._release_state == "release_failed"

    @property
    def is_cleanly_released(self) -> bool:
        """是否已正常释放；释放失败时为 False，应用不得据此认为锁已释放。"""
        return self._release_state == "released"

    def release(self) -> None:
        """释放锁。

        ReleaseMutex 必须由持有线程调用；释放失败、跨线程释放均显式记录到
        ``last_error``，不静默宣称锁已正常释放。异常退出路径由 OS 回收句柄。
        """
        if self._placeholder is not None:
            try:
                self._placeholder.unlink(missing_ok=True)
            except OSError as exc:
                self.last_error = f"占位锁删除失败：{exc}"
                self._release_state = "release_failed"
                return
            self._placeholder = None
            self._owner_tid = None
            self._second = False
            self._release_state = "released"
            return

        if self._win:
            self._release_windows()
