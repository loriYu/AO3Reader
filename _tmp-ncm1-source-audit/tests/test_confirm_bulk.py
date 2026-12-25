"""批量确认：几十本一起确认要能落库、离开 _待确认，并且待确认集合能一次查清。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import LocationKind  # noqa: E402
from novelcloud.core.util import sha256_file  # noqa: E402

NOVEL = "第一章 起\n风从舷边掠过。\n"


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.2, "size_stable_seconds": 1,
         "confirm_before_library": False},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    yield context
    context.shutdown()


def make_pending(ctx: AppContext, title: str) -> str:
    from novelcloud.modules.identify import parse_filename
    from novelcloud.modules.parsers import parse_novel

    root = Path(ctx.config.dir("library")) / "_待确认" / title
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{title}.txt"
    path.write_text(NOVEL, encoding="utf-8")
    parse = parse_novel(path)
    ident = parse_filename(path.name, ctx.rules)
    book_id = ctx.library.create_book(title, "", "", "未知", needs_confirm=True)
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    file_id = ctx.library.add_file(content_id, parse, ident, path, path.name,
                                   original_name=path.name, is_current=True)
    sha = sha256_file(path)
    ctx.library.set_file_sha(file_id, sha, path.stat().st_size)
    ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="verified",
                             size=path.stat().st_size, sha256=sha)
    return book_id


def test_bulk_confirm_moves_files_and_clears_pending(ctx):
    titles = [f"批量确认之书{i}" for i in range(30)]
    ids = [make_pending(ctx, t) for t in titles]
    assert ctx.library.pending_book_ids() == set(ids)

    for title, book_id in zip(titles, ids):
        ctx.confirm_book(book_id, title, "佚名", "已完结")

    assert ctx.library.pending_book_ids() == set(), "批量确认后不该还有书挂在待确认"
    for book_id in ids:
        detail = ctx.library.book_detail(book_id)
        local = [loc for c in detail["contents"] for f in c["files"]
                 for loc in f["locations"] if loc["kind"] == "local"]
        assert local, "确认后本地文件记录不能丢"
        assert Path(local[0]["path"]).exists(), local[0]["path"]
        assert "_待确认" not in local[0]["path"], "文件必须已离开 _待确认"


def test_bulk_confirm_leaves_trashed_books_out_of_pending(ctx):
    """移进回收站的书不该再算待确认（否则等它的任务永远放行不了）。"""
    book_id = make_pending(ctx, "进了回收站之书")
    ctx.library.trash_book(book_id, ctx.safety, ctx.config.dir("library"))
    assert book_id not in ctx.library.pending_book_ids()
    ctx._resume_confirm_tasks_bulk([book_id])   # 空集合也要安全返回


def test_confirm_clears_ready_placeholder(ctx):
    """就绪占位原因（识别结果已齐，等你确认入库）不是毛病，确认后应当放行入库。

    旧口径把它归到「其他原因」、不在可清除集合里，导致这类书批量确认永远 0 入库。
    """
    book_id = make_pending(ctx, "就绪占位之书")
    from novelcloud.db.models import Book
    with ctx.db.session() as s:
        book = s.get(Book, book_id)
        book.confirm_reason = "识别结果已齐（书名和作者都有），等你确认入库"

    ctx.confirm_book(book_id, "就绪占位之书", "佚名", "已完结")
    assert book_id not in ctx.library.pending_book_ids()


def test_return_to_library_clears_pending(ctx):
    """退回书库：清待确认标记、原因和命中信号，文件不动。"""
    book_id = make_pending(ctx, "退回之书")
    from novelcloud.db.models import Book
    with ctx.db.session() as s:
        book = s.get(Book, book_id)
        book.confirm_reason = "结尾截断，待补全或重传"
        book.tail_signal = "结尾停在半句"

    assert book_id in ctx.library.pending_book_ids()
    result = ctx.library.return_to_library([book_id])
    assert result["released"] == [book_id]
    assert book_id not in ctx.library.pending_book_ids()
    with ctx.db.session() as s:
        book = s.get(Book, book_id)
        assert book.needs_confirm is False
        assert book.confirm_reason == ""
        assert book.tail_signal == ""
    detail = ctx.library.book_detail(book_id)
    local = [loc for c in detail["contents"] for f in c["files"]
             for loc in f["locations"] if loc["kind"] == "local"]
    assert local and Path(local[0]["path"]).exists()


def test_pending_books_expose_tail_signal(ctx):
    """待处理列表必须把命中信号带到顶层 dict，界面才能填「命中信号」列。"""
    book_id = make_pending(ctx, "信号透传之书")
    from novelcloud.db.models import Book
    with ctx.db.session() as s:
        s.get(Book, book_id).tail_signal = "结尾有站点尾巴「http://」"
    rows = ctx.library.pending_books(fresh=True)
    row = next(r for r in rows if r["book_id"] == book_id)
    assert row["tail_signal"] == "结尾有站点尾巴「http://」"
