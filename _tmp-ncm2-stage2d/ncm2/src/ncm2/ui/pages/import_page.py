"""本地导入页（D8-3 / C1：NCM1 导入页本地链路能力迁入）。

口径与边界：
- 选文件 / 文件夹后接入既有 ``import-books`` 调度链路（``IngestService`` /
  ``build_import_handler``），不另造一套后台；受理分类、编码、查重、落库由
  既有流水线完成。
- 最近导入任务表与批次结果回看只读取任务中心实际落库的记录 / 终态结果，
  不在 UI 层补造分组、状态或统计值。
- 本批只迁本地导入：按包正则、百度分享 / 账号、监控目录 watcher 不迁入；
  RAR / 7z / tar / gz / EPUB / MOBI / PDF / AZW 等后端维持 unsupported，
  不偷偷接通。
- 生产可信绑定受挂账①阻断（新入库对象授权快照模型未定型）：生产形态下
  本页不在无授权绑定下创建入库任务；隔离旧链（``grant_tasks=None``）沿用
  既有隔离测试链直调调度器提交。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...config import RUNTIME_TRIAL, RUNTIME_PRODUCTION
from ...library.ingest.models import (
    REJECT_ACCESS_DENIED,
    REJECT_CORRUPT,
    REJECT_FORMAT_UNSUPPORTED,
    REJECT_PATH_BLOCKED,
    STATE_ARCHIVE,
    STATE_CANDIDATE,
    STATE_DUPLICATE,
    STATE_FAILED,
    STATE_INGESTED,
    STATE_SKIPPED,
    STATE_UNRELIABLE,
    STATE_UNSUPPORTED,
)
from ...library.tasks_reader import TaskReader
from ..zip_prompts import ZipVaultManagerDialog

#: 导入任务在调度器 / 任务中心的类型标识（与 ``build_import_handler`` 注册名一致）。
IMPORT_TASK_TYPE = "import-books"

#: 选择器暴露的已支持类型；其余类型后端维持 unsupported，不进选择器。
_FILE_FILTER = "文本 / 压缩包 (*.txt *.zip);;所有文件 (*.*)"

#: 结果回看分组顺序与展示标签（对齐 ingest.models 条目状态）。
_GROUP_ORDER: tuple[tuple[str, str], ...] = (
    (STATE_INGESTED, "已入库"),
    (STATE_CANDIDATE, "待确认"),
    (STATE_DUPLICATE, "重复"),
    (STATE_SKIPPED, "路径幂等跳过"),
    (STATE_UNSUPPORTED, "不支持"),
    (STATE_UNRELIABLE, "待复核（编码可信度不足）"),
    (STATE_FAILED, "失败"),
    (STATE_ARCHIVE, "归档容器（汇总）"),
)

#: 拒绝 / 失败原因二级分组标签（reject_kind，不改变既有状态与计数口径）。
_KIND_LABELS: dict[str, str] = {
    REJECT_PATH_BLOCKED: "路径 / 访问被拒",
    REJECT_FORMAT_UNSUPPORTED: "格式不支持",
    REJECT_CORRUPT: "文件损坏",
    REJECT_ACCESS_DENIED: "权限不足 / 读取失败",
}


def _fmt_time(value: Any) -> str:
    if value is None:
        return "—"
    try:
        return value.strftime("%Y-%m-%d %H:%M")
    except (AttributeError, ValueError):
        return str(value)


class ImportResultDialog(QWidget):
    """一批导入任务终态结果的只读回看（按真实条目状态分组）。

    明细来自任务中心 ``task_results.detail_json``；无记录 / 无明细时显示兜底，
    不补造任何条目。
    """

    def __init__(
        self,
        result: dict[str, Any],
        *,
        presentation: object | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._pres = presentation
        self._result = result or {}
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        summary = self._result.get("summary") or ""
        outcome = self._result.get("outcome") or ""
        head = QLabel("上一批导入结果（只读）")
        head.setObjectName("Title")
        root.addWidget(head)
        if summary:
            note = summary
            if outcome:
                note = f"{note}｜终态：{outcome}"
            note_label = QLabel(note)
            root.addWidget(note_label)

        detail = self._result.get("detail") or {}
        items = detail.get("results") or []
        if not isinstance(items, list):
            items = []

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setSpacing(10)

        grouped = self._group(items)
        if not any(grouped.values()):
            empty = QLabel("本批没有明细条目。")
            body_layout.addWidget(empty)
        else:
            for state, label, rows in self._ordered_groups(grouped):
                body_layout.addWidget(self._group_header(label, len(rows)))
                for kind, kind_rows in self._by_kind(rows):
                    if kind:
                        body_layout.addWidget(
                            self._group_header(_KIND_LABELS[kind], len(kind_rows))
                        )
                    for row in kind_rows:
                        body_layout.addWidget(self._item_line(row))

        scroll.setWidget(body)
        root.addWidget(scroll, stretch=1)

    @staticmethod
    def _group(items: list[Any]) -> dict[str, list[dict[str, Any]]]:
        grouped: dict[str, list[dict[str, Any]]] = {}
        for raw in items:
            if not isinstance(raw, dict):
                continue
            grouped.setdefault(raw.get("state", ""), []).append(raw)
        return grouped

    @staticmethod
    def _ordered_groups(grouped: dict[str, list[dict[str, Any]]]) -> list[tuple[str, str, list[dict[str, Any]]]]:
        """已知状态按 ``_GROUP_ORDER`` 顺序；不在已知集合内的真实状态按首次
        出现顺序追加，标签保留原始状态值，不映射为成功 / 失败等已知状态。"""
        known = {state for state, _ in _GROUP_ORDER}
        ordered: list[tuple[str, str, list[dict[str, Any]]]] = []
        for state, label in _GROUP_ORDER:
            rows = grouped.get(state)
            if rows:
                ordered.append((state, label, rows))
        for state, rows in grouped.items():
            if state not in known and rows:
                ordered.append((state, state, rows))
        return ordered

    @staticmethod
    def _by_kind(rows: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
        """按 ``reject_kind`` 二级分组；未标注分类的条目排在末位、不插二级标题。"""
        buckets: dict[str, list[dict[str, Any]]] = {}
        order: list[str] = []
        for row in rows:
            kind = row.get("reject_kind") or ""
            if kind not in buckets:
                buckets[kind] = []
                order.append(kind)
            buckets[kind].append(row)
        return [(kind, buckets[kind]) for kind in order]

    def _group_header(self, label: str, count: int) -> QLabel:
        title = QLabel(f"{label}（{count}）")
        title.setObjectName("Stat")
        return title

    def _item_line(self, row: dict[str, Any]) -> QLabel:
        name = row.get("original_name") or ""
        title = row.get("title") or ""
        author = row.get("author") or ""
        reason = row.get("reason") or ""
        who = " · ".join(p for p in (title, author) if p)
        parts = [name]
        if who:
            parts.append(who)
        if reason:
            parts.append(reason)
        text = "｜".join(p for p in parts if p)
        if self._pres is not None:
            text = self._pres.mask_label(text)
        return QLabel("· " + text)


_COLUMNS = ("创建时间", "状态", "说明", "进度")


class ImportPage(QWidget):
    """本地导入页：动作入口 + 最近导入任务表 + 批次结果只读回看。"""

    def __init__(
        self,
        reader: TaskReader,
        *,
        scheduler: Any = None,
        grant_tasks: Any = None,
        paths: Any = None,
        presentation: object | None = None,
        zip_password_service: object | None = None,
        zip_prompt_bridge: object | None = None,
        runtime_mode: str = RUNTIME_PRODUCTION,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._reader = reader
        self._scheduler = scheduler
        self._grant_tasks = grant_tasks
        self._paths = paths
        self._pres = presentation
        self._zip_password_service = zip_password_service
        self._zip_prompt_bridge = zip_prompt_bridge
        self._runtime_mode = runtime_mode
        # 只有显式 trial 形态才走试用提交；production 与非法值一律拒绝。
        # 不以 grant_tasks 是否注入作为试用 / 生产判据。
        self._is_trial = runtime_mode == RUNTIME_TRIAL
        self._build_ui()
        self.refresh()

    # ---- UI 装配 ----

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("导入中心")
        title.setObjectName("Title")
        top.addWidget(title)
        if self._is_trial:
            trial_tag = QLabel("隔离试用模式（非生产）")
            trial_tag.setObjectName("Stat")
            top.addWidget(trial_tag)
        top.addStretch(1)

        self.btn_files = QPushButton("导入文件…")
        self.btn_files.clicked.connect(self._pick_files)
        top.addWidget(self.btn_files)

        self.btn_folder = QPushButton("导入文件夹…")
        self.btn_folder.clicked.connect(self._pick_folder)
        top.addWidget(self.btn_folder)

        self.btn_open = QPushButton("打开资料目录")
        self.btn_open.setToolTip("在系统文件管理器中打开本地资料目录（只读浏览）")
        self.btn_open.clicked.connect(self._open_inbox)
        top.addWidget(self.btn_open)

        self.btn_last = QPushButton("看上一批结果")
        self.btn_last.setToolTip("回看最近一批导入任务在任务中心保存的真实结果")
        self.btn_last.clicked.connect(self._show_last_result)
        top.addWidget(self.btn_last)

        if self._zip_password_service is not None:
            self.btn_vault = QPushButton("密码库管理")
            self.btn_vault.setToolTip("管理 ZIP 解压口令：查看、新增、启用 / 停用、排序、删除")
            self.btn_vault.clicked.connect(self._open_vault_manager)
            top.addWidget(self.btn_vault)
        root.addLayout(top)

        self.table = QTableWidget(0, len(_COLUMNS))
        self.table.setHorizontalHeaderLabels(_COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(False)
        root.addWidget(self.table, stretch=1)

        self.stat_label = QLabel("")
        self.stat_label.setObjectName("Stat")
        root.addWidget(self.stat_label)

    def refresh_presentation(self) -> None:
        """隐私模式变化后由主窗口触发刷新。"""
        self.refresh()

    # ---- 动作 ----

    def _start_dir(self) -> str:
        if self._paths is not None:
            return str(self._paths.library)
        return ""

    def _pick_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择要导入的文件", self._start_dir(), _FILE_FILTER,
        )
        if not paths:
            return
        self._submit_import([Path(p) for p in paths])

    def _pick_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "选择要导入的文件夹", self._start_dir(),
        )
        if not folder:
            return
        self._submit_import([Path(folder)])

    def _open_inbox(self) -> None:
        if self._paths is None:
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._paths.library)))

    def _open_vault_manager(self) -> None:
        if self._zip_password_service is None:
            return
        ZipVaultManagerDialog(self._zip_password_service, parent=self).exec()

    def _submit_import(self, paths: list[Path]) -> None:
        resolved = [str(p) for p in paths if str(p).strip()]
        if not resolved:
            return

        # 只有显式隔离试用形态才进入试用提交链路。生产形态（无论 grant_tasks 是否注入）
        # 与非法 runtime_mode 一律拒绝入库；生产正式授权入口尚未接通，不在此放行。
        if self._is_trial:
            self._submit_trial(resolved)
            return

        QMessageBox.warning(
            self, "入库授权绑定未接通",
            "当前非隔离试用形态：本地入库生产授权绑定尚未接通（挂账①：新入库对象授权"
            "快照模型未定型），不在无授权绑定下创建入库任务。隔离试用请以试用模式启动。",
        )

    def _submit_trial(self, resolved: list[str]) -> None:
        if self._scheduler is None:
            QMessageBox.warning(self, "任务中心未就绪", "本地导入需要任务中心支持。")
            return

        try:
            self._scheduler.submit(
                task_type=IMPORT_TASK_TYPE,
                name=f"本地导入 · {len(resolved)} 项",
                params={"paths": resolved},
                source="manual",
            )
        except Exception as exc:  # noqa: BLE001 - 界面层兜底，不伪造成功
            reason = self._pres.error_text(str(exc)) if self._pres is not None else str(exc)
            QMessageBox.warning(self, "提交失败", f"导入任务未提交成功：{reason}")
            return

        QMessageBox.information(
            self, "已加入队列",
            f"已提交 {len(resolved)} 个路径到导入任务；处理进度与结果见任务中心。",
        )
        self.refresh()

    @staticmethod
    def _ordered_tasks(tasks: list[Any]) -> list[Any]:
        """确定性排序：`created_at` 升序，同刻以 `task_id` 兜底，不依赖数据库
        未声明顺序。取最近一条即排序后列表末位。"""
        return sorted(
            tasks,
            key=lambda t: (t.created_at is None, t.created_at or datetime.min, t.task_id),
        )

    def _show_last_result(self) -> None:
        try:
            tasks = self._ordered_tasks(self._reader.list_tasks(task_type=IMPORT_TASK_TYPE))
        except Exception as exc:  # noqa: BLE001 - 界面层兜底
            reason = self._pres.error_text(str(exc)) if self._pres is not None else str(exc)
            QMessageBox.warning(self, "读不到导入记录", reason)
            return
        if not tasks:
            QMessageBox.information(
                self, "还没有导入记录", "先导入一批资料，这里就能回看那一批的去处。",
            )
            return

        # 仅取最近一条；该任务尚无终态结果时不回退到更早批次，避免误显其他结果。
        last = tasks[-1]
        result = self._reader.get_result(last.task_id)
        if result is None:
            QMessageBox.information(
                self, "暂无结果", "该导入任务尚未产生终态结果，可稍后再回看。",
            )
            return
        ImportResultDialog(result, presentation=self._pres, parent=self).show()

    # ---- 任务表刷新 ----

    def refresh(self) -> None:
        try:
            tasks = self._ordered_tasks(self._reader.list_tasks(task_type=IMPORT_TASK_TYPE))
        except Exception as exc:  # noqa: BLE001 - 界面层兜底
            self.table.setRowCount(0)
            reason = self._pres.error_text(str(exc)) if self._pres is not None else str(exc)
            self.stat_label.setText(f"读取导入任务失败：{reason}")
            return

        self.table.setRowCount(0)
        for task in tasks:
            row = self.table.rowCount()
            self.table.insertRow(row)
            progress = self._progress(task.progress_done, task.progress_total)
            summary = task.result_summary or task.message
            if self._pres is not None:
                name = self._pres.mask_label(task.name)
                summary = self._pres.mask_label(summary)
                error = self._pres.error_text(task.error_message)
            else:
                name = task.name
                error = task.error_message or ""
            if error:
                summary = " · ".join(p for p in (summary, error) if p)
            values = (
                _fmt_time(task.created_at), task.status, summary or "—", progress,
            )
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(row, col, item)

        if self._pres is not None:
            self.stat_label.setText(self._pres.stat_line(len(tasks)))
        else:
            self.stat_label.setText(f"共 {len(tasks)} 个导入任务")

    @staticmethod
    def _progress(done: int, total: int) -> str:
        if total <= 0:
            return "—"
        return f"{done}/{total}"
