"""P3-B-3：标签 / 平台识别建议层 UI 真实控件闭环 offscreen 测试。

装配隔离 SQLite + 真实 ``IdentifyService`` 注入真实 ``IdentifyPage``，经实际按钮
读取候选、勾选、预览、回填，走既有 writer / 准入 / 审计 / 乐观并发链路；不直插
BookRow 冒充业务链路，不连正式库 / 正式资料目录 / 云端。

覆盖：
- 标签 / 平台候选只读展示；
- 勾选 → 预览 → 回填闭环，落库且页面重读后保持；
- 已有非空值默认受保护，未勾选覆盖不回填；
- 未预览直接回填被拒绝、数据库不变。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.core.path_guard import PathGuard  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library import tags as tags_mod  # noqa: E402
from ncm2.library.identify_service import IdentifyService  # noqa: E402
from ncm2.library.orm import BookFileRow, BookRow  # noqa: E402
from ncm2.library.preview_service import PreviewService  # noqa: E402
from ncm2.library.writer import LibraryWriter  # noqa: E402
from ncm2.security.entry_point import ProtectedOperationEntry  # noqa: E402
from ncm2.security.issuer import PermitIssuer  # noqa: E402
from ncm2.security.sec_context import SecurityContext  # noqa: E402
from ncm2.ui.pages.identify_page import IdentifyPage  # noqa: E402

B1 = "a10000000000000000000000000001"
B2 = "a10000000000000000000000000002"

TAG_HEAD = "内容标签：古风 甜文 1V1\n"
BODY = TAG_HEAD + "正文段落内容铺陈情节与人物对话。" * 30 + "全文完"


class _Paths:
    def __init__(self, root: Path):
        self.root = root
        self.library = root / "library"
        self.archive = root / "archive"
        self.temp = root / "temp"
        for p in (self.library, self.archive, self.temp):
            p.mkdir(parents=True, exist_ok=True)


@pytest.fixture(scope="session")
def qapp():
    yield QApplication.instance() or QApplication([])


def _entry(tmp: Path, db: Database) -> ProtectedOperationEntry:
    guard = PathGuard([tmp / "library", tmp / "archive", tmp / "temp"])
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(
        guard, HashService(), issuer, ctx, tmp / "archive",
        database=db, isolated_test=True,
    )


def _seed(db: Database, paths: _Paths, *, book_id: str, original_name: str,
          title: str, author: str, body: str = BODY, tags: str = "",
          source_platform: str = "") -> None:
    fpath = paths.library / f"{book_id}.txt"
    raw = body.encode("utf-8")
    fpath.write_bytes(raw)
    sha = HashService.hash_bytes(raw)
    now = datetime.now()
    with db.session() as s:
        s.add(BookRow(
            book_id=book_id, title=title, author=author, sort_title=title,
            sort_author=author, summary="", tags=tags, series="",
            completion="未知", rating=0, confirmed=True, needs_confirm=False,
            source_platform=source_platform, body_cleaned=False, title_flagged=False,
            author_pending=False, created_at=now, updated_at=now,
        ))
        s.add(BookFileRow(
            file_id=f"{book_id}-f1", book_id=book_id,
            source_path=str(fpath), sha256=sha, size=len(raw),
            original_name=original_name, chars=len(body), chapter_count=1,
            last_chapter="第一章", created_at=now, updated_at=now,
        ))


@pytest.fixture()
def env(tmp_path: Path, qapp):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    paths = _Paths(tmp_path)
    writer = LibraryWriter(db, _entry(tmp_path, db))
    preview = PreviewService(db, paths)
    identify = IdentifyService(db, writer, preview_service=preview)
    page = IdentifyPage(identify_service=identify)
    yield db, paths, identify, writer, page
    db.close()


def _row(db: Database, book_id: str) -> BookRow:
    with db.session() as s:
        return s.get(BookRow, book_id)


def _check_meta(page: IdentifyPage, book_id: str, checked: bool = True) -> None:
    for row in range(page.meta_table.rowCount()):
        item = page.meta_table.item(row, 1)
        if item is not None and item.data(Qt.UserRole) == book_id:
            page.meta_table.cellWidget(row, 0).setChecked(checked)
            return
    raise AssertionError(f"标签/平台表未找到 {book_id}")


def test_meta_read_readonly_and_renders(env):
    db, paths, identify, _, page = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    page.meta_read_btn.click()
    assert page.tag_count() == 1
    assert page.platform_count() == 1
    assert page.meta_table.rowCount() == 1
    # 只读：库内未改
    assert _row(db, B1).tags == "" and _row(db, B1).source_platform == ""


def test_meta_changed_preview_then_apply_persisted(env):
    db, paths, identify, _, page = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    page.meta_read_btn.click()
    _check_meta(page, B1)
    page.meta_preview_btn.click()
    page.meta_apply_btn.click()

    row = _row(db, B1)
    names = {t["t"] for t in tags_mod.parse_tags(row.tags)}
    assert names == {"古代", "甜文", "1V1"}
    assert row.source_platform == "长佩"
    # 页面重读后保持
    page.refresh()
    row = _row(db, B1)
    assert {t["t"] for t in tags_mod.parse_tags(row.tags)} == names
    assert row.source_platform == "长佩"


def test_meta_protected_skip_without_override(env):
    db, paths, identify, _, page = env
    old_tags = tags_mod.serialize_tags([{"g": "题材", "t": "旧标签"}])
    _seed(db, paths, book_id=B2, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲", tags=old_tags, source_platform="海棠")
    page.meta_read_btn.click()
    assert page.tag_count() == 1 and page.platform_count() == 1
    _check_meta(page, B2)
    # 未勾选覆盖
    page.meta_override_check.setChecked(False)
    page.meta_preview_btn.click()
    page.meta_apply_btn.click()
    row = _row(db, B2)
    assert row.tags == old_tags
    assert row.source_platform == "海棠"

    # 勾选覆盖后回填成功
    page.meta_read_btn.click()
    _check_meta(page, B2)
    page.meta_override_check.setChecked(True)
    page.meta_preview_btn.click()
    page.meta_apply_btn.click()
    row = _row(db, B2)
    assert row.source_platform == "长佩"
    assert {t["t"] for t in tags_mod.parse_tags(row.tags)} == {"古代", "甜文", "1V1"}


def test_meta_apply_without_preview_denied(env):
    db, paths, identify, writer, page = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    page.meta_read_btn.click()
    _check_meta(page, B1)
    page.meta_apply_btn.click()  # 未先预览
    row = _row(db, B1)
    assert row.tags == "" and row.source_platform == ""
    assert writer.list_records(B1) == []
    assert "预览" in page.notice.text()
