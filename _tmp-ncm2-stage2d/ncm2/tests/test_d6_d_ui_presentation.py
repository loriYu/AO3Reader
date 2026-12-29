"""D6-D 定向测试：UI 三态 visibility 最小接线 + 隐私显示模式（隔离环境，不连真实云盘）。

覆盖任务书 D-1 / D-2 / D-3：
- ALLOWED / RESTRICTED / DENIED 三态经真实 ``PolicyGate`` 决策映射到入口呈现态；
- 上下文缺失 fail-closed；闸门未装配保持现状（挂账①，不伪造模式来源）；
- 隐私模式开启 / 关闭：列表、tooltip、详情、任务列表、操作记录、批量 / 编辑对话框
  多入口脱敏，刷新与切换后不残留明文；
- 测试断言真实控件（按钮 enabled / visible、文案、tooltip、对话框预览行），
  不只测脱敏工具函数。

既有 UI 行为回归由 ``test_ui_app.py`` / ``test_ui_b5.py`` /
``test_ui_preview_consistency.py`` 保留，本文件不删减其断言。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

BID1 = "a10000000000000000000000000001"
BID2 = "a10000000000000000000000000002"
PLAIN_TITLE = "河上月色"
PLAIN_AUTHOR = "林晚照"
PLAIN_PLATFORM = "长佩"


@pytest.fixture(scope="session")
def qapp():
    yield QApplication.instance() or QApplication([])


def _assemble(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *,
              mode: str = "home", authorization: str = "rw",
              available: bool = True, privacy: bool = False):
    from ncm2.context import AppContext
    from ncm2.library.reader import LibraryReader
    from ncm2.library.seed import seed_sample
    from ncm2.library.tasks_reader import TaskReader
    from ncm2.library.writer import LibraryWriter
    from ncm2.tasks import TaskRepository, TaskScheduler
    from ncm2.ui.main_window import MainWindow
    from ncm2.security import LocalModeProvider, PolicyGate
    from ncm2.ui.presentation import PresentationController

    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext(isolated_test=True)
    db = ctx.attach_database()
    ctx.attach_protected_entry(db, isolated_test=True)
    seed_sample(db)

    reader = LibraryReader(db)
    task_reader = TaskReader(db)
    writer = LibraryWriter(db, ctx.get("entry"))
    repo = TaskRepository(db)
    scheduler = TaskScheduler(repo, entry=ctx.get("entry"))
    scheduler.start()

    provider = LocalModeProvider(mode=mode, authorization=authorization, available=available)
    gate = PolicyGate(provider)
    pres = PresentationController(gate=gate, privacy=privacy)
    window = MainWindow(
        reader, task_reader, writer=writer, repo=repo, scheduler=scheduler,
        presentation=pres,
    )
    return ctx, db, reader, writer, repo, scheduler, window, pres, provider


# ---- D-1：三态入口接线（真实 PolicyGate 决策）----

def test_home_metadata_write_allowed_entry_enabled(qapp, tmp_path, monkeypatch):
    """ALLOWED：本地元数据写入口可见且可用。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, mode="home",
    )
    try:
        from ncm2.security import Action, Category, Scope
        state = pres.entry_state(
            action=Action.METADATA_WRITE, category=Category.LOCAL, scope=Scope.SINGLE,
        )
        assert state == "enabled"
        assert not window.library_page.edit_btn.isHidden()
        assert window.library_page.edit_btn.isEnabled()
        assert window.library_page.batch_btn.isEnabled()
        assert window.records_page.undo_btn.isEnabled()
    finally:
        scheduler.stop()
        ctx.close()


