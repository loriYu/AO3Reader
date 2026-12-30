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
from PySide6.QtCore import QUrl  # noqa: E402

from ncm2.db.database import Database  # noqa: E402
from ncm2.library.models import BookDetail, BookSummary  # noqa: E402
from ncm2.library.orm import BookRow, BookVersionRow  # noqa: E402
from ncm2.library.preview_service import PreviewService  # noqa: E402
from ncm2.ui.presentation import PresentationController, PRIVACY_PREVIEW  # noqa: E402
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


SAMPLE_TEXT = "第一章 开头标题\n正文样例行，供预览展示。\n最后一章 全书终\n"


def _build_privacy_page(tmp_path: Path, book_id: str, *, privacy: bool,
                        fixture_name: str = "ui-sample.txt",
                        text: str = SAMPLE_TEXT):
    db = Database(tmp_path / f"preview-{book_id}.db")
    db.create_all()
    paths = _paths(tmp_path)
    fixture = paths.library / fixture_name
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_text(text, encoding="utf-8")
    _seed(db, book_id, str(fixture))
    pres = PresentationController(privacy=privacy)
    svc = PreviewService(db, paths)
    page = DetailPage(presentation=pres, preview_service=svc)
    page.load_detail(_detail(book_id))
    return page, pres, fixture


def test_privacy_off_shows_sample(tmp_path: Path, qapp: QApplication) -> None:
    page, _, fixture = _build_privacy_page(tmp_path, "p-off", privacy=False)
    text = page.preview_view.toPlainText()
    assert "开头标题" in text
    assert "全书终" in text
    assert fixture.name in text


def test_privacy_on_hides_sample(tmp_path: Path, qapp: QApplication) -> None:
    page, _, fixture = _build_privacy_page(tmp_path, "p-on", privacy=True)
    text = page.preview_view.toPlainText()
    assert text == PRIVACY_PREVIEW
    assert "开头标题" not in text
    assert "全书终" not in text
    assert fixture.name not in text
    assert str(fixture) not in text


def test_toggle_off_to_on_clears_body(tmp_path: Path, qapp: QApplication) -> None:
    page, pres, _ = _build_privacy_page(tmp_path, "p-toggle", privacy=False)
    assert "开头标题" in page.preview_view.toPlainText()

    pres.set_privacy_mode(True)
    page.refresh_presentation()

    text = page.preview_view.toPlainText()
    assert text == PRIVACY_PREVIEW
    assert "开头标题" not in text
    assert "全书终" not in text


def test_toggle_on_to_off_restores_body(tmp_path: Path, qapp: QApplication) -> None:
    page, pres, _ = _build_privacy_page(tmp_path, "p-restore", privacy=True)
    assert page.preview_view.toPlainText() == PRIVACY_PREVIEW

    pres.set_privacy_mode(False)
    page.refresh_presentation()

    text = page.preview_view.toPlainText()
    assert "开头标题" in text
    assert "全书终" in text


def test_privacy_on_no_leak_via_tooltip_or_text(tmp_path: Path, qapp: QApplication) -> None:
    page, _, fixture = _build_privacy_page(tmp_path, "p-leak", privacy=True)
    assert page.preview_view.toolTip() == ""
    text = page.preview_view.toPlainText()
    assert "开头标题" not in text
    assert "全书终" not in text
    assert fixture.name not in text
    assert str(fixture) not in text


def test_privacy_on_failure_hides_without_raw_error(tmp_path: Path, qapp: QApplication) -> None:
    db = Database(tmp_path / "preview-privfail.db")
    db.create_all()
    paths = _paths(tmp_path)
    missing = paths.library / "missing-body.txt"
    _seed(db, "p-fail", str(missing))
    pres = PresentationController(privacy=True)
    svc = PreviewService(db, paths)
    page = DetailPage(presentation=pres, preview_service=svc)
    page.load_detail(_detail("p-fail"))

    text = page.preview_view.toPlainText()
    assert text == PRIVACY_PREVIEW
    assert "missing-body.txt" not in text
    assert "本地文件缺失" not in text
    assert str(missing) not in text


# ---- S-1 本地资料定位与打开（只读定位）----

def test_local_path_guarded_existing_missing_and_outside(tmp_path: Path, qapp: QApplication) -> None:
    db = Database(tmp_path / "open-path.db")
    db.create_all()
    paths = _paths(tmp_path)
    fixture = paths.library / "open-sample.txt"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_text("第一章 开头\n", encoding="utf-8")
    _seed(db, "op1", str(fixture))
    svc = PreviewService(db, paths)

    assert svc.local_path("op1") == str(fixture)

    absent = paths.library / "absent-open.txt"
    _seed(db, "op2", str(absent))
    assert svc.local_path("op2") is None

    outside = tmp_path / "outside" / "leak.txt"
    outside.parent.mkdir(parents=True, exist_ok=True)
    outside.write_text("x", encoding="utf-8")
    _seed(db, "op3", str(outside))
    assert svc.local_path("op3") is None


