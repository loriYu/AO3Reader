"""第一批：待整理页（PendingPage）offscreen 装配与交互隔离测试。

offscreen 平台构造控件；数据来自注入的 ``PendingService``（隔离库 + 虚构数据），
不使用静态演示数据。不连接真实云盘、不操作正式库 / 正式资料目录。
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ncm2.db.database import Database  # noqa: E402
from ncm2.library import models, orm  # noqa: E402
from ncm2.library.orm import BookRow, BookFileRow, BookVersionRow, CandidateRow  # noqa: E402
from ncm2.library.pending_service import PendingService  # noqa: E402
from ncm2.security.audit_service import AuditService  # noqa: E402
from ncm2.ui.main_window import MainWindow  # noqa: E402
from ncm2.ui.pages.pending_page import PendingPage  # noqa: E402
from ncm2.library.reader import LibraryReader  # noqa: E402
from ncm2.library.tasks_reader import TaskReader  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _seed(db: Database) -> dict[str, str]:
    with db.session() as s:
        s.add(BookRow(
            book_id="b-clean", title="信息齐全戊", author="作者戊", sort_title="信息齐全戊",
            sort_author="作者戊", completion="已完结", needs_confirm=True, confirmed=False,
            source_platform="测试", title_flagged=False, author_pending=False,
            created_at=datetime.now(), updated_at=datetime.now(),
        ))
        s.add(BookRow(
            book_id="b-cand", title="北岸来信", author="沈既明", sort_title="北岸来信",
            sort_author="沈既明", completion="已完结", needs_confirm=True, confirmed=False,
            source_platform="测试", title_flagged=False, author_pending=False,
            created_at=datetime.now(), updated_at=datetime.now(),
        ))
        s.add(BookRow(
            book_id="b-existing", title="北岸来信", author="沈既明", sort_title="北岸来信",
            sort_author="沈既明", completion="已完结", needs_confirm=False, confirmed=True,
            source_platform="测试", created_at=datetime.now(), updated_at=datetime.now(),
        ))
        s.add(CandidateRow(
            candidate_id="cand-1", new_book_id="b-cand", existing_book_id="b-existing",
            title_norm="北岸来信", author_norm="沈既明", match_basis="title_author",
            status="pending", reason="同名同作者不同内容", sha256="b" * 64,
            task_id=None, created_at=datetime.now(),
        ))
        s.add(BookFileRow(
            file_id="f-cand", book_id="b-cand", source_path="/lib/cand.txt",
            sha256="b" * 64, size=2048, original_name="cand.txt",
            chars=1500, chapter_count=8, last_chapter="第八章 终章",
            created_at=datetime.now(), updated_at=datetime.now(),
        ))
        s.add(BookVersionRow(
            version_id="v-cand", book_id="b-cand", source_path="/lib/cand.txt",
            sha256="b" * 64, size=2048, status="current", relation="initial",
            basis="测试", parent_version_id="", original_name="cand.txt", task_id=None,
            chars=1500, chapter_count=8, last_chapter="第八章 终章",
            created_at=datetime.now(),
        ))
    return {"clean": "b-clean", "cand": "b-cand", "existing": "b-existing"}


_ROLE_BOOK_ID = Qt.UserRole + 1


def _page(db: Database, audit=None) -> PendingPage:
    svc = PendingService(db, audit=audit)
    return PendingPage(svc)


def test_page_loads_real_pending_rows(qapp, tmp_path: Path):
    db = Database(tmp_path / "ui.db")
    db.create_all()
    ids = _seed(db)
    page = _page(db, audit=AuditService(db))

    assert page.list_widget.count() == 2
    assert "共 2 条待整理" in page.status_label.text()
    db.close()


def test_filter_by_reason(qapp, tmp_path: Path):
    db = Database(tmp_path / "ui.db")
    db.create_all()
    _seed(db)
    page = _page(db, audit=AuditService(db))

    page.reason_combo.setCurrentIndex(
        next(i for i in range(page.reason_combo.count())
             if page.reason_combo.itemData(i) == models.PENDING_REASON_CANDIDATE)
    )
    assert page.list_widget.count() == 1
    row = page.list_widget.item(0)
    assert row.data(_ROLE_BOOK_ID) == "b-cand"
    db.close()


def test_empty_state(qapp, tmp_path: Path):
    db = Database(tmp_path / "ui.db")
    db.create_all()
    page = _page(db, audit=AuditService(db))
    assert "暂无待整理资料" in page.status_label.text()
    db.close()


def test_version_panel_shows_compare_fields(qapp, tmp_path: Path):
    db = Database(tmp_path / "ui.db")
    db.create_all()
    _seed(db)
    page = _page(db, audit=AuditService(db))
    cand_row = next(page.list_widget.item(i) for i in range(page.list_widget.count())
                    if page.list_widget.item(i).data(_ROLE_BOOK_ID) == "b-cand")
    page.list_widget.setCurrentRow(page.list_widget.row(cand_row))
    page._on_item_clicked(cand_row)

    texts = [page.version_widget.item(i).text() for i in range(page.version_widget.count())]
    assert any("字数 1500" in t and "章节 8" in t and "第八章 终章" in t for t in texts)
    assert page.same_btn.isEnabled() and page.different_btn.isEnabled()
    db.close()


def test_confirm_selected_refreshes_list(qapp, tmp_path: Path):
    db = Database(tmp_path / "ui.db")
    db.create_all()
    ids = _seed(db)
    page = _page(db, audit=AuditService(db))

    clean_row = next(page.list_widget.item(i) for i in range(page.list_widget.count())
                     if page.list_widget.item(i).data(_ROLE_BOOK_ID) == ids["clean"])
    clean_row.setCheckState(Qt.Checked)  # Qt.Checked
    page._on_confirm_selected()

    with db.session() as s:
        row = s.get(BookRow, ids["clean"])
        assert row.confirmed is True and row.needs_confirm is False
    assert all(page.list_widget.item(i).data(_ROLE_BOOK_ID) != ids["clean"] for i in range(page.list_widget.count()))
    db.close()


def test_resolve_candidate_from_page(qapp, tmp_path: Path):
    db = Database(tmp_path / "ui.db")
    db.create_all()
    _seed(db)
    page = _page(db, audit=AuditService(db))
    cand_row = next(page.list_widget.item(i) for i in range(page.list_widget.count())
                    if page.list_widget.item(i).data(_ROLE_BOOK_ID) == "b-cand")
    page.list_widget.setCurrentRow(page.list_widget.row(cand_row))
    page._on_resolve(models.CANDIDATE_DECISION_SAME)

    with db.session() as s:
        row = s.get(CandidateRow, "cand-1")
        assert row.status == models.CANDIDATE_DECISION_SAME
        assert row.resolved_by == "ui-local"
    db.close()


def test_confirm_blocked_when_audit_missing_shows_status(qapp, tmp_path: Path):
    db = Database(tmp_path / "ui.db")
    db.create_all()
    _seed(db)
    page = _page(db, audit=None)  # 无审计服务

    clean_row = next(page.list_widget.item(i) for i in range(page.list_widget.count())
                     if page.list_widget.item(i).data(_ROLE_BOOK_ID) == "b-clean")
    clean_row.setCheckState(Qt.Checked)
    page._on_confirm_selected()

    assert "安全门禁阻断" in page.status_label.text()
    with db.session() as s:
        row = s.get(BookRow, "b-clean")
        assert row.confirmed is False
    db.close()


def test_main_window_nav_includes_pending(qapp, tmp_path: Path):
    db = Database(tmp_path / "ui.db")
    db.create_all()
    _seed(db)
    svc = PendingService(db, audit=AuditService(db))
    reader = LibraryReader(db)
    task_reader = TaskReader(db)
    window = MainWindow(reader, task_reader, pending_service=svc)

    labels = [window.nav.item(i).text() for i in range(window.nav.count())]
    assert "待整理" in labels
    # 切到待整理页签
    pending_row = next(i for i in range(window.nav.count()) if window.nav.item(i).text() == "待整理")
    window.nav.setCurrentRow(pending_row)
    assert window.pending_page is not None
    assert window.pending_page.list_widget.count() == 2
    db.close()
