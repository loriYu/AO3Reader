"""存量简介重刷：候选识别、预览重抽、回填不破坏干净简介。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import ContentKind, LocationKind  # noqa: E402
from novelcloud.core.safety import Safety  # noqa: E402
from novelcloud.db.models import Book, BookContent, BookFile, FileLocation  # noqa: E402
from novelcloud.db.session import Database  # noqa: E402
from novelcloud.modules.intro_clean import IntroCleaner  # noqa: E402
from novelcloud.modules.library import LibraryService  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402

# 文件开头：一行广告 + 真正的文案段，供重抽。
HEAD = (
    "此文件由书友上传 网址：www.aishu999.com\n"
    "一个关于复仇的故事。主角最终离开故乡，远走他乡。\n"
)


@pytest.fixture()
def env(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    cfg = Config({"data_root": str(data), "min_free_gb": 0.2}, path=tmp_path / "config.json")
    cfg.save()
    cfg.ensure_dirs()
    db = Database(cfg.db_path)
    db.create_all()
    lib = LibraryService(db, RuleStore(cfg.dir("database") / "rules.json"))
    lib.library_root = cfg.dir("library")
    safety = Safety(cfg, db)

    class _Ctx:
        pass

    ctx = _Ctx()
    ctx.config = cfg
    ctx.db = db
    ctx.library = lib
    ctx.safety = safety
    ctx.library_root = cfg.dir("library")
    yield ctx
    db.close()


def _add_book(ctx, title: str, summary: str, body: str = HEAD) -> dict:
    folder = Path(ctx.library_root) / "刑侦"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{title}-作者.txt"
    path = folder / name
    path.write_text(body, encoding="utf-8")
    with ctx.db.session() as s:
        book = Book(title=title, author="作者", completion="已完结", confirmed=True, summary=summary)
        s.add(book)
        s.flush()
        content = BookContent(book_id=book.book_id, kind=ContentKind.MAIN)
        s.add(content)
        s.flush()
        file_row = BookFile(
            content_id=content.content_id, format="txt", is_current=True,
            current_name=name, original_name=name, size=path.stat().st_size,
        )
        s.add(file_row)
        s.flush()
        s.add(FileLocation(
            file_id=file_row.file_id, kind=LocationKind.LOCAL,
            path=str(path), state="local", size=file_row.size,
        ))
        return {"book_id": book.book_id, "file_id": file_row.file_id, "path": path}


def test_candidates_pick_ad_and_homophone_summaries(env):
    _add_book(env, "广告句简介", "欢迎加入资源一群：192605260，每日同步追更。")
    _add_book(env, "谐音群号简介", "秋秋群一二三四五六七八九，进群交流剧情。")
    _add_book(env, "干净简介", "她推开门，雨下得很大，没有回头。")
    cleaner = IntroCleaner(env)
    titles = {row["title"] for row in cleaner.candidates()}
    assert "广告句简介" in titles
    assert "谐音群号简介" in titles
    assert "干净简介" not in titles


def test_preview_reextracts_clean_summary(env):
    item = _add_book(env, "重抽样本", "欢迎加入资源一群：192605260，每日同步追更。")
    cleaner = IntroCleaner(env)
    result = cleaner.preview(limit=20)
    assert result["total"] == 1
    sample = result["samples"][0]
    assert sample["title"] == "重抽样本"
    assert "192605260" not in sample["new"]
    assert "复仇" in sample["new"]

    with env.db.session() as s:
        book = s.get(Book, item["book_id"])
        assert "192605260" in book.summary, "预览不写回"


def test_clean_all_apply_backfills(env):
    item = _add_book(env, "回填样本", "欢迎加入资源一群：192605260，每日同步追更。")
    cleaner = IntroCleaner(env)
    stats = cleaner.clean_all(apply=True)
    assert stats["changed"] == 1 and stats["applied"] == 1
    with env.db.session() as s:
        book = s.get(Book, item["book_id"])
        assert "192605260" not in book.summary
        assert "复仇" in book.summary


def test_preview_carries_book_id_and_status(env):
    item = _add_book(env, "字段样本", "欢迎加入资源一群：192605260，每日同步追更。")
    cleaner = IntroCleaner(env)
    sample = cleaner.preview()["samples"][0]
    assert sample["book_id"] == item["book_id"]
    assert sample["status"] == "changed"


def test_apply_selected_only_writes_eligible(env):
    good = _add_book(env, "可覆盖", "欢迎加入资源一群：192605260，每日同步追更。")
    unread = _add_book(env, "读不到", "欢迎加入资源一群：192605260，每日同步追更。")
    unread["path"].unlink()
    cleaner = IntroCleaner(env)
    stats = cleaner.apply_selected([good["book_id"], unread["book_id"]])
    assert stats["applied"] == 1 and stats["skipped"] == 1
    with env.db.session() as s:
        g = s.get(Book, good["book_id"])
        u = s.get(Book, unread["book_id"])
    assert "192605260" not in g.summary and "复仇" in g.summary
    assert "192605260" in u.summary, "取不到文件不许覆盖成空"


def test_apply_selected_skips_unreadable(env):
    item = _add_book(env, "读不到", "欢迎加入资源一群：192605260，每日同步追更。")
    item["path"].unlink()
    cleaner = IntroCleaner(env)
    stats = cleaner.apply_selected([item["book_id"]])
    assert stats["applied"] == 0 and stats["skipped"] == 1
    with env.db.session() as s:
        book = s.get(Book, item["book_id"])
    assert "192605260" in book.summary, "取不到文件不许覆盖成空"