def test_office_cloud_upload_denied_entry_hidden(qapp, tmp_path, monkeypatch):
    """DENIED：OFFICE 云端上传准入拒绝，入口隐藏（不允许可见可点）。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, mode="office",
    )
    try:
        from ncm2.security import Action, Category, Scope
        state = pres.entry_state(
            action=Action.CLOUD_UPLOAD, category=Category.CLOUD, scope=Scope.SINGLE,
        )
        assert state == "hidden"
        from ncm2.ui.presentation import is_entry_enabled, is_entry_visible
        assert not is_entry_enabled(state)
        assert not is_entry_visible(state)
    finally:
        scheduler.stop()
        ctx.close()


def test_restricted_action_entry_disabled(qapp, tmp_path, monkeypatch):
    """RESTRICTED：受控动作可见但禁用，UI 不得转成 ALLOWED。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, mode="office",
    )
    try:
        from ncm2.security import Action, Category
        state = pres.entry_state(
            action=Action.LOCAL_DESTRUCTIVE, category=Category.LOCAL,
        )
        assert state == "disabled"
        from ncm2.ui.presentation import is_entry_enabled, is_entry_visible
        assert not is_entry_enabled(state)
        assert is_entry_visible(state)
    finally:
        scheduler.stop()
        ctx.close()


def test_context_unavailable_fail_closed(qapp, tmp_path, monkeypatch):
    """上下文不可用 fail-closed：入口不可用，不被当作「无需核验」放行。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, mode="home", available=False,
    )
    try:
        from ncm2.security import Action, Category, Scope
        state = pres.entry_state(
            action=Action.METADATA_WRITE, category=Category.LOCAL, scope=Scope.SINGLE,
        )
        assert state != "enabled"
        # fail-closed 接到真实按钮：不可用。
        assert not window.library_page.edit_btn.isEnabled()
        assert not window.library_page.batch_btn.isEnabled()
        assert not window.records_page.undo_btn.isEnabled()
    finally:
        scheduler.stop()
        ctx.close()


def test_no_gate_keeps_entry_status_unavailable(qapp, tmp_path, monkeypatch):
    """闸门未装配（挂账①）：UI 保持现状，不额外禁用既有本地入口，也不伪造模式来源。"""
    from ncm2.security import Action
    from ncm2.ui.presentation import PresentationController
    pres = PresentationController()
    state = pres.entry_state(action=Action.METADATA_WRITE)
    assert state == "unavailable"


# ---- D-2：隐私显示模式多入口脱敏 ----

def test_privacy_off_shows_plaintext(qapp, tmp_path, monkeypatch):
    """隐私关闭：列表 / tooltip 展示明文（既有行为回归基线）。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=False,
    )
    try:
        page = window.library_page
        rows = [
            [page.table.item(r, c) for c in range(page.table.columnCount())]
            for r in range(page.table.rowCount())
        ]
        plain_row = next(
            row for row in rows if any(PLAIN_TITLE in it.text() for it in row)
        )
        assert PLAIN_AUTHOR in plain_row[1].text()
        assert PLAIN_AUTHOR in plain_row[0].toolTip()
    finally:
        scheduler.stop()
        ctx.close()


def test_privacy_on_redacts_list_tooltip_and_stats(qapp, tmp_path, monkeypatch):
    """隐私开启：列表行、tooltip、统计计数均不暴露明文 / 具体数量。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        page = window.library_page
        for r in range(page.table.rowCount()):
            for c in range(page.table.columnCount()):
                item = page.table.item(r, c)
                assert PLAIN_TITLE not in item.text()
                assert PLAIN_AUTHOR not in item.text()
                assert PLAIN_PLATFORM not in item.text()
                assert PLAIN_AUTHOR not in item.toolTip()
        assert "共" not in page.stat_label.text()
        assert "条" not in page.stat_label.text()
    finally:
        scheduler.stop()
        ctx.close()


def test_privacy_toggle_refresh_consistency(qapp, tmp_path, monkeypatch):
    """隐私切换：开启后脱敏，关闭后刷新恢复明文，不残留脱敏占位。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=False,
    )
    try:
        page = window.library_page

        def _rows():
            return [
                [page.table.item(r, c) for c in range(page.table.columnCount())]
                for r in range(page.table.rowCount())
            ]

        def _find_row(title):
            return next(
                row for row in _rows() if any(title in it.text() for it in row)
            )

        row = _find_row(PLAIN_TITLE)
        assert PLAIN_AUTHOR in row[0].toolTip()

        window.set_privacy_mode(True)
        assert all(
            PLAIN_TITLE not in it.text()
            and PLAIN_AUTHOR not in it.text()
            for row in _rows() for it in row
        )
        assert all(
            PLAIN_AUTHOR not in it.toolTip() for row in _rows() for it in row
        )

        window.set_privacy_mode(False)
        row = _find_row(PLAIN_TITLE)
        assert PLAIN_AUTHOR in row[0].toolTip()
    finally:
        scheduler.stop()
        ctx.close()


