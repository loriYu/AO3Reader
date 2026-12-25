"""三方对账：索引剔除、回收站云端隔离/恢复、包内孤儿扫描。"""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import ARCHIVE_INNER_INDEX, LocationKind  # noqa: E402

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


class FakeRemote:
    def __init__(self, paths: dict[str, int] | None = None):
        self.paths = {k: v for k, v in (paths or {}).items()}
        self.moves: list[tuple[str, str]] = []
        self.made: list[str] = []

    def exists(self, path):
        return path in self.paths

    def mkdirs(self, path):
        self.made.append(path)

    def move(self, src, dst, **kwargs):
        self.moves.append((src, dst))
        self.paths[dst] = self.paths.pop(src)
        return True

    def delete(self, path, **kwargs):
        self.paths.pop(path, None)
        return True


def _seed(ctx: AppContext, title: str) -> tuple[str, Path, str]:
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
    cloud_path = f"小说书库/已完结/{title[0]}/{path.name}"
    ctx.library.add_location(file_id, LocationKind.CLOUD, cloud_path, state="verified")
    return book_id, path, cloud_path


def _install_fake(ctx, monkeypatch, remote: FakeRemote) -> None:
    monkeypatch.setattr(ctx.accounts, "primary", lambda: {"id": 1})
    monkeypatch.setattr(ctx.accounts, "client", lambda account_id=None: remote)


def test_purge_drops_archive_index(ctx):
    book_id, path, _cloud = _seed(ctx, "彻底删除")
    ctx.archive.write_index({"version": 3, "books": [
        {"book_id": book_id, "title": "彻底删除", "author": "佚名",
         "archive": "已完结/C/C-01.zip", "files": [{"inner_name": "彻底删除 - 佚名.txt"}]},
    ]})
    assert len(ctx.archive.read_index()["books"]) == 1
    ctx.library.purge_book(book_id, ctx.safety, ctx.config.dir("library"))
    assert ctx.archive.read_index()["books"] == []


def test_sync_trashed_moves_cloud_and_index(ctx, monkeypatch):
    book_id, _path, cloud_path = _seed(ctx, "进回收站")
    ctx.archive.write_index({"version": 3, "books": [
        {"book_id": book_id, "title": "进回收站", "author": "佚名",
         "archive": "已完结/J/J-01.zip", "files": [{"inner_name": "进回收站 - 佚名.txt"}]},
    ]})
    remote = FakeRemote({cloud_path: 100})
    _install_fake(ctx, monkeypatch, remote)
    ctx.library.trash_book(book_id, ctx.safety, ctx.config.dir("library"))
    got = ctx.reconcile.sync_trashed([book_id])
    assert len(got["moved"]) == 1
    assert remote.moves[0][1].startswith("小说书库/_回收站/")
    assert ctx.archive.read_index()["books"] == []
    with ctx.db.session() as s:
        from novelcloud.db.models import FileLocation
        locs = [l for l in s.query(FileLocation).filter(
            FileLocation.kind == LocationKind.CLOUD).all()]
        assert locs[0].state == "trashed"
        assert "cloud_trash:" in (locs[0].note or "")


def test_restore_moves_cloud_back(ctx, monkeypatch):
    book_id, _path, cloud_path = _seed(ctx, "恢复测试")
    remote = FakeRemote({cloud_path: 100})
    _install_fake(ctx, monkeypatch, remote)
    ctx.library.trash_book(book_id, ctx.safety, ctx.config.dir("library"))
    ctx.reconcile.sync_trashed([book_id])
    assert cloud_path not in remote.paths
    ctx.library.restore_book(book_id, ctx.safety, ctx.config.dir("library"))
    assert cloud_path in remote.paths
    with ctx.db.session() as s:
        from novelcloud.db.models import FileLocation
        loc = s.query(FileLocation).filter(
            FileLocation.kind == LocationKind.CLOUD).first()
        assert loc.state == "verified"
        assert loc.path == cloud_path


def test_scan_reports_index_and_package_orphan(ctx):
    root = ctx.archive.root()
    pkg_rel = "未完结/W/W-01.zip"
    pkg = root / pkg_rel
    pkg.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(pkg, "w") as zf:
        zf.writestr("a.txt", "aaa")
        zf.writestr("b.txt", "bbb")
        zf.writestr(ARCHIVE_INNER_INDEX, json.dumps(
            {"books": [{"book_id": "bk1", "files": [{"inner_name": "a.txt"}]}]},
            ensure_ascii=False))
    ctx.archive.write_index({"version": 3, "books": [
        {"book_id": "bk1", "title": "包外书", "author": "谁",
         "archive": pkg_rel, "files": [{"inner_name": "a.txt"}]},
    ]})
    report = ctx.reconcile.scan(include_cloud=False)
    assert [e["book_id"] for e in report["index"]["orphan"]] == ["bk1"]
    names = [p["name"] for p in report["index"]["package_orphan"]]
    assert "b.txt" in names


def test_fix_removes_live_orphan_cloud_file(ctx, monkeypatch):
    _seed(ctx, "在架")
    extra = "小说书库/已完结/X/不该在.txt"
    remote = FakeRemote({extra: 10})
    _install_fake(ctx, monkeypatch, remote)
    report = {"cloud": {"orphan": [extra], "missing": [], "trashed": [], "error": ""},
              "index": {"orphan": [], "missing": [], "package_orphan": []},
              "counts": {}}
    got = ctx.reconcile.fix(report)
    assert extra not in remote.paths
    assert got["cloud"]["done"] == [extra]
