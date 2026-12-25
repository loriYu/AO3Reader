"""C1 · 规则词库管理页 UI 定向测试（offscreen，隔离库，不连云端）。

覆盖：
- 页面渲染规则列表；
- 启停 / 删除动作经仓储落库并刷新；
- 主窗口注入词库仓储时挂载规则词库页，未注入时不挂导航。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from ncm2.db.database import Database  # noqa: E402
from ncm2.library.reader import LibraryReader  # noqa: E402
from ncm2.library.tasks_reader import TaskReader  # noqa: E402
from ncm2.rules.rule_store import AdRuleStore  # noqa: E402
from ncm2.ui.main_window import MainWindow  # noqa: E402
from ncm2.ui.pages import RulesLibraryPage  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture()
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "ncm2.ui.pages.rules_library_page.QMessageBox.question",
        staticmethod(lambda *a, **k: QMessageBox.Yes),
    )
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = AdRuleStore(db)
    yield svc
    db.close()


def test_page_renders_rules(store: AdRuleStore, qapp) -> None:
    store.upsert_rule(rule_type="keyword", pattern="加微信", name="引流词")
    store.upsert_rule(rule_type="regex", pattern=r"QQ\s*\d+")
    page = RulesLibraryPage(store)
    assert page.table.rowCount() == 2
    assert "共 2 条" in page.status_label.text()


def test_page_toggle_and_delete(store: AdRuleStore, qapp) -> None:
    rid = store.upsert_rule(rule_type="keyword", pattern="待停用")
    page = RulesLibraryPage(store)
    page.table.selectRow(0)

    page._on_toggle()
    assert store.get_rule(rid).enabled is False
    assert store.diagnosis_context().keywords == ()

    page.table.selectRow(0)
    page._on_toggle()
    assert store.get_rule(rid).enabled is True

    page.table.selectRow(0)
    page._on_delete()
    assert store.list_rules() == []
    assert page.table.rowCount() == 0


def test_main_window_attaches_library_page(store: AdRuleStore, tmp_path: Path, qapp) -> None:
    db = store._db
    window = MainWindow(LibraryReader(db), TaskReader(db), rule_store=store)
    assert window.rules_library_page is not None
    nav_labels = [window.nav.item(i).text() for i in range(window.nav.count())]
    assert "规则词库" in nav_labels

    plain = MainWindow(LibraryReader(db), TaskReader(db))
    assert plain.rules_library_page is None
    plain_labels = [plain.nav.item(i).text() for i in range(plain.nav.count())]
    assert "规则词库" not in plain_labels
