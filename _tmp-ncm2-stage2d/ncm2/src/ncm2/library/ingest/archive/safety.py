"""归档条目名安全校验（D7-IN-2）。

防护对象：
- 路径穿越：``../`` 分量、父目录逃逸；
- 绝对路径：``/`` 起始、Windows 盘符、UNC 前缀；
- 非法字符：NUL、反斜杠（ZIP 规范分隔符为 ``/``）、文件系统非法字符；
- 符号链接条目：不解包为软链、不跟随其目标；
- 归一化后必须落在解压目标目录之内（二次边界复核）。

本模块只做判定与路径规范化，不执行任何写 / 删副作用。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

_ILLEGAL_CHARS = '<>:"|?*'
# Unix 模式位：符号链接类型。
_S_IFLNK = 0o120000


def is_symlink_member(info: Any) -> bool:
    """条目是否为 Unix 符号链接。"""
    mode = (getattr(info, "external_attr", 0) >> 16) & 0o170000
    return mode == _S_IFLNK


def is_encrypted_member(info: Any) -> bool:
    """条目是否设置加密标记（flag bit 0）。"""
    return bool(getattr(info, "flag_bits", 0) & 0x1)


def is_dir_member(info: Any) -> bool:
    """条目是否为目录。"""
    if getattr(info, "is_dir", None) is not None:
        try:
            return bool(info.is_dir())
        except Exception:
            pass
    return str(getattr(info, "filename", "")).endswith("/")


def _reject(reason: str) -> tuple[None, str]:
    return None, reason


def validate_member_name(name: str) -> tuple[str | None, str]:
    """校验条目名，返回归一化后的 Posix 风格相对路径（``/`` 分隔）或拒绝原因。"""
    if name is None or str(name) == "":
        return _reject("条目名为空")
    raw = str(name)
    if "\x00" in raw:
        return _reject("条目名含 NUL 字节")
    if "\\" in raw:
        return _reject("条目名含反斜杠（规范分隔符为 /）")
    for ch in _ILLEGAL_CHARS:
        if ch in raw:
            return _reject(f"条目名含非法字符 {ch!r}")

    # 绝对路径 / 盘符 / UNC 前缀。
    if raw.startswith("/"):
        return _reject("条目名为绝对路径")
    if len(raw) >= 2 and raw[1] == ":":
        return _reject("条目名含 Windows 盘符")
    if raw.startswith("//"):
        return _reject("条目名含 UNC 前缀")

    parts = [p for p in raw.split("/") if p not in ("", ".")]
    for part in parts:
        if part == "..":
            return _reject("条目名含父目录穿越分量 ../")
        if part in (".", ".."):
            return _reject("条目名含非法路径分量")

    if not parts:
        return _reject("条目名归一化后为空")
    return "/".join(parts), ""


def resolve_member_target(name: str, dest: Path) -> tuple[Path | None, str]:
    """校验条目名并解析到 ``dest`` 内的目标路径；越界即拒绝。"""
    rel, reason = validate_member_name(name)
    if rel is None:
        return None, reason
    target = (dest / rel).resolve(strict=False)
    root = dest.resolve(strict=False)
    if target != root and root not in target.parents:
        return None, f"条目解析后越出解压目录: {target}"
    return target, ""
