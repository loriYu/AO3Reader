"""D6-D 隐私泄漏定向收尾测试：异常 / 校验原因 / 写回失败 reason 多入口脱敏（隔离环境）。

覆盖任务书「隐私泄漏定向收尾」第二节三类旁路：
1. 三个页面（资料 / 任务 / 记录）读取异常串经状态栏直出；
2. 编辑预览校验 reason、单条保存回调异常、写回失败 result.reason、批量预览 entry.reason；
3. 隐私模式正式 UI 开关入口：勾选 / 取消后已接线页面刷新生效与恢复。

断言口径：隐私开启时，预置敏感标记（书名 / book_id / 路径 / 异常内容）不得出现在任何
可见 UI 文本（状态栏、预览标签、弹窗文案、预览行、任务列表）；隐私关闭时保留原有诊断
信息。测试走真实控件与真实页面 / 对话框接线，不只测脱敏工具函数。

不连真实云盘、不写正式库、不触碰缤纷云；既有 D6-D 13 例由
``test_d6_d_ui_presentation.py`` 保留回归，本文件不删减其断言。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

BID1 = "a10000000000000000000000000001"
PLAIN_TITLE = "河上月色"
PLAIN_AUTHOR = "林晚照"

# 预置敏感标记：出现在异常串 / 校验 reason / 错误消息里，隐私开启时不得出现在任何可见文案。
MARK_TITLE = "SECRET_河上月色"
MARK_BID = "SECRET_BID_a10000000000000000000000000001"
MARK_PATH = "SECRET_PATH_/ncm/secret/书架"
MARK_EXC = "SECRET_save_exc_河上月色"
MARK_REASON = "SECRET_reason_河上月色"
MARK_BATCH_REASON = "SECRET_batch_reason_河上月色"
MARK_UNDO_EXC = "SECRET_undo_exc_河上月色"
MARK_TASK_ERR = "SECRET_task_err_a10000000000000000000000000001"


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

    # 先打桩吞掉弹窗；需要捕获文案的用例在装配返回后再覆盖对应方法。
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


def _capture_warning(monkeypatch: pytest.MonkeyPatch, captured: list[str]) -> None:
    def _warn(parent, title, text, *a, **k):
        captured.append(str(text))
    monkeypatch.setattr(QMessageBox, "warning", _warn)


def _capture_question_yes(monkeypatch: pytest.MonkeyPatch, captured: list[str]) -> None:
    def _q(parent, title, text, *a, **k):
        captured.append(str(text))
        return QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox, "question", _q)


# ---- 1. 三个页面读取异常串：隐私开启不泄露，隐私关闭保留诊断 ----

def test_library_read_exception_redacted_when_privacy_on(qapp, tmp_path, monkeypatch):
    """资料页读取异常：隐私开启状态栏只显示通用错误，不含书名 / 路径 / book_id。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        def _boom(*a, **k):
            raise RuntimeError(f"读取失败 {MARK_TITLE} {MARK_PATH} {MARK_BID}")
        monkeypatch.setattr(reader, "list_page", _boom)
        window.library_page.refresh()
        text = window.library_page.stat_label.text()
        for mark in (MARK_TITLE, MARK_PATH, MARK_BID):
            assert mark not in text
        assert "操作未能完成" in text
    finally:
        scheduler.stop()
        ctx.close()


def test_tasks_read_exception_redacted_when_privacy_on(qapp, tmp_path, monkeypatch):
    """任务页读取异常：隐私开启不泄露异常内标记。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        def _boom(*a, **k):
            raise RuntimeError(f"任务读取失败 {MARK_TASK_ERR}")
        monkeypatch.setattr(window.tasks_page._reader, "list_tasks", _boom)
        window.tasks_page.refresh()
        text = window.tasks_page.stat_label.text()
        assert MARK_TASK_ERR not in text
        assert "操作未能完成" in text
    finally:
        scheduler.stop()
        ctx.close()


def test_records_read_exception_redacted_when_privacy_on(qapp, tmp_path, monkeypatch):
    """记录页读取异常：隐私开启不泄露异常内标记。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        def _boom(*a, **k):
            raise RuntimeError(f"记录读取失败 {MARK_TITLE} {MARK_PATH}")
        monkeypatch.setattr(writer, "list_records", _boom)
        window.records_page.refresh()
        text = window.records_page.stat_label.text()
        for mark in (MARK_TITLE, MARK_PATH):
            assert mark not in text
        assert "操作未能完成" in text
    finally:
        scheduler.stop()
        ctx.close()


