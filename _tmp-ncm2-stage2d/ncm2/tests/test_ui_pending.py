"""第一批：待整理页（PendingPage）offscreen 装配与交互隔离测试。

offscreen 平台构造控件；数据来自注入的 ``PendingService``（隔离库 + 虚构数据），
不使用静态演示数据。不连接真实云盘、不操作正式库 / 正式资料目录。
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ncm2.db.database import Database  # noqa: E402
from ncm2.library import models, orm  # noqa: E402
from ncm2.library.orm import BookRow, BookFileRow, BookVersionRow, CandidateRow  # noqa: E402
from ncm2.library.pending_service import PendingService  # noqa: E402
from ncm2.library.preview_service import PreviewService  # noqa: E402
from ncm2.security.audit_service import AuditService  # noqa: E402
from ncm2.ui.main_window import MainWindow  # noqa: E402
from ncm2.ui.pages.pending_page import PendingPage  # noqa: E402
from ncm2.ui.presentation import PresentationController, PRIVACY_PREVIEW  # noqa: E402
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


# ---- D8-9：待整理页本地正文只读预览接入（复用 PreviewService，只读）----


def _preview_paths(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(
        library=tmp_path / "Library",
        archive=tmp_path / "Archive",
        temp=tmp_path / "Temp",
    )


def _seed_preview_book(s: Database, book_id: str, source_path: str,
                       *, needs_confirm: bool = True) -> None:
    s.add(BookRow(
        book_id=book_id, title="预览待整理", author="作者", sort_title="预览待整理",
        sort_author="作者", completion="未知", needs_confirm=needs_confirm,
        confirmed=not needs_confirm, source_platform="测试", title_flagged=False,
        author_pending=False, created_at=datetime.now(), updated_at=datetime.now(),
    ))
    s.add(BookVersionRow(
        version_id=f"{book_id}-v1", book_id=book_id, source_path=source_path,
        sha256="c" * 64, size=0, status="current", relation="initial",
        basis="测试", parent_version_id="", original_name="preview.txt",
        task_id=None, chars=100, chapter_count=1, last_chapter="",
        created_at=datetime.now(),
    ))


def _pending_row_by_id(page: PendingPage, book_id: str) -> QListWidgetItem:
    return next(
        page.list_widget.item(i) for i in range(page.list_widget.count())
        if page.list_widget.item(i).data(_ROLE_BOOK_ID) == book_id
    )


def test_pending_preview_renders_local_sample(qapp, tmp_path: Path):
    db = Database(tmp_path / "pending-preview.db")
    db.create_all()
    paths = _preview_paths(tmp_path)
    fixture = paths.library / "preview.txt"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_text("第一章 开头标题\n正文样例行，供预览展示。\n最后一章 全书终\n", encoding="utf-8")
    with db.session() as s:
        _seed_preview_book(s, "p1", str(fixture))

    svc = PreviewService(db, paths)
    page = PendingPage(PendingService(db, audit=AuditService(db)), preview_service=svc)
    row = _pending_row_by_id(page, "p1")
    page.list_widget.setCurrentRow(page.list_widget.row(row))
    page._on_item_clicked(row)

    text = page.preview_view.toPlainText()
    assert "开头标题" in text
    assert "全书终" in text
    assert "—— 开头 ——" in text
    db.close()


def test_pending_preview_missing_file_shows_note(qapp, tmp_path: Path):
    db = Database(tmp_path / "pending-preview-miss.db")
    db.create_all()
    paths = _preview_paths(tmp_path)
    missing = paths.library / "absent.txt"
    with db.session() as s:
        _seed_preview_book(s, "p2", str(missing))

    svc = PreviewService(db, paths)
    page = PendingPage(PendingService(db, audit=AuditService(db)), preview_service=svc)
    row = _pending_row_by_id(page, "p2")
    page._on_item_clicked(row)

    assert "本地文件缺失" in page.preview_view.toPlainText()
    db.close()


def test_pending_preview_absent_service_placeholder(qapp, tmp_path: Path):
    db = Database(tmp_path / "pending-preview-nosvc.db")
    db.create_all()
    with db.session() as s:
        _seed_preview_book(s, "p3", "")

    page = PendingPage(PendingService(db, audit=AuditService(db)), preview_service=None)
    row = _pending_row_by_id(page, "p3")
    page._on_item_clicked(row)

    assert "正文预览未接入" in page.preview_view.toPlainText()
    db.close()


def test_pending_preview_privacy_hides_sample(qapp, tmp_path: Path):
    db = Database(tmp_path / "pending-preview-priv.db")
    db.create_all()
    paths = _preview_paths(tmp_path)
    fixture = paths.library / "preview-priv.txt"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_text("第一章 开头标题\n正文样例行，供预览展示。\n最后一章 全书终\n", encoding="utf-8")
    with db.session() as s:
        _seed_preview_book(s, "p4", str(fixture))

    pres = PresentationController(privacy=True)
    svc = PreviewService(db, paths)
    page = PendingPage(
        PendingService(db, audit=AuditService(db)),
        presentation=pres, preview_service=svc,
    )
    row = _pending_row_by_id(page, "p4")
    page._on_item_clicked(row)

    text = page.preview_view.toPlainText()
    assert text == PRIVACY_PREVIEW
    assert "开头标题" not in text
    assert "全书终" not in text
    assert fixture.name not in text
    db.close()


def _boom_factory(secret: str):
    def _boom(**_kwargs):
        raise RuntimeError(secret)
    return _boom


def test_pending_privacy_refresh_failure_clears_body(qapp, tmp_path: Path):
    """隐私模式下刷新读取失败：经真实 refresh_presentation→refresh 路径清除旧正文。"""
    db = Database(tmp_path / "priv-fail.db")
    db.create_all()
    paths = _preview_paths(tmp_path)
    fixture = paths.library / "priv-fail.txt"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_text("第一章 开头标题\n正文样例行，供预览展示。\n最后一章 全书终\n", encoding="utf-8")
    with db.session() as s:
        _seed_preview_book(s, "pf1", str(fixture))

    pres = PresentationController(privacy=False)
    svc = PreviewService(db, paths)
    page = PendingPage(
        PendingService(db, audit=AuditService(db)),
        presentation=pres, preview_service=svc,
    )
    row = _pending_row_by_id(page, "pf1")
    page.list_widget.setCurrentRow(page.list_widget.row(row))
    page._on_item_clicked(row)
    assert "开头标题" in page.preview_view.toPlainText()
    assert fixture.name in page.preview_view.toPlainText()

    pres.set_privacy_mode(True)
    secret = "机密路径 secret-book.txt"
    page._svc.list_pending = _boom_factory(secret)
    page.refresh_presentation()  # 真实隐私刷新路径：refresh_presentation → refresh

    text = page.preview_view.toPlainText()
    assert text == PRIVACY_PREVIEW
    assert "开头标题" not in text and "全书终" not in text
    assert fixture.name not in text and str(fixture) not in text and secret not in text
    assert secret not in page.status_label.text()
    db.close()


def test_pending_nonprivacy_refresh_failure_clears_old_preview(qapp, tmp_path: Path):
    """非隐私刷新失败：旧正文 / 路径被清除，预览与状态栏显示明确失败状态。"""
    db = Database(tmp_path / "nonpriv-fail.db")
    db.create_all()
    paths = _preview_paths(tmp_path)
    fixture = paths.library / "nonpriv-fail.txt"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_text("第一章 开头标题\n正文样例行，供预览展示。\n最后一章 全书终\n", encoding="utf-8")
    with db.session() as s:
        _seed_preview_book(s, "nf1", str(fixture))

    pres = PresentationController(privacy=False)
    svc = PreviewService(db, paths)
    page = PendingPage(
        PendingService(db, audit=AuditService(db)),
        presentation=pres, preview_service=svc,
    )
    row = _pending_row_by_id(page, "nf1")
    page.list_widget.setCurrentRow(page.list_widget.row(row))
    page._on_item_clicked(row)
    assert "开头标题" in page.preview_view.toPlainText()

    secret = "读取失败 secret-path/absent.txt"
    page._svc.list_pending = _boom_factory(secret)
    page.refresh_presentation()  # 真实刷新路径

    text = page.preview_view.toPlainText()
    assert "开头标题" not in text and "全书终" not in text
    assert fixture.name not in text and str(fixture) not in text
    assert secret in text  # 非隐私保留诊断信息
    assert "读取待整理失败" in page.status_label.text()
    db.close()


def test_pending_preview_privacy_toggle_clears_body(qapp, tmp_path: Path):
    db = Database(tmp_path / "pending-preview-toggle.db")
    db.create_all()
    paths = _preview_paths(tmp_path)
    fixture = paths.library / "preview-toggle.txt"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_text("第一章 开头标题\n正文样例行，供预览展示。\n最后一章 全书终\n", encoding="utf-8")
    with db.session() as s:
        _seed_preview_book(s, "p5", str(fixture))

    pres = PresentationController(privacy=False)
    svc = PreviewService(db, paths)
    page = PendingPage(
        PendingService(db, audit=AuditService(db)),
        presentation=pres, preview_service=svc,
    )
    row = _pending_row_by_id(page, "p5")
    page._on_item_clicked(row)
    assert "开头标题" in page.preview_view.toPlainText()

    pres.set_privacy_mode(True)
    page.refresh_presentation()

    text = page.preview_view.toPlainText()
    assert text == PRIVACY_PREVIEW
    assert "开头标题" not in text
    db.close()
