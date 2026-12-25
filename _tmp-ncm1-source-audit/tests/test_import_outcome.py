"""导入结束时的交代：没有新书时也得说一句（重复 / 非小说 / 失败），别静默。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from novelcloud.ui.main_window import MainWindow  # noqa: E402


def task(source="D:/书/包A.zip", **payload):
    base = {"source": source, "source_kind": "manual", "phase": "done"}
    base.update(payload)
    return {"task_id": "t1", "type": "import", "status": "success", "payload": base}


def test_note_when_all_duplicates():
    note = MainWindow._import_outcome_note([task(processed=[1, 2, 3], duplicates=[1, 2, 3])])
    assert "包A.zip" in note
    assert "重复" in note
    assert "没有需要核对的新书" in note


def test_note_when_others_only():
    note = MainWindow._import_outcome_note([task(processed=[], others=["目录.txt"])])
    assert "非小说" in note


def test_note_empty_when_has_review_books():
    books = [{"book_id": "b1", "title": "甲", "author": "乙", "ok": True}]
    assert MainWindow._import_outcome_note([task(review_books=books)]) == ""


def test_note_empty_when_serial_updates():
    assert MainWindow._import_outcome_note([task(serial_updates=[{"book_id": "b1"}])]) == ""


def test_note_empty_when_nothing_happened():
    assert MainWindow._import_outcome_note([task()]) == ""


def test_version_pending_reason_has_version_diff_category():
    reason = MainWindow._version_pending_reason({
        "cur_completion": "未完结", "cur_seq": 20,
        "new_completion": "已完结", "new_seq": 0,
        "summary": "新文件字数明显少于现有版本",
    })
    assert reason.startswith("版本差异待比对：")
    assert "未完结·更20" in reason
    assert "已完结·无更号" in reason
    assert len(reason) <= 255
