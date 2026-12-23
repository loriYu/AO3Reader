"""D7 批次 E4-R1.1：A07 持久化入口脱敏反例测试（直查数据库原始字段）。

任务书二：不只断言视图已脱敏，必须直接检查数据库实际持久化内容。

覆盖：
- before_snapshot 嵌套 Authorization Bearer；
- after_snapshot URL query token；
- add_item 的 target_ref 含 api_key；
- add_item 的 note 含 client_secret；
- write_back 的 written_ref 含敏感 query 参数；
- old_copy_refs 含 signature；
- 数据库原始字段与 get_review / list_items 视图均不得出现原始敏感值；
- 正常标题、非敏感对象标识、普通备注、普通旧本名必须保留。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from sqlalchemy import select  # noqa: E402

from ncm2.db.database import Database  # noqa: E402
from ncm2.library.orm import ReviewItemRow, ReviewTaskRow  # noqa: E402
from ncm2.library.review_service import ReviewAdapter, ReviewService  # noqa: E402

# 专门生成的假凭据片段（隔离测试使用，非真实凭据）。
BEARER_TOKEN = "eyJ-R11-BEARER-SECRET-7788"
URL_TOKEN = "tok-1234567890"
API_KEY = "ak-9876543210"
CLIENT_SECRET = "cs-5555secret"
WRITE_SIG = "sig-9999xyz"
OLD_SIG = "sig-7777abc"


class MockReviewAdapter(ReviewAdapter):
    """隔离写回 Mock；write_back 返回带敏感 query 的写回引用。"""

    def __init__(self) -> None:
        self.old_copies: list[str] = []

    def write_back(self, *, review_id: str, book_id: str, file_id: str,
                   cleaned_text: str, sha256: str, size: int) -> str:
        return f"mock-write://{review_id}?signature={WRITE_SIG}&keep=yes"

    def record_old_copy(self, *, review_id: str, book_id: str, file_id: str,
                        ref: str) -> str:
        self.old_copies.append(ref)
        return f"mock-archive://{ref}"


def _close_loop(
    db: Database, svc: ReviewService, *, before: dict, after: dict,
    target_ref: str, item_note: str, old_refs: list[str],
) -> str:
    rv = svc.create_review(
        book_id="b1", file_id="f1", source_sha256="abc", source_size=100,
        before_snapshot=before, after_snapshot=after, note="待复核",
    )
    i1 = svc.add_item(rv.review_id, target_ref, note=item_note)
    svc.check_item(rv.review_id, i1.item_id, decision="approved", actor="op1", note="去水印")
    svc.submit_conclusion(rv.review_id, conclusion="confirmed", actor="op1")
    adapter = MockReviewAdapter()
    svc.write_back(rv.review_id, adapter=adapter, actor="op1",
                   cleaned_text="clean body", old_copy_refs=old_refs)
    return rv.review_id


def _raw_task(db: Database, review_id: str) -> ReviewTaskRow:
    with db.session() as s:
        return s.get(ReviewTaskRow, review_id)


def _raw_items(db: Database, review_id: str) -> list[ReviewItemRow]:
    with db.session() as s:
        return list(s.scalars(
            select(ReviewItemRow).where(ReviewItemRow.review_id == review_id)
        ).all())


# ------------------------------------------------------------ 快照入口


def test_before_snapshot_bearer_redacted_in_db(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = ReviewService(db)
    before = {"title": "第一章正文段落", "headers": {"Authorization": f"Bearer {BEARER_TOKEN}"}}
    rv = svc.create_review(
        book_id="b1", file_id="f1", source_sha256="abc", source_size=10,
        before_snapshot=before, after_snapshot={},
    )
    row = _raw_task(db, rv.review_id)

    assert BEARER_TOKEN not in row.before_snapshot_json
    assert "第一章正文段落" in row.before_snapshot_json
    # 视图同样不得出现原始敏感值。
    view = svc.get_review(rv.review_id)
    assert BEARER_TOKEN not in view.note
    db.close()


def test_after_snapshot_url_token_redacted_in_db(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = ReviewService(db)
    after = {"url": f"https://example.com/path?token={URL_TOKEN}&page=2"}
    rv = svc.create_review(
        book_id="b1", file_id="f1", source_sha256="abc", source_size=10,
        before_snapshot={}, after_snapshot=after,
    )
    row = _raw_task(db, rv.review_id)

    assert URL_TOKEN not in row.after_snapshot_json
    # 非敏感参数保留。
    assert "page=2" in row.after_snapshot_json
    db.close()


# ------------------------------------------------------------ 逐项明细入口


def test_add_item_target_ref_api_key_redacted_in_db(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = ReviewService(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    svc.add_item(rv.review_id, f"段落位置 api_key={API_KEY}")

    raw = _raw_items(db, rv.review_id)[0]
    assert API_KEY not in raw.target_ref
    # 视图同样不得出现原始敏感值。
    views = svc.list_items(rv.review_id)
    assert API_KEY not in views[0].target_ref
    db.close()


def test_add_item_note_client_secret_redacted_in_db(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = ReviewService(db)
    rv = svc.create_review(book_id="b1", file_id="f1", source_sha256="abc", source_size=10)
    svc.add_item(rv.review_id, "段落位置", note=f"备注 client_secret={CLIENT_SECRET}")

    raw = _raw_items(db, rv.review_id)[0]
    assert CLIENT_SECRET not in raw.note
    views = svc.list_items(rv.review_id)
    assert CLIENT_SECRET not in views[0].note
    db.close()


# ------------------------------------------------------------ 写回入口


def test_write_back_written_ref_sensitive_query_redacted_in_db(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = ReviewService(db)
    review_id = _close_loop(
        db, svc, before={}, after={},
        target_ref="段落位置", item_note="去水印",
        old_refs=["old-pack-v1.zip"],
    )
    row = _raw_task(db, review_id)

    assert WRITE_SIG not in row.note
    # 非敏感参数保留。
    assert "keep=yes" in row.note
    view = svc.get_review(review_id)
    assert WRITE_SIG not in view.note
    db.close()


def test_old_copy_refs_signature_redacted_in_db(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = ReviewService(db)
    review_id = _close_loop(
        db, svc, before={}, after={},
        target_ref="段落位置", item_note="去水印",
        old_refs=[f"old-pack-v1.zip?signature={OLD_SIG}"],
    )
    row = _raw_task(db, review_id)

    assert OLD_SIG not in row.old_copy_list_json
    # 普通旧本名保留。
    assert "old-pack-v1.zip" in row.old_copy_list_json
    view = svc.get_review(review_id)
    assert OLD_SIG not in " ".join(view.old_copy_list)
    db.close()


# ------------------------------------------------------------ 非敏感保留


def test_non_sensitive_identifiers_and_notes_preserved(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = ReviewService(db)
    review_id = _close_loop(
        db, svc, before={"title": "第一章正文段落"}, after={"page": 2},
        target_ref="段落位置", item_note="去水印",
        old_refs=["old-pack-v1.zip"],
    )
    row = _raw_task(db, review_id)
    items = _raw_items(db, review_id)

    assert row.book_id == "b1"
    assert row.file_id == "f1"
    assert "待复核" in row.note
    assert "old-pack-v1.zip" in row.old_copy_list_json
    assert "第一章正文段落" in row.before_snapshot_json
    # 明细普通备注在数据库与视图均保留。
    assert any("去水印" in it.note for it in items)
    assert any("去水印" in it.note for it in svc.list_items(review_id))
    db.close()