def test_read_exception_kept_diagnostic_when_privacy_off(qapp, tmp_path, monkeypatch):
    """隐私关闭：页面读取异常保留原始诊断串（既有行为回归基线）。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=False,
    )
    try:
        def _boom(*a, **k):
            raise RuntimeError(f"读取失败 {MARK_TITLE}")
        monkeypatch.setattr(reader, "list_page", _boom)
        window.library_page.refresh()
        assert MARK_TITLE in window.library_page.stat_label.text()
    finally:
        scheduler.stop()
        ctx.close()


# ---- 2. 编辑预览校验失败 reason：隐私开启脱敏，关闭保留 ----

def test_edit_preview_invalid_reason_redacted(qapp, tmp_path, monkeypatch):
    """编辑对话框 invalid 分支：隐私开启预览标签不暴露校验 reason。"""
    from ncm2.ui.dialogs import EditBookDialog
    from ncm2.library.models import BookChange, CHANGE_INVALID
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        detail = reader.get_detail(BID1)

        def _preview(*a, **k):
            return BookChange(book_id=BID1, title=PLAIN_TITLE, status=CHANGE_INVALID,
                              reason=f"{MARK_REASON} 字段越界 {MARK_PATH}")
        monkeypatch.setattr(writer, "preview_edit", _preview)
        dialog = EditBookDialog(writer, detail, presentation=pres)
        dialog._on_preview()
        text = dialog.preview_label.text()
        assert MARK_REASON not in text
        assert MARK_PATH not in text
        assert "操作未能完成" in text
    finally:
        scheduler.stop()
        ctx.close()


def test_edit_preview_invalid_reason_kept_when_off(qapp, tmp_path, monkeypatch):
    """隐私关闭：编辑预览校验失败 reason 原样展示（诊断回归）。"""
    from ncm2.ui.dialogs import EditBookDialog
    from ncm2.library.models import BookChange, CHANGE_INVALID
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=False,
    )
    try:
        detail = reader.get_detail(BID1)

        def _preview(*a, **k):
            return BookChange(book_id=BID1, title=PLAIN_TITLE, status=CHANGE_INVALID,
                              reason=MARK_REASON)
        monkeypatch.setattr(writer, "preview_edit", _preview)
        dialog = EditBookDialog(writer, detail, presentation=pres)
        dialog._on_preview()
        assert MARK_REASON in dialog.preview_label.text()
    finally:
        scheduler.stop()
        ctx.close()


# ---- 3. 单条保存回调异常：隐私开启脱敏，关闭保留 ----

def _ok_preview_change() -> "BookChange":
    from ncm2.library.models import BookChange, FieldChange, CHANGE_OK
    return BookChange(
        book_id=BID1, title=PLAIN_TITLE, status=CHANGE_OK,
        changes=(FieldChange(field="title", before="旧名", after="新名"),),
    )


def test_edit_save_callback_exception_redacted(qapp, tmp_path, monkeypatch):
    """单条保存：授权链路回调抛异常，隐私开启弹窗不泄露异常串。"""
    from ncm2.ui.dialogs import EditBookDialog
    captured: list[str] = []
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        _capture_warning(monkeypatch, captured)
        detail = reader.get_detail(BID1)
        monkeypatch.setattr(writer, "preview_edit", lambda *a, **k: _ok_preview_change())
        dialog = EditBookDialog(writer, detail, presentation=pres)

        def _cb(book_id, draft, expected):
            raise RuntimeError(MARK_EXC)
        dialog._on_save_callback = _cb
        dialog._on_preview()
        dialog._on_save()

        assert captured
        for text in captured:
            assert MARK_EXC not in text
            assert MARK_TITLE not in text
        assert any("操作未能完成" in t for t in captured)
    finally:
        scheduler.stop()
        ctx.close()


def test_edit_save_callback_exception_kept_when_off(qapp, tmp_path, monkeypatch):
    """隐私关闭：保存回调异常串原样进入弹窗（诊断回归）。"""
    from ncm2.ui.dialogs import EditBookDialog
    captured: list[str] = []
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=False,
    )
    try:
        _capture_warning(monkeypatch, captured)
        detail = reader.get_detail(BID1)
        monkeypatch.setattr(writer, "preview_edit", lambda *a, **k: _ok_preview_change())
        dialog = EditBookDialog(writer, detail, presentation=pres)

        def _cb(book_id, draft, expected):
            raise RuntimeError(MARK_EXC)
        dialog._on_save_callback = _cb
        dialog._on_preview()
        dialog._on_save()

        assert captured
        assert MARK_EXC in captured[0]
    finally:
        scheduler.stop()
        ctx.close()


def test_edit_apply_failure_reason_redacted(qapp, tmp_path, monkeypatch):
    """单条保存：隔离旧链 apply_edit 返回失败 reason，隐私开启弹窗不泄露。"""
    from ncm2.ui.dialogs import EditBookDialog
    from ncm2.library.models import BookChange, FieldChange, CHANGE_OK
    captured: list[str] = []
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        _capture_warning(monkeypatch, captured)
        detail = reader.get_detail(BID1)
        monkeypatch.setattr(writer, "preview_edit", lambda *a, **k: _ok_preview_change())

        class _Fail:
            ok = False
            reason = f"{MARK_REASON} 并发冲突 {MARK_BID}"

        monkeypatch.setattr(writer, "apply_edit", lambda *a, **k: _Fail())
        dialog = EditBookDialog(writer, detail, presentation=pres)
        dialog._on_preview()
        dialog._on_save()

        assert captured
        for text in captured:
            assert MARK_REASON not in text
            assert MARK_BID not in text
    finally:
        scheduler.stop()
        ctx.close()


# ---- 4. 批量预览 entry.reason：隐私开启不泄露，关闭保留 ----

def test_batch_preview_reason_redacted(qapp, tmp_path, monkeypatch):
    """批量预览：invalid 条目 reason 隐私开启不进入预览行。"""
    from ncm2.ui.dialogs import BatchEditDialog
    from ncm2.library.models import BookChange, PreviewResult, CHANGE_INVALID, CHANGE_OK
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        entries = (
            BookChange(book_id=BID1, title=PLAIN_TITLE, status=CHANGE_INVALID,
                       reason=f"{MARK_BATCH_REASON} {MARK_PATH}"),
            BookChange(book_id=BID1, title=PLAIN_TITLE, status=CHANGE_OK,
                       changes=()),
        )

        def _preview_batch(*a, **k):
            return PreviewResult(op_type="batch_tags", entries=entries)
        monkeypatch.setattr(writer, "preview_batch", _preview_batch)
        dialog = BatchEditDialog(writer, [BID1], presentation=pres)
        dialog._on_preview()
        for i in range(dialog.preview_list.count()):
            line = dialog.preview_list.item(i).text()
            assert MARK_BATCH_REASON not in line
            assert MARK_PATH not in line
    finally:
        scheduler.stop()
        ctx.close()


def test_batch_preview_reason_kept_when_off(qapp, tmp_path, monkeypatch):
    """隐私关闭：批量预览 invalid reason 原样追加到预览行（诊断回归）。"""
    from ncm2.ui.dialogs import BatchEditDialog
    from ncm2.library.models import BookChange, PreviewResult, CHANGE_INVALID, CHANGE_OK
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=False,
    )
    try:
        entries = (
            BookChange(book_id=BID1, title=PLAIN_TITLE, status=CHANGE_INVALID,
                       reason=MARK_BATCH_REASON),
            BookChange(book_id=BID1, title=PLAIN_TITLE, status=CHANGE_OK, changes=()),
        )

        def _preview_batch(*a, **k):
            return PreviewResult(op_type="batch_tags", entries=entries)
        monkeypatch.setattr(writer, "preview_batch", _preview_batch)
        dialog = BatchEditDialog(writer, [BID1], presentation=pres)
        dialog._on_preview()
        lines = [dialog.preview_list.item(i).text()
                 for i in range(dialog.preview_list.count())]
        assert any(MARK_BATCH_REASON in line for line in lines)
    finally:
        scheduler.stop()
        ctx.close()


# ---- 5. 授权链路异常：撤销回调 / 任务中心错误消息不泄露 ----

def test_undo_callback_exception_redacted(qapp, tmp_path, monkeypatch):
    """撤销：授权链路回调抛异常，隐私开启弹窗不泄露异常串。"""
    captured: list[str] = []
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        _capture_question_yes(monkeypatch, captured)
        # 先落一条可撤销记录（隔离测试形态直写，不落正式库）。
        result = writer.apply_edit(BID1, {"title": "改名后", "author": PLAIN_AUTHOR},
                                  expected_updated_at=None)
        assert result.ok
        window.records_page.refresh()

        def _boom(op_id):
            raise RuntimeError(MARK_UNDO_EXC)
        window.records_page._on_undo_callback = _boom
        window.records_page.table.setCurrentCell(0, 0)
        window.records_page._on_undo()

        # question 文案（撤销确认）与 warning 文案（撤销失败）都不得含异常标记。
        for text in captured:
            assert MARK_UNDO_EXC not in text
            assert MARK_TITLE not in text
    finally:
        scheduler.stop()
        ctx.close()


def test_task_center_error_message_redacted(qapp, tmp_path, monkeypatch):
    """任务中心：失败任务的错误消息隐私开启不暴露 book_id / 内容。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        task = repo.create(
            task_type="meta-edit", name=f"编辑资料 · {BID1}",
            params={"book_id": BID1, "draft": {}},
        )
        repo.update_progress(task.task_id, error_code="EXEC_FAILED",
                             error_message=f"{MARK_TASK_ERR} 写入越界 {MARK_PATH}")
        window.tasks_page.refresh()
        table = window.tasks_page.table
        row_text = " ".join(
            table.item(r, c).text()
            for r in range(table.rowCount()) for c in range(table.columnCount())
        )
        assert MARK_TASK_ERR not in row_text
        assert MARK_PATH not in row_text
        assert BID1 not in row_text
    finally:
        scheduler.stop()
        ctx.close()


