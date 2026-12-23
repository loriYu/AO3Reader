"""D7 批次 E4-R1：A07 全明细闸门定向测试（隔离库 + Mock Adapter）。

覆盖任务书三：
- 两项明细只勾选一项，提交 confirmed 必须失败；
- 多项明细全部勾选后才允许提交；
- 零明细任务必须失败；
- 存在 pending 时，即使其余项全部 approved 也不能提交；
- 全部处理后仍需人工显式提交整体结论；
- 未 confirmed 不得写回。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.db.database import Database  # noqa: E402
from ncm2.library.review_service import ReviewAdapter, ReviewService  # noqa: E402


class MockReviewAdapter(ReviewAdapter):
    def __init__(self) -> None:
        self.writes: list[dict[str, Any]] = []

    def write_back(self, *, review_id: str, book_id: str, file_id: str,
                   cleaned_text: str, sha256: str, size: int) -> str:
        self.writes.append({"review_id": review_id})
        return f"mock-write://{review_id}"

    def record_old_copy(self, *, review_id: str, book_id: str, file_id: str,
                        ref: str) -> str:
        return f"mock-archive://{ref}"


def _make(db: Database) -> ReviewService:
    return ReviewService(db)


def test_two_items_one_checked_submit_confirmed_rejected(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    i1 = svc.add_item(rv.review_id, "para-1")
    svc.add_item(rv.review_id, "para-2")
    svc.check_item(rv.review_id, i1.item_id, decision="approved", actor="op1")
    with pytest.raises(ValueError, match="未处理"):
        svc.submit_conclusion(rv.review_id, conclusion="confirmed", actor="op1")
    current = svc.get_review(rv.review_id)
    assert current.conclusion == ""
    db.close()


def test_all_items_checked_allows_submit(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    i1 = svc.add_item(rv.review_id, "para-1")
    i2 = svc.add_item(rv.review_id, "para-2")
    svc.check_item(rv.review_id, i1.item_id, decision="approved", actor="op1")
    svc.check_item(rv.review_id, i2.item_id, decision="changed", actor="op1")
    out = svc.submit_conclusion(rv.review_id, conclusion="confirmed", actor="op1")
    assert out.status == "confirmed" and out.conclusion == "confirmed"
    db.close()


def test_zero_items_submit_rejected(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    with pytest.raises(ValueError, match="无任何逐项明细"):
        svc.submit_conclusion(rv.review_id, conclusion="confirmed", actor="op1")
    db.close()


def test_pending_among_approved_blocks_submit(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    i1 = svc.add_item(rv.review_id, "para-1")
    i2 = svc.add_item(rv.review_id, "para-2")
    i3 = svc.add_item(rv.review_id, "para-3")
    svc.check_item(rv.review_id, i1.item_id, decision="approved", actor="op1")
    svc.check_item(rv.review_id, i2.item_id, decision="approved", actor="op1")
    # i3 保持 pending。
    with pytest.raises(ValueError, match="未处理"):
        svc.submit_conclusion(rv.review_id, conclusion="confirmed", actor="op1")
    db.close()


def test_all_processed_still_requires_explicit_conclusion(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    i1 = svc.add_item(rv.review_id, "para-1")
    svc.check_item(rv.review_id, i1.item_id, decision="approved", actor="op1")
    # 全部 approved 不等于 confirmed；须人工显式提交。
    current = svc.get_review(rv.review_id)
    assert current.conclusion == "" and current.status == "checked"
    db.close()


def test_not_confirmed_cannot_write_back(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    i1 = svc.add_item(rv.review_id, "para-1")
    svc.check_item(rv.review_id, i1.item_id, decision="approved", actor="op1")
    adapter = MockReviewAdapter()
    with pytest.raises(ValueError, match="confirmed"):
        svc.write_back(rv.review_id, adapter=adapter, actor="op1", cleaned_text="x")
    assert adapter.writes == []
    db.close()
