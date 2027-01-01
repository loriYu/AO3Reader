"""ZIP 解压密码交互与跨线程桥接（S3-R1 B-4b）。

职责边界：

- 真实对话框在主线程弹出；后台解压线程经 :class:`ZipPromptBridge` 把询问投递到
  主线程并阻塞等待应答，主线程事件循环不被阻塞（槽在主线程事件循环内模态执行）。
- 口令只在对话框内存与回调参数中存在：不写日志、任务结果、操作记录、审计事件或
  错误提示；密码库管理视图不展示库内明文口令。
- Vault 未解锁时密码库相关操作 fail-closed：界面明确提示锁定，不自动解锁、不生成
  兜底口令、不退化明文配置。
- 多选顺序按库内排序（``sort_order``）行序参与尝试；用户未勾选的条目不进入候选，
  本层不自动遍历整个密码库。
"""

from __future__ import annotations

import threading
from typing import Any, Optional, Sequence

from PySide6.QtCore import Qt, QObject, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..library.ingest.archive import PasswordChoice
from ..security.vault import VaultLockedError
from ..security.zip_passwords import ZipPasswordService, ZipPasswordView


# =============================================================================
# 密码输入 / 多选对话框
# =============================================================================


class ZipPasswordDialog(QDialog):
    """单层口令询问：手动输入 + 从密码库勾选若干条目（按行序尝试）。

    未勾选库内条目、未手动输入时返回空选择；调用方不得据此自动遍历整库。
    """

    def __init__(
        self,
        service: Optional[ZipPasswordService],
        archive_name: str,
        level: int,
        has_inherited: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self.setWindowTitle("解压密码")
        self.resize(440, 420)

        self._locked = False
        self._entries: list[ZipPasswordView] = []
        self._build_ui(archive_name, level, has_inherited)
        self._load_entries()

    # ---- 界面装配 ----

    def _build_ui(self, archive_name: str, level: int, has_inherited: bool) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        where = f"第 {level + 1} 层" if level > 0 else "第一层"
        head = QLabel(f"需要解压：{archive_name}（{where}）")
        root.addWidget(head)

        hint = "已优先尝试上一层成功使用的口令；若仍不正确，请在本层手动输入或勾选库内口令。"
        if not has_inherited:
            hint = "本层未继承到可尝试的口令，请手动输入或勾选库内口令。"
        root.addWidget(QLabel(hint))

        root.addWidget(QLabel("手动输入口令（可留空）："))
        self._manual = QLineEdit()
        self._manual.setEchoMode(QLineEdit.Password)
        self._manual.setPlaceholderText("输入本层口令")
        root.addWidget(self._manual)

        root.addWidget(QLabel("从密码库选择（按列表顺序参与尝试；可多选）："))
        self._list = QListWidget()
        root.addWidget(self._list, stretch=1)

        self._lock_note = QLabel("")
        self._lock_note.setObjectName("Stat")
        root.addWidget(self._lock_note)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _load_entries(self) -> None:
        if self._service is None:
            self._lock_note.setText("密码库服务未装配。")
            return
        try:
            self._entries = self._service.list_entries(include_disabled=False)
        except VaultLockedError:
            self._locked = True
            self._list.setEnabled(False)
            self._lock_note.setText("Vault 未解锁，密码库不可用（未自动遍历库内口令）。")
            return
        except Exception:  # noqa: BLE001 - 读取失败不抛出到后台线程
            self._locked = True
            self._list.setEnabled(False)
            self._lock_note.setText("读取密码库失败，本层仅可手动输入口令。")
            return

        for entry in self._entries:
            item = QListWidgetItem()
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            item.setData(Qt.UserRole, entry.entry_id)
            label = self._entry_label(entry)
            item.setText(label)
            self._list.addItem(item)

    @staticmethod
    def _entry_label(entry: ZipPasswordView) -> str:
        parts = [entry.note or "（无备注）", entry.source or ""]
        return " · ".join(p for p in parts if p)

    # ---- 取值 ----

    def to_choice(self) -> PasswordChoice:
        """按对话框当前取值构造选择；取消 / 留空均不产生候选口令。"""
        manual = self._manual.text()
        manual_password = manual if manual else None
        chosen: list[str] = []
        for row in range(self._list.count()):
            item = self._list.item(row)
            if item.checkState() == Qt.Checked:
                chosen.append(str(item.data(Qt.UserRole)))
        return PasswordChoice(manual_password=manual_password, chosen_ids=tuple(chosen))


# =============================================================================
# 保存确认对话框
# =============================================================================


class ZipSaveConfirmDialog(QDialog):
    """解压成功后询问是否保存本次各层成功口令；拒绝则一个都不落库。"""

    def __init__(self, passwords: Sequence[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("保存解压口令")
        self.resize(440, 300)
        self._build_ui(passwords)

    def _build_ui(self, passwords: Sequence[str]) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        root.addWidget(QLabel(
            f"本次解压成功使用了 {len(passwords)} 个口令，是否保存到本机密码库？"
        ))
        note = QLabel("保存后将由 Vault 加密存储；仅在本机解锁 Vault 后可取用。")
        root.addWidget(note)

        for index, password in enumerate(passwords, start=1):
            root.addWidget(QLabel(f"口令 {index}：{password}"))

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Discard)
        buttons.button(QDialogButtonBox.Save).setText("保存到密码库")
        buttons.button(QDialogButtonBox.Discard).setText("不保存")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)


# =============================================================================
# 密码库管理对话框
# =============================================================================


class ZipVaultManagerDialog(QDialog):
    """密码库管理：查看、新增、启用 / 停用、上移 / 下移排序、删除。

    视图不含库内明文；Vault 未解锁时整窗 fail-closed，禁用全部写操作。
    """

    def __init__(
        self,
        service: Optional[ZipPasswordService],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self.setWindowTitle("ZIP 密码库管理")
        self.resize(560, 480)
        self._entries: list[ZipPasswordView] = []
        self._build_ui()
        self._reload()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        self._lock_note = QLabel("")
        self._lock_note.setObjectName("Stat")
        root.addWidget(self._lock_note)

        self._list = QListWidget()
        root.addWidget(self._list, stretch=1)

        ops = QHBoxLayout()
        self._btn_toggle = QPushButton("启用 / 停用")
        self._btn_up = QPushButton("上移")
        self._btn_down = QPushButton("下移")
        self._btn_remove = QPushButton("删除")
        ops.addWidget(self._btn_toggle)
        ops.addWidget(self._btn_up)
        ops.addWidget(self._btn_down)
        ops.addWidget(self._btn_remove)
        ops.addStretch(1)
        root.addLayout(ops)

        add_row = QHBoxLayout()
        add_row.addWidget(QLabel("新增口令："))
        self._new_password = QLineEdit()
        self._new_password.setEchoMode(QLineEdit.Password)
        self._new_note = QLineEdit()
        self._new_note.setPlaceholderText("备注（可选）")
        self._btn_add = QPushButton("新增")
        add_row.addWidget(self._new_password)
        add_row.addWidget(self._new_note)
        add_row.addWidget(self._btn_add)
        root.addLayout(add_row)

        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(self.reject)
        root.addWidget(close)

        self._btn_toggle.clicked.connect(self._toggle)
        self._btn_up.clicked.connect(lambda: self._move(-1))
        self._btn_down.clicked.connect(lambda: self._move(1))
        self._btn_remove.clicked.connect(self._remove)
        self._btn_add.clicked.connect(self._add)

    # ---- 数据 ----

    def _reload(self) -> None:
        self._entries = []
        self._list.clear()
        if self._service is None:
            self._lock_note.setText("密码库服务未装配。")
            self._set_ops_enabled(False)
            return
        try:
            self._entries = self._service.list_entries(include_disabled=True)
        except VaultLockedError:
            self._lock_note.setText("Vault 未解锁，密码库不可用（fail-closed）。")
            self._set_ops_enabled(False)
            return
        except Exception:  # noqa: BLE001
            self._lock_note.setText("读取密码库失败。")
            self._set_ops_enabled(False)
            return

        self._lock_note.setText("")
        self._set_ops_enabled(True)
        for entry in self._entries:
            flags = "启用" if entry.enabled else "停用"
            text = f"[{flags}] {entry.note or '（无备注）'} · {entry.source or ''}"
            text += f" · 尝试 {entry.try_count} / 成功 {entry.success_count}"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, entry.entry_id)
            self._list.addItem(item)

    def _set_ops_enabled(self, enabled: bool) -> None:
        for button in (
            self._btn_toggle, self._btn_up, self._btn_down,
            self._btn_remove, self._btn_add,
        ):
            button.setEnabled(enabled)

    def _selected_id(self) -> Optional[str]:
        row = self._list.currentRow()
        if row < 0:
            return None
        return str(self._list.item(row).data(Qt.UserRole))

    def _toggle(self) -> None:
        entry_id = self._selected_id()
        if entry_id is None or self._service is None:
            return
        current = next((e for e in self._entries if e.entry_id == entry_id), None)
        if current is None:
            return
        self._service.set_enabled(entry_id, not current.enabled)
        self._reload()

    def _move(self, offset: int) -> None:
        row = self._list.currentRow()
        if row < 0 or self._service is None:
            return
        ids = [e.entry_id for e in self._entries]
        target = row + offset
        if target < 0 or target >= len(ids):
            return
        ids[row], ids[target] = ids[target], ids[row]
        self._service.reorder(ids)
        self._reload()
        self._list.setCurrentRow(target)

    def _remove(self) -> None:
        entry_id = self._selected_id()
        if entry_id is None or self._service is None:
            return
        confirm = QMessageBox.question(
            self, "删除口令", "确定从密码库删除该口令吗？此操作不可撤销。",
        )
        if confirm != QMessageBox.Yes:
            return
        self._service.remove(entry_id)
        self._reload()

    def _add(self) -> None:
        if self._service is None:
            return
        password = self._new_password.text()
        if not password:
            QMessageBox.information(self, "口令为空", "请输入要保存的口令。")
            return
        note = self._new_note.text()
        try:
            self._service.add(password, note=note, source="手动新增")
        except VaultLockedError:
            QMessageBox.warning(self, "Vault 未解锁", "密码库未解锁，无法新增口令。")
            return
        except ValueError as exc:
            QMessageBox.warning(self, "无法新增", str(exc))
            return
        self._new_password.clear()
        self._new_note.clear()
        self._reload()


# =============================================================================
# 对话框工厂（可注入 fake，便于隔离测试）
# =============================================================================


class ZipDialogFactory:
    """真实对话框工厂：在主线程构造并模态执行对话框。"""

    def __init__(self, service: Optional[ZipPasswordService]) -> None:
        self._service = service

    def password(
        self, archive_name: str, level: int, has_inherited: bool,
    ) -> PasswordChoice:
        dialog = ZipPasswordDialog(self._service, archive_name, level, has_inherited)
        if dialog.exec() != QDialog.Accepted:
            return PasswordChoice()
        return dialog.to_choice()

    def save(self, passwords: Sequence[str]) -> bool:
        dialog = ZipSaveConfirmDialog(passwords)
        return dialog.exec() == QDialog.Accepted


# =============================================================================
# 跨线程桥接
# =============================================================================


class ZipPromptBridge(QObject):
    """后台解压线程 → 主线程对话框的阻塞应答桥接。

    - :meth:`ask_password` / :meth:`ask_save` 可在 worker 线程调用；请求经 Qt 信号
      投递到本对象所在线程（主线程），槽内模态弹出对话框，结果经事件回传。
    - 应答结果只在内存中往返；桥接不记录口令、不写日志或审计事件。
    - 工厂可注入：隔离测试传 fake 工厂返回脚本化选择，不弹真实对话框。
    """

    _ask_password = Signal(str, int, bool)
    _ask_save = Signal(list)

    def __init__(
        self,
        service: Optional[ZipPasswordService],
        factory: Any = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._factory = factory if factory is not None else ZipDialogFactory(service)
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._result: Any = None

        self._ask_password.connect(self._on_ask_password)
        self._ask_save.connect(self._on_ask_save)

    # ---- worker 线程入口 ----

    def ask_password(self, archive_name: str, level: int, has_inherited: bool) -> PasswordChoice:
        self._reset()
        self._ask_password.emit(archive_name, level, has_inherited)
        self._event.wait()
        with self._lock:
            result = self._result
        return result if isinstance(result, PasswordChoice) else PasswordChoice()

    def ask_save(self, passwords: Sequence[str]) -> bool:
        self._reset()
        self._ask_save.emit(list(passwords))
        self._event.wait()
        with self._lock:
            result = self._result
        return bool(result)

    # ---- 主线程槽 ----

    def _on_ask_password(self, archive_name: str, level: int, has_inherited: bool) -> None:
        choice = self._factory.password(archive_name, level, has_inherited)
        self._finish(choice)

    def _on_ask_save(self, passwords: list) -> None:
        agreed = self._factory.save(passwords)
        self._finish(agreed)

    # ---- 内部 ----

    def _reset(self) -> None:
        with self._lock:
            self._result = None
        self._event.clear()

    def _finish(self, result: Any) -> None:
        with self._lock:
            self._result = result
        self._event.set()
