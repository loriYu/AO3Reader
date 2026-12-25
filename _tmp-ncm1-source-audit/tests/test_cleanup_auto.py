"""本地中转副本自动清理：到期删文件 + 连空文件夹一起删，未校验/未到期不删。"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import LocationKind  # noqa: E402

NOVEL = """第一章 夜航
风从舷边掠过，灯火在水面上拉出一条细线。

第二章 渡口
江面上没有一盏灯，只有水声。
"""


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.2, "size_stable_seconds": 1,
         "confirm_before_library": False, "retain_local_days": 3, "auto_clean_local": True},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    yield context
    context.shutdown()


def seed(ctx: AppContext, title: str, due: bool, cloud_verified: bool) -> tuple[Path, str]:
    """造一本已入库的书：本地文件放在 书库/<书名>/，按需配云端已校验记录与保留期。"""
    lib = ctx.config.dir("library")
    folder = lib / title
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{title} - 佚名.txt"
    path.write_text(NOVEL, encoding="utf-8")

    book_id = ctx.library.create_book(title, "佚名", "", "已完结")
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    file_id = ctx.library.add_file(
        content_id, _parse(path), _ident(title, path), path, path.name,
        original_name=path.name, is_current=True,
    )
    ctx.library.set_file_sha(file_id, _sha(path), path.stat().st_size)
    loc_id = ctx.library.add_location(
        file_id, LocationKind.LOCAL, str(path), state="verified",
        size=path.stat().st_size, sha256=_sha(path),
    )

    with ctx.db.session() as s:
        from novelcloud.db.models import FileLocation

        loc = s.get(FileLocation, loc_id)
        retain = datetime.now(timezone.utc) + (timedelta(days=-1) if due else timedelta(days=3))
        loc.retain_until = retain

    if cloud_verified:
        ctx.library.add_location(
            file_id, LocationKind.CLOUD, f"小说书库/已完结/{path.name}", state="verified",
            size=path.stat().st_size,
        )
    # 现行清理前置：除云端已校验外，还必须已有本地 ZIP 归档 verified 条目，
    # 否则只清本地会让这本书只剩云端一份。桩数据补齐这条归档记录。
    archive_pkg = ctx.config.dir("archive") / f"{title}.zip"
    ctx.library.add_location(
        file_id, LocationKind.ARCHIVE, str(archive_pkg), state="verified",
        size=path.stat().st_size, note=path.name,
    )
    return path, loc_id


def _parse(path: Path):
    from novelcloud.modules.parsers import parse_novel

    return parse_novel(path)


def _ident(title: str, path: Path):
    from novelcloud.modules.identify import parse_filename
    from novelcloud.modules.rules import RuleStore

    return parse_filename(path.name, RuleStore(Path("rules-empty.json")))


def _sha(path: Path) -> str:
    from novelcloud.core.util import sha256_file

    return sha256_file(path)


def test_auto_clean_removes_file_and_empty_folder(ctx):
    path, _ = seed(ctx, "长夜行舟", due=True, cloud_verified=True)
    folder = path.parent
    assert path.exists()

    stats = ctx.cleanup.auto_clean()
    assert stats["files"] == 1
    assert not path.exists()
    assert not folder.exists(), "书名文件夹应一起删掉"
    # 书库根目录必须保留
    assert ctx.config.dir("library").exists()


def test_auto_clean_skips_before_retain_date(ctx):
    path, _ = seed(ctx, "未到期之书", due=False, cloud_verified=True)
    stats = ctx.cleanup.auto_clean()
    assert stats["files"] == 0
    assert path.exists()


def test_auto_clean_skips_without_cloud_verified(ctx):
    path, _ = seed(ctx, "未上传之书", due=True, cloud_verified=False)
    stats = ctx.cleanup.auto_clean()
    assert stats["files"] == 0
    assert path.exists()


def test_auto_clean_respects_switch_off(ctx):
    path, _ = seed(ctx, "关掉开关之书", due=True, cloud_verified=True)
    ctx.config.update(auto_clean_local=False)
    stats = ctx.cleanup.auto_clean()
    assert stats["files"] == 0
    assert path.exists()


def test_auto_clean_keeps_folder_when_other_volume_remains(ctx):
    """同一本书还有别的卷没上传时，文件夹不能删。"""
    path, _ = seed(ctx, "多卷之书", due=True, cloud_verified=True)
    folder = path.parent
    spare = folder / "多卷之书（番外）.txt"
    spare.write_text(NOVEL, encoding="utf-8")

    ctx.cleanup.auto_clean()
    assert not path.exists()
    assert folder.exists(), "还有番外文件在，文件夹必须保留"
