"""D6-D 末轮定向测试：来源平台下拉与搜索框显示脱敏（隔离环境）。

覆盖任务书「最后一轮隐私显示旁路收尾」两个尚未脱敏的 UI 显示出口：

1. 来源平台筛选下拉框（`platform_combo`）：隐私开启显示通用来源占位，真实平台值保留在
   `itemData`，筛选功能与查询条件不变；隐私关闭恢复真实名称。
2. 搜索框（`search_edit`）：隐私开启用 `QLineEdit` 密码回显隐藏明文，不清空搜索条件；
   隐私关闭恢复普通回显；切换前后实际文本与查询结果一致。

断言真实控件（下拉项文本 / itemData、回显模式、查询对象、查询结果），不只测脱敏工具函数。
首轮 13 例（`test_d6_d_ui_presentation.py`）与旁路收口 15 例
（`test_d6_d_privacy_leak_closure.py`）原样保留回归，本文件不删减其断言。

不连真实云盘、不写正式库、不触碰缤纷云。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox  # noqa: E402

BID1 = "a10000000000000000000000000001"
PLAIN_TITLE = "河上月色"
PLAIN_AUTHOR = "林晚照"
PLATFORM_HOME = "长佩"
ALL_PLATFORMS = ("长佩", "废文", "海棠", "番茄", "晋江")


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


def _combo_items(combo) -> list[tuple[str, object]]:
    return [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())]


# ---- 1 / 2. 平台下拉：关闭显示真实名称，开启脱敏 ----

def test_platform_combo_shows_real_name_when_privacy_off(qapp, tmp_path, monkeypatch):
    """隐私关闭：平台下拉显示真实平台名称。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=False,
    )
    try:
        page = window.library_page
        texts = [text for text, _ in _combo_items(page.platform_combo)]
        assert PLATFORM_HOME in texts
        assert "废文" in texts
    finally:
        scheduler.stop()
        ctx.close()


def test_platform_combo_redacts_when_privacy_on(qapp, tmp_path, monkeypatch):
    """隐私开启：平台下拉显示占位文字，不出现真实平台名称。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        page = window.library_page
        texts = [text for text, _ in _combo_items(page.platform_combo)]
        for platform in ALL_PLATFORMS:
            assert platform not in texts
        # 占位来自统一脱敏接口，不是另造文案。
        assert any("来源隐藏" in text for text in texts)
    finally:
        scheduler.stop()
        ctx.close()


# ---- 3. 切换后 itemData 不变，筛选仍有效 ----

def test_platform_itemdata_preserved_and_filter_still_works(qapp, tmp_path, monkeypatch):
    """隐私切换前后 itemData 恒为真实平台值，按平台筛选结果正确。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=False,
    )
    try:
        page = window.library_page

        # 关闭态记录每项 itemData。
        data_off = [data for _, data in _combo_items(page.platform_combo)]
        assert PLATFORM_HOME in data_off

        window.set_privacy_mode(True)
        data_on = [data for _, data in _combo_items(page.platform_combo)]
        # 脱敏只改显示文本，itemData 集合与顺序不变。
        assert data_on == data_off

        # 选中「长佩」并核对查询条件与筛选结果。
        for i in range(page.platform_combo.count()):
            if page.platform_combo.itemData(i) == PLATFORM_HOME:
                page.platform_combo.setCurrentIndex(i)
                break
        query = page._build_query()
        assert query.source_platform == PLATFORM_HOME
        results = reader.search(query)
        assert results
        assert all(b.source_platform == PLATFORM_HOME for b in results)
    finally:
        scheduler.stop()
        ctx.close()


# ---- 4 / 5. 搜索框：开启密码回显，关闭普通回显 ----

def test_search_box_password_echo_when_privacy_on(qapp, tmp_path, monkeypatch):
    """隐私开启：搜索框切密码回显，明文不在控件回显中；文本仍保留。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=True,
    )
    try:
        page = window.library_page
        page.search_edit.setText(PLAIN_TITLE)
        assert page.search_edit.echoMode() == QLineEdit.Password
        # 文本与查询条件未被清空。
        assert page.search_edit.text() == PLAIN_TITLE
        assert page._build_query().keyword == PLAIN_TITLE
    finally:
        scheduler.stop()
        ctx.close()


def test_search_box_normal_echo_when_privacy_off(qapp, tmp_path, monkeypatch):
    """隐私关闭：搜索框恢复普通回显。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=False,
    )
    try:
        page = window.library_page
        page.search_edit.setText(PLAIN_TITLE)
        assert page.search_edit.echoMode() == QLineEdit.Normal
        assert page.search_edit.text() == PLAIN_TITLE
    finally:
        scheduler.stop()
        ctx.close()


# ---- 6. 切换前后搜索文本与查询结果不变 ----

def test_search_text_and_results_unchanged_across_toggle(qapp, tmp_path, monkeypatch):
    """隐私切换前后搜索框实际文本、命中结果 book_id 集合一致。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=False,
    )
    try:
        page = window.library_page
        page.search_edit.setText(PLAIN_TITLE)
        ids_off = [b.book_id for b in page._books]

        window.set_privacy_mode(True)
        assert page.search_edit.text() == PLAIN_TITLE
        ids_on = [b.book_id for b in page._books]
        assert ids_on == ids_off
        assert BID1 in ids_on

        window.set_privacy_mode(False)
        assert page.search_edit.text() == PLAIN_TITLE
        assert [b.book_id for b in page._books] == ids_off
    finally:
        scheduler.stop()
        ctx.close()


# ---- 7. 多次开 / 关 / 刷新后状态不错乱 ----

def test_repeated_toggle_and_refresh_consistent(qapp, tmp_path, monkeypatch):
    """多次开启 / 关闭 / 刷新：回显模式与文本保持一致，不错乱。"""
    ctx, db, reader, writer, repo, scheduler, window, pres, provider = _assemble(
        tmp_path, monkeypatch, privacy=False,
    )
    try:
        page = window.library_page
        page.search_edit.setText(f"{PLAIN_TITLE} {PLAIN_AUTHOR}")

        for _ in range(3):
            window.set_privacy_mode(True)
            assert page.search_edit.echoMode() == QLineEdit.Password
            assert page.search_edit.text() == f"{PLAIN_TITLE} {PLAIN_AUTHOR}"
            window.set_privacy_mode(False)
            assert page.search_edit.echoMode() == QLineEdit.Normal
            assert page.search_edit.text() == f"{PLAIN_TITLE} {PLAIN_AUTHOR}"

        page.refresh()
        assert page.search_edit.echoMode() == QLineEdit.Normal
        assert page.search_edit.text() == f"{PLAIN_TITLE} {PLAIN_AUTHOR}"

        # 开启态下刷新也保持密码回显。
        window.set_privacy_mode(True)
        page.refresh()
        assert page.search_edit.echoMode() == QLineEdit.Password
        assert page.search_edit.text() == f"{PLAIN_TITLE} {PLAIN_AUTHOR}"
    finally:
        scheduler.stop()
        ctx.close()
