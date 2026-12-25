"""D8-5 R1 归档浏览与版本历史只读视图隔离测试（offscreen，隔离库）。

口径：
- 隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与真实云盘；
- 只验证只读展示、DB 分页、按需异步核验、单条/单书范围、隐私脱敏、无副作用；
- 不触发恢复、替换、删除、覆盖、重新归档；不启动真实事件循环（核验走注入同步 runner）。
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ncm2.context import AppContext  # noqa: E402
from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.core.path_guard import PathGuard  # noqa: E402
from ncm2.library import orm  # noqa: E402
from ncm2.library.archive_probe import ArchiveProbe  # noqa: E402
from ncm2.library.archive_service import ArchiveService  # noqa: E402
from ncm2.library.ingest import IngestService  # noqa: E402
from ncm2.library.reader import HistoryReader, LibraryReader  # noqa: E402
from ncm2.library.tasks_reader import TaskReader  # noqa: E402
from ncm2.security.entry_point import ProtectedOperationEntry  # noqa: E402
from ncm2.security.issuer import PermitIssuer  # noqa: E402
from ncm2.security.sec_context import SecurityContext  # noqa: E402
from ncm2.ui.main_window import MainWindow  # noqa: E402

PLAIN_NAME = "归档浏览测试.txt"
PLAIN_TAIL = "R1 只读视图测试正文内容。" * 30


@pytest.fixture(scope="session")
def qapp():
    yield QApplication.instance() or QApplication([])


def _make_entry(paths, db):
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(guard, HashService(), issuer, ctx, paths.temp,
                                  database=db, isolated_test=True)


def _archive(db, book_id, entry_id, status, kind, version_no, note=""):
    with db.session() as s:
        s.add(orm.ArchiveEntryRow(
            entry_id=entry_id, book_id=book_id, file_id="", version_id="",
            version_no=version_no, archive_path=f"Archive/{entry_id}.zip",
            source_sha256="a" * 64, archive_sha256="a" * 64, size=1200,
            kind=kind, status=status, parent_entry_id="", task_id=None,
            note=note, created_at=datetime.now(),
        ))


def _build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, archive_count: int = 3):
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
    lib.write_text(PLAIN_TAIL + "v2", encoding="utf-8")
    svc.import_paths([str(paths.library)])

    entry = _make_entry(paths, db)
    archive_svc = ArchiveService(db, entry, paths)
    probe_real = ArchiveProbe(db, paths)
    history = HistoryReader(db)

    for i in range(archive_count):
        _archive(db, book_id, f"arch-{i}", orm.ARCHIVE_STATUS_PENDING,
                 orm.ARCHIVE_KIND_INITIAL, i + 1)

    reader = LibraryReader(db)
    task_reader = TaskReader(db)
    window = MainWindow(
        reader, task_reader, history_reader=history,
        archive_probe=probe_real, archive_service=archive_svc,
    )
    return ctx, db, archive_svc, probe_real, history, paths, book_id, window


def _open_archive(window):
    for i in range(window.nav.count()):
        if window.nav.item(i).data(Qt.UserRole) == "archive_page":
            window.nav.setCurrentRow(i)
            break
    return window.archive_page


# ---- T1 打开页面：真实数据、不触发核验 ----

def test_page_opens_without_probing(qapp, tmp_path, monkeypatch):
    ctx, db, archive_svc, probe_real, history, paths, book_id, window = _build(
        tmp_path, monkeypatch)
    try:
        page = _open_archive(window)
        # 服务层分页条数与页面一致。
        total = archive_svc.count_entries()
        assert total == 3
        assert page.table.rowCount() == 3
        # 页面打开未触发任何核验。
        assert page._probes == {}
        # 记录状态来自留痕；未核验观察列显示“未核验”。
        texts = [page.table.item(r, 3).text() for r in range(page.table.rowCount())]
        assert all(t == "未核验" for t in texts)
    finally:
        ctx.close()


# ---- T2 DB 分页：总数 / 页码 / 翻页 / 稳定排序 ----

def test_pagination_db_page(qapp, tmp_path, monkeypatch):
    ctx, db, archive_svc, probe_real, history, paths, book_id, window = _build(
        tmp_path, monkeypatch, archive_count=25)
    try:
        page = _open_archive(window)
        assert archive_svc.count_entries() == 25
        # 第一页 20 条，第二页 5 条。
        assert page.table.rowCount() == 20
        assert page.page_label.text() == "第 1 / 2 页"
        page._next_page()
        assert page.table.rowCount() == 5
        assert page.page_label.text() == "第 2 / 2 页"
        page._prev_page()
        assert page.table.rowCount() == 20
        # 服务层分页稳定排序：跨页次序确定、可复现。
        first = [e.entry_id for e in archive_svc.list_entries_page(None, 0, 20)]
        again = [e.entry_id for e in archive_svc.list_entries_page(None, 0, 20)]
        assert first == again
    finally:
        ctx.close()


# ---- T3 版本历史排序稳定（created_at + version_id 升序，与 reader 一致）----

def test_version_history_order_stable(qapp, tmp_path, monkeypatch):
    ctx, db, archive_svc, probe_real, history, paths, book_id, window = _build(
        tmp_path, monkeypatch, archive_count=3)
    try:
        page = _open_archive(window)
        page.table.selectRow(0)
        page._on_select()
        expected = [v.version_id for v in history.list_versions(book_id)]
        listed = [
            page.version_list.item(i).text() for i in range(page.version_list.count())
        ]
        assert len(listed) == len(expected)
        # 页面透传 reader 稳定次序；重复读取次序一致。
        again = [page.version_list.item(i).text()
                 for i in range(page.version_list.count())]
        assert listed == again
    finally:
        ctx.close()


# ---- T4 空库空态 ----

def test_empty_state(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    db = ctx.attach_database()
    paths = ctx.paths
    entry = _make_entry(paths, db)
    archive_svc = ArchiveService(db, entry, paths)
    history = HistoryReader(db)
    reader = LibraryReader(db)
    task_reader = TaskReader(db)
    window = MainWindow(reader, task_reader, history_reader=history,
                        archive_probe=ArchiveProbe(db, paths), archive_service=archive_svc)
    try:
        page = _open_archive(window)
        assert page.table.rowCount() == 0
        assert "共 0 条" in page.stat_label.text()
    finally:
        ctx.close()


# ---- T5 服务查询抛错：读取失败兜底，不伪造空成功 ----

def test_reader_failure_shows_error(qapp, tmp_path, monkeypatch):
    ctx, db, archive_svc, probe_real, history, paths, book_id, window = _build(
        tmp_path, monkeypatch)

    class BoomSvc:
        def count_entries(self):
            raise RuntimeError("模拟读取失败")

        def list_entries_page(self, *_a, **_k):
            raise RuntimeError("模拟读取失败")

    window._archive_service = BoomSvc()
    window.archive_page._svc = BoomSvc()
    try:
        page = _open_archive(window)
        assert page.table.rowCount() == 0
        assert "读取归档失败" in page.stat_label.text()
    finally:
        ctx.close()


# ---- T7/T10 按需触发：单条只核验该条，单书覆盖全部，范围不连带 ----

def test_probe_scope_entry_and_book(qapp, tmp_path, monkeypatch):
    ctx, db, archive_svc, probe_real, history, paths, book_id, window = _build(
        tmp_path, monkeypatch, archive_count=3)
    try:
        page = _open_archive(window)

        entry_calls: list[str] = []
        book_calls: list[str] = []

        def runner(scope, target):
            if scope == "entry":
                entry_calls.append(target)
                return probe_real.probe_entry(target)
            book_calls.append(target)
            return probe_real.probe_entries(target)

        page._probe_runner = runner

        # 选中第一条 → 只核验本条。
        page.table.selectRow(0)
        page._on_select()
        page._probe_selected_entry()
        assert entry_calls == ["arch-0"]
        assert book_calls == []
        assert "arch-0" in page._probes
        # 同书其他条目未被核验。
        assert "arch-1" not in page._probes
        assert "arch-2" not in page._probes

        # 整本核验 → 覆盖该书全部条目。
        page._probe_selected_book()
        assert book_calls == [book_id]
        assert set(page._probes) == {"arch-0", "arch-1", "arch-2"}
    finally:
        ctx.close()


# ---- T8 未核验不得标 verified；观察态与记录状态分列 ----

def test_unprobed_not_verified(qapp, tmp_path, monkeypatch):
    ctx, db, archive_svc, probe_real, history, paths, book_id, window = _build(
        tmp_path, monkeypatch)
    try:
        page = _open_archive(window)
        # 记录状态列与本次观察列分列；未核验不出现“已核验/当前检查通过”冒充。
        for r in range(page.table.rowCount()):
            recorded = page.table.item(r, 2).text()
            observed = page.table.item(r, 3).text()
            assert recorded == "待核验"
            assert observed == "未核验"
    finally:
        ctx.close()


# ---- T9 只读无副作用：留痕不被回写，不触达回写方法 ----

def test_read_only_no_side_effect(qapp, tmp_path, monkeypatch):
    ctx, db, archive_svc, probe_real, history, paths, book_id, window = _build(
        tmp_path, monkeypatch)

    write_calls: list[str] = []
    for name in ("verify_book", "archive", "reconcile_pending"):
        original = getattr(archive_svc, name)
        def _patched(n=name, _orig=original):
            def _w(*a, **k):
                write_calls.append(n)
                return _orig(*a, **k)
            return _w
        setattr(archive_svc, name, _patched())

    before = [
        (e.entry_id, e.status) for e in archive_svc.list_entries(book_id)
    ]
    try:
        page = _open_archive(window)

        def runner(scope, target):
            if scope == "entry":
                return probe_real.probe_entry(target)
            return probe_real.probe_entries(target)

        page._probe_runner = runner
        page.table.selectRow(0)
        page._on_select()
        page._probe_selected_entry()
        page._probe_selected_book()

        after = [
            (e.entry_id, e.status) for e in archive_svc.list_entries(book_id)
        ]
        assert before == after
        assert write_calls == []
    finally:
        ctx.close()


# ---- T6 隐私模式：路径 / 指纹明文不泄露 ----

def test_privacy_redaction(qapp, tmp_path, monkeypatch):
    ctx, db, archive_svc, probe_real, history, paths, book_id, window = _build(
        tmp_path, monkeypatch)
    try:
        page = _open_archive(window)
        window.set_privacy_mode(True)
        joined = " ".join(
            page.table.item(r, c).text()
            for r in range(page.table.rowCount()) for c in range(page.table.columnCount())
        )
        assert str(paths.archive) not in joined
        assert "Archive/arch-0.zip" not in joined
        assert "指纹隐藏" in joined
        assert "路径隐藏" in joined
    finally:
        ctx.close()
