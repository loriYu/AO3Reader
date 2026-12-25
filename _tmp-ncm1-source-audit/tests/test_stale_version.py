"""只剩一版的「版本差异」：原因失效要能清掉，不然永远卡在待确认。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.2,
         "size_stable_seconds": 1, "confirm_before_library": False},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    yield context
    context.shutdown()


def _book_with_reason(ctx: AppContext, title: str, reason: str) -> str:
    book_id = ctx.library.create_book(title, "某作者", "", "已完结", needs_confirm=True)
    ctx.library.flag_confirm(book_id, reason)
    return book_id


def test_stale_only_when_single_file(ctx):
    stale = _book_with_reason(ctx, "只剩一版", "新文件更完整（章节或字数更多）")
    ids = [i["book_id"] for i in ctx.library.stale_version_books()]
    assert stale in ids


def test_clear_version_reason_releases_book(ctx):
    book_id = _book_with_reason(ctx, "只剩一版", "新文件更完整（章节或字数更多）")
    result = ctx.library.clear_version_reasons(book_id)
    assert result["cleared"] is True
    assert ctx.library.is_needs_confirm(book_id) is False


def test_clear_keeps_other_reasons(ctx):
    book_id = _book_with_reason(
        ctx, "还剩别的问题", "作者缺失（允许留空，不猜测）；新文件更完整（章节或字数更多）"
    )
    result = ctx.library.clear_version_reasons(book_id)
    assert result["cleared"] is False
    assert ctx.library.is_needs_confirm(book_id) is True
    detail = ctx.library.book_detail(book_id) or {}
    assert "版本差异" not in (detail.get("confirm_reason") or "")
    assert "作者缺失" in (detail.get("confirm_reason") or "")


def test_drop_category_removes_whole_version_block():
    """对比结论那半句不带「版本差异」，也要一起删掉，否则又会留下僵尸书。"""
    from novelcloud.modules.reasons import CATEGORY_VERSION, drop_category

    reason = "版本差异待比对：未完结·更73 → 未完结·更96；新文件更完整（章节或字数更多）"
    assert drop_category(reason, CATEGORY_VERSION) == ""
    mixed = "作者缺失（允许留空，不猜测）；版本差异待确认：两者差异不大"
    assert drop_category(mixed, CATEGORY_VERSION) == "作者缺失（允许留空，不猜测）"
