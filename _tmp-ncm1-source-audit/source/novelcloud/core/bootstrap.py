"""阶段 0 · 启动前置引导骨架（隔离实现，对齐真实启动顺序）。

真实启动顺序见 ``novelcloud.app.AppContext.__init__``：

1. ``config = Config.load()``                加载配置
2. ``config.ensure_dirs()``                  建目录
3. ``setup_file_logging(...)``               日志
4. ``self.db = Database(config.db_path)``    打开数据库
5. ``create_all()`` 之后再装配 Vault / Safety / 各业务模块

本编排把两道启动前置校验放在对应位置（阶段 0 尚未接线进生产
``AppContext``，仅提供与真实顺序对齐的隔离引导入口，供独立验证程序调用）：

- **单实例 Mutex**：第 1 步之前（任何配置/账户/数据库/业务加载之前）；
- **正式库路径守卫**：第 4 步 ``Database(...)`` 构造之前。

边界（阶段 0）：
- 不创建数据库、不打开正式库、不加载账户、不触发任何上传动作；
- 命中正式库清单或检测到第二实例即拒绝启动，不进入后续业务装配；
- 本骨架不被生产业务链路引用，接线属阶段 1 范围。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from .guards import assert_not_prod_db
from .single_instance import SingleInstance, SingleInstanceError


@dataclass(frozen=True)
class StartupHandle:
    """前置校验通过后的句柄：持有单实例锁，给出规范化后的库路径。"""

    instance: SingleInstance
    db_path: Path

    def release(self) -> None:
        self.instance.release()


def run_startup_preflight(
    db_path: str | Path,
    *,
    prod_paths: Iterable[str] | None = None,
    instance: Optional[SingleInstance] = None,
) -> StartupHandle:
    """按真实启动顺序执行两道前置校验。

    顺序不可调换：先取单实例锁（最前端），再做正式库路径守卫。
    任一项失败立即抛错，不构造数据库、不加载业务模块。

    :param db_path: 目标数据库路径（来自 ``config.db_path``）。
    :param prod_paths: 正式库路径清单；缺省走守卫默认清单 + 环境变量。
    :param instance: 可注入既有 ``SingleInstance``（便于测试复用）。
    """
    # ① 单实例：在加载配置/账户/数据库/业务之前。
    inst = instance or SingleInstance()
    if not inst.acquire():
        raise SingleInstanceError(
            "已有实例在运行：第二实例在加载账户、打开数据库之前被拒绝启动"
        )

    # ② 守卫：在 Database(...) 构造之前。守卫失败必须回滚已获取的实例锁，
    # 避免句柄/锁泄漏到进程内，影响后续启动判断。
    try:
        normalized = assert_not_prod_db(db_path, prod_paths=prod_paths)
    except Exception:
        inst.release()
        raise

    return StartupHandle(instance=inst, db_path=normalized)
