"""B1 待整理页只读归类与完结扫描建议展示（offscreen 隔离测试）。

校验：
- 待整理条目派生的九类归类在列表行只读展示；
- 注入真实 ``CompletionScanService`` 后，「完结扫描建议（只读）」按钮经服务跑通，
  结果（建议 / 信号 / 证据位置 / 未知原因）落到只读结果列表；
- 全过程不调用 Writer、不写回元数据、不动文件。
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ncm2.config import Ncm2Paths  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library import models  # noqa: E402
from ncm2.library.completion_scan_service import CompletionScanService  # noqa: E402
from ncm2.library.orm import BookRow, BookVersionRow, VERSION_STATUS_CURRENT  # noqa: E402
from ncm2.library.pending_service import PendingService  # noqa: E402
from ncm2.ui.pages.pending_page import PendingPage  # noqa: E402

_BODY = "这是正文段落，铺陈情节、人物对话与场景描写，推动故事向前发展。" * 8 + "\n全文完"


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _seed(db: Database, paths: Ncm2Paths) -> None:
    target = paths.library / "b1-ui.txt"
    target.write_text(_BODY, encoding="utf-8")
    with db.session() as s:
        s.add(BookRow(
            book_id="b1-ui", title="界面扫描书", author="测试作者", sort_title="界面扫描书",
            sort_author="测试作者", summary="", tags="", series="",
            completion=models.COMPLETION_UNKNOWN, rating=0, confirmed=False,
            needs_confirm=True, source_platform="测试", body_cleaned=False,
            title_flagged=False, author_pending=True,
            created_at=datetime.now(), updated_at=datetime.now(),
        ))
        s.add(BookVersionRow(
            version_id="b1-ui-v1", book_id="b1-ui", source_path=str(target),
            sha256="", size=len(_BODY), chars=len(_BODY), chapter_count=5,
            last_chapter="第五章 末章", status=VERSION_STATUS_CURRENT,
            relation="initial", basis="", parent_version_id="",
            original_name="b1-ui.txt", task_id=None, created_at=datetime.now(),
        ))


def test_pending_row_shows_category_and_scan_panel(qapp, tmp_path: Path):
    paths = Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    _seed(db, paths)

    scan_svc = CompletionScanService(db, paths)
    page = PendingPage(PendingService(db), scan_service=scan_svc)

    # 归类（作者待补 → 作者缺失）在列表行只读展示。
    row_text = page.list_widget.item(0).text()
    assert "归类：作者缺失" in row_text

    # 触发只读扫描，结果落到结果列表；不写回完结字段。
    page._on_scan_suggestions()
    assert page.scan_widget.count() == 1
    result_text = page.scan_widget.item(0).text()
    assert "[已完结]" in result_text
    assert "位置：" in result_text

    with db.session() as s:
        row = s.get(BookRow, "b1-ui")
        assert row.completion == models.COMPLETION_UNKNOWN
    db.close()
