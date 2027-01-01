"""S3-R1 B-4b：ZIP 密码交互与跨线程桥接隔离测试（offscreen，假口令 / 隔离 SQLite）。

口径：
- 桥接在同线程（测试主线程）验证请求参数透传与内存回传；后台 worker 线程阻塞等待、
  主线程模态应答的线程模型由既有调度器保证，本批不接真实解压进程。
- 对话框在已解锁 Vault 的隔离库上操作假口令；未解锁路径验证 fail-closed 提示。
- 口令不进入 repr / 日志；不连正式数据库、云端或真实凭据。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QLabel  # noqa: E402

from ncm2.db.database import Database  # noqa: E402
from ncm2.library.ingest.archive import PasswordChoice, ZipImportFlow  # noqa: E402
from ncm2.security.vault import VaultService  # noqa: E402
from ncm2.security.zip_passwords import ZipPasswordService  # noqa: E402
from ncm2.ui.zip_prompts import (  # noqa: E402
    ZipPasswordDialog,
    ZipPromptBridge,
    ZipSaveConfirmDialog,
    ZipVaultManagerDialog,
)

_TEST_ITERATIONS = 1_000


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    yield QApplication.instance() or QApplication([])


def _make_unlocked(tmp_path: Path) -> tuple[Database, VaultService, ZipPasswordService]:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("vault-pw")
    return db, vault, ZipPasswordService(db, vault)


class _FakeFactory:
    """脚本化对话框工厂：记录入参，返回固定选择 / 保存结论。"""

    def __init__(self, choice: PasswordChoice, save_ok: bool = True) -> None:
        self.choice = choice
        self.save_ok = save_ok
        self.password_calls: list[tuple[str, int, bool]] = []
        self.save_calls: list[list[str]] = []

    def password(self, name: str, level: int, has_inherited: bool) -> PasswordChoice:
        self.password_calls.append((name, level, has_inherited))
        return self.choice

    def save(self, passwords: list[str]) -> bool:
        self.save_calls.append(list(passwords))
        return self.save_ok


# ------------------------------------------------------------ 桥接回传


def test_bridge_ask_password_passes_args_and_choice(qapp: QApplication, tmp_path: Path) -> None:
    _, _, svc = _make_unlocked(tmp_path)
    choice = PasswordChoice(manual_password="manual-pw", chosen_ids=("id-a", "id-b"))
    fake = _FakeFactory(choice)
    bridge = ZipPromptBridge(svc, factory=fake)

    result = bridge.ask_password("inner.zip", 1, has_inherited=True)

    assert result is choice
    assert fake.password_calls == [("inner.zip", 1, True)]


def test_bridge_ask_save_passes_passwords_and_bool(qapp: QApplication, tmp_path: Path) -> None:
    _, _, svc = _make_unlocked(tmp_path)
    fake = _FakeFactory(PasswordChoice(), save_ok=False)
    bridge = ZipPromptBridge(svc, factory=fake)

    agreed = bridge.ask_save(["pw-a", "pw-b"])

    assert agreed is False
    assert fake.save_calls == [["pw-a", "pw-b"]]

    fake.save_ok = True
    assert bridge.ask_save(["only-a"]) is True


def test_bridge_fallback_empty_choice_when_factory_returns_none(
    qapp: QApplication, tmp_path: Path,
) -> None:
    _, _, svc = _make_unlocked(tmp_path)

    class NoneFactory:
        def password(self, name: str, level: int, has_inherited: bool) -> None:
            return None

        def save(self, passwords: list[str]) -> bool:
            return False

    bridge = ZipPromptBridge(svc, factory=NoneFactory())
    result = bridge.ask_password("x.zip", 0, False)
    assert result.manual_password is None
    assert result.chosen_ids == ()
    assert bridge.ask_save(["x"]) is False


# ------------------------------------------------------------ 密码输入对话框


def test_password_dialog_reads_manual_and_checked_order(qapp: QApplication, tmp_path: Path) -> None:
    _, _, svc = _make_unlocked(tmp_path)
    id1 = svc.add("alpha-pw", note="一条")
    id2 = svc.add("beta-pw", note="二条")

    dialog = ZipPasswordDialog(svc, "outer.zip", 0, has_inherited=False)
    dialog._manual.setText("manual-手动")
    dialog._list.item(0).setCheckState(Qt.Checked)
    dialog._list.item(1).setCheckState(Qt.Checked)

    choice = dialog.to_choice()
    assert choice.manual_password == "manual-手动"
    assert choice.chosen_ids == (id1, id2)


def test_password_dialog_empty_when_nothing_selected(qapp: QApplication, tmp_path: Path) -> None:
    _, _, svc = _make_unlocked(tmp_path)
    svc.add("only-pw", note="一条")
    dialog = ZipPasswordDialog(svc, "outer.zip", 0, has_inherited=True)
    choice = dialog.to_choice()
    assert choice.manual_password is None
    assert choice.chosen_ids == ()


def test_password_dialog_locked_service_is_fail_closed(qapp: QApplication, tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    svc = ZipPasswordService(db, vault)  # 未解锁
    dialog = ZipPasswordDialog(svc, "outer.zip", 0, has_inherited=False)
    assert dialog._list.isEnabled() is False
    assert "未解锁" in dialog._lock_note.text()
    choice = dialog.to_choice()
    assert choice.manual_password is None and choice.chosen_ids == ()


# ------------------------------------------------------------ 保存确认对话框


def test_save_confirm_accept_and_reject(qapp: QApplication, tmp_path: Path) -> None:
    dlg = ZipSaveConfirmDialog(["pw-a", "pw-b"])
    texts = " ".join(label.text() for label in dlg.findChildren(QLabel))
    assert "pw-a" not in texts and "pw-b" not in texts
    assert "2" in texts  # 只展示数量，不含明文
    dlg.accept()
    assert dlg.result() == QDialog.Accepted

    dlg2 = ZipSaveConfirmDialog(["pw-a"])
    texts2 = " ".join(label.text() for label in dlg2.findChildren(QLabel))
    assert "pw-a" not in texts2
    dlg2.reject()
    assert dlg2.result() == QDialog.Rejected


# ------------------------------------------------------------ 密码库管理对话框


def test_vault_manager_add_and_toggle(qapp: QApplication, tmp_path: Path) -> None:
    _, _, svc = _make_unlocked(tmp_path)
    manager = ZipVaultManagerDialog(svc)

    manager._new_password.setText("manager-pw")
    manager._new_note.setText("备注")
    manager._btn_add.click()

    entries = svc.list_entries(include_disabled=True)
    assert len(entries) == 1
    assert entries[0].note == "备注"
    assert entries[0].enabled is True

    # 选中首条 → 停用
    manager._list.setCurrentRow(0)
    manager._btn_toggle.click()
    assert svc.list_entries(include_disabled=True)[0].enabled is False


def test_vault_manager_reorder(qapp: QApplication, tmp_path: Path) -> None:
    _, _, svc = _make_unlocked(tmp_path)
    svc.add("pw-1", note="一条")
    svc.add("pw-2", note="二条")
    manager = ZipVaultManagerDialog(svc)

    manager._list.setCurrentRow(0)
    manager._btn_down.click()

    ids = [e.entry_id for e in svc.list_entries(include_disabled=True)]
    order = [e.note for e in svc.list_entries(include_disabled=True)]
    assert order == ["二条", "一条"]
    assert len(ids) == 2


def test_vault_manager_locked_disables_ops(qapp: QApplication, tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    svc = ZipPasswordService(db, vault)
    manager = ZipVaultManagerDialog(svc)
    assert manager._btn_add.isEnabled() is False
    assert "未解锁" in manager._lock_note.text()


# ------------------------------------------------------------ 装配 wiring（trial）


def test_trial_assembly_wires_zip_flow_and_bridge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qapp: QApplication,
) -> None:
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))
    from ncm2.ui.trial_app import build_trial_application

    app = build_trial_application([])
    try:
        ctx = app.context
        zip_service = ctx.get("zip_password_service")
        assert zip_service is not None
        flow = app.ingest_service._zip_flow
        assert isinstance(flow, ZipImportFlow)
        assert flow._probe is not None
        assert flow._save_probe is not None
        # 导入页可拿到密码库服务句柄
        assert app.window.import_page._zip_password_service is zip_service
        assert app.window.import_page._zip_prompt_bridge is not None
    finally:
        app.close()
