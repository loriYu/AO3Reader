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
# 不作为对外槽位暴露。task_center 留待 M6。grant_service 为批次 D 授权服务，
# 受控注册：装配时先完成启动恢复再挂槽位，恢复完成前不可被业务取用。
_SLOTS: tuple[str, ...] = (
    "db_session",        # M1 数据层会话/仓储入口
    "entry",             # M5b 统一副作用执行入口（内部持有适配器）
    "grant_service",     # D3 受控例外授权服务（启动恢复先于开放）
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

    def attach_protected_entry(self, database=None, *, isolated_test: bool = False):
        """M2/M3/M4/M5b：装配守卫/哈希/上下文/签发器，适配器由入口内部装配持有。

        适配器不挂到对外槽位；业务层只能经入口发起受保护操作。
        传入隔离库后装配元数据写适配器（批次 B）；不传则元数据写分发即拒绝。

        D4 fail-closed：生产装配（``isolated_test=False``）要求授权服务已先挂载；
        未挂载即装配期拒绝，不留下"缺服务却可放行副作用"的入口实例。隔离测试
        须显式传 ``isolated_test=True``，保留 M5b 旧当场凭证链，不作为生产默认。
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
        # D4：把已装配的持久化授权服务注入执行入口；写 / 副作用经其核验 / 占用。
        grant_service = self.get("grant_service")
        if grant_service is None and not isolated_test:
            raise RuntimeError(
                "生产装配：授权服务未先挂载，拒绝装配可放行写 / 副作用的执行入口"
            )
        entry = ProtectedOperationEntry(
            guard, hash_service, issuer, sec_context, self.paths.archive,
            database=database, grant_service=grant_service,
            isolated_test=isolated_test,
        )
        self.attach("entry", entry)
        return entry

    def attach_grant_service(self, database=None):
        """D3：装配授权服务并先完成启动恢复，再开放授权入口。

        顺序（设计稿 §5.6.1）：实例化授权服务 → ``recover_after_restart()``
        把未消费一次性授权转 ``EXPIRED`` → 恢复成功后才挂到 ``grant_service``
        槽位。恢复动作完成前，业务入口取不到授权服务；恢复异常向上抛出，
        应用以失败关闭方式启动，不继续以可使用授权的状态运行。

        本方法只做授权侧恢复；M6 ``TaskRecovery`` 是任务侧恢复，二者职责分离、
        互不替代。本批不接入 M5b/M6 执行层授权复核（归 D4/D5）。
        """
        from .security.grant_service import GrantService

        db = database or self.get("db_session")
        if db is None:
            raise RuntimeError("授权服务装配前须先装配数据库")
        service = GrantService(db)
        # 先恢复：异常不吞、不降级；恢复失败即失败关闭。
        service.recover_after_restart()
        # 恢复成功后再挂槽位：恢复完成前槽位不可取用。
        self.attach("grant_service", service)
        return service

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
