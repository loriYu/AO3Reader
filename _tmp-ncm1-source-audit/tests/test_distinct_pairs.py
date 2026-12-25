"""人工拆过的两本不再被查重扫在一起；之后新来的同名书仍然要提示。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402

NOVEL_OLD = "第一章 起\n风从舷边掠过。\n"
NOVEL_NEW = "第一章 起\n风从舷边掠过。\n第二章 转\n浪头压了下来。\n"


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


def _book(ctx: AppContext, title: str, author: str = "") -> str:
    return ctx.library.create_book(title, author, "", "已完结", needs_confirm=False)


def _same_group(groups, *book_ids) -> list[dict]:
    wanted = set(book_ids)
    return [g for g in groups if wanted <= {b["book_id"] for b in g["books"]}]


def test_scan_flags_same_title_books_without_pair(ctx):
    first = _book(ctx, "撞名之书", "甲")
    second = _book(ctx, "撞名之书", "乙")
    groups = ctx.library.scan_same_books()
    assert _same_group(groups, first, second)


def test_pair_makes_scan_ignore_them(ctx):
    first = _book(ctx, "撞名之书", "甲")
    second = _book(ctx, "撞名之书", "乙")
    ctx.library.record_distinct_pair(first, second, "test")
    groups = ctx.library.scan_same_books()
    assert not _same_group(groups, first, second)
    assert all(len(g["books"]) >= 2 for g in groups)


def test_new_book_still_flagged_against_recorded_pair(ctx):
    first = _book(ctx, "撞名之书", "甲")
    second = _book(ctx, "撞名之书", "乙")
    ctx.library.record_distinct_pair(first, second, "test")
    newcomer = _book(ctx, "撞名之书", "丙")
    groups = ctx.library.scan_same_books()
    hits = [g for g in groups if newcomer in {b["book_id"] for b in g["books"]}]
    assert len(hits) == 1
    ids = {b["book_id"] for b in hits[0]["books"]}
    assert newcomer in ids
    assert len(ids & {first, second}) == 1       # 只跟其中一本撞上，不会又把两本凑齐


def test_split_records_pair(ctx):
    from novelcloud.constants import LocationKind
    from novelcloud.core.util import sha256_file
    from novelcloud.modules.identify import parse_filename
    from novelcloud.modules.parsers import parse_novel

    book_id = ctx.library.create_book("撞名之书", "甲", "", "已完结", needs_confirm=True)
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)

    folder = Path(ctx.config.dir("library")) / "撞名之书" / "待确认版本"
    folder.mkdir(parents=True, exist_ok=True)
    keep_path = folder / "撞名之书（旧）.txt"
    keep_path.write_text(NOVEL_OLD, encoding="utf-8")
    split_path = folder / "撞名之书 - 乙.txt"
    split_path.write_text(NOVEL_NEW, encoding="utf-8")

    keep_id = ctx.library.add_file(content_id, parse_novel(keep_path),
                                   parse_filename(keep_path.name, ctx.rules),
                                   keep_path, keep_path.name,
                                   original_name=keep_path.name, is_current=True)
    split_id = ctx.library.add_file(content_id, parse_novel(split_path),
                                    parse_filename(split_path.name, ctx.rules),
                                    split_path, split_path.name,
                                    original_name=split_path.name, is_current=False)
    for file_id, path in ((keep_id, keep_path), (split_id, split_path)):
        sha = sha256_file(path)
        ctx.library.set_file_sha(file_id, sha, path.stat().st_size)
        ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="pending",
                                 size=path.stat().st_size, sha256=sha)

    result = ctx.library.split_version_into_book(
        book_id, split_id, "撞名之书", "乙", "已完结",
        safety=ctx.safety, library_root=Path(ctx.config.dir("library")),
    )
    new_id = result["book_id"]
    assert new_id != book_id
    assert frozenset((book_id, new_id)) in ctx.library.distinct_pairs()

    groups = ctx.library.scan_same_books()
    assert not _same_group(groups, book_id, new_id)
