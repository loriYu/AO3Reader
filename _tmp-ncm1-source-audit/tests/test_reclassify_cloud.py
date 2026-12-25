"""云端重新归类：已上云文件按本地当前完结状态/书名服务端 MOVE 归位。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import LocationKind  # noqa: E402

NOVEL = "第一章 夜航\n风从舷边掠过。\n"


class FakeCloud:
    def __init__(self, files: dict[str, bytes], move_ok: bool = True):
        self.files = dict(files)
        self.move_ok = move_ok
        self.moved: list[tuple[str, str]] = []

    def stat(self, path):
        data = self.files.get(path)
        if data is None:
            return None

        class _Item:
            size = len(data)

        return _Item()

    def exists(self, path):
        return path in self.files

    def mkdirs(self, _folder):
        return True

    def move(self, old_path, new_path, overwrite=False):
        if not self.move_ok:
            return False
        self.moved.append((old_path, new_path))
        data = self.files.pop(old_path, b"")
        self.files[new_path] = data
        return True


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.2,
         "size_stable_seconds": 1, "confirm_before_library": False,
         "cloudreve_mount_root": str(tmp_path / "mount")},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    yield context
    context.shutdown()


def _seed(ctx: AppContext, title: str, completion: str, cloud_path: str, state: str = "verified"):
    lib = ctx.config.dir("library") / title
    lib.mkdir(parents=True, exist_ok=True)
    name = f"{title} - 佚名.txt"
    path = lib / name
    path.write_bytes(NOVEL.encode("utf-8"))

    book_id = ctx.library.create_book(title, "佚名", "", completion)
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    from novelcloud.modules.identify import parse_filename
    from novelcloud.modules.parsers import parse_novel
    from novelcloud.modules.rules import RuleStore

    file_id = ctx.library.add_file(
        content_id, parse_novel(path),
        parse_filename(path.name, RuleStore(Path("rules-empty.json"))),
        path, path.name, original_name=path.name, is_current=True,
    )
    ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="verified")
    ctx.library.add_location(file_id, LocationKind.CLOUD, cloud_path, state=state)
    return book_id, file_id, cloud_path


def _router(ctx: AppContext, files: dict[str, bytes], monkeypatch, move_ok: bool = True):
    monkeypatch.setattr(ctx.accounts, "list_accounts",
                        lambda: [{"id": 1, "role": "primary", "enabled": True}])
    cloud = FakeCloud(files, move_ok=move_ok)
    monkeypatch.setattr(ctx.accounts, "client", lambda *a, **k: cloud)
    return ctx.upload, cloud


def _cloud_path(ctx: AppContext, file_id: str) -> str:
    with ctx.db.session() as s:
        from novelcloud.db.models import FileLocation

        loc = s.query(FileLocation).filter(
            FileLocation.file_id == file_id,
            FileLocation.kind == LocationKind.CLOUD,
        ).one()
        return loc.path


def test_reclassify_moves_finished_from_unknown_dir(ctx, monkeypatch):
    # 本地已完结，云端还留在「完结未知」目录 → 归位到「已完结」
    _, file_id, old_path = _seed(
        ctx, "归类归位", "已完结", "小说书库/完结未知/G/归类归位 - 佚名.txt",
    )
    router, cloud = _router(ctx, {old_path: NOVEL.encode("utf-8")}, monkeypatch)
    result = router.reclassify_cloud()
    assert result["total"] == 1
    assert result["moved"]
    new_path = _cloud_path(ctx, file_id)
    assert new_path.split("/")[1] == "已完结"
    assert cloud.moved and cloud.moved[0][0] == old_path


def test_reclassify_skips_when_already_correct(ctx, monkeypatch):
    # 云端已在「已完结」目录 → 一致跳过，不发 MOVE
    _, file_id, old_path = _seed(
        ctx, "已经在对目录", "已完结", "小说书库/已完结/Y/已经在对目录 - 佚名.txt",
    )
    router, cloud = _router(ctx, {old_path: NOVEL.encode("utf-8")}, monkeypatch)
    result = router.reclassify_cloud()
    assert result["skipped"] == 1
    assert not result["moved"]
    assert not cloud.moved
    assert _cloud_path(ctx, file_id) == old_path


def test_reclassify_records_failure(ctx, monkeypatch):
    _, _, old_path = _seed(
        ctx, "移动失败", "已完结", "小说书库/完结未知/Y/移动失败 - 佚名.txt",
    )
    router, _ = _router(ctx, {old_path: NOVEL.encode("utf-8")}, monkeypatch, move_ok=False)
    result = router.reclassify_cloud()
    assert result["failed"]
    assert not result["moved"]
