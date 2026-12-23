"""D7 批次 E4：A07 人工复核服务层隔离测试（不接 UI，写回只走隔离 Mock Adapter）。

走 ``ReviewService.create_review → add_item → check_item → submit_conclusion →
write_back`` 真实编排路径。覆盖：逐项勾选与单独追溯；结论落库并记录操作者 / 时间 /
前后快照；未勾选不得提交；服务不自动替用户下结论；非 confirmed 拒绝写回；旧本只记
清单不自动删；无 Adapter / 缺操作者 fail-closed；无效决策 / 结论拒绝。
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
    """隔离写回 Mock；只提供写回正本与旧本留档，不提供旧本删除方法。"""

    def __init__(self) -> None:
        self.writes: list[dict[str, Any]] = []
        self.old_copies: list[str] = []

    def write_back(self, *, review_id: str, book_id: str, file_id: str,
                   cleaned_text: str, sha256: str, size: int) -> str:
        self.writes.append({"review_id": review_id, "size": size})
        return f"mock-write://{review_id}"

    def record_old_copy(self, *, review_id: str, book_id: str, file_id: str,
                        ref: str) -> str:
        self.old_copies.append(ref)
        return f"mock-archive://{ref}"


def _make(db: Database) -> ReviewService:
    return ReviewService(db)


# ------------------------------------------------------------ 正常闭环


def test_review_closed_loop_writeback_and_old_copy_list(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(
        book_id="b1", file_id="f1", source_sha256="abc", source_size=100,
        before_snapshot={"sha": "abc"}, after_snapshot={"sha": "def"}, note="待复核",
    )
    i1 = svc.add_item(rv.review_id, "para-1")
    i2 = svc.add_item(rv.review_id, "para-2")
    svc.check_item(rv.review_id, i1.item_id, decision="approved", actor="op1")
    svc.check_item(rv.review_id, i2.item_id, decision="changed", actor="op1", note="去水印")

    rv = svc.submit_conclusion(rv.review_id, conclusion="confirmed", actor="op1")
    assert rv.status == "confirmed" and rv.conclusion == "confirmed"

    adapter = MockReviewAdapter()
    rv = svc.write_back(rv.review_id, adapter=adapter, actor="op1",
                        cleaned_text="clean body", old_copy_refs=["old-pack-v1.zip"])
    assert rv.status == "written"
    assert rv.old_copy_list == ("old-pack-v1.zip",)
    assert len(adapter.writes) == 1
    assert adapter.old_copies == ["old-pack-v1.zip"]
    db.close()


def test_review_items_individually_traceable(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    i1 = svc.add_item(rv.review_id, "para-1")
    svc.check_item(rv.review_id, i1.item_id, decision="rejected", actor="op2", note="保留")
    items = svc.list_items(rv.review_id)
    assert len(items) == 1
    item = items[0]
    assert item.decision == "rejected"
    assert item.actor == "op2"
    assert item.decided_at  # 逐项记录时间
    db.close()


# ------------------------------------------------------------ 结论前置约束


def test_review_cannot_submit_conclusion_without_check(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    svc.add_item(rv.review_id, "para-1")
    with pytest.raises(ValueError, match="逐项勾选"):
        svc.submit_conclusion(rv.review_id, conclusion="confirmed", actor="op1")
    db.close()


def test_review_does_not_auto_infer_conclusion_from_approved(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    i1 = svc.add_item(rv.review_id, "para-1")
    svc.check_item(rv.review_id, i1.item_id, decision="approved", actor="op1")
    # 全部 approved 不等于 confirmed；结论只能人工显式提交。
    current = svc.get_review(rv.review_id)
    assert current.conclusion == "" and current.status == "checked"
    db.close()


def test_review_rejected_cannot_write_back(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    i1 = svc.add_item(rv.review_id, "para-1")
    svc.check_item(rv.review_id, i1.item_id, decision="rejected", actor="op1")
    rv = svc.submit_conclusion(rv.review_id, conclusion="rejected", actor="op1")
    adapter = MockReviewAdapter()
    with pytest.raises(ValueError, match="confirmed"):
        svc.write_back(rv.review_id, adapter=adapter, actor="op1", cleaned_text="x")
    assert adapter.writes == []
    db.close()


# ------------------------------------------------------------ fail-closed


def test_review_no_adapter_fail_closed(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    i1 = svc.add_item(rv.review_id, "para-1")
    svc.check_item(rv.review_id, i1.item_id, decision="approved", actor="op1")
    rv = svc.submit_conclusion(rv.review_id, conclusion="confirmed", actor="op1")
    with pytest.raises(ValueError, match="Adapter"):
        svc.write_back(rv.review_id, adapter=None, actor="op1")
    db.close()


def test_review_missing_actor_rejected(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    i1 = svc.add_item(rv.review_id, "para-1")
    with pytest.raises(ValueError, match="操作者"):
        svc.check_item(rv.review_id, i1.item_id, decision="approved", actor="")
    db.close()


def test_review_invalid_decision_rejected(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    i1 = svc.add_item(rv.review_id, "para-1")
    with pytest.raises(ValueError, match="决策"):
        svc.check_item(rv.review_id, i1.item_id, decision="auto", actor="op1")
    db.close()


def test_review_invalid_conclusion_rejected(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    i1 = svc.add_item(rv.review_id, "para-1")
    svc.check_item(rv.review_id, i1.item_id, decision="approved", actor="op1")
    with pytest.raises(ValueError, match="结论"):
        svc.submit_conclusion(rv.review_id, conclusion="maybe", actor="op1")
    db.close()


# ------------------------------------------------------------ 落库追溯


def test_review_conclusion_persisted_with_actor_and_timestamps(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(
        book_id="b1", file_id="f1", source_sha256="abc", source_size=10,
        before_snapshot={"sha": "abc"}, after_snapshot={"sha": "def"},
    )
    i1 = svc.add_item(rv.review_id, "para-1")
    svc.check_item(rv.review_id, i1.item_id, decision="approved", actor="op9")
    rv = svc.submit_conclusion(rv.review_id, conclusion="confirmed", actor="op9", note="通过")
    # 重新从库读取，结论 / 操作者 / 时间已落库。
    reread = svc.get_review(rv.review_id)
    assert reread.conclusion == "confirmed"
    assert reread.actor == "op9"
    assert reread.decided_at
    db.close()


def test_review_old_copies_listed_but_not_deleted(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = _make(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    i1 = svc.add_item(rv.review_id, "para-1")
    svc.check_item(rv.review_id, i1.item_id, decision="approved", actor="op1")
    rv = svc.submit_conclusion(rv.review_id, conclusion="confirmed", actor="op1")
    adapter = MockReviewAdapter()
    rv = svc.write_back(rv.review_id, adapter=adapter, actor="op1",
                        cleaned_text="x", old_copy_refs=["old-a.zip", "old-b.zip"])
    # 旧本记入清单；Adapter 无删除方法，未自动删除旧本。
    assert rv.old_copy_list == ("old-a.zip", "old-b.zip")
    assert adapter.old_copies == ["old-a.zip", "old-b.zip"]
    assert not hasattr(adapter, "delete_old_copy")
    db.close()
