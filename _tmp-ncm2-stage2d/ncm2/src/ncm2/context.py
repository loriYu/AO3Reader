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
    "mode_registry",     # D 批次 D-1：生产唯一可信模式 / 授权 / 代际来源
    "audit_service",     # D6：执行前意图持久化与事件落库服务
    "confirm_service",   # D6-C：HOME 高风险动作一次性确认凭证服务
    "policy_gate",       # D 批次 D-2：准入策略闸门（Provider=注册表）
    "cloud_read_service",  # E1 R1：受控云端只读服务门面（装配不开放入口）
    "cloud_upload_service",  # E2：受控云端上传编排服务（装配不开放入口；隔离传输）
    "cloud_delete_service",  # E3：受控云端删除编排服务（装配不开放入口；隔离传输）
    "vault_service",      # E4：受控凭据 Vault（未解锁 fail-closed）
    "zip_password_service",  # S3-R1 B-4b：ZIP 解压密码库（复用同一 Vault，未解锁 fail-closed）
    "vault_migration_service",  # E4：plain→encrypted 隔离迁移演练编排（复用既有 Vault，不挂生产写入口）
    "clean_service",      # E4 A06：本地清洗闭环编排（隔离 reader/Adapter 待注入）
    "review_service",     # E4 A07：人工复核服务层（不接 UI）
    "rule_store",         # C1：动态广告规则词库持久化仓储（隔离库）
)


