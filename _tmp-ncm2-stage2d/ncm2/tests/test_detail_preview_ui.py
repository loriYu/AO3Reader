"""详情页正文只读预览 UI 接线隔离测试（offscreen）。

验证详情页在装配真实 ``PreviewService`` 后，经最终 ``load_detail`` 准入链路把本地
当前版本 TXT 首尾样例渲染到预览区块；缺失 / 未接入情形显示对应占位文案。
全程 ``tmp_path`` 隔离库 + 隔离资料目录，不连真实库 / 正式资料目录 / 云端。
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ncm2.db.database import Database  # noqa: E402
from ncm2.library.models import BookDetail, BookSummary  # noqa: E402
from ncm2.library.orm import BookRow, BookVersionRow  # noqa: E402
from ncm2.library.preview_service import PreviewService  # noqa: E402
from ncm2.ui.pages.detail_page import DetailPage  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _paths(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(
        library=tmp_path / "Library",
        archive=tmp_path / "Archive",
        temp=tmp_path / "Temp",
    )


def _seed(db: Database, book_id: str, source_path: str) -> None:
    with db.session() as s:
        s.add(BookRow(
            book_id=book_id, title="预览样例", author="作者", sort_title="预览样例",
            sort_author="作者", summary="", tags="", series="", completion="未知",
            rating=0, confirmed=False, needs_confirm=False, source_platform="测试",
            body_cleaned=False, title_flagged=False, author_pending=False,
            created_at=datetime.now(), updated_at=datetime.now(),
        ))
        s.add(BookVersionRow(
            version_id=f"{book_id}-v1", book_id=book_id, source_path=source_path,
            sha256="a" * 64, size=0, status="current", relation="initial",
            basis="测试", parent_version_id="", original_name="sample.txt",
            task_id=None, chars=100, chapter_count=1, last_chapter="",
            created_at=datetime.now(),
        ))


def _detail(book_id: str) -> BookDetail:
    summary = BookSummary(
        book_id=book_id, title="预览样例", author="作者", series="", completion="未知",
        rating=0, source_platform="测试", body_cleaned=False, confirmed=False,
        needs_confirm=False, title_flagged=False, author_pending=False, tags="",
        created_at=datetime.now(), updated_at=datetime.now(),
    )
    return BookDetail(summary="", sort_title="预览样例", sort_author="作者", base=summary)


def test_preview_rendered_into_detail_page(tmp_path: Path, qapp: QApplication) -> None:
    db = Database(tmp_path / "preview-ui.db")
    db.create_all()
    paths = _paths(tmp_path)
    fixture = paths.library / "ui-sample.txt"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_text("第一章 开头标题\n正文样例行，供预览展示。\n", encoding="utf-8")
    _seed(db, "u1", str(fixture))

    svc = PreviewService(db, paths)
    page = DetailPage(presentation=None, preview_service=svc)
    page.load_detail(_detail("u1"))

    text = page.preview_view.toPlainText()
    assert "开头标题" in text
    assert "正文样例行" in text
    assert "—— 开头 ——" in text


def test_missing_file_shown_in_detail_page(tmp_path: Path, qapp: QApplication) -> None:
    db = Database(tmp_path / "preview-missing.db")
    db.create_all()
    paths = _paths(tmp_path)
    fixture = paths.library / "absent.txt"
    _seed(db, "u2", str(fixture))

    svc = PreviewService(db, paths)
    page = DetailPage(presentation=None, preview_service=svc)
    page.load_detail(_detail("u2"))

    assert "本地文件缺失" in page.preview_view.toPlainText()


def test_preview_service_absent_shows_placeholder(tmp_path: Path, qapp: QApplication) -> None:
    db = Database(tmp_path / "preview-nosvc.db")
    db.create_all()
    page = DetailPage(presentation=None, preview_service=None)
    page.load_detail(_detail("u3"))

    assert "正文预览未接入" in page.preview_view.toPlainText()
