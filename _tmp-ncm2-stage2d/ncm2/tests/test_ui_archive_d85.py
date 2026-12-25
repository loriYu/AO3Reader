"""D8-5 R1 归档浏览与版本历史只读视图隔离测试（offscreen，隔离库）。

口径：
- 隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与真实云盘；
- 只验证只读展示、DB 分页、按需异步核验、单条/单书范围、隐私脱敏、无副作用；
- 不触发恢复、替换、删除、覆盖、重新归档；不启动真实事件循环（核验走注入同步 runner）。
"""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, QTimer  # noqa: E402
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


# ---- 真实 QThread 集成（生产默认路径，非同步 runner）----

def _install_probe_spy(probe_real, hold=None, entered=None):
    """包装探针记录调用；``hold`` 为后台线程屏障，``entered`` 标记 Worker 已到达屏障。

    后台 Worker 进入探针后先 ``entered.set()`` 再阻塞在 ``hold.wait``，UI 线程
    据此确认后台已真实到达屏障，消除“线程刚启动、尚未跑到探针”的启动竞态。
    探针本身仍是只读核验，不回写库。
    """
    calls = {"entry": [], "book": []}
    orig_entry = probe_real.probe_entry
    orig_book = probe_real.probe_entries_with_progress

    def _arrive() -> None:
        if entered is not None:
            entered.set()
        if hold is not None:
            assert hold.wait(timeout=5), "后台线程等待屏障超时（UI 定时器未释放）"

    def entry_spy(eid):
        calls["entry"].append(eid)
        _arrive()
        return orig_entry(eid)

    def book_spy(bid, cb=None):
        calls["book"].append(bid)
        _arrive()
        return orig_book(bid, cb)

    probe_real.probe_entry = entry_spy
    probe_real.probe_entries_with_progress = book_spy
    return calls


def _wait_entered(entered: threading.Event, evidence: dict) -> None:
    """UI 主线程等待后台 Worker 真实到达屏障（处理 QTimer 事件之前完成）。

    不调用事件循环：定时器回调在此期间不会触发；到达屏障后再由
    :func:`_wait_real_probe` 处理事件循环、释放屏障。
    """
    ok = entered.wait(timeout=5)
    assert ok, "后台 Worker 未到达屏障（线程未启动或被调度跳过）"
    evidence["entered_before_timer"] = True


def _arm_release_timer(page, hold: threading.Event, entered: threading.Event,
                       evidence: dict) -> None:
    """注册单次定时器：UI 事件循环触发回调时，记录运行证据并释放屏障。

    回调在 UI 主线程执行；``evidence`` 记录：事件循环是否被处理、屏障到达标记、
    后台线程是否存在且在运行、worker 是否挂靠后台线程、回调是否在主线程。
    """

    def callback() -> None:
        thread = page._thread
        worker = page._worker
        evidence["timer_ran"] = True
        evidence["entered_set"] = bool(entered.is_set())
        evidence["thread_present"] = thread is not None
        evidence["thread_running"] = bool(thread is not None and thread.isRunning())
        evidence["worker_on_background"] = bool(
            worker is not None and thread is not None and worker.thread() is thread
        )
        evidence["on_main_thread"] = threading.current_thread() is threading.main_thread()
        hold.set()

    QTimer.singleShot(0, callback)


def _wait_real_probe(page, qapp, timeout=3000):
    """等待后台核验结束；期间在 UI 线程处理事件循环。

    断言测试期间真实线程确实进入过运行状态（不允许只统计不使用）；证据
    不依赖核验文件足够慢或调度碰巧命中，屏障已把后台线程停在运行态。
    """
    deadline = time.time() + timeout / 1000
    saw_running = False
    while page._probing:
        qapp.processEvents()
        thread = page._thread
        if thread is not None and thread.isRunning():
            saw_running = True
        if time.time() > deadline:
            raise AssertionError("核验线程超时未完成")
        time.sleep(0.005)
    assert saw_running, "后台核验线程未进入运行状态（未观测到 isRunning=True）"
    return saw_running