class AppContext:
    """依赖注入容器：按接口装配各基础层服务。"""

    def __init__(self, paths: Ncm2Paths | None = None,
                 logger: logging.Logger | None = None, *,
                 isolated_test: bool = False,
                 signing_store: Any = None,
                 signing_material: Any = None) -> None:
        self.paths: Ncm2Paths = paths or load_paths()
        self.paths.ensure_dirs()
        self.logger = logger or logging.getLogger("ncm2")
        self._services: dict[str, Any] = {}
        self._closed = False
        self._isolated_test = isolated_test
        # 受信任装配入口统一持有一份签名材料；授权 / 确认 / 签发服务共享同一实例。
        self._signing_material: Any = None
        self._signing_source: Any = None
        # 受控可信标记：仅 attach_production_signing_store()（工厂路径）置 True；
        # 直接注入材料 / 外部 Store 一律 False。门禁只信这个内部标记，不信 Store 自报属性。
        self._signing_trusted: bool = False
        self._signing_store_type: Any = None
        if signing_material is not None:
            self.attach_signing_material(signing_material)
        elif signing_store is not None:
            self.attach_signing_store(signing_store)

    # ---- 装配与取用 ----

    def attach_database(self):
        """M1：装配隔离数据层入口（建表并写入 schema 版本），挂到 db_session 槽。"""
        from .db.database import Database

        db = Database(self.paths.db_path)
        db.create_all()
        self.attach("db_session", db)
        return db

    # ---- 签名材料可信分发（UV-7B）----

    def attach_signing_material(self, material: Any) -> Any:
        """直接注入一份已校验的签名材料（测试 / 受控装配接缝）。

        来源标记为 :data:`SigningSource.TEST_INJECTED`；生产入口不得将其当作
        持久化生产材料。
        """
        from .security.signing import (
            SigningMaterial, SigningMaterialError, SigningSource,
        )

        if not isinstance(material, SigningMaterial):
            raise SigningMaterialError("material 必须为 SigningMaterial")
        self._signing_material = material
        self._signing_source = SigningSource.TEST_INJECTED
        self._signing_trusted = False
        self._signing_store_type = None
        return material

    def attach_signing_store(self, store: Any) -> Any:
        """通用外部 Store 接缝：读取 / 解封材料，但一律视为非生产来源。

        生产链路不得经此方法接入持久材料；信任只由受控工厂路径
        :meth:`attach_production_signing_store` 建立。本方法不读取 Store 上任何
        可被继承覆盖的属性来判定来源，自定义 / 子类 Store 无法借此伪装持久来源。
        """
        from .security.signing import SigningSecretStore, SigningSource

        if not isinstance(store, SigningSecretStore):
            raise TypeError("store 必须为 SigningSecretStore")
        self._signing_material = store.load()
        self._signing_source = SigningSource.TEST_INJECTED
        self._signing_trusted = False
        self._signing_store_type = type(store).__name__
        return self._signing_material

    def attach_production_signing_store(
        self, *, fallback_enabled: bool = False, fallback_dir: Any = None,
    ) -> Any:
        """生产装配：经平台持久可信 Store 读取 / 解封同一份签名材料（口径 B 状态门禁）。

        状态门禁（临时验收要求，非永久禁止 Win/Linux 生产运行）：
        - ``NOT_IMPLEMENTED``：后端未实现，拒绝挂载为可信生产凭据；
        - ``LIVE_UNVERIFIED``：平台首选后端未实机验收，不得直接作为可信生产凭据；
          仅当显式启用文件兜底且已退化到已验收本地兜底时，才按兜底来源放行；
        - ``LIVE_VERIFIED``：本地受控后端已完成权限 / ACL 收口验收，放行。

        首选凭据服务不可用、材料缺失、身份 / 材料校验失败、读取异常、权限不合格
        一律由 Store 层 fail-closed；本方法不生成临时秘密、不静默退化明文兜底，
        除非 ``fallback_enabled=True`` 显式启用文件兜底。门禁只认后端类上的验收
        状态属性，不采信实例可覆写伪装；未识别状态按 fail-closed 处理。
        """
        from .security.signing import (
            STATUS_LIVE_UNVERIFIED,
            STATUS_LIVE_VERIFIED,
            STATUS_NOT_IMPLEMENTED,
            FileFallbackSigningStore,
            SigningSource,
            SigningStoreUnavailableError,
            build_platform_store,
        )
        from pathlib import Path

        store = build_platform_store(
            fallback_enabled=fallback_enabled, fallback_dir=fallback_dir,
        )
        # 门禁先于任何持久化读取：未验收 / 未实现首选后端在被拒绝前不调用 load，
        # 避免产生 DPAPI 自建密封块 / Secret Service 首次落库等持久化副作用。
        preferred_status = getattr(
            type(store), "IMPLEMENTATION_STATUS", STATUS_NOT_IMPLEMENTED
        )
        if preferred_status == STATUS_LIVE_VERIFIED:
            effective = store
        else:
            if preferred_status not in (
                STATUS_LIVE_UNVERIFIED,
                STATUS_NOT_IMPLEMENTED,
            ):
                # 未识别 / 异常状态保守 fail-closed，不放宽门禁放行。
                raise SigningStoreUnavailableError(
                    f"生产装配拒绝验收状态未识别的后端: {preferred_status!r}"
                )
            # 只读探测首选既有材料（不新建、不落库）：既有材料损坏 / 身份不符在此由
            # 后端接缝抛错 fail-closed；既有材料校验通过但首选未验收的，也不得借兜底
            # 绕过——遗留未验收材料不作为可信生产凭据装配。
            existing = store.read_existing()
            if existing is not None:
                raise SigningStoreUnavailableError(
                    "首选后端存在遗留材料但验收状态未通过，fail-closed；不退化兜底绕过"
                )
            if not fallback_enabled:
                raise SigningStoreUnavailableError(
                    "生产装配拒绝未实机验收的平台首选后端作为可信凭据；文件兜底未显式启用，"
                    "fail-closed，不生成临时秘密或静默退化明文兜底"
                )
            if fallback_dir is None:
                raise SigningStoreUnavailableError("文件兜底已启用但未提供兜底目录")

            effective = FileFallbackSigningStore(
                Path(fallback_dir) / "signing_material.json", enabled=True,
            )
            if getattr(
                type(effective), "IMPLEMENTATION_STATUS", STATUS_NOT_IMPLEMENTED
            ) != STATUS_LIVE_VERIFIED:
                raise SigningStoreUnavailableError("兜底后端未通过验收状态门禁，fail-closed")

        material = effective.load()
        # 按实际采用后端标记来源：不把兜底材料伪标为 DPAPI / Secret Service，
        # 也不把首选材料误标为兜底。
        self._signing_material = material
        self._signing_source = SigningSource.PERSISTENT_STORE
        # 信任依据：本方法是唯一调用受控平台工厂的装配路径；材料由工厂产物解封取得。
        self._signing_trusted = True
        self._signing_store_type = type(effective).__name__
        return self._signing_material

    def has_signing_material(self) -> bool:
        """容器是否已持有签名材料（仅表示持有，不区分来源）。"""
        return self._signing_material is not None

    def signing_source(self) -> Any:
        """已持有材料的来源标记；未持有返回 ``None``。"""
        return self._signing_source

    def require_persistent_signing(self) -> Any:
        """生产装配门禁：只承认平台持久 Store 取得的材料；其余来源 fail-closed。

        测试注入 / 进程内临时材料不得被生产入口当作持久化生产材料。
        """
        from .security.signing import SigningStoreUnavailableError

        if not self._signing_trusted:
            raise SigningStoreUnavailableError(
                "生产装配拒绝测试注入 / 外部 Store / 进程内临时签名材料；必须经受控平台工厂取得持久化生产材料"
            )
        return self._signing_material

    def _resolve_signing(self) -> Any:
        """解析统一签名材料（严格门禁）。

        优先级：
        1. 已注入 / 已从持久 Store 读取的材料 → 直接返回（不受 ``isolated_test``
           影响）；
        2. 未持有材料且 ``isolated_test=True``（明确隔离 / 测试形态）→ 允许进程内
           临时 ``EphemeralBootstrapStore``；
        3. 未持有材料且 ``isolated_test=False``（生产容器）→ fail-closed，
           不自动生成临时秘密放行。

        ``isolated_test`` 只能由装配方显式传入，默认 ``False``；不从环境变量、
        运行异常或 Store 故障自动开启。
        """
        if self._signing_material is not None:
            if not self._isolated_test:
                from .security.signing import SigningStoreUnavailableError

                if not self._signing_trusted:
                    raise SigningStoreUnavailableError(
                        "生产装配拒绝测试注入 / 外部 Store / 进程内临时签名材料；必须经受控平台工厂取得持久化生产材料"
                    )
            return self._signing_material
        if self._isolated_test:
            from .security.signing import EphemeralBootstrapStore, SigningSource

            self._signing_material = EphemeralBootstrapStore().load()
            self._signing_source = SigningSource.EPHEMERAL_TEST
            return self._signing_material
        from .security.signing import SigningStoreUnavailableError

        raise SigningStoreUnavailableError(
            "生产容器未取得持久签名材料；拒绝自动生成进程内临时秘密放行"
        )

    def attach_protected_entry(self, database=None, *, isolated_test: bool = False):
        """M2/M3/M4/M5b：装配守卫/哈希/上下文/签发器，适配器由入口内部装配持有。

        适配器不挂到对外槽位；业务层只能经入口发起受保护操作。
        传入隔离库后装配元数据写适配器（批次 B）；不传则元数据写分发即拒绝。

        D4 fail-closed：生产装配（``isolated_test=False``）要求授权服务已先挂载；
        未挂载即装配期拒绝，不留下"缺服务却可放行副作用"的入口实例。隔离测试
        须显式传 ``isolated_test=True``，保留 M5b 旧当场凭证链，不作为生产默认。

        D-1：生产形态还要求可信模式注册表与审计服务已先挂载；执行入口、签发器、
        安全上下文快照共享同一注册表实例。注册表 / 审计缺失时装配期拒绝，
        不退回固定 local/rw 内存快照或无审计兜底形态。
        """
        from .core.hash_service import HashService
        from .core.path_guard import PathGuard
        from .security.entry_point import ProtectedOperationEntry
        from .security.issuer import PermitIssuer
        from .security.sec_context import SecurityContext

        registry = self.get("mode_registry")
        audit = self.get("audit_service")
        confirm = self.get("confirm_service")
        grant_service = self.get("grant_service")
        if not isolated_test:
            # D4 既有口径：授权服务前置检查保持最前；注册表 / 审计紧随其后。
            if grant_service is None:
                raise RuntimeError(
                    "生产装配：授权服务未先挂载，拒绝装配可放行写 / 副作用的执行入口"
                )
            if registry is None:
                raise RuntimeError(
                    "生产装配：可信模式注册表未先挂载，拒绝装配执行入口"
                )
            if audit is None:
                raise RuntimeError(
                    "生产装配：审计服务未先挂载，拒绝装配可落副作用的执行入口"
                )
        guard = PathGuard([self.paths.library, self.paths.archive, self.paths.temp])
        hash_service = HashService()
        # D-1：安全上下文绑定可信注册表；绑定后 current()/snapshot() 一律取注册表
        # 当前快照，构造参数 local/rw 仅为隔离形态占位，不被读取。
        sec_context = SecurityContext(mode="local", authorization="rw", registry=registry)
        issuer = PermitIssuer(sec_context, material=self._resolve_signing())
        # D4：持久化授权服务已在上方生产检查中取值，注入执行入口；写 / 副作用经其核验 / 占用。
        entry = ProtectedOperationEntry(
            guard, hash_service, issuer, sec_context, self.paths.archive,
            database=database, grant_service=grant_service,
            audit_service=audit, mode_registry=registry,
            confirm_service=confirm, isolated_test=isolated_test,
        )
        self.attach("entry", entry)
        return entry

    def attach_grant_service(self, database=None, bus=None):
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
        service = GrantService(db, bus=bus, material=self._resolve_signing())
        # 先恢复：异常不吞、不降级；恢复失败即失败关闭。
        service.recover_after_restart()
        # 恢复成功后再挂槽位：恢复完成前槽位不可取用。
        self.attach("grant_service", service)
        return service

    def attach_mode_registry(
        self, mode="office", authorization="rw", *, available=True,
        database=None, isolated_test=False, bus=None,
    ):
        """D-1：装配唯一可信模式 / 授权 / 代际注册表。

        生产形态（``isolated_test=False``）从 ``database`` 接入本地权威持久化
        后端（``ModeStateStore``），由 ``ModeRegistry.from_store`` 加载权威状态：
        缺失 → 保守不可用态，损坏 / 不可读 → 装配抛错 fail-closed；生产可信状态
        只来自权威来源，调用方传入的 ``mode`` / ``authorization`` 默认值不被采用。
        执行入口、签发任务、策略闸门、安全上下文快照共享这同一注册表实例。

        ``isolated_test=True`` 为隔离测试显式内存形态：不接权威后端，保留既有
        初始值 / 内存切换口径，**不作为生产回退路径**。
        """
        from .security.mode_registry import ModeRegistry
        from .security.mode_state_store import ModeStateStore

        if isolated_test:
            registry = ModeRegistry(mode, authorization, available=available, bus=bus)
        else:
            if database is None:
                raise RuntimeError(
                    "生产装配：缺少数据库权威模式状态来源，拒绝装配可放行写 / 副作用的注册表"
                )
            store = ModeStateStore(database)
            registry = ModeRegistry.from_store(store, bus=bus)
        self.attach("mode_registry", registry)
        return registry

    def attach_audit_service(self, database=None, *, journal_dir=None):
        """D6：装配执行前意图持久化审计服务（库 / journal 三档可靠来源）。"""
        from .security.audit_service import AuditService

        db = database or self.get("db_session")
        service = AuditService(db, journal_dir=journal_dir or self.paths.temp)
        self.attach("audit_service", service)
        return service

    def attach_confirm_service(self, database=None):
        """D6-C：装配高风险动作一次性确认凭证服务，绑定审计服务留痕。"""
        from .security.confirm_service import ConfirmService

        db = database or self.get("db_session")
        audit = self.get("audit_service")
        service = ConfirmService(db, audit_service=audit, material=self._resolve_signing())
        self.attach("confirm_service", service)
        return service

    def attach_policy_gate(self):
        """D-2：装配准入策略闸门，Provider 绑定可信注册表（唯一快照来源）。"""
        from .security.policy_gate import PolicyGate

        registry = self.get("mode_registry")
        if registry is None:
            raise RuntimeError("策略闸门装配前须先装配可信模式注册表")
        gate = PolicyGate(provider=registry)
        self.attach("policy_gate", gate)
        return gate

    def attach_cloud_read_service(self):
        """E1 R2：受控装配云端只读服务门面（复用既有注册表 / 闸门，不开放入口）。

        生产形态要求可信注册表与策略闸门已先挂载；缺失即在装配期 fail-closed。
        配置来自隔离数据目录下的本地受控 JSON（不读环境变量 / 历史配置）；凭据经
        Vault 解析器按引用名取用，明文不落配置 / 日志 / 数据库。装配阶段只构造客户端，
        不发起任何网络请求；未显式配置的后端在只读调用前 fail-closed。不在 UI / 任务
        中心暴露云端入口。
        """
        from .cloud.config_source import LocalJsonCloudConfigSource
        from .cloud.credentials import VaultCredentialResolver
        from .cloud.read_service import CloudReadService

        registry = self.get("mode_registry")
        gate = self.get("policy_gate")
        if registry is None:
            raise RuntimeError(
                "生产装配：可信模式注册表未先挂载，拒绝装配云端只读服务"
            )
        if gate is None:
            raise RuntimeError(
                "生产装配：策略闸门未先挂载，拒绝装配云端只读服务"
            )
        config_source = LocalJsonCloudConfigSource(
            self.paths.root / "cloud_settings.json"
        )
        vault = self.get("vault_service")
        resolver = VaultCredentialResolver(vault) if vault is not None else None
        service = CloudReadService(
            gate, registry,
            config_source=config_source,
            credential_resolver=resolver,
        )
        self.attach("cloud_read_service", service)
        return service

    def attach_cloud_upload_service(self, database=None):
        """E2：受控装配云端上传 / 补缺编排服务（复用既有闸门 / 注册表 / 授权 / 审计）。

        生产形态要求可信注册表、策略闸门、授权服务、审计服务已先挂载；任一缺失
        即在装配期 fail-closed，不留可放行的上传编排。本轮不装配真实 HTTP 上传
        传输、不持真实凭据；``transports`` 留空，首次执行若命中未注册后端即阻断，
        不在 UI / 任务中心暴露云端写入口。
        """
        from .cloud.upload_service import UploadService
        from .cloud.local_reader import GuardedLocalSourceReader
        from .core.hash_service import HashService
        from .core.path_guard import PathGuard

        registry = self.get("mode_registry")
        gate = self.get("policy_gate")
        if registry is None or gate is None:
            raise RuntimeError(
                "生产装配：可信注册表 / 策略闸门未先挂载，拒绝装配云端上传服务"
            )
        grant_service = self.get("grant_service")
        confirm_service = self.get("confirm_service")
        audit = self.get("audit_service")
        db = database if database is not None else self.get("db_session")
        guard = PathGuard([self.paths.library, self.paths.archive, self.paths.temp])
        reader = GuardedLocalSourceReader(guard)
        export_dir = self.paths.temp / "UploadFailures"
        service = UploadService(
            db,
            gate=gate,
            registry=registry,
            grant_service=grant_service,
            audit=audit,
            transports=None,
            reader=reader,
            hash_service=HashService(),
            confirm_service=confirm_service,
            export_dir=str(export_dir),
        )
        self.attach("cloud_upload_service", service)
        return service

    def attach_cloud_delete_service(self, database=None):
        """E3：受控装配云端删除编排服务（复用既有闸门 / 注册表 / 授权 / 确认 / 审计）。

        生产形态要求可信注册表、策略闸门、授权服务、确认服务、审计服务已先挂载；
        任一缺失即在装配期 fail-closed，不留可放行的删除编排。本轮不装配真实 HTTP 删除
        传输、不持真实凭据；``transports`` 留空，首次执行若命中未注册后端即阻断，
        不在 UI / 任务中心暴露云端删除入口。
        """
        from .cloud.delete_service import DeleteService

        registry = self.get("mode_registry")
        gate = self.get("policy_gate")
        if registry is None or gate is None:
            raise RuntimeError(
                "生产装配：可信注册表 / 策略闸门未先挂载，拒绝装配云端删除服务"
            )
        grant_service = self.get("grant_service")
        confirm_service = self.get("confirm_service")
        audit = self.get("audit_service")
        db = database if database is not None else self.get("db_session")
        service = DeleteService(
            db,
            gate=gate,
            registry=registry,
            grant_service=grant_service,
            confirm_service=confirm_service,
            audit=audit,
            transports=None,
        )
        self.attach("cloud_delete_service", service)
        return service

    def attach_vault_service(self, database=None):
        """E4：受控装配凭据 Vault（未解锁状态挂槽；口令由受控解锁入口提供）。

        Vault 装配时不解锁、不持久化派生密钥；未解锁读取 / 写入均 fail-closed。
        本轮不使用真实凭据，不接真实云盘。
        """
        from .security.vault import VaultService
        db = database if database is not None else self.get("db_session")
        service = VaultService(db)
        self.attach("vault_service", service)
        return service

    def attach_zip_password_service(self, database=None):
        """S3-R1 B-4b：装配 ZIP 解压密码库，复用既有 Vault 与同一隔离库。

        Vault 未解锁时服务层读写 fail-closed；本接缝不解锁 Vault、不使用真实凭据、
        不接真实云盘。缺少 Vault / 数据库即在装配期拒绝，不留部分装配状态。
        """
        from .security.zip_passwords import ZipPasswordService

        vault = self.get("vault_service")
        if vault is None:
            raise RuntimeError("装配 ZIP 密码库前须先装配 Vault；不得绕开既有 Vault")
        db = database if database is not None else self.get("db_session")
        if db is None:
            raise RuntimeError("装配 ZIP 密码库前须先装配数据库")
        service = ZipPasswordService(db, vault)
        self.attach("zip_password_service", service)
        return service

    def attach_vault_migration_service(self, database=None, backup_dir=None):
        """E4：受控装配 plain→encrypted 隔离迁移演练编排（仅供隔离迁移演练编排）。

        复用既有 ``VaultService`` 与隔离数据库，备份落隔离临时目录；不接生产凭据库、
        不挂生产写入口、不解除生产门禁。迁移必须经既有 Vault 加解密：Vault 未解锁时
        迁移执行 fail-closed（服务层既有口径），本接缝不绕开 Vault / 授权 / 审计机制。

        一致性校验（先于构造 / 挂载）：
        - 迁移所用数据库必须与既有 Vault 所用数据库为同一实例；context 已挂载
          ``db_session`` 时还须与其一致；不允许凭传入另一个库实例让迁移记录与凭据条目
          分属不同数据库。
        - 备份目录仅允许位于隔离临时目录内部的子目录；默认路径
          ``paths.temp/vault-migration-backup`` 与显式 ``backup_dir`` 统一经 PathGuard
          解析与边界校验。拒绝临时目录本身、临时目录外部、父目录穿越与符号链接 /
          重解析点逃逸；默认目录已存在且指向 temp 外部的链接 / junction 同样 fail-closed。
          不合规即在装配期 fail-closed，不建目录、不写文件、不挂载服务。

        缺少数据库 / Vault、数据库实例不一致即在装配期 fail-closed，不留可绕开 Vault 的
        迁移编排，也不留下部分装配状态。正式库 plain 凭据迁移须隔离演练通过后单独批准；
        本方法不使用真实凭据、不执行真实迁移。
        """
        from pathlib import Path

        from .core.path_guard import PathGuard, PathGuardError
        from .security.vault_migration import VaultMigrationService

        session = self.get("db_session")
        vault = self.get("vault_service")
        if vault is None:
            raise RuntimeError("迁移服务装配前须先装配 Vault；迁移不得绕开既有 Vault")
        candidate = database if database is not None else session
        if candidate is None:
            raise RuntimeError("迁移服务装配前须先装配数据库")
        if session is not None and candidate is not session:
            raise RuntimeError("迁移服务数据库与 context 已挂载数据库不一致，fail-closed")
        if candidate is not vault._db:  # noqa: SLF001 - 复用既有 Vault 的同一隔离库
            raise RuntimeError("迁移服务数据库与既有 Vault 数据库不一致，fail-closed")

        temp = self.paths.temp.resolve(strict=False)
        guard = PathGuard([temp])
        raw = (
            Path(backup_dir) if backup_dir is not None
            else temp / "vault-migration-backup"
        )
        try:
            resolved = guard.resolve(raw)
        except PathGuardError as exc:
            raise RuntimeError(
                f"备份目录隔离校验失败：必须位于隔离临时目录内部，拒绝越界路径: {exc}"
            ) from exc
        if resolved == temp or temp not in resolved.parents:
            raise RuntimeError(
                "备份目录必须位于隔离临时目录内部；拒绝临时目录本身 / 外部 / 穿越 / 链接逃逸"
            )
        backup = resolved

        service = VaultMigrationService(candidate, vault, backup)
        self.attach("vault_migration_service", service)
        return service

    def attach_clean_service(self, database=None):
        """E4 A06：受控装配本地清洗闭环编排（隔离 reader / Adapter 待注入）。

        默认本地事务，不自动触发云端上传 / 删除 / 覆盖；reader 未注入时读取失败
        fail-closed。审计复用既有 audit_service。
        """
        from .library.clean_service import CleanService
        audit = self.get("audit_service")
        db = database if database is not None else self.get("db_session")
        service = CleanService(db, reader=None, audit=audit)
        self.attach("clean_service", service)
        return service

    def attach_review_service(self, database=None):
        """E4 A07：受控装配人工复核服务层（不接 UI；写回只走隔离 Adapter）。"""
        from .library.review_service import ReviewService
        audit = self.get("audit_service")
        db = database if database is not None else self.get("db_session")
        service = ReviewService(db, audit=audit)
        self.attach("review_service", service)
        return service

    def attach_rule_store(self, database=None):
        """C1：装配动态广告规则词库持久化仓储（隔离库）。"""
        from .rules.rule_store import AdRuleStore
        db = database if database is not None else self.get("db_session")
        service = AdRuleStore(db)
        self.attach("rule_store", service)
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
                    from .security.redact_ext import redact_extended
                    self.logger.exception("关闭服务 %s 失败", redact_extended(name))
        self._services.clear()
        self._closed = True