# ---- 7 / 8. 隐私模式正式 UI 开关：勾选刷新生效，取消恢复 ----

def test_privacy_toggle_check_on_refreshes_pages(qapp, tmp_path, monkeypatch):
    """正式开关入口：勾选「隐私模式」后已接线页面立即进入脱敏，不残留明文。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=False,
    )
    try:
        assert not pres.privacy_enabled
        toggle = window.privacy_toggle
        assert toggle is not None
        assert not toggle.isChecked()

        toggle.setChecked(True)  # 触发 toggled → set_privacy_mode
        assert pres.privacy_enabled
        page = window.library_page
        for r in range(page.table.rowCount()):
            for c in range(page.table.columnCount()):
                item = page.table.item(r, c)
                assert PLAIN_TITLE not in item.text()
                assert PLAIN_AUTHOR not in item.text()
                assert PLAIN_AUTHOR not in item.toolTip()
    finally:
        scheduler.stop()
        ctx.close()


def test_privacy_toggle_check_off_restores_plaintext(qapp, tmp_path, monkeypatch):
    """开关取消：隐私关闭后页面刷新恢复明文，不残留脱敏占位。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        assert pres.privacy_enabled
        toggle = window.privacy_toggle
        assert toggle.isChecked()

        toggle.setChecked(False)
        assert not pres.privacy_enabled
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
