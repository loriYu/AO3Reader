"""隔离试用形态装配（S-2）。

用途：在**独立试用数据库 + 独立试用资料根目录**内，让用户导入自己的测试资料，
走通 导入 → 资料库列表 → 详情 → 元数据编辑保存 → 重读 的本地试用闭环。

隔离与边界（严格保持）：
- 仅构造隔离试用链路：独立 SQLite、独立 Library/Archive/Temp 根；不连正式库、
  正式资料目录或真实云端，不触发上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 修复。
- 复用既有 ``IngestService`` / ``build_import_handler`` / 任务中心与既有导入逻辑，
  不另造一套导入流水线。
- 试用形态使用既有隔离执行入口（``isolated_test=True``）；**生产形态的可信绑定链
  （挂账①：新入库对象授权快照模型）不在本形态被接通或绕过**。生产装配保持既有
  fail-closed，本模块不提供任何生产写 / 云端写入口。
- 不播种 seed 样例数据；试用资料由用户在试用根目录内选取。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Any, Sequence

from PySide6.QtWidgets import QApplication

from ..config import (
    LEGACY_DATA_ROOT,
    Ncm2Paths,
    PROD_DATA_ROOT,
    RUNTIME_TRIAL,
    load_paths,
    validate_trial_paths,
)
from ..context import AppContext
from ..core.hash_service import HashService
from ..core.path_guard import PathGuard
from ..library.ad_clean_service import AdCleanService
from ..library.archive_probe import ArchiveProbe
from ..library.ingest import IngestService, build_import_handler
from ..library.ingest.archive import ZipImportFlow
from ..library.ingest.source_policy import SourcePolicy
from ..library.pending_service import PendingService
from ..library.preview_service import PreviewService
from ..library.reader import HistoryReader, LibraryReader
from ..library.tasks_reader import TaskReader
from ..library.writer import LibraryWriter
from ..rules.service import RuleDiagnosisService
from ..security import LocalModeProvider, PolicyGate
from ..tasks import TaskActionService, TaskRepository, TaskScheduler
from .main_window import MainWindow
from .zip_prompts import ZipPromptBridge


@dataclass
class TrialApplication:
    """隔离试用装配产物：保留各服务句柄供端到端验证与关闭。"""

    window: MainWindow
    context: AppContext
    db: Any
    paths: Ncm2Paths
    repo: TaskRepository
    scheduler: TaskScheduler
    task_action: TaskActionService
    reader: LibraryReader
    task_reader: TaskReader
    writer: LibraryWriter
    preview_service: PreviewService
    ingest_service: IngestService
    pending: PendingService
    ad_clean_service: AdCleanService
    policy_gate: PolicyGate

    def close(self) -> None:
        if getattr(self, "scheduler", None) is not None:
            self.scheduler.stop()
        self.context.close()


def build_trial_application(
    argv: Sequence[str] | None = None,
    *,
    context: AppContext | None = None,
) -> TrialApplication:
    """装配隔离试用形态；不播种样例数据。"""
    app = QApplication.instance() or QApplication(list(argv) if argv is not None else sys.argv)

    ctx = context or AppContext(paths=load_paths(RUNTIME_TRIAL), isolated_test=True)
    paths = ctx.paths
    # 装配前强制校验外部注入 context 的路径：不信任调用方承诺其为隔离试用。
    # 库名 / 各可写目录必须落在试用根内，且与生产根不相交；越界 / 重叠 / 解析失败即拒绝。
    validate_trial_paths(paths)
    db = ctx.attach_database()
    # 隔离试用执行入口：沿用既有 isolated_test 兼容豁免链；不装配生产可信绑定 /
    # 注册表 / 生产审计链，也不向本形态暴露云端写入口。
    ctx.attach_protected_entry(db, isolated_test=True)
    entry = ctx.get("entry")
    # 隔离试用形态同样装配审计服务：待整理受控写（确认 / 完结回写 / 候选决议）的
    # 审计前置闸门必须真实可用，不因试用形态省略审计留痕。
    audit = ctx.attach_audit_service(db)

    reader = LibraryReader(db)
    history_reader = HistoryReader(db)
    task_reader = TaskReader(db)
    writer = LibraryWriter(db, entry)
    # 试用 wide 来源策略：允许用户自选本机普通目录作为只读来源；正式 / 生产目录、
    # 重解析点仍排除；写侧守卫与归档副本作用域不变。
    source_policy = SourcePolicy(
        "wide", excluded_roots=(LEGACY_DATA_ROOT, PROD_DATA_ROOT),
    )
    preview_service = PreviewService(db, paths, read_policy=source_policy)
    probe = ArchiveProbe(db, paths)
    pending = PendingService(db, audit=audit)

    guard = PathGuard([paths.library, paths.archive, paths.temp])

    # E4：先装配凭据 Vault（保持未解锁 fail-closed），再装配 S3-R1 B-4b ZIP 解压
    # 密码库，复用同一 Vault 与同一隔离库。未解锁时密码库读写 fail-closed，不兜底、
    # 不自动遍历整库；桥接把后台线程的口令询问投递到主线程对话框。
    ctx.attach_vault_service(db)
    zip_password_service = ctx.attach_zip_password_service(db)
    zip_bridge = ZipPromptBridge(zip_password_service)
    zip_flow = ZipImportFlow(
        password_service=zip_password_service,
        probe=zip_bridge.ask_password,
        save_probe=zip_bridge.ask_save,
    )
    ingest_service = IngestService(
        db, guard, paths, hash_service=HashService(),
        source_read_mode="wide", zip_flow=zip_flow,
    )

    # E4：隔离试用形态经既有 context 接缝装配迁移演练编排、本地清洗与人工复核服务。
    # Vault 保持未解锁、不使用真实凭据、不连接真实云端；迁移服务复用既有 Vault 与
    # 同一隔离库，备份落隔离 Temp。这些服务不向 UI / 任务中心开放云端写入口；生产
    # 可信链仍受挂账①阻断，本形态不绕过授权 / 确认 / 审计 / fail-closed 机制。
    ctx.attach_vault_migration_service(db)
    ctx.attach_clean_service(db)
    ctx.attach_review_service(db)

    # C2-C5：试用形态装配广告诊断 / 受控清洗服务，复用既有 writer / entry / 审计骨架；
    # 诊断服务与规则词库仓储同源；试用链不传生产 grant_tasks。
    rule_store = ctx.attach_rule_store(db)
    diagnosis_service = RuleDiagnosisService(rule_store=rule_store)
    ad_clean_service = AdCleanService(
        db, diagnosis_service=diagnosis_service, writer=writer,
        entry=entry, paths=paths, hash_service=HashService(),
    )

    # 隔离试用准入闸门：内存试用范围提供者（home/rw/available）+ 真实 PolicyGate。
    # 仅作用于本试用形态的独立库 / 独立目录；闸门对象不外泄到生产装配，不替代执行层
    # ProtectedOperationEntry 的当场核验。生产模式仍由 AppContext 装配的真实 policy_gate
    # 兜底，挂账①未解除。
    trial_provider = LocalModeProvider(mode="home", authorization="rw", available=True)
    trial_gate = PolicyGate(trial_provider)

    repo = TaskRepository(db)
    scheduler = TaskScheduler(repo, entry=entry)
    task_action = TaskActionService(repo, scheduler, audit=audit)

    def _post_ad_diagnosis(book_ids: list[str]) -> None:
        # 导入收尾只读诊断：仅扫描留痕，不调用 confirm / restore 等写回接口。
        ad_clean_service.scan_books(book_ids)

    scheduler.register(
        "import-books",
        build_import_handler(
            ingest_service, repo,
            post_diagnosis=_post_ad_diagnosis,
        ),  # 试用隔离链：不传生产 grant_tasks
    )

    window = MainWindow(
        reader, task_reader,
        writer=writer, repo=repo, scheduler=scheduler, task_action=task_action,
        history_reader=history_reader, archive_probe=probe,
        pending_service=pending, paths=paths,
        diagnosis_service=diagnosis_service,
        ad_clean_service=ad_clean_service,
        policy_gate=trial_gate,
        preview_service=preview_service, runtime_mode=RUNTIME_TRIAL,
        zip_password_service=zip_password_service, zip_prompt_bridge=zip_bridge,
    )

    # 试用形态不接生产恢复重检；任务终态以调度器实际结果为准。
    scheduler.restore_pending()
    scheduler.start()

    return TrialApplication(
        window=window, context=ctx, db=db, paths=paths, repo=repo,
        scheduler=scheduler, reader=reader, task_reader=task_reader,
        writer=writer, preview_service=preview_service,
        ingest_service=ingest_service, pending=pending,
        ad_clean_service=ad_clean_service,
        policy_gate=trial_gate, task_action=task_action,
    )


def run_trial(argv: Sequence[str] | None = None) -> int:
    """隔离试用形态入口。"""
    app = build_trial_application(argv)
    qapp = QApplication.instance()
    try:
        app.window.show()
        return qapp.exec()
    finally:
        app.close()
