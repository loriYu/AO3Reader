"""疑似重复组里只剩待整理一本、对手在书库时：应用保留项只放行待整理这本，书库不动。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402

NOVEL = "第一章 起\n风从舷边掠过。\n第二章 转\n浪头压了下来。\n"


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


def _seed(ctx: AppContext, title: str, author: str, needs_confirm: bool,
          reason: str = "") -> tuple[str, str]:
    from novelcloud.modules.identify import parse_filename
    from novelcloud.modules.parsers import parse_novel
    from novelcloud.modules.rules import RuleStore

    folder = ctx.config.dir("library") / title
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{title} - {author}.txt"
    path = folder / name
    path.write_bytes(NOVEL.encode("utf-8"))

    book_id = ctx.library.create_book(
        title, author, "", "已完结", needs_confirm=needs_confirm, confirm_reason=reason,
    )
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    file_id = ctx.library.add_file(
        content_id, parse_novel(path),
        parse_filename(path.name, RuleStore(Path("rules-empty.json"))),
        path, path.name, original_name=path.name, is_current=True,
    )
    return book_id, file_id


def test_cross_group_releases_only_pending_book(ctx):
    lib_book, _ = _seed(ctx, "同名之书", "甲", needs_confirm=False)
    pending, pending_file = _seed(
        ctx, "同名之书", "乙", needs_confirm=True, reason="疑似同一本书（查重）",
    )

    result = ctx.library.apply_duplicate_choices(
        [{"book_id": pending, "file_id": pending_file}], [], ctx.safety, ctx.library_root,
    )
    assert result["needs_confirm"][pending] is False
    assert result["dropped"] == []
    assert result["failed"] == []

    detail = ctx.library.book_detail(pending)
    assert detail["needs_confirm"] == 0

    from novelcloud.db.models import Book
    with ctx.db.session() as s:
        pending_book = s.get(Book, pending)
        lib_kept = s.get(Book, lib_book)
        assert pending_book.needs_confirm == 0
        # 书库里的同名书一本都不能动
        assert lib_kept is not None
        assert lib_kept.deleted_at is None
        assert not lib_kept.trash_reason
