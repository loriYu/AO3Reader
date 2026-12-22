"""C-2 R2：归档探针诊断信息隐私脱敏回归（offscreen，隔离库）。

口径：
- 隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与真实云盘；
- 只验证最终 UI 展示字符串：隐私开启时归档探针的路径、指纹、备注、异常诊断
  均不得泄露绝对路径或文件名；隐私关闭时保留原始诊断便于排查；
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
from ncm2.library.models import (  # noqa: E402
    ArchiveEntryView,
    ArchiveProbeResult,
    OBS_HASH_MISMATCH,
    OBS_INACCESSIBLE,
    OBS_MISSING,
    OBS_PATH_INVALID,
)
from ncm2.ui.main_window import MainWindow  # noqa: E402


PLAIN_NAME = "北岸来信.txt"
PLAIN_TAIL = "UI 隐私回归用正文内容。" * 30

# 伪造的诊断 / 路径串：覆盖 Linux 绝对路径与 Windows 盘符路径两类形态。
LINUX_PATH = "/home/user/Doubao/chats/38457041479142402/Archive/v2.zip"
WIN_PATH = r"C:\Users\123\AppData\Local\Temp\ncm2-win-check\Archive\v3.zip"
LINUX_DIR = "/home/user/Doubao/chats/38457041479142402"
WIN_DIR = r"C:\Users\123\AppData\Local\Temp\ncm2-win-check"


@pytest.fixture(scope="session")
def qapp():
    yield QApplication.instance() or QApplication([])


def _entry(entry_id, book_id, version_no, path, sha, size, status, note=""):
    return ArchiveEntryView(
        entry_id=entry_id, book_id=book_id, version_id="", version_no=version_no,
        archive_path=path, source_sha256=sha, archive_sha256=sha, size=size,
        kind=orm.ARCHIVE_KIND_INITIAL, status=status, parent_entry_id="",
        task_id=None, note=note, created_at=datetime.now(),
    )


def _probe_results(book_id: str) -> list[ArchiveProbeResult]:
    sha = "d" * 64
    return [
        ArchiveProbeResult(
            entry=_entry("r2-1", book_id, 1, LINUX_PATH, sha, 1200,
                         orm.ARCHIVE_STATUS_VERIFIED, note="备注含 Linux 路径 " + LINUX_DIR),
            observed=OBS_MISSING, recorded_status=orm.ARCHIVE_STATUS_VERIFIED,
            conflict=True, detail="归档副本缺失", actual_size=None, actual_sha256=None,
        ),
        ArchiveProbeResult(
            entry=_entry("r2-2", book_id, 2, LINUX_PATH, sha, 1300,
                         orm.ARCHIVE_STATUS_PENDING),
            observed=OBS_PATH_INVALID, recorded_status=orm.ARCHIVE_STATUS_PENDING,
            conflict=False, detail=f"路径复核拒绝: {LINUX_PATH}",
            actual_size=None, actual_sha256=None,
        ),
        ArchiveProbeResult(
            entry=_entry("r2-3", book_id, 3, WIN_PATH, sha, 1400,
                         orm.ARCHIVE_STATUS_MISMATCH),
            observed=OBS_INACCESSIBLE, recorded_status=orm.ARCHIVE_STATUS_MISMATCH,
            conflict=False, detail=f"读取文件状态失败: {WIN_PATH}",
            actual_size=None, actual_sha256=None,
        ),
        ArchiveProbeResult(
            entry=_entry("r2-4", book_id, 4, WIN_PATH, sha, 1500,
                         orm.ARCHIVE_STATUS_MISSING, note="备注含 Windows 路径 " + WIN_DIR),
            observed=OBS_HASH_MISMATCH, recorded_status=orm.ARCHIVE_STATUS_MISSING,
            conflict=True, detail=f"副本哈希读取失败: {LINUX_PATH}",
            actual_size=1500, actual_sha256="e" * 64,
        ),
    ]


class StubProbe:
    def __init__(self, results: list[ArchiveProbeResult]) -> None:
        self._results = results

    def probe_entries(self, book_id: str) -> list[ArchiveProbeResult]:
        return list(self._results)


def _build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    db = ctx.attach_database()
    paths = ctx.paths
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    svc = IngestService(db, guard, paths, hash_service=HashService())

    lib = paths.library / PLAIN_NAME
    lib.parent.mkdir(parents=True, exist_ok=True)
    lib.write_text(PLAIN_TAIL + "v1", encoding="utf-8")
    book_id = svc.import_paths([str(paths.library)]).items[0].book_id

    reader = LibraryReader(db)
    task_reader = TaskReader(db)
    history = HistoryReader(db)
    probe = StubProbe(_probe_results(book_id))
    window = MainWindow(reader, task_reader, history_reader=history,
                        archive_probe=probe)
    return ctx, db, svc, paths, book_id, window


def _open_archives(window, book_id: str) -> list[str]:
    window._open_detail(book_id)
    page = window.detail_page
    return [page.archive_list.item(i).text() for i in range(page.archive_list.count())]


# ---- 1. 隐私关闭：诊断原文（含路径）正常保留 ----

def test_privacy_off_keeps_diagnostic(qapp, tmp_path, monkeypatch):
    ctx, db, svc, paths, book_id, window = _build(tmp_path, monkeypatch)
    try:
        window.set_privacy_mode(False)
        archives = _open_archives(window, book_id)
        joined = " ".join(archives)
        # 关闭时保留原始诊断与路径，便于排查。
        assert LINUX_PATH in joined
        assert WIN_PATH in joined
        assert "路径复核拒绝" in joined
        assert "读取文件状态失败" in joined
    finally:
        ctx.close()


# ---- 2. 隐私开启：Linux 绝对路径不得出现 ----

def test_privacy_on_hides_linux_path(qapp, tmp_path, monkeypatch):
    ctx, db, svc, paths, book_id, window = _build(tmp_path, monkeypatch)
    try:
        window.set_privacy_mode(True)
        archives = _open_archives(window, book_id)
        joined = " ".join(archives)
        assert LINUX_PATH not in joined
        assert LINUX_DIR not in joined
        assert "d" * 64 not in joined
    finally:
        ctx.close()


# ---- 3. 隐私开启：Windows 盘符路径不得出现 ----

def test_privacy_on_hides_windows_drive_path(qapp, tmp_path, monkeypatch):
    ctx, db, svc, paths, book_id, window = _build(tmp_path, monkeypatch)
    try:
        window.set_privacy_mode(True)
        archives = _open_archives(window, book_id)
        joined = " ".join(archives)
        assert WIN_PATH not in joined
        assert WIN_DIR not in joined
    finally:
        ctx.close()


# ---- 4. 路径越界错误详情不得泄漏绝对路径 ----

def test_privacy_on_path_invalid_detail_no_path(qapp, tmp_path, monkeypatch):
    ctx, db, svc, paths, book_id, window = _build(tmp_path, monkeypatch)
    try:
        window.set_privacy_mode(True)
        archives = _open_archives(window, book_id)
        joined = " ".join(archives)
        # 越界观察态标签保留，但其诊断详情不含路径。
        assert "路径异常" in joined
        assert LINUX_PATH not in joined
    finally:
        ctx.close()


# ---- 5. 不可访问 / 哈希读取异常不得泄漏文件路径 ----

def test_privacy_on_inaccessible_hash_detail_no_path(qapp, tmp_path, monkeypatch):
    ctx, db, svc, paths, book_id, window = _build(tmp_path, monkeypatch)
    try:
        window.set_privacy_mode(True)
        archives = _open_archives(window, book_id)
        joined = " ".join(archives)
        assert "无法检查" in joined
        assert "哈希不一致" in joined
        assert WIN_PATH not in joined
        assert LINUX_PATH not in joined
    finally:
        ctx.close()


# ---- 6. 隐私开关切换后，已打开的详情页重新脱敏 ----

def test_privacy_toggle_re_masks_open_detail(qapp, tmp_path, monkeypatch):
    ctx, db, svc, paths, book_id, window = _build(tmp_path, monkeypatch)
    try:
        # 先关闭隐私打开详情（此时路径可见）。
        window.set_privacy_mode(False)
        before = " ".join(_open_archives(window, book_id))
        assert LINUX_PATH in before

        # 切换到隐私开启：已打开详情页必须重新脱敏，不再保留路径。
        window.set_privacy_mode(True)
        after = " ".join(_open_archives(window, book_id))
        assert LINUX_PATH not in after
        assert WIN_PATH not in after
    finally:
        ctx.close()


# ---- 7. 路径 / 指纹 / 文件名 / 异常详情全部符合 D6-D 规则 ----

def test_privacy_hides_path_fingerprint_name_detail(qapp, tmp_path, monkeypatch):
    ctx, db, svc, paths, book_id, window = _build(tmp_path, monkeypatch)
    try:
        window.set_privacy_mode(True)
        archives = _open_archives(window, book_id)
        joined = " ".join(archives)
        # 明文文件名 / 路径 / 指纹不得出现。
        assert PLAIN_NAME not in joined
        assert LINUX_PATH not in joined
        assert WIN_PATH not in joined
        assert "d" * 64 not in joined
        # 占位表达出现。
        assert "路径隐藏" in joined
        assert "指纹隐藏" in joined
        assert "操作未能完成，请稍后重试" in joined
    finally:
        ctx.close()


# ---- 8. 观察态 / 记录态 / 冲突展示不回归 ----

def test_probe_statuses_not_regressed(qapp, tmp_path, monkeypatch):
    ctx, db, svc, paths, book_id, window = _build(tmp_path, monkeypatch)
    try:
        window.set_privacy_mode(False)
        archives = _open_archives(window, book_id)
        joined = " ".join(archives)
        # 记录态 / 观察态 / 冲突标记仍正确展示。
        assert "记录:已核验" in joined
        assert "检查:副本缺失" in joined
        assert "记录与实际冲突" in joined
        assert "检查:路径异常" in joined
        assert "检查:无法检查" in joined
        assert "检查:哈希不一致" in joined
    finally:
        ctx.close()
