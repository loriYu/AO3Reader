"""RAR 后端探测与依赖边界（D7-IN-2）。

本批依赖边界（以当前隔离环境实测为准）：
- Python 侧 ``rarfile`` 未安装；
- 系统无 ``unrar`` / ``7z`` / ``7za`` / ``bsdtar``；
- 系统存在 ``/usr/bin/unar``，但其外部进程后端尚未在本批的条目限额、路径穿越、
  软链与隔离目录约束下完成校验，本批不接入外部进程后端，避免把未审计的解压行为
  当成完整安全保护。

因此 RAR 在本批显式标记为不支持（unsupported），并在原因中注明依赖边界；
不假装已支持、不静默跳过。后端可用性待后续批次补齐依赖与对应安全测试后再接通。
"""

from __future__ import annotations

import importlib


def rar_backend_available() -> bool:
    """RAR 后端是否在本批口径下可用。

    本批统一返回 False：即便未来安装 ``rarfile``，也须先完成外部解压后端的
    隔离 / 限额 / 穿越校验测试后再置为可用。
    """
    try:
        importlib.import_module("rarfile")
    except ImportError:
        return False
    # 后端存在但未纳入本批安全校验口径，仍按不可用处理。
    return False


def rar_unsupported_reason() -> str:
    return (
        "RAR 解压本批不支持：缺少已纳入隔离 / 限额 / 路径穿越校验的可靠后端"
        "（rarfile 未安装，无 unrar/7z/bsdtar；外部 unar 未通过本批安全校验），"
        "待后续批次补齐依赖与安全测试后接通"
    )
