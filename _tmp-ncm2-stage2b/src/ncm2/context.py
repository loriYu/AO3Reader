"""应用上下文（AppContext）：依赖装配容器。

M0 基础层骨架：
- 持有隔离配置与路径；
- 为后续数据层、路径守卫、哈希、本地适配、归档、备份、安全执行入口、
  任务中心预留统一挂载点；
- 提供装配注册与生命周期关闭。

M0 不装配任何业务服务、不连接正式库、不连接云端；业务服务后续经各基础层
接口接入，不直接持有底层适配器实例。
"""

from __future__ import annotations

import logging
from typing import Any, Iterator

from .config import Ncm2Paths, load_paths

# 对外挂载点：业务层只可取数据层入口与统一执行入口；适配器由入口内部持有，
# 不作为对外槽位暴露。task_center 留待 M6。
_SLOTS: tuple[str, ...] = (
    "db_session",        # M1 数据层会话/仓储入口
    "entry",             # M5b 统一副作用执行入口（内部持有适配器）
    "task_center",       # M6 任务中心基础框架
)


class AppContext:
    """依赖注入容器：按接口装配各基础层服务。"""

    def __init__(self, paths: Ncm2Paths | None = None,
                 logger: logging.Logger | None = None) -> None:
        self.paths: Ncm2Paths = paths or load_paths()
        self.paths.ensure_dirs()
        self.logger = logger or logging.getLogger("ncm2")
        self._services: dict[str, Any] = {}
        self._closed = False

    # ---- 装配与取用 ----

    def attach_database(self):
        """M1：装配隔离数据层入口（建表并写入 schema 版本），挂到 db_session 槽。"""
        from .db.database import Database

        db = Database(self.paths.db_path)
        db.create_all()
        self.attach("db_session", db)
        return db

    def attach_protected_entry(self, database=None):
        """M2/M3/M4/M5b：装配守卫/哈希/上下文/签发器，适配器由入口内部装配持有。

        适配器不挂到对外槽位；业务层只能经入口发起受保护操作。
        传入隔离库后装配元数据写适配器（批次 B）；不传则元数据写分发即拒绝。
        """
        from .core.hash_service import HashService
        from .core.path_guard import PathGuard
        from .security.entry_point import ProtectedOperationEntry
        from .security.issuer import PermitIssuer
        from .security.sec_context import SecurityContext

        guard = PathGuard([self.paths.library, self.paths.archive, self.paths.temp])
        hash_service = HashService()
        # 独立当前安全上下文：签发器与入口都从这里读取当前模式 / 授权。
        # 隔离环境最小实现：固定 local / rw 内存快照；生产环境的真实运行模式、
        # 授权状态来源由 04 专题上下文提供者接口接入（见 sec_context 模块说明），
        # 本批未接入、未验收生产模式 / 授权实时联动。
        sec_context = SecurityContext(mode="local", authorization="rw")
        issuer = PermitIssuer(sec_context)
        entry = ProtectedOperationEntry(
            guard, hash_service, issuer, sec_context, self.paths.archive,
            database=database,
        )
        self.attach("entry", entry)
        return entry

    def attach(self, name: str, service: Any) -> None:
        """注册一个已装配的基础层服务到挂载点。"""
        if name not in _SLOTS:
            raise KeyError(f"未知挂载点: {name!r}")
        if self._closed:
            raise RuntimeError("上下文已关闭，禁止装配")
        self._services[name] = service

    def get(self, name: str) -> Any:
        """取已装配服务；未装配返回 None，不构造底层适配器。"""
        if name not in _SLOTS:
            raise KeyError(f"未知挂载点: {name!r}")
        return self._services.get(name)

    def slots(self) -> tuple[str, ...]:
        return _SLOTS

    def iter_services(self) -> Iterator[tuple[str, Any]]:
        yield from self._services.items()

    # ---- 生命周期 ----

    @property
    def is_closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        """逆序关闭已装配服务（有 close/stop 方法则调用），释放资源。"""
        if self._closed:
            return
        for name in reversed(_SLOTS):
            service = self._services.get(name)
            if service is None:
                continue
            closer = getattr(service, "close", None) or getattr(service, "stop", None)
            if callable(closer):
                try:
                    closer()
                except Exception:  # noqa: BLE001 - 骨架关闭阶段记录后继续
                    self.logger.exception("关闭服务 %s 失败", name)
        self._services.clear()
        self._closed = True
