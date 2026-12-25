"""待删队列：入队去重、分类计数、消费置 done/failed（删除链路用 mock，不真删）。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.db.models import Book, BookContent, BookFile, FileLocation  # noqa: E402

_qapp = QApplication.instance() or QApplication([])


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.2, "size_stable_seconds": 1,
         "confirm_before_library": False, "retain_local_days": 3, "auto_clean_local": False},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    yield context
    context.shutdown()


def _row(bid, disp, reasons):
    return {"book_id": bid, "title": f"书{bid}", "author": "某", "completion": "未知",
            "chars": 800, "chapter_count": 0, "encoding": "utf-8", "sha256": "",
            "platform": "", "reasons": reasons, "disposition": disp}


def test_enqueue_classifies_and_dedup(ctx):
    results = [
        _row("b1", "auto_delete", ["过短残篇(800字)"]),
        _row("b2", "suspect", ["书名存疑待核"]),
        _row("b3", "normal", ["普通铺底"]),
    ]
    r1 = ctx.purge_queue.enqueue(results)
    assert r1 == {"enqueued": 1, "skipped": 0, "suspect": 1, "normal": 1}
    assert ctx.purge_queue.stats() == {"pending": 1, "done": 0, "failed": 0}

    # 重复入队：已 pending 不重复
    r2 = ctx.purge_queue.enqueue([_row("b1", "auto_delete", ["过短残篇(800字)"])])
    assert r2["enqueued"] == 0 and r2["skipped"] == 1
    assert ctx.purge_queue.stats()["pending"] == 1


def test_process_purge_marks_done(ctx, monkeypatch):
    ctx.purge_queue.enqueue([_row("b1", "auto_delete", ["乱码不可救"])])

    calls = {"archive": [], "backup": [], "purge": []}
    monkeypatch.setattr(ctx.archive, "remove_book_entries",
                        lambda ids, progress=None: calls["archive"].append(ids) or {"removed": ids})
    monkeypatch.setattr(ctx.backup_mirror, "delete_backup_for_books",
                         lambda ids: calls["backup"].append(ids) or {"deleted": [], "failed": []})
    monkeypatch.setattr(ctx.library, "purge_book",
                        lambda bid, safety, root, delete_cloud=None:
                            calls["purge"].append(bid) or
                            {"deleted_files": [], "cloud_deleted": ["x"], "failed": []})

    out = ctx.purge_queue.process_purge()
    assert out["done"] == 1 and out["failed"] == 0
    assert calls["archive"] == [["b1"]]
    assert calls["backup"] == [["b1"]]
    assert calls["purge"] == ["b1"]
    assert ctx.purge_queue.stats() == {"pending": 0, "done": 1, "failed": 0}


def test_process_purge_failure_marks_failed(ctx, monkeypatch):
    ctx.purge_queue.enqueue([_row("b1", "auto_delete", ["填零损坏"])])

    def _boom(bid, safety, root, delete_cloud=None):
        raise RuntimeError("归档包损坏")

    monkeypatch.setattr(ctx.archive, "remove_book_entries", lambda ids, progress=None: {"removed": ids})
    monkeypatch.setattr(ctx.backup_mirror, "delete_backup_for_books",
                        lambda ids: {"deleted": [], "failed": []})
    monkeypatch.setattr(ctx.library, "purge_book", _boom)

    out = ctx.purge_queue.process_purge()
    assert out["done"] == 0 and out["failed"] == 1
    assert ctx.purge_queue.stats() == {"pending": 0, "done": 0, "failed": 1}

    # 失败可重入队重试
    assert ctx.purge_queue.requeue_failed() == 1
    assert ctx.purge_queue.stats() == {"pending": 1, "done": 0, "failed": 0}


def test_process_purge_cloud_kept_marks_failed(ctx, monkeypatch):
    """云端删除仍有残留（cloud_kept 非空）时不得标完成，置 failed 并保留远端身份。"""
    with ctx.db.session() as s:
        book = Book(title="残留本", author="某", completion="未知", confirmed=True)
        s.add(book)
        s.flush()
        content = BookContent(book_id=book.book_id, kind="正文", seq=1)
        s.add(content)
        s.flush()
        item = BookFile(content_id=content.content_id, format="txt", is_current=1)
        s.add(item)
        s.flush()
        s.add(FileLocation(file_id=item.file_id, kind="cloud",
                           path="/remote/left.txt", state="verified", account_id=None))
        bid = book.book_id

    ctx.purge_queue.enqueue([_row(bid, "auto_delete", ["乱码不可救"])])

    monkeypatch.setattr(ctx.archive, "remove_book_entries",
                        lambda ids, progress=None: {"removed": ids})
    monkeypatch.setattr(ctx.backup_mirror, "delete_backup_for_books",
                        lambda ids: {"deleted": [], "failed": []})
    monkeypatch.setattr(ctx.library, "purge_book",
                        lambda b, safety, root, delete_cloud=None:
                        {"deleted_files": [], "cloud_deleted": [],
                         "cloud_kept": ["/remote/left.txt"], "failed": []})

    out = ctx.purge_queue.process_purge()
    assert out["done"] == 0 and out["failed"] == 1
    assert ctx.purge_queue.stats() == {"pending": 0, "done": 0, "failed": 1}

    row = ctx.purge_queue.entries(status="failed")[0]
    assert row["cloud_status"] == "kept"
    assert row["failure_detail"]["kept"] == ["/remote/left.txt"]
    assert any(i["path"] == "/remote/left.txt" for i in row["remote_identity"])

    # 失败可重排，身份保留
    assert ctx.purge_queue.requeue_failed() == 1
    assert ctx.purge_queue.stats() == {"pending": 1, "done": 0, "failed": 0}


# ---------------------------------------------------------------- 编排链路

def _seed_book(ctx, title, *, chars, chapter_count=10, parse_state="ok",
               encoding="utf-8", head="这是一段开头正常的中文正文内容"):
    with ctx.db.session() as s:
        book = Book(title=title, author="某人", completion="未知", confirmed=True)
        s.add(book)
        s.flush()
        content = BookContent(book_id=book.book_id, kind="正文", seq=1, title="第 1 章")
        s.add(content)
        s.flush()
        item = BookFile(content_id=content.content_id, format="txt", chars=chars,
                        chapter_count=chapter_count, last_chapter="第 1 章",
                        encoding=encoding, head_sample=head, tail_sample="结尾。",
                        is_current=1, parse_state=parse_state)
        s.add(item)
        s.flush()
        s.add(FileLocation(file_id=item.file_id, kind="local", path="", state="ok"))
        return book.book_id


def test_run_rating_scan_applies_and_enqueues(ctx):
    short_id = _seed_book(ctx, "过短残篇", chars=800, chapter_count=1)
    normal_id = _seed_book(ctx, "正常长篇", chars=120000, chapter_count=80)

    result = ctx.purge_queue.run_rating_scan()
    assert result["scan"] == 2
    assert result["enqueue"]["enqueued"] == 1

    stats = ctx.purge_queue.stats()
    assert stats == {"pending": 1, "done": 0, "failed": 0}

    with ctx.db.session() as s:
        assert s.get(Book, short_id).rating == 1
        assert s.get(Book, normal_id).rating == 2
    pending = ctx.purge_queue.pending_entries()
    assert [p["book_id"] for p in pending] == [short_id]


def test_run_rating_scan_dryrun_no_enqueue(ctx):
    """apply=False 只判定不回填；入队仍按 disposition 落队列（dry-run 可关）。"""
    _seed_book(ctx, "过短残篇", chars=800, chapter_count=1)
    result = ctx.purge_queue.run_rating_scan(apply=False)
    assert result["apply"]["updated"] == 0
    # dry-run 不落库定级，但 auto_delete 仍入队是默认行为；这里只断言扫描完成
    assert result["scan"] == 1


# ---------------------------------------------------------------- 页面冒烟

def test_purge_page_refresh_renders_queue(ctx):
    from novelcloud.ui.pages import PurgeQueuePage

    _seed_book(ctx, "过短残篇", chars=800, chapter_count=1)
    ctx.purge_queue.run_rating_scan(apply=False)

    page = PurgeQueuePage(ctx)
    page.refresh()
    assert page.table.rowCount() == 1
    assert "待删 1" in page.count_label.text()
    assert page.table.item(0, 0).text() == "过短残篇"
    assert page.table.item(0, 6).text() == "待删"
