"""C-2 详情页版本历史 / 归档副本只读展示 UI 测试（offscreen，隔离库）。

口径：
- 隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与真实云盘；
- 只验证只读展示：版本链 / 父子 / 关系标签 / 归档异常状态 / 隐私脱敏 / 失败兜底；
- 不触发恢复、替换、删除、覆盖或重新归档；不启动真实事件循环。
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pytest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ncm2.context import AppContext  # noqa: E402
from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.core.path_guard import PathGuard  # noqa: E402
from ncm2.library import orm  # noqa: E402
from ncm2.library.ingest import IngestService  # noqa: E402
from ncm2.library.reader import HistoryReader, LibraryReader  # noqa: E402
from ncm2.library.tasks_reader import TaskReader  # noqa: E402
from ncm2.ui.main_window import MainWindow  # noqa: E402


PLAIN_NAME = "北岸来信.txt"
PLAIN_TAIL = "UI 展示用正文内容。" * 30


@pytest.fixture(scope="session")
def qapp():
    yield QApplication.instance() or QApplication([])


def _build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, with_history: bool = True):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    db = ctx.attach_database()
    paths = ctx.paths
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    svc = IngestService(db, guard, paths, hash_service=HashService())

    lib = paths.library / PLAIN_NAME
    lib.parent.mkdir(parents=True, exist_ok=True)
    lib.write_text(PLAIN_TAIL + "v1", encoding="utf-8")
    report = svc.import_paths([str(paths.library)])
    book_id = report.items[0].book_id

    # 第二次同路径变化（经真实入库链路）。
    lib.write_text(PLAIN_TAIL + "v2", encoding="utf-8")
    svc.import_paths([str(paths.library)])

    # 归档条目：已核验 / 缺失 / 校验不一致。
    _archive(db, book_id, orm.ARCHIVE_STATUS_VERIFIED, orm.ARCHIVE_KIND_INITIAL,
             "Archive/v1.zip", "a" * 64, 1200, 1)
    _archive(db, book_id, orm.ARCHIVE_STATUS_MISSING, orm.ARCHIVE_KIND_CHANGED,
             "Archive/v2.zip", "b" * 64, 1300, 2, "副本已不在")
    _archive(db, book_id, orm.ARCHIVE_STATUS_MISMATCH, orm.ARCHIVE_KIND_DUPLICATE,
             "Archive/v3.zip", "c" * 64, 1400, 3)

    reader = LibraryReader(db)
    task_reader = TaskReader(db)
    history = HistoryReader(db) if with_history else None
    window = MainWindow(reader, task_reader, history_reader=history)
    return ctx, db, svc, paths, book_id, window


def _archive(db, book_id, status, kind, path, sha, size, version_no, note=""):
    with db.session() as s:
        s.add(orm.ArchiveEntryRow(
            entry_id=f"ui-{status}-{version_no}", book_id=book_id, file_id="",
            version_id="", version_no=version_no, archive_path=path,
            source_sha256=sha, archive_sha256=sha, size=size, kind=kind,
            status=status, parent_entry_id="", task_id=None, note=note,
            created_at=datetime.now(),
        ))


def _open(window, book_id):
    window._open_detail(book_id)
    page = window.detail_page
    versions = [page.version_list.item(i).text() for i in range(page.version_list.count())]
    archives = [page.archive_list.item(i).text() for i in range(page.archive_list.count())]
    return versions, archives


# ---- 1. 版本链与归档状态正常展示 ----

def test_history_and_archive_rendered(qapp, tmp_path, monkeypatch):
    ctx, db, svc, paths, book_id, window = _build(tmp_path, monkeypatch)
    try:
        versions, archives = _open(window, book_id)
        assert len(versions) == 2
        assert any("当前" in v for v in versions)
        assert any("历史" in v for v in versions)
        assert any("同路径变化" in v for v in versions)
        # 父子链：新版本行带父版本短码。
        assert any("父版本" in v for v in versions)

        assert len(archives) == 3
        joined = " ".join(archives)
        assert "已核验" in joined
        assert "副本缺失" in joined
        assert "校验不一致" in joined
        assert "共享副本" in joined
    finally:
        ctx.close()


# ---- 2. uncertain 标待确认，不显示为当前 ----

def test_uncertain_marked_pending_not_current(qapp, tmp_path, monkeypatch):
    ctx, db, svc, paths, book_id, window = _build(tmp_path, monkeypatch)
    try:
        data = (PLAIN_TAIL + "存疑").encode("utf-8")
        svc.register_version_uncertain(
            book_id, source_path=str(paths.library / PLAIN_NAME),
            sha=HashService.hash_bytes(data), size=len(data),
            original_name=PLAIN_NAME, note="身份尚未确认",
        )
        versions, _ = _open(window, book_id)
        uncertain = [v for v in versions if "待确认" in v]
        assert len(uncertain) == 1
        assert "当前" not in uncertain[0]
    finally:
        ctx.close()


# ---- 3. 隐私模式：路径 / 文件名 / 指纹明文不泄露 ----

def test_privacy_hides_path_name_fingerprint(qapp, tmp_path, monkeypatch):
    ctx, db, svc, paths, book_id, window = _build(tmp_path, monkeypatch)
    try:
        versions, archives = _open(window, book_id)
        plain_sha = HashService.hash_bytes((PLAIN_TAIL + "v1").encode("utf-8"))
        plain_short = plain_sha[:8]

        window.set_privacy_mode(True)
        versions, archives = _open(window, book_id)
        joined = " ".join(versions + archives)

        # 明文文件名 / 路径 / 指纹短码不得出现。
        assert PLAIN_NAME not in joined
        assert str(paths.library) not in joined
        assert "Archive/v1.zip" not in joined
        assert plain_short not in joined
        # 占位表达出现。
        assert "文件名隐藏" in joined
        assert "路径隐藏" in joined
        assert "指纹隐藏" in joined
    finally:
        ctx.close()


# ---- 4. 未接入只读历史：明确标注，不伪造空成功 ----

def test_history_unavailable_label(qapp, tmp_path, monkeypatch):
    ctx, db, svc, paths, book_id, window = _build(
        tmp_path, monkeypatch, with_history=False,
    )
    try:
        versions, archives = _open(window, book_id)
        assert versions == ["历史记录未接入"]
        assert archives == ["历史记录未接入"]
    finally:
        ctx.close()


# ---- 5. 读取失败：区块显示读取失败，不崩、不伪造空列表 ----

def test_reader_failure_shows_error(qapp, tmp_path, monkeypatch):
    ctx, db, svc, paths, book_id, window = _build(tmp_path, monkeypatch)

    class BoomReader:
        def list_versions(self, book_id):
            raise RuntimeError("模拟读取失败")

        def get_current_version(self, book_id):
            raise RuntimeError("模拟读取失败")

        def list_archive_entries(self, book_id):
            raise RuntimeError("模拟读取失败")

    window._history_reader = BoomReader()
    try:
        versions, archives = _open(window, book_id)
        assert versions == ["读取失败"]
        assert archives == ["读取失败"]
    finally:
        ctx.close()


# ---- 6. 日间 / 夜间主题切换不崩 ----

def test_theme_light_and_dark(qapp, tmp_path, monkeypatch):
    from ncm2.ui.theme import ThemeController
    ctx, db, svc, paths, book_id, window = _build(tmp_path, monkeypatch)
    try:
        theme = ThemeController(qapp)
        theme.apply("light")
        _open(window, book_id)
        theme.apply("dark")
        _open(window, book_id)
        assert window.detail_page.version_list.count() == 2
    finally:
        ctx.close()
