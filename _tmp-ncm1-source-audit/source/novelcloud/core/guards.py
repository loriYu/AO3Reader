"""阶段 0 · 正式数据库路径守卫（隔离骨架）。

职责：在打开数据库之前，识别目标路径是否指向已知正式生产库；
命中则拒绝启动，防止测试/隔离流程误连正式库。

边界（阶段 0）：
- 只做路径规范化比对，不写库、不连真实云盘；
- 正式库路径清单可由环境变量 ``NCM_PROD_DB_PATHS``（分号分隔）追加；
- 本守卫不被任何"模式开关"绕过：隔离环境通过使用隔离路径（tmp/独立目录）满足，
  而不是关闭守卫。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable


class ProdDatabaseGuardError(Exception):
    """目标数据库路径命中正式生产库清单，拒绝启动。"""


# 已知正式库默认位置（可被环境变量追加；不含任何秘密信息）。
_DEFAULT_PROD_DB_PATHS: tuple[str, ...] = (
    r"F:\NCM\data\Database\library.db",
)

_ENV_KEY = "NCM_PROD_DB_PATHS"


def _env_prod_paths() -> list[str]:
    raw = os.environ.get(_ENV_KEY, "")
    return [p.strip() for p in raw.split(";") if p.strip()]


def default_prod_paths() -> list[str]:
    return list(_DEFAULT_PROD_DB_PATHS) + _env_prod_paths()


def _normalize(path: str | Path) -> Path:
    try:
        return Path(path).expanduser().resolve()
    except OSError:
        return Path(path).expanduser()


def is_prod_db(path: str | Path, prod_paths: Iterable[str] | None = None) -> bool:
    """判断 ``path`` 是否指向正式生产库（文件本身或其上级正式数据库目录）。

    比对规则：规范化后路径相等，或位于任一正式库文件所在目录之内。
    """
    target = _normalize(path)
    roots = [_normalize(p) for p in (prod_paths if prod_paths is not None else default_prod_paths())]
    for root in roots:
        if target == root:
            return True
        root_dir = root.parent
        try:
            if root_dir in target.parents:
                return True
        except OSError:
            continue
    return False


def assert_not_prod_db(
    path: str | Path,
    *,
    prod_paths: Iterable[str] | None = None,
) -> Path:
    """命中正式库清单即抛 :class:`ProdDatabaseGuardError`；否则返回规范化路径。"""
    target = _normalize(path)
    if is_prod_db(target, prod_paths):
        raise ProdDatabaseGuardError(
            f"拒绝启动：目标数据库路径命中正式生产库清单：{target}"
        )
    return target
