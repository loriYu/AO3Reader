"""备份镜像：只补正本、无备份盘空转、彻底删除跟随删备份盘副本。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import LocationKind  # noqa: E402
from novelcloud.db.models import FileLocation  # noqa: E402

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


def _seed(ctx: AppContext, title: str, *, is_current: bool = True) -> tuple[str, str]:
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
        path, path.name, original_name=path.name, is_current=is_current,
    )
    ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="verified")
    ctx.library.add_location(
        file_id, LocationKind.CLOUD, f"小说书库/已完结/{path.name}", state="verified")
    return book_id, file_id


def test_no_backup_account_idles(ctx):
    _seed(ctx, "无备份盘")
    result = ctx.backup_mirror.mirror_missing()
    assert result["mirrored"] == 0
    assert "未配置备份网盘" in result["message"]
    purge = ctx.backup_mirror.delete_backup_for_books(["whatever"])
    assert purge["deleted"] == [] and purge["failed"] == []


def test_missing_plan_only_current_primary(ctx):
    _seed(ctx, "正本", is_current=True)
    _seed(ctx, "淘汰副本", is_current=False)
    plan = ctx.backup_mirror.missing_plan()
    assert len(plan) == 1
    assert "正本" in plan[0]["cloud_path"]
    assert "淘汰副本" not in plan[0]["cloud_path"]


def test_delete_backup_follows_purge(ctx):
    book_id, file_id = _seed(ctx, "跟随删除")
    # 登记一条备份盘镜像记录（账户 id=1，角色稍后补）
    with ctx.db.session() as s:
        s.add(FileLocation(
            file_id=file_id, kind=LocationKind.BACKUP,
            path="小说书库/已完结/跟随删除 - 佚名.txt",
            state="verified", account_id=1, note="备份网盘镜像",
        ))

    ctx.accounts.add("备份盘", "https://backup/dav", "u", "pw", role="backup")

    class FakeClient:
        def __init__(self):
            self.deleted = []

        def exists(self, p):
            return True

        def delete(self, p):
            self.deleted.append(p)
            return True

    fake = FakeClient()
    ctx.backup_mirror._client = lambda _aid: fake  # type: ignore[method-assign]

    result = ctx.backup_mirror.delete_backup_for_books([book_id])
    assert len(fake.deleted) == 1
    assert result["failed"] == []

    # 备份盘记录已清，主盘云端记录保留
    with ctx.db.session() as s:
        backup_left = s.query(FileLocation).filter(
            FileLocation.file_id == file_id, FileLocation.kind == LocationKind.BACKUP).count()
        cloud_left = s.query(FileLocation).filter(
            FileLocation.file_id == file_id, FileLocation.kind == LocationKind.CLOUD).count()
    assert backup_left == 0
    assert cloud_left == 1
