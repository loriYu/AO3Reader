"""导入忽略目录 / 文件名清单（P02-J.1，对齐 NCM1 v0.4.207）。

仅迁移 NCM1 固定六项规则：

- 目录名：``__macosx``、``.git``、``.svn``
- 文件名：``thumbs.db``、``desktop.ini``、``.ds_store``

匹配大小写不敏感；目录按路径组件判断，文件名只针对文件名本身。本模块为纯判定函数，
不访问数据库 / Qt / 文件系统副作用；空值与异常输入安全返回 ``False``，不在忽略判定上
丢弃真实文件。不新增 NCM1 六项之外的忽略名称。

对齐来源（NCM1 固定基线 ``eaa3665830a91b8944e3c68ff9f96152f7ec4eb4``）：

- ``modules/constants.py``：``IGNORED_DIR_NAMES`` / ``IGNORED_FILE_NAMES``
- ``modules/importer.py`` ``Importer._ignored()``：文件名小写命中文件清单，或任一路径
  组件小写命中目录清单
- ``modules/archive.py``：解压后目录树按文件名跳过清单内条目
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

#: 忽略目录名（小写比对）。
IGNORED_DIR_NAMES: frozenset[str] = frozenset({"__macosx", ".git", ".svn"})

#: 忽略文件名（小写比对）。
IGNORED_FILE_NAMES: frozenset[str] = frozenset({"thumbs.db", "desktop.ini", ".ds_store"})


def _lower(value: Any) -> str:
    try:
        return str(value).lower()
    except Exception:
        return ""


def is_ignored_file_name(name: Any) -> bool:
    """文件名是否命中忽略清单（仅文件名本身，不含目录）。"""
    if name is None:
        return False
    return _lower(name) in IGNORED_FILE_NAMES


def is_ignored_dir_component(part: Any) -> bool:
    """单个路径组件是否命中忽略目录清单。"""
    if part is None:
        return False
    return _lower(part) in IGNORED_DIR_NAMES


def is_ignored_member(name: Any) -> bool:
    """ZIP 归档条目名判定：目录组件按目录清单，文件名按文件清单。

    对齐 NCM1 ``_ignored``：任一路径组件小写命中目录清单即忽略；目录条目（无后缀）
    的末段同样按目录组件判定。
    """
    if name is None:
        return False
    text = str(name)
    if text == "":
        return False
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if not parts:
        return False
    if is_ignored_file_name(parts[-1]):
        return True
    return any(is_ignored_dir_component(part) for part in parts)


def is_ignored_path(path: Any) -> bool:
    """文件系统路径判定（对齐 NCM1 ``Importer._ignored``）。

    文件名小写命中文件清单，或任一路径组件小写命中目录清单；异常输入返回 ``False``。
    """
    if path is None:
        return False
    try:
        p = Path(path)
    except Exception:
        return False
    if is_ignored_file_name(p.name):
        return True
    return any(is_ignored_dir_component(part) for part in p.parts)
