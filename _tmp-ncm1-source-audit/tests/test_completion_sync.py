"""改完结串联：本地改库 → 云端归类（仅本次书）→ 归档刷新；日期范围解析。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from novelcloud.ui.pages import (  # noqa: E402
    _CompletionSyncWorker,
    LibraryPage,
)

app = QApplication.instance() or QApplication([])


class _FakeLib:
    def __init__(self, ids):
        self.ids = list(ids)
        self.changed: dict[str, str] = {}

    def set_completion(self, book_id: str, completion: str) -> bool:
        self.changed[book_id] = completion
        return True


class _FakeUpload:
    def __init__(self):
        self.calls: list[object] = []

    def reclassify_cloud(self, book_ids=None, progress=None, should_stop=None):
        self.calls.append(book_ids)
        return {"moved": ["x"], "skipped": 2, "failed": [], "total": 1, "unchanged": 0}


class _FakeArchive:
    def __init__(self):
        self.called = False

    def refresh_entries(self, progress=None, dry_run=True):
        self.called = True
        if progress:
            progress(50, "核对 某书")
        return {"replaced": 3, "changed": 3, "total": 10}


class _FakeCtx:
    def __init__(self, ids):
        self.library = _FakeLib(ids)
        self.upload = _FakeUpload()
        self.archive = _FakeArchive()


def _run(worker: _CompletionSyncWorker):
    box: dict = {}
    worker.finished_with.connect(lambda ok, msg, result: box.update(
        {"ok": ok, "msg": msg, "result": result}))
    worker.run()
    return box


def test_sync_worker_runs_all_three_steps_in_order():
    ids = ["b1", "b2", "b3"]
    ctx = _FakeCtx(ids)
    worker = _CompletionSyncWorker(ctx, ids, "已完结")
    box = _run(worker)

    assert box["ok"] is True
    result = box["result"]
    assert result["done"] == 3 and result["failed"] == 0
    assert all(ctx.library.changed[b] == "已完结" for b in ids)
    # 云端归类只传本次改的书
    assert ctx.upload.calls == [ids]
    assert ctx.archive.called is True
    assert result["reclassify"]["skipped"] == 2
    assert result["archive"]["replaced"] == 3


def test_sync_worker_stop_before_cloud_and_archive():
    ids = ["b1", "b2"]
    ctx = _FakeCtx(ids)
    worker = _CompletionSyncWorker(ctx, ids, "已完结")
    worker.request_stop()
    box = _run(worker)

    assert box["ok"] is True
    assert box["msg"] == "已取消"
    # 第一步在首个检查点即停下，云端/归档都不跑
    assert ctx.upload.calls == []
    assert ctx.archive.called is False


def test_date_range_parser():
    parse = LibraryPage._parse_date_range
    assert parse("2026-12-11 - 2026-12-12") == {
        "op": "range", "min": "2026-12-11", "max": "2026-12-12"}
    assert parse("2026/12/11 - 2026/12/12") == {
        "op": "range", "min": "2026-12-11", "max": "2026-12-12"}
    assert parse(">=2026-12-11") == {"op": "range", "min": "2026-12-11"}
    assert parse("<=2026-12-12") == {"op": "range", "max": "2026-12-12"}
    assert parse("2026-12-11") == {"op": "range", "min": "2026-12-11", "max": "2026-12-11"}
    assert parse("2026-12-12 - 2026-12-11") is None  # 起晚于止
    assert parse("坏格式") is None