def test_open_source_file_and_dir_opens_local(tmp_path: Path, qapp: QApplication, monkeypatch) -> None:
    db = Database(tmp_path / "open-ui.db")
    db.create_all()
    paths = _paths(tmp_path)
    fixture = paths.library / "open-ui.txt"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_text("第一章 开头\n", encoding="utf-8")
    _seed(db, "op-ui", str(fixture))

    svc = PreviewService(db, paths)
    page = DetailPage(presentation=None, preview_service=svc)
    page.load_detail(_detail("op-ui"))

    opened: list[str] = []
    monkeypatch.setattr(
        "ncm2.ui.pages.detail_page.QDesktopServices.openUrl",
        lambda url: (opened.append(url.toString()) or True),
    )

    expected_file = QUrl.fromLocalFile(str(fixture)).toString()
    expected_dir = QUrl.fromLocalFile(str(fixture.parent)).toString()

    page._open_source_file()
    assert opened == [expected_file]

    page._open_source_dir()
    assert opened[-1] == expected_dir


def test_privacy_on_disables_open_buttons(tmp_path: Path, qapp: QApplication) -> None:
    page, _, _ = _build_privacy_page(tmp_path, "p-open", privacy=True)
    assert not page.open_file_btn.isEnabled()
    assert not page.open_dir_btn.isEnabled()

    page._pres.set_privacy_mode(False)
    page.refresh_presentation()
    assert page.open_file_btn.isEnabled()
    assert page.open_dir_btn.isEnabled()


def test_open_missing_file_does_not_open(tmp_path: Path, qapp: QApplication, monkeypatch) -> None:
    db = Database(tmp_path / "open-missing.db")
    db.create_all()
    paths = _paths(tmp_path)
    absent = paths.library / "absent-open-ui.txt"
    _seed(db, "op-miss", str(absent))

    svc = PreviewService(db, paths)
    page = DetailPage(presentation=None, preview_service=svc)
    page.load_detail(_detail("op-miss"))

    opened: list[str] = []
    monkeypatch.setattr(
        "ncm2.ui.pages.detail_page.QDesktopServices.openUrl",
        lambda url: opened.append(url.toString()),
    )
    notified: list[str] = []
    monkeypatch.setattr(
        "ncm2.ui.pages.detail_page.QMessageBox.information",
        lambda *a, **k: notified.append(a[1] if len(a) > 1 else ""),
    )

    page._open_source_file()
    assert opened == []
    assert notified

    page._open_source_dir()
    assert opened == []


def _build_open_page(tmp_path: Path, book_id: str, fixture_name: str = "open-flag.txt"):
    db = Database(tmp_path / f"open-{book_id}.db")
    db.create_all()
    paths = _paths(tmp_path)
    fixture = paths.library / fixture_name
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_text("第一章 开头\n", encoding="utf-8")
    _seed(db, book_id, str(fixture))
    svc = PreviewService(db, paths)
    page = DetailPage(presentation=None, preview_service=svc)
    page.load_detail(_detail(book_id))
    return page


def test_open_returns_false_shows_failure(tmp_path: Path, qapp: QApplication, monkeypatch) -> None:
    page = _build_open_page(tmp_path, "op-false")
    monkeypatch.setattr(
        "ncm2.ui.pages.detail_page.QDesktopServices.openUrl", lambda url: False,
    )
    warnings: list[str] = []
    monkeypatch.setattr(
        "ncm2.ui.pages.detail_page.QMessageBox.warning",
        lambda *a, **k: warnings.append(a[2] if len(a) > 2 else ""),
    )

    page._open_source_file()
    page._open_source_dir()
    assert len(warnings) == 2
    assert all("未能打开" in w for w in warnings)


def test_open_raises_shows_masked_failure(tmp_path: Path, qapp: QApplication, monkeypatch) -> None:
    page = _build_open_page(tmp_path, "op-raise")

    def _boom(url):
        raise OSError("secret-system-denied")

    monkeypatch.setattr(
        "ncm2.ui.pages.detail_page.QDesktopServices.openUrl", _boom,
    )
    warnings: list[str] = []
    monkeypatch.setattr(
        "ncm2.ui.pages.detail_page.QMessageBox.warning",
        lambda *a, **k: warnings.append(a[2] if len(a) > 2 else ""),
    )

    page._open_source_file()
    assert len(warnings) == 1
    assert "secret-system-denied" not in warnings[0]
    assert "系统打开失败" in warnings[0]
