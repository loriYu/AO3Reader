"""主窗口：导航骨架 + 内容区统一页面切换（批次 A1）。

结构：左侧导航栏，右侧 ``QStackedWidget`` 内容区。导航只挂一级主页面；详情页由
列表交互切入，不占导航位，为后续专题页面保留扩展位置。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import RUNTIME_PRODUCTION
from ..library.reader import LibraryReader
from ..library.tag_recovery_service import TagRecoveryService
from ..library.tasks_reader import TaskReader
from ..rules.service import RuleDiagnosisService
from ..security import Action, Category, GrantObject, Scope, Source
from ..tasks.repository import TaskRepository
from .dialogs import BatchEditDialog, EditBookDialog
from .pages import (
    AdCleanPage,
    ArchivePage,
    DetailPage,
    IdentifyPage,
    ImportPage,
    LibraryPage,
    PendingPage,
    RecordsPage,
    RulesCatalogPage,
    RulesDiagnosisPage,
    RulesLibraryPage,
    SecurityStatusPage,
    TagRecoveryPage,
    TasksPage,
)
from .presentation import PresentationController

# 栈内页面索引（详情 / 回退定位用；导航切换按页面对象动态取栈索引）。
_PAGE_LIBRARY = 0
_PAGE_DETAIL = 1
_PAGE_TASKS = 2

# 导航项 -> 主窗口上的页面属性名；条件隐藏页在装配为 None 时不挂导航。
_NAV_ITEMS = (
    ("资料", "library_page"),
    ("导入", "import_page"),
    ("待整理", "pending_page"),
    ("归档", "archive_page"),
    ("规则诊断", "rules_diagnosis_page"),
    ("内置规则", "rules_catalog_page"),
    ("规则词库", "rules_library_page"),
    ("标签恢复", "tag_recovery_page"),
    ("广告清洗", "ad_clean_page"),
    ("识别整理", "identify_page"),
    ("任务中心", "tasks_page"),
    ("权限模式", "security_page"),
    ("操作记录", "records_page"),
)


class MainWindow(QMainWindow):
    """NCM 2.0 批次 A 主窗口。"""

    def __init__(
        self,
        library_reader: LibraryReader,
        task_reader: TaskReader,
        *,
        writer=None,
        repo=None,
        scheduler=None,
        task_action=None,
        grant_tasks=None,
        history_reader=None,
        archive_probe=None,
        archive_service=None,
        policy_gate=None,
        mode_switch=None,
        presentation: PresentationController | None = None,
        pending_service=None,
        scan_service=None,
        state_store=None,
        paths=None,
        rule_store=None,
        diagnosis_service: RuleDiagnosisService | None = None,
        tag_recovery_service: TagRecoveryService | None = None,
        tag_recovery_writer=None,
        preview_service=None,
        ad_clean_service=None,
        identify_service=None,
        completion_batch=None,
        bus=None,
        registry=None,
        grant_service=None,
        zip_password_service=None,
        zip_prompt_bridge=None,
        runtime_mode: str = RUNTIME_PRODUCTION,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("NCM2")
        self.resize(1080, 720)

        self._library_reader = library_reader
        self._task_reader = task_reader
        self._writer = writer
        self._repo = repo
        self._scheduler = scheduler
        self._task_action = task_action
        self._grant_tasks = grant_tasks
        self._history_reader = history_reader
        self._archive_probe = archive_probe
        self._archive_service = archive_service
        self._pending_service = pending_service
        self._scan_service = scan_service
        self._rule_store = rule_store
        self._tag_recovery_service = tag_recovery_service
        self._tag_recovery_writer = tag_recovery_writer
        self._ad_clean_service = ad_clean_service
        self._identify_service = identify_service
        self._completion_batch = completion_batch
        self._bus = bus
        self._registry = registry
        self._grant_service = grant_service
        self._zip_password_service = zip_password_service
        self._zip_prompt_bridge = zip_prompt_bridge
        self._preview_service = preview_service
        # 诊断服务复用注入的同一词库仓储；未显式传入时由主窗口按 rule_store 构造，
        # 保证诊断预览页与词库管理页读写同一个持久化词库实例。
        self._diagnosis_service = diagnosis_service or RuleDiagnosisService(rule_store=self._rule_store)
        self._paths = paths
        self._runtime_mode = runtime_mode
        # D-2 准入策略闸门：Provider 绑定可信注册表；未注入（隔离形态）时由服务层 /
        # 执行层兜底闸门，UI 层不伪造模式来源。
        self._policy_gate = policy_gate
        # D-3/D-4 模式切换服务：注册表定序 + 旧例外授权失效 + 审计留痕。
        self._mode_switch = mode_switch
        # 隐私脱敏为独立展示层能力，不依赖准入闸门；未注入控制器时兜底创建无闸门
        # 控制器（准入仍 unavailable 降级，不伪造模式来源，延续挂账①）。
        # 调用方显式传入 presentation 时以其为准；否则必须把真实装配的 policy_gate
        # 透传给 PresentationController，不得丢弃闸门导致准入退化为无闸评估。
        self._pres = (
            presentation if presentation is not None
            else PresentationController(policy_gate)
        )
        self._current_detail = None

        # D-γ：权限与模式状态页；未装配总线 / 注册表的隔离形态不挂导航。
        self.security_page = (
            SecurityStatusPage(
                registry=self._registry, grant_service=self._grant_service,
                mode_switch=self._mode_switch, bus=self._bus, presentation=self._pres,
            )
            if self._bus is not None or self._registry is not None else None
        )

        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.nav = QListWidget()
        self.nav.setObjectName("NavPanel")
        self.nav.setFixedWidth(176)
        self.nav.setFocusPolicy(Qt.NoFocus)
        nav_items = tuple(
            (label, attr) for label, attr in _NAV_ITEMS
            if not (attr == "records_page" and writer is None)
            and not (attr == "pending_page" and pending_service is None)
            and not (attr == "archive_page" and archive_service is None)
            and not (attr == "rules_library_page" and rule_store is None)
            and not (attr == "tag_recovery_page" and tag_recovery_service is None)
            and not (attr == "ad_clean_page" and ad_clean_service is None)
            and not (attr == "identify_page" and identify_service is None and completion_batch is None)
            and not (attr == "security_page" and self.security_page is None)
        )
        for label, attr in nav_items:
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, attr)
            self.nav.addItem(item)
        self.nav.currentRowChanged.connect(self._on_nav_changed)
        nav_container = QWidget()
        nav_col = QVBoxLayout(nav_container)
        nav_col.setContentsMargins(8, 8, 8, 8)
        nav_col.setSpacing(8)
        nav_col.addWidget(self.nav, stretch=1)
        self.privacy_toggle = QCheckBox("隐私模式")
        self.privacy_toggle.setObjectName("PrivacyToggle")
        self.privacy_toggle.setChecked(self._pres.privacy_enabled)
        self.privacy_toggle.toggled.connect(self.set_privacy_mode)
        nav_col.addWidget(self.privacy_toggle)
        layout.addWidget(nav_container)

        self.stack = QStackedWidget()
        self.library_page = LibraryPage(
            library_reader, presentation=self._pres, state_store=state_store,
        )
        self.detail_page = DetailPage(
            presentation=self._pres, preview_service=self._preview_service,
        )
        self.tasks_page = TasksPage(
            task_reader, presentation=self._pres, action=self._task_action,
        )
        self.records_page = (
            RecordsPage(writer, on_undo=self._submit_undo, presentation=self._pres)
            if writer is not None else None
        )
        self.pending_page = (
            PendingPage(
                pending_service, scan_service=self._scan_service,
                presentation=self._pres,
                preview_service=self._preview_service,
            )
            if pending_service is not None else None
        )
        self.import_page = ImportPage(
            self._task_reader, scheduler=self._scheduler,
            grant_tasks=self._grant_tasks, paths=self._paths,
            presentation=self._pres, runtime_mode=self._runtime_mode,
            zip_password_service=self._zip_password_service,
            zip_prompt_bridge=self._zip_prompt_bridge,
        )
        self.archive_page = (
            ArchivePage(
                archive_service, self._history_reader, archive_probe,
                presentation=self._pres,
            )
            if archive_service is not None else None
        )
        self.rules_diagnosis_page = RulesDiagnosisPage(
            self._diagnosis_service, presentation=self._pres,
        )
        self.rules_catalog_page = RulesCatalogPage(presentation=self._pres)
        self.rules_library_page = (
            RulesLibraryPage(rule_store, presentation=self._pres)
            if rule_store is not None else None
        )
        self.tag_recovery_page = (
            TagRecoveryPage(
                tag_recovery_service, presentation=self._pres,
                writer=tag_recovery_writer,
            )
            if tag_recovery_service is not None else None
        )
        self.ad_clean_page = (
            AdCleanPage(ad_clean_service, presentation=self._pres)
            if ad_clean_service is not None else None
        )
        self.identify_page = (
            IdentifyPage(
                identify_service=identify_service,
                completion_batch=completion_batch,
                pending_service=pending_service,
                presentation=self._pres,
            )
            if identify_service is not None or completion_batch is not None else None
        )
        self.stack.addWidget(self.library_page)
        self.stack.addWidget(self.detail_page)
        self.stack.addWidget(self.tasks_page)
        if self.records_page is not None:
            self.stack.addWidget(self.records_page)
        if self.pending_page is not None:
            self.stack.addWidget(self.pending_page)
        if self.archive_page is not None:
            self.stack.addWidget(self.archive_page)
        self.stack.addWidget(self.import_page)
        self.stack.addWidget(self.rules_diagnosis_page)
        self.stack.addWidget(self.rules_catalog_page)
        if self.rules_library_page is not None:
            self.stack.addWidget(self.rules_library_page)
        if self.tag_recovery_page is not None:
            self.stack.addWidget(self.tag_recovery_page)
        if self.ad_clean_page is not None:
            self.stack.addWidget(self.ad_clean_page)
        if self.identify_page is not None:
            self.stack.addWidget(self.identify_page)
        if self.security_page is not None:
            self.stack.addWidget(self.security_page)
        layout.addWidget(self.stack, stretch=1)

        self.library_page.book_selected.connect(self._open_detail)
        self.library_page.batch_requested.connect(self._on_batch)
        self.library_page.ad_clean_requested.connect(self._open_ad_clean)
        self.tasks_page.goto_confirm.connect(self._goto_pending)
        self.detail_page.back_requested.connect(self._back_to_library)
        self.detail_page.edit_requested.connect(self._on_edit_detail)
        self.detail_page.ad_clean_requested.connect(self._open_ad_clean_from_detail)

        if self._scheduler is not None:
            self._scheduler.register("batch-metadata", self._batch_handler)
            self._scheduler.register("meta-edit", self._meta_edit_handler)
            self._scheduler.register("undo", self._undo_handler)

        self.nav.setCurrentRow(0)

    # ---- 导航 / 切换 ----

    def set_privacy_mode(self, enabled: bool) -> None:
        """切换隐私显示模式；已打开页面与后续刷新内容遵守同一规则（D6-D）。

        仅切换展示层脱敏，不改底层资料、数据库内容、任务参数或授权对象。
        """
        if self._pres is not None:
            self._pres.set_privacy_mode(enabled)
        toggle = getattr(self, "privacy_toggle", None)
        if toggle is not None and toggle.isChecked() != enabled:
            toggle.blockSignals(True)
            toggle.setChecked(enabled)
            toggle.blockSignals(False)
        for page in (self.library_page, self.detail_page, self.tasks_page,
                     self.records_page, self.pending_page, self.archive_page,
                     self.import_page, self.rules_diagnosis_page,
                     self.rules_catalog_page, self.rules_library_page,
                     self.tag_recovery_page, self.ad_clean_page, self.identify_page,
                     self.security_page):
            if page is not None:
                refresh = getattr(page, "refresh_presentation", None)
                if callable(refresh):
                    refresh()

    def _goto_pending(self) -> None:
        """任务中心跳转待整理（待确认）页面；未装配待整理页时忽略。"""
        if self.pending_page is not None:
            self.stack.setCurrentIndex(self.stack.indexOf(self.pending_page))
            self.pending_page.refresh()

    def _on_nav_changed(self, row: int) -> None:
        item = self.nav.item(row)
        if item is None:
            return
        attr = item.data(Qt.UserRole)
        page = getattr(self, attr, None)
        if page is None:
            return
        self.stack.setCurrentIndex(self.stack.indexOf(page))
        if attr == "records_page" and self.records_page is not None:
            self.records_page.refresh()
        elif attr == "pending_page" and self.pending_page is not None:
            self.pending_page.refresh()
        elif attr == "import_page":
            self.import_page.refresh()
        elif attr == "archive_page" and self.archive_page is not None:
            self.archive_page.refresh()
        elif attr == "ad_clean_page" and self.ad_clean_page is not None:
            self.ad_clean_page.refresh()
        elif attr == "identify_page" and self.identify_page is not None:
            self.identify_page.refresh()
        elif attr == "security_page" and self.security_page is not None:
            self.security_page._refresh()

    def _open_detail(self, book_id: str) -> None:
        detail = self._library_reader.get_detail(book_id)
        self._current_detail = detail
        versions = archives = current = probes = None
        history_error = False
        history_available = self._history_reader is not None
        if self._history_reader is not None:
            try:
                versions = self._history_reader.list_versions(book_id)
                current = self._history_reader.get_current_version(book_id)
                archives = self._history_reader.list_archive_entries(book_id)
            except Exception:
                # 读取失败不伪造空成功：区块明确显示读取失败，底层数据保持不变。
                versions = archives = current = None
                history_error = True
        if self._archive_probe is not None:
            try:
                probes = self._archive_probe.probe_entries(book_id)
            except Exception:
                # 核验读取失败不伪造空成功：区块明确显示读取失败，底层数据保持不变。
                probes = None
                history_error = True
        self.detail_page.load_detail(
            detail, versions=versions, archives=archives, probes=probes,
            current=current,
            history_error=history_error, history_available=history_available,
        )
        self.stack.setCurrentIndex(_PAGE_DETAIL)

    def _back_to_library(self) -> None:
        self.stack.setCurrentIndex(_PAGE_LIBRARY)
        self.library_page.refresh()

    def _open_ad_clean(self, book_id: str) -> None:
        """资料页入口：预选 book_id 进入广告诊断清洗页（服务未装配则不动作）。"""
        if self.ad_clean_page is None:
            return
        self.ad_clean_page.open_book(book_id)
        self.stack.setCurrentIndex(self.stack.indexOf(self.ad_clean_page))

    def _open_ad_clean_from_detail(self) -> None:
        """详情页入口：以当前详情 book_id 预选进入广告诊断清洗页。"""
        if self._current_detail is None:
            return
        self._open_ad_clean(self._current_detail.base.book_id)

    def open_library_with_filters(self, filters: dict | None = None) -> None:
        """其他页面统计 / 入口穿透：切到资料页并自动应用对应筛选条件（D8-2）。"""
        self.stack.setCurrentIndex(_PAGE_LIBRARY)
        self.nav.setCurrentRow(0)
        if filters:
            self.library_page.apply_filters(filters)
        else:
            self.library_page.refresh()

    # ---- 编辑 / 批量 / 记录（批次 B5）----

    def _on_edit_detail(self) -> None:
        if self._writer is None or self._current_detail is None:
            return
        dialog = EditBookDialog(
            self._writer, self._current_detail, self,
            on_save=self._submit_meta_edit, presentation=self._pres,
        )
        if dialog.exec():
            self._open_detail(self._current_detail.base.book_id)
            self.library_page.refresh()
            if self.records_page is not None:
                self.records_page.refresh()

    def _on_batch(self, book_ids: list[str]) -> None:
        if self._writer is None:
            return
        dialog = BatchEditDialog(self._writer, book_ids, self, presentation=self._pres)
        if not dialog.exec():
            return
        op_type, draft, ids, scope = dialog.result_values()
        self._submit_batch(op_type, draft, ids, scope)

    def _binding_for(self, task, book_ids: list[str]):
        """按当前任务记录与实际对象集合重建持久化绑定快照；旧隔离形态无授权服务时返回 None。"""
        if self._grant_tasks is None:
            return None
        return self._grant_tasks.resolve_binding(
            task,
            object_provider=lambda _t: [GrantObject(book_id=b) for b in book_ids],
        )

    def _admit(self, *, action: Action, scope: Scope, source: Source,
               object_count: int) -> None:
        """D-2 提交前准入判定。

        闸门未装配（隔离形态）时跳过 UI 层判定，由服务层 / 执行层兜底；闸门拒绝
        即抛 ``PermissionError``，不登记授权、不入队。模式 / 授权只取自闸门 Provider
        绑定的可信注册表，本方法不接收调用方覆盖。
        """
        if self._policy_gate is None:
            return
        decision = self._policy_gate.decide(
            action=action, category=Category.LOCAL, scope=scope,
            source=source, object_count=object_count,
        )
        if not decision.allowed:
            raise PermissionError(decision.reason)

    def _register_and_enqueue(
        self, *, task_type: str, name: str, params: dict, book_ids: list[str],
        target_path: str, scope: Scope,
    ) -> None:
        """经唯一可信入口登记授权 → 确认入队；隔离旧链由调用方回退直调。

        D-1：运行模式由任务服务从可信注册表快照固化，UI 不在此处硬编码模式。
        """
        objects = [GrantObject(book_id=b) for b in book_ids]
        self._admit(
            action=Action.METADATA_WRITE, scope=scope,
            source=Source.CONFIRMED, object_count=len(objects),
        )
        _task, pending = self._grant_tasks.register_request(
            task_type=task_type, name=name, params=params,
            action=Action.METADATA_WRITE, scope=scope, source=Source.CONFIRMED,
            objects=objects, target_drive="local", target_path=target_path,
        )
        self._grant_tasks.confirm_and_enqueue(pending.grant_id)

    def _submit_meta_edit(self, book_id: str, draft: dict, expected_updated_at: str | None = None) -> bool:
        """单条编辑提交：生产形态经可信任务入口登记授权 → 确认入队；隔离旧链回退直调。"""
        if self._grant_tasks is None:
            result = self._writer.apply_edit(book_id, draft, expected_updated_at=expected_updated_at)
            return result.ok
        params = {"book_id": book_id, "draft": draft, "expected_updated_at": expected_updated_at}
        self._register_and_enqueue(
            task_type="meta-edit", name=f"编辑资料 · {book_id}", params=params,
            book_ids=[book_id], target_path=book_id, scope=Scope.SINGLE,
        )
        return True

    def _submit_undo(self, op_id: str) -> bool:
        """撤销提交：先核验记录存在，生产形态经可信任务入口登记授权 → 确认入队。"""
        record = self._writer.get_record(op_id)
        if record is None:
            return False
        book_id = record.book_id
        if self._grant_tasks is None:
            return self._writer.undo(op_id).ok
        params = {"op_id": op_id, "book_id": book_id}
        self._register_and_enqueue(
            task_type="undo", name=f"撤销修改 · {book_id}", params=params,
            book_ids=[book_id], target_path=book_id, scope=Scope.SINGLE,
        )
        return True

    def _submit_batch(self, op_type: str, draft: dict, book_ids: list[str], scope: dict | None = None) -> None:
        if self._scheduler is None or self._repo is None:
            QMessageBox.information(self, "任务中心未就绪", "批量整理需要任务中心支持。")
            return
        # 参数（含待改取值 draft、有效写回范围与各条目并发快照）持久化进任务记录，
        # handler 可自包含执行 / 恢复；恢复时读原始 params，不重新生成预览或快照。
        params = {"ids": book_ids, "op": op_type, "draft": draft, "scope": scope or {}}
        if self._grant_tasks is None:
            self._scheduler.submit(
                task_type="batch-metadata",
                name=f"批量整理 · {op_type}",
                params=params,
            )
            return
        self._register_and_enqueue(
            task_type="batch-metadata", name=f"批量整理 · {op_type}", params=params,
            book_ids=book_ids, target_path=",".join(book_ids), scope=Scope.SELECTED,
        )

    def _meta_edit_handler(self, task, entry) -> dict:
        params = TaskRepository.params(task)
        book_id = str(params["book_id"])
        draft = params.get("draft") or {}
        expected = params.get("expected_updated_at")
        binding = self._binding_for(task, [book_id])
        res = self._writer.apply_edit(
            book_id, draft, task_id=task.task_id,
            expected_updated_at=expected, binding=binding,
        )
        if not res.ok:
            raise PermissionError(res.reason)
        return {"summary": f"元数据写回 {book_id}"}

    def _undo_handler(self, task, entry) -> dict:
        params = TaskRepository.params(task)
        op_id = str(params["op_id"])
        book_id = str(params["book_id"])
        binding = self._binding_for(task, [book_id])
        res = self._writer.undo(op_id, task_id=task.task_id, binding=binding)
        if not res.ok:
            raise PermissionError(res.reason)
        return {"summary": f"撤销修改 {op_id}"}

    def _batch_handler(self, task, entry) -> dict:
        import json

        params = json.loads(task.params_json)
        op_type = params.get("op", "")
        draft = params.get("draft") or {}
        book_ids = params.get("ids") or []
        total = len(book_ids)
        self._repo.update_progress(task.task_id, stage="批量整理", done=0, total=total)

        def on_progress(done: int, count: int) -> None:
            self._repo.update_progress(task.task_id, done=done, total=count)

        # 新白名单以参数键 ``scope`` 为准。历史参数格式（旧 ``snapshots`` 键或
        # 完全无范围键）不构成本批可执行范围：不得把旧快照当成新的 CHANGE_OK
        # 白名单自动扩大范围，整批拒绝、不调用写回入口。
        if "scope" not in params:
            results = [
                {
                    "book_id": book_id,
                    "ok": False,
                    "outcome": "denied",
                    "reason": "历史任务缺少已确认预览范围白名单，拒绝执行",
                    "changed": False,
                }
                for book_id in book_ids
            ]
        else:
            scope = params.get("scope") or {}
            binding = self._binding_for(task, book_ids)
            results = self._writer.apply_batch(
                book_ids, draft, op_type, task_id=task.task_id,
                on_progress=on_progress, scope=scope, binding=binding,
            )
        ok = sum(1 for r in results if r["ok"])
        changed = sum(1 for r in results if r["changed"])
        return {
            "summary": f"成功 {ok}/{total}，实际变更 {changed}",
            "results": results,
        }

    # ---- 对外便于测试 ----

    def page_index(self) -> int:
        return self.stack.currentIndex()

    def refresh_current(self) -> None:
        widget = self.stack.currentWidget()
        refresh = getattr(widget, "refresh", None)
        if callable(refresh):
            refresh()
