"""开机自启（当前用户，Windows 注册表 Run 键）。

只写 HKCU，不需要管理员权限；非 Windows 平台为空实现。
"""
from __future__ import annotations

import sys
from pathlib import Path

from ..constants import APP_ID

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _launch_command() -> str:
    """自启命令：优先用 pythonw（无控制台），后跟 main.py 绝对路径。"""
    interp = Path(sys.executable)
    if interp.name.lower() == "python.exe":
        pyw = interp.with_name("pythonw.exe")
        if pyw.exists():
            interp = pyw
    script = Path(__file__).resolve().parents[2] / "main.py"
    return f'"{interp}" "{script}"'


def _winreg():
    import winreg  # noqa: PLC0415 - 仅 Windows 可用

    return winreg


def is_enabled() -> bool:
    if sys.platform != "win32":
        return False
    winreg = _winreg()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, APP_ID)
        return bool(val)
    except OSError:
        return False


def enable() -> None:
    if sys.platform != "win32":
        return
    winreg = _winreg()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, APP_ID, 0, winreg.REG_SZ, _launch_command())


def disable() -> None:
    if sys.platform != "win32":
        return
    winreg = _winreg()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, APP_ID)
    except OSError:
        pass
