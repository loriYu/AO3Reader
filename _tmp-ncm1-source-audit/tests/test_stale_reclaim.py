"""误标的「旧名副本」自动转正：只有文件名与库内一致、云端 SHA 也一致才动。"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import LocationKind  # noqa: E402

NOVEL = "第一章 夜航\n风从舷边掠过。\n"


class FakeCloud:
    def __init__(self, files: dict[str, bytes]):
        self.files = dict(files)

    def stat(self, path):
        data = self.files.get(path)
        if data is None:
            return None

        class _Item:
            size = len(data)

        return _Item()

    def download(self, path, dest):
        Path(dest).write_bytes(self.files[path])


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


def _seed(ctx: AppContext, title: str, cloud_name: str | None = None,
          state: str = "stale"):
    lib = ctx.config.dir("library")
    folder = lib / title
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{title} - 佚名.txt"
    path = folder / name
    path.write_bytes(NOVEL.encode("utf-8"))

    book_id = ctx.library.create_book(title, "佚名", "", "已完结")
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    from novelcloud.modules.identify import parse_filename
    from novelcloud.modules.parsers import parse_novel
    from novelcloud.modules.rules import RuleStore

    file_id = ctx.library.add_file(
        content_id, parse_novel(path),
        parse_filename(path.name, RuleStore(Path("rules-empty.json"))),
        path, path.name, original_name=path.name, is_current=True,
    )
    # add_file 不写 sha256，这里补上，才能验证 SHA 分支
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with ctx.db.session() as s:
        from novelcloud.db.models import BookFile

        row = s.query(BookFile).filter(BookFile.file_id == file_id).one()
        row.sha256 = digest
        row.size = path.stat().st_size
    ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="verified")
    cloud_path = f"小说书库/已完结/{cloud_name or name}"
    ctx.library.add_location(file_id, LocationKind.CLOUD, cloud_path, state=state)
    return file_id, cloud_path


def _router(ctx: AppContext, files: dict[str, bytes], monkeypatch):
    monkeypatch.setattr(ctx.accounts, "list_accounts",
                        lambda: [{"id": 1, "role": "primary", "enabled": True}])
    monkeypatch.setattr(ctx.accounts, "client", lambda *a, **k: FakeCloud(files))
    return ctx.upload


def _cloud_state(ctx: AppContext, file_id: str) -> str:
    with ctx.db.session() as s:
        from novelcloud.db.models import FileLocation

        loc = s.query(FileLocation).filter(
            FileLocation.file_id == file_id,
            FileLocation.kind == LocationKind.CLOUD,
        ).one()
        return loc.state


def test_reclaim_turns_same_name_stale_into_verified(ctx, monkeypatch):
    file_id, cloud_path = _seed(ctx, "同名误标")
    router = _router(ctx, {cloud_path: NOVEL.encode("utf-8")}, monkeypatch)
    result = router.reclaim_mislabeled_stale()
    assert result["fixed"]
    assert _cloud_state(ctx, file_id) == "verified"


def test_reclaim_leaves_real_old_name_copy_alone(ctx, monkeypatch):
    file_id, cloud_path = _seed(ctx, "真旧名副本", cloud_name="旧名字 - 佚名.txt")
    router = _router(ctx, {cloud_path: NOVEL.encode("utf-8")}, monkeypatch)
    result = router.reclaim_mislabeled_stale()
    assert not result["fixed"]
    assert _cloud_state(ctx, file_id) == "stale"


def test_reclaim_stays_put_when_sha_differs(ctx, monkeypatch):
    file_id, cloud_path = _seed(ctx, "内容不一致")
    router = _router(ctx, {cloud_path: b"different bytes"}, monkeypatch)
    result = router.reclaim_mislabeled_stale()
    assert not result["fixed"]
    assert result["failed"]
    assert _cloud_state(ctx, file_id) == "stale"


def test_reclaim_skips_when_same_path_has_another_verified(ctx, monkeypatch):
    file_id, cloud_path = _seed(ctx, "路径被占")
    # 另一本在同一路径上已有 verified → 这条 stale 是真重复记账，交给旧名副本流程
    other = ctx.library.create_book("占位书", "某人", "", "已完结")
    content_id = ctx.library.ensure_content(other, "main", "", 0)
    from novelcloud.modules.identify import parse_filename
    from novelcloud.modules.parsers import parse_novel
    from novelcloud.modules.rules import RuleStore

    lib = ctx.config.dir("library") / "占位书"
    lib.mkdir(parents=True, exist_ok=True)
    p = lib / "占位书 - 某人.txt"
    p.write_bytes("另一份内容\n".encode("utf-8"))
    other_file = ctx.library.add_file(
        content_id, parse_novel(p),
        parse_filename(p.name, RuleStore(Path("rules-empty.json"))),
        p, p.name, original_name=p.name, is_current=True)
    ctx.library.add_location(other_file, LocationKind.CLOUD, cloud_path, state="verified")
    router = _router(ctx, {cloud_path: NOVEL.encode("utf-8")}, monkeypatch)
    result = router.reclaim_mislabeled_stale()
    assert not result["fixed"]
    assert _cloud_state(ctx, file_id) == "stale"