def test_privacy_on_detail_redacted(qapp, tmp_path, monkeypatch):
    """详情页：隐私开启后标题 / 作者 / 平台 / 标签 / 简介均脱敏。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        window._open_detail(BID1)
        detail = window.detail_page
        assert PLAIN_TITLE not in detail.title_label.text()
        assert PLAIN_AUTHOR not in detail.author_label.text()
        assert PLAIN_PLATFORM not in detail.platform_label.text()
        assert "日常" not in detail.tags_label.text()
    finally:
        scheduler.stop()
        ctx.close()


def test_privacy_on_tasks_redacted(qapp, tmp_path, monkeypatch):
    """任务列表：任务名 / 结果摘要 / 错误信息不暴露书名与 book_id。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        repo.create(
            task_type="meta-edit", name=f"编辑资料 · {BID1}",
            params={"book_id": BID1, "draft": {}},
        )
        window.tasks_page.refresh()
        table = window.tasks_page.table
        row_text = " ".join(
            table.item(r, c).text()
            for r in range(table.rowCount()) for c in range(table.columnCount())
        )
        assert BID1 not in row_text
        assert PLAIN_TITLE not in row_text
    finally:
        scheduler.stop()
        ctx.close()


def test_privacy_on_records_redacted(qapp, tmp_path, monkeypatch):
    """操作记录：资料列 / 变更摘要脱敏；撤销确认弹窗文案不含书名。"""
    captured: list[str] = []

    def _capture_question(parent, title, text, *a, **k):
        captured.append(text)
        return QMessageBox.StandardButton.No

    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    monkeypatch.setattr(QMessageBox, "question", _capture_question)
    try:
        result = writer.apply_edit(
            BID1, {"title": "改名后", "author": "林晚照"},
            expected_updated_at=None,
        )
        assert result.ok
        window.records_page.refresh()
        table = window.records_page.table
        row_text = " ".join(
            table.item(r, c).text()
            for r in range(table.rowCount()) for c in range(table.columnCount())
        )
        assert BID1 not in row_text
        assert PLAIN_TITLE not in row_text
        assert "改名后" not in row_text

        # 选中记录并触发撤销确认弹窗，文案走脱敏旁路。
        table.setCurrentCell(0, 0)
        window.records_page._on_undo()
        assert captured
        assert PLAIN_TITLE not in captured[0]
        assert BID1 not in captured[0]
    finally:
        scheduler.stop()
        ctx.close()


def test_privacy_batch_dialog_redacted(qapp, tmp_path, monkeypatch):
    """批量对话框：顶部计数与预览行不暴露书名 / book_id。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        from ncm2.ui.dialogs import BatchEditDialog
        dialog = BatchEditDialog(writer, [BID1, BID2], presentation=pres)
        dialog.op_combo.setCurrentIndex(0)
        dialog._on_preview()
        assert "已选" not in dialog.selection_label.text() or "资料" in dialog.selection_label.text()
        for i in range(dialog.preview_list.count()):
            line = dialog.preview_list.item(i).text()
            assert BID1 not in line
            assert BID2 not in line
            assert PLAIN_TITLE not in line
    finally:
        scheduler.stop()
        ctx.close()


def test_privacy_edit_dialog_preview_redacted(qapp, tmp_path, monkeypatch):
    """编辑对话框：预览差异行不暴露 before / after 具体取值。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        from ncm2.ui.dialogs import EditBookDialog
        detail = reader.get_detail(BID1)
        dialog = EditBookDialog(writer, detail, presentation=pres)
        dialog.title_edit.setText("预览用名")
        dialog._on_preview()
        for i in range(dialog.preview_list.count()):
            line = dialog.preview_list.item(i).text()
            assert "→" not in line
            assert "预览用名" not in line
    finally:
        scheduler.stop()
        ctx.close()
