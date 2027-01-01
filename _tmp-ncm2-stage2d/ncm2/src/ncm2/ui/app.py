"""应用装配（批次 A）。

把基础层 ``AppContext``、隔离数据库、只读读者层与主窗口装配到一起。

口径：
- 只装配隔离库连接与只读读者；不接云端、不提供写回 / 删除入口；
- 安全执行入口按基础层方式装配，批次 A 不发起受保护副作用操作；
- 内测样例数据不自动播种，需显式 ``seed=True``（仅写隔离库）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Sequence

from PySide6.QtWidgets import QApplication

from ..context import AppContext
from ..security.context_events import ContextEventBus
from ..security.signing import SigningStoreUnavailableError
from ..core.hash_service import HashService
from ..core.path_guard import PathGuard
from ..core.ui_state import UiStateStore
from ..library.ad_clean_service import AdCleanService
from ..library.archive_probe import ArchiveProbe
from ..library.archive_service import ArchiveService, build_archive_handler
from ..library.completion_scan_handler import build_completion_scan_handler
from ..library.completion_scan_service import CompletionScanService
from ..library.completion_batch_service import CompletionBatchService
from ..library.identify_service import IdentifyService
from ..library.ingest import IngestService, build_import_handler
from ..library.ingest.archive import ZipImportFlow
from ..cloud.upload_handler import build_upload_handler
from ..cloud.delete_handler import build_delete_handler
from ..library.pending_service import PendingService
from ..library.preview_service import PreviewService
from ..library.reader import HistoryReader, LibraryReader
from ..library.seed import seed_sample
from ..library.tag_recovery_service import TagRecoveryService
from ..library.tasks_reader import TaskReader
from ..library.writer import LibraryWriter
from ..rules.service import RuleDiagnosisService
from ..tasks import GrantedTaskService, ModeSwitchService, RecoveryRecheckService, TaskRecovery, TaskRepository, TaskScheduler
from .main_window import MainWindow
from .zip_prompts import ZipPromptBridge
from .theme import ThemeController


class Ncm2Application:
    """批次 A 桌面应用装配对象。"""

    @staticmethod
    def _build_trusted_context(external: AppContext | None) -> AppContext:
        """生产入口只掌握自建的原始 :class:`AppContext`。

        外部传入的 context 必须通过严格校验，否则 fail-closed：
        - 必须是精确 ``AppContext`` 类型（拒绝任何子类，``isinstance`` 放行不算）；
        - 关键签名装配方法未被实例级覆盖（绑定方法的 ``__func__`` 仍是类原始函数）；
        - 未预置签名材料、未预置可信标记（直接读内部属性，不经可覆盖方法）。

        校验通过后仍由入口新建原始上下文，不采纳外部对象的状态或可覆盖分派；
        生产信任不依赖外部对象可覆盖的方法。
        """
        if external is not None:
            if type(external) is not AppContext:
                raise SigningStoreUnavailableError(
                    "生产入口拒绝外部 AppContext 子类上下文；"
                    "必须使用入口自建的原始 AppContext"
                )
            for method in (
                AppContext.attach_production_signing_store,
                AppContext.require_persistent_signing,
            ):
                bound = getattr(external, method.__name__, None)
                if getattr(bound, "__func__", None) is not method:
                    raise SigningStoreUnavailableError(
                        "生产入口拒绝关键签名装配方法被实例级覆盖的上下文"
                    )
            if getattr(external, "_signing_material", None) is not None:
                raise SigningStoreUnavailableError(
                    "生产入口拒绝外部 context 预置签名材料"
                )
            if getattr(external, "_signing_trusted", False) is not False:
                raise SigningStoreUnavailableError(
                    "生产入口拒绝外部 context 预置可信标记"
                )
        return AppContext()

    def __init__(
        self,
        argv: Sequence[str] | None = None,
        *,
        seed: bool = False,
        context: AppContext | None = None,
        signing_store: Any = None,
    ) -> None:
        self.app = QApplication.instance() or QApplication(
            list(argv) if argv is not None else sys.argv
        )
        # UV-7B R6：生产入口不接受调用方经 signing_store 注入任意 Store；外部 context
        # 必须通过受控校验（精确类型 / 方法未覆盖 / 未预置材料与可信标记），由入口自建
        # 原始 AppContext；持久材料只能由下方受控平台工厂读取并解封。
        if signing_store is not None:
            raise SigningStoreUnavailableError(
                "生产入口拒绝经 signing_store 注入任意签名 Store；"
                "持久化材料必须经受控平台工厂装配"
            )
        self.context = self._build_trusted_context(context)
        # 生产装配经平台持久可信 Store 取得同一份签名材料；首选凭据不可用即
        # fail-closed，不生成临时秘密、不静默退化明文兜底。文件兜底仅在
        # NCM2_SIGNING_FILE_FALLBACK 显式开启时允许（默认关闭）。
        fallback_dir = None
        if os.environ.get("NCM2_SIGNING_DIR", "").strip():
            fallback_dir = Path(os.environ["NCM2_SIGNING_DIR"].strip())
        fallback_enabled = os.environ.get(
            "NCM2_SIGNING_FILE_FALLBACK", ""
        ).strip().lower() in ("1", "true", "yes", "on")
        self.context.attach_production_signing_store(
            fallback_enabled=fallback_enabled, fallback_dir=fallback_dir,
        )

        # 生产入口门禁：只承认受控工厂路径取得的持久材料；其余来源在挂载数据库与
        # 装配业务服务前 fail-closed。
        self.context.require_persistent_signing()

        db = self.context.attach_database()
        # D-β/D-γ：进程内共享事件总线，供注册表 / 授权服务发布通知、页面订阅刷新。
        self._bus = ContextEventBus()
        # D3 启动恢复：数据库装配后先实例化授权服务并完成重启失效，恢复成功后
        # 再开放授权入口；恢复失败向上抛出、失败关闭。先于 protected entry /
        # 读者 / 写回 / 归档 / 调度器等任何业务入口装配。
        self.context.attach_grant_service(db, bus=self._bus)
        # D-1：可信模式注册表（从本地权威持久化来源加载，缺失/损坏 fail-closed）→
        # 审计服务 → 确认服务 → 准入闸门，先于执行入口装配；执行入口 / 签发任务 /
        # 闸门 / 安全上下文共享同一注册表当前快照。
        self._registry = self.context.attach_mode_registry(database=db, bus=self._bus)
        self._audit = self.context.attach_audit_service(db)
        self.context.attach_confirm_service(db)
        self.context.attach_policy_gate()
        # E1 R1：受控云端只读服务门面（复用上方注册表 / 闸门）；只装配服务，
        # 不向 MainWindow / 任务中心暴露云端入口，本轮不接真实传输 / 凭据。
        self.cloud_read_service = self.context.attach_cloud_read_service()
        # E2：受控上传 / 补缺编排服务（复用同一闸门 / 注册表 / 授权 / 审计；
        # 只装配服务，不向 MainWindow / 任务中心暴露云端写入口，本轮不接真实传输 / 凭据。
        self.cloud_upload_service = self.context.attach_cloud_upload_service(db)
        # E3：受控删除编排服务（复用同一闸门 / 注册表 / 授权 / 确认 / 审计；
        # 只装配服务，不向 MainWindow / 任务中心暴露云端删除入口，本轮不接真实传输 / 凭据。
        self.cloud_delete_service = self.context.attach_cloud_delete_service(db)
        self.context.attach_protected_entry(db)
        entry = self.context.get("entry")

        if seed:
            seed_sample(db)

        self.library_reader = LibraryReader(db)
        self.history_reader = HistoryReader(db)
        # 归档副本只读核验：只读取回记录并检查当前文件，不回写库状态。
        self.archive_probe = ArchiveProbe(db, self.context.paths)
        # 资料正文只读预览：本地当前版本 TXT 首尾样例，只读不落库、不动文件。
        self.preview_service = PreviewService(db, self.context.paths)
        self.task_reader = TaskReader(db)
        grant_service = self.context.get("grant_service")
        self.writer = LibraryWriter(db, entry, grant_service)
        # 批次 C：本地归档服务与批量归档任务 handler（文件副作用经 M5b，记录落隔离库）。
        self.archive_service = ArchiveService(db, entry, self.context.paths, grant_service)
        self.repo = TaskRepository(db)
        self.scheduler = TaskScheduler(self.repo, entry=entry)
        # D5 唯一可信任务提交入口：授权确认 → 绑定句柄落 context_json → 入队；
        # handler 经其重建持久化授权绑定。
        self.grant_tasks = GrantedTaskService(
            self.repo, grant_service, scheduler=self.scheduler,
            mode_registry=self._registry, isolated_test=False,
        )
        # D-3/D-4：模式切换服务（注册表定序 + 旧例外授权失效 + 审计留痕）与
        # 崩溃恢复重检服务；均不重放副作用，不确定状态保守拒绝。
        self.mode_switch = ModeSwitchService(
            self._registry, self.repo, grant_service, self._audit
        )
        self.recovery_recheck = RecoveryRecheckService(self._audit)
        self.pending_service = PendingService(db, audit=self._audit)
        # C1：动态广告规则词库持久化仓储（隔离库）；规则只参与只读诊断。
        self.rule_store = self.context.attach_rule_store(db)
        self.tag_recovery_service = TagRecoveryService(db)
        # R4：受控回填 / 撤销编排复用既有 writer / entry / 审计骨架，不另造平行写回体系。
        from ..library.tag_recovery_writer import TagRecoveryWriter
        self.tag_recovery_writer = TagRecoveryWriter(
            db, self.tag_recovery_service, entry=entry,
            writer=self.writer, grant_service=grant_service,
        )
        # C2-C5：广告诊断 / 受控清洗服务复用既有 writer / entry / 审计 / 授权骨架，
        # 不另造平行写入体系；诊断服务与规则词库仓储同源。
        self.diagnosis_service = RuleDiagnosisService(rule_store=self.rule_store)
        self.ad_clean_service = AdCleanService(
            db, diagnosis_service=self.diagnosis_service, writer=self.writer,
            entry=entry, paths=self.context.paths, hash_service=HashService(),
            grant_service=grant_service,
        )
        self.scheduler.register(
            "archive-books",
            build_archive_handler(self.archive_service, self.repo, self.grant_tasks),
        )

        # D7-IN-1：本地入库服务与 import-books handler 声明式接线。
        # 生产可信绑定受挂账①阻断：handler 在 grant_tasks 注入下 fail-closed；
        # 此处不提供 scheduler.submit 直提交入口，任务创建只能经 GrantedTaskService。
        ingest_guard = PathGuard([
            self.context.paths.library, self.context.paths.archive, self.context.paths.temp,
        ])
        # S3-R1 B-4b：装配 ZIP 解压密码库（复用同一 Vault，未解锁 fail-closed）与
        # 后台线程→主线程对话框桥接；加密 ZIP 经编排器逐层询问口令，不自动遍历整库。
        self.context.attach_vault_service(db)
        self.zip_password_service = self.context.attach_zip_password_service(db)
        self.zip_bridge = ZipPromptBridge(self.zip_password_service)
        self.zip_flow = ZipImportFlow(
            password_service=self.zip_password_service,
            probe=self.zip_bridge.ask_password,
            save_probe=self.zip_bridge.ask_save,
        )
        self.ingest_service = IngestService(
            db, ingest_guard, self.context.paths, hash_service=HashService(),
            zip_flow=self.zip_flow,
        )
        def _post_ad_diagnosis(book_ids: list[str]) -> None:
            # 导入收尾只读诊断：仅扫描留痕，不调用 confirm / restore 等写回接口。
            self.ad_clean_service.scan_books(book_ids)

        self.scheduler.register(
            "import-books",
            build_import_handler(
                self.ingest_service, self.repo,
                grant_tasks=self.grant_tasks,
                post_diagnosis=_post_ad_diagnosis,
            ),
        )

        # B1：完结扫描只读建议（不写回元数据、不动文件）；经既有任务调度器注册，
        # 不另造后台线程或定时任务。
        self.completion_scan_service = CompletionScanService(db, self.context.paths)
        # B2-b/2：识别命名 / 简介重提取服务复用既有 writer / 预览 / 准入审计链路；
        # 完结批量回写编排复用 pending 受控链路与只读扫描服务。
        self.identify_service = IdentifyService(
            db, self.writer, preview_service=self.preview_service)
        self.completion_batch_service = CompletionBatchService(
            db, self.pending_service, scan_service=self.completion_scan_service)
        self.scheduler.register(
            "completion-scan",
            build_completion_scan_handler(self.completion_scan_service, self.repo),
        )

        # E2：云端上传任务执行消费通道；授权 / 确认 / 版本复核在 UploadService 编排层完成。
        self.scheduler.register(
            "cloud-upload",
            build_upload_handler(self.cloud_upload_service, self.repo),
        )

        # E3：云端删除任务执行消费通道；授权 / 确认 / 执行前身份复核在 DeleteService
        # 编排层完成。本轮不接真实传输 / 凭据，不向 MainWindow 暴露删除入口。
        self.scheduler.register(
            "cloud-delete",
            build_delete_handler(self.cloud_delete_service, self.repo),
        )

        # 先创建主窗口并注册各类任务 handler，再启动调度器；避免启动后入队的
        # 任务找不到处理器。
        self.theme = ThemeController(self.app)
        self.theme.apply("light")
        self.state_store = UiStateStore(self.context.paths.root / "ui_state.json")
        self.window = MainWindow(
            self.library_reader, self.task_reader,
            writer=self.writer, repo=self.repo, scheduler=self.scheduler,
            grant_tasks=self.grant_tasks, history_reader=self.history_reader,
            archive_probe=self.archive_probe,
            archive_service=self.archive_service,
            pending_service=self.pending_service,
            scan_service=self.completion_scan_service,
            policy_gate=self.context.get("policy_gate"),
            mode_switch=self.mode_switch,
            bus=self._bus, registry=self._registry,
            grant_service=self.context.get("grant_service"),
            state_store=self.state_store,
            paths=self.context.paths,
            rule_store=self.rule_store,
            tag_recovery_service=self.tag_recovery_service,
            tag_recovery_writer=self.tag_recovery_writer,
            preview_service=self.preview_service,
            diagnosis_service=self.diagnosis_service,
            ad_clean_service=self.ad_clean_service,
            identify_service=self.identify_service,
            completion_batch=self.completion_batch_service,
            zip_password_service=self.zip_password_service, zip_prompt_bridge=self.zip_bridge,
        )

        # 启动恢复：归位未完成任务（PENDING→QUEUED；RUNNING/CANCEL_REQUESTED→
        # INTERRUPTED 待核验，不自动重放）；再把 QUEUED 任务重新装入内存队列。
        self.recovery = TaskRecovery(self.repo)
        self.recovery.reconcile_on_start()
        # D-4：崩溃恢复后重检未完成意图，按痕迹三档落审计，不自动重放副作用。
        self.recovery_recheck.reconcile_unfinished()
        self.scheduler.restore_pending()

        self.scheduler.start()

    def show(self) -> None:
        self.window.show()

    def exec(self) -> int:
        self.show()
        return self.app.exec()

    def close(self) -> None:
        if getattr(self, "scheduler", None) is not None:
            self.scheduler.stop()
        self.context.close()


def run(
    argv: Sequence[str] | None = None,
    *, seed: bool = False,
    runtime_mode: str | None = None,
) -> int:
    """按运行形态路由：生产装配或隔离试用装配（非法/未设回退生产）。"""
    from ..config import RUNTIME_TRIAL, resolve_runtime_mode
    from .trial_app import run_trial
    mode = runtime_mode or resolve_runtime_mode()
    if mode == RUNTIME_TRIAL:
        return run_trial(argv)
    app = Ncm2Application(argv, seed=seed)
    try:
        return app.exec()
    finally:
        app.close()
