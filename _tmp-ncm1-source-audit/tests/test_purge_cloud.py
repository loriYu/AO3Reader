"""彻底删除：默认只删本地、云端留底；给了 delete_cloud 回调则把云端路径交出去删。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import LocationKind  # noqa: E402

NOVEL = "第一章 夜航\n风从舷边掠过。\n"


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


def _seed(ctx: AppContext, title: str) -> tuple[str, Path]:
    lib = ctx.config.dir("library")
    folder = lib / title
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{title} - 佚名.txt"
    path.write_text(NOVEL, encoding="utf-8")

    book_id = ctx.library.create_book(title, "佚名", "", "已完结")
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    from novelcloud.modules.identify import parse_filename
    from novelcloud.modules.parsers import parse_novel
    from novelcloud.modules.rules import RuleStore

    file_id = ctx.library.add_file(
        content_id, parse_novel(path), parse_filename(path.name, RuleStore(Path("rules-empty.json"))),
        path, path.name, original_name=path.name, is_current=True,
    )
    ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="verified")
    ctx.library.add_location(
        file_id, LocationKind.CLOUD, f"小说书库/已完结/{path.name}", state="verified")
    return book_id, path


def test_purge_keeps_cloud_by_default(ctx):
    book_id, path = _seed(ctx, "默认留云端")
    result = ctx.library.purge_book(book_id, ctx.safety, ctx.config.dir("library"))
    assert not path.exists()
    assert result["cloud_deleted"] == []
    assert result["cloud_kept"] == []


def test_purge_with_cloud_callback_deletes_cloud(ctx):
    book_id, path = _seed(ctx, "连云端一起删")
    seen: list[list[str]] = []

    def _delete_cloud(paths):
        seen.append(list(paths))
        return list(paths), []

    result = ctx.library.purge_book(
        book_id, ctx.safety, ctx.config.dir("library"), delete_cloud=_delete_cloud)
    assert not path.exists()
    assert seen and len(seen[0]) == 1
    assert seen[0][0].endswith("连云端一起删 - 佚名.txt")
    assert result["cloud_deleted"] == seen[0]
    assert result["cloud_kept"] == []
    with pytest.raises(ValueError):
        ctx.library.purge_book(book_id, ctx.safety, ctx.config.dir("library"))


def test_purge_reports_cloud_failure_as_kept(ctx):
    book_id, _ = _seed(ctx, "云端删失败")

    def _fail(paths):
        return [], ["云端 网络错误"]

    result = ctx.library.purge_book(
        book_id, ctx.safety, ctx.config.dir("library"), delete_cloud=_fail)
    assert result["cloud_kept"]
    assert any("网络错误" in f for f in result["failed"])