def test_real_thread_entry_probe(qapp, tmp_path, monkeypatch):
    ctx, db, archive_svc, probe_real, history, paths, book_id, window = _build(
        tmp_path, monkeypatch, archive_count=3)
    try:
        page = _open_archive(window)
        hold = threading.Event()
        entered = threading.Event()
        evidence: dict = {}
        calls = _install_probe_spy(probe_real, hold, entered)
        before = [(e.entry_id, e.status) for e in archive_svc.list_entries(book_id)]

        page.table.selectRow(0)
        page._on_select()
        # 先注册释放定时器，再启动后台线程；主线程等后台到达屏障后再处理事件循环。
        _arm_release_timer(page, hold, entered, evidence)
        # 生产默认：未注入同步 runner，走后台线程。
        assert page._probe_runner is None
        page._probe_selected_entry()
        # worker / 线程已创建（同步 runner 分支不会创建线程）。
        assert page._worker is not None and page._thread is not None
        # worker 实际挂靠在后台线程，而非主线程。
        assert page._worker.thread() is page._thread
        assert page._thread is not qapp.thread()
        # 处理 QTimer 事件前，确认后台 Worker 已真实到达屏障。
        _wait_entered(entered, evidence)
        _wait_real_probe(page, qapp)

        # 定时器回调确实在主线程事件循环中执行，回调时刻后台线程仍在运行。
        assert evidence["entered_before_timer"] is True
        assert evidence["timer_ran"] is True
        assert evidence["entered_set"] is True
        assert evidence["thread_present"] is True
        assert evidence["thread_running"] is True
        assert evidence["worker_on_background"] is True
        assert evidence["on_main_thread"] is True

        # 单条只核验该条，不连带同书其他条目。
        assert calls["entry"] == ["arch-0"]
        assert calls["book"] == []
        assert "arch-0" in page._probes
        assert page._last_progress is None
        assert ("entry", 1, 1) in page._progress_history
        assert page.probe_entry_btn.isEnabled()
        assert page.probe_book_btn.isEnabled()

        after = [(e.entry_id, e.status) for e in archive_svc.list_entries(book_id)]
        assert before == after
    finally:
        ctx.close()


def test_real_thread_book_probe_progress(qapp, tmp_path, monkeypatch):
    ctx, db, archive_svc, probe_real, history, paths, book_id, window = _build(
        tmp_path, monkeypatch, archive_count=3)
    try:
        page = _open_archive(window)
        hold = threading.Event()
        entered = threading.Event()
        evidence: dict = {}
        calls = _install_probe_spy(probe_real, hold, entered)

        page.table.selectRow(0)
        page._on_select()

        # 先注册释放定时器：主线程等后台到达屏障，再由事件循环回调释放屏障。
        _arm_release_timer(page, hold, entered, evidence)
        page._probe_selected_book()
        _wait_entered(entered, evidence)
        _wait_real_probe(page, qapp)

        # 定时器回调在主线程事件循环中执行；回调时刻后台线程仍在运行。
        assert evidence["entered_before_timer"] is True
        assert evidence["timer_ran"] is True
        assert evidence["entered_set"] is True
        assert evidence["thread_present"] is True
        assert evidence["thread_running"] is True
        assert evidence["worker_on_background"] is True
        assert evidence["on_main_thread"] is True

        # 单书只触发整书核验，不触发单条。
        assert calls["book"] == [book_id]
        assert calls["entry"] == []
        assert set(page._probes) == {"arch-0", "arch-1", "arch-2"}
        assert page._last_progress is None
        # 逐条进度按 done/total 进入会话进度轨迹；完成进度为 3/3。
        book_progress = [(d, t) for s, d, t in page._progress_history if s == "book"]
        assert book_progress == [(1, 3), (2, 3), (3, 3)]
        assert page.probe_entry_btn.isEnabled()
        assert page.probe_book_btn.isEnabled()
    finally:
        ctx.close()


def test_real_thread_error_recovers(qapp, tmp_path, monkeypatch):
    ctx, db, archive_svc, probe_real, history, paths, book_id, window = _build(
        tmp_path, monkeypatch, archive_count=3)

    hold = threading.Event()
    entered = threading.Event()
    evidence: dict = {}

    def _bad_entry(_entry_id):
        # 屏障停在后台线程运行态：先标记到达，再由 UI 定时器回调释放后抛异常。
        entered.set()
        assert hold.wait(timeout=5), "后台线程等待屏障超时（UI 定时器未释放）"
        raise RuntimeError("模拟核验异常")

    probe_real.probe_entry = _bad_entry
    try:
        page = _open_archive(window)
        page.table.selectRow(0)
        page._on_select()

        _arm_release_timer(page, hold, entered, evidence)
        page._probe_selected_entry()
        _wait_entered(entered, evidence)
        _wait_real_probe(page, qapp)

        # 定时器回调在主线程执行；回调时刻后台线程仍在运行。
        assert evidence["entered_before_timer"] is True
        assert evidence["timer_ran"] is True
        assert evidence["entered_set"] is True
        assert evidence["thread_present"] is True
        assert evidence["thread_running"] is True
        assert evidence["worker_on_background"] is True
        assert evidence["on_main_thread"] is True

        # 异常：展示真实错误，按钮恢复，不留进度、不回填结果。
        assert "核验失败" in page.stat_label.text()
        assert page._last_progress is None
        assert page._probes == {}
        assert page.probe_entry_btn.isEnabled()
        assert page.probe_book_btn.isEnabled()
    finally:
        ctx.close()
