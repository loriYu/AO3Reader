"""按完结状态分仓选盘：已完结→备份盘，未完结/未知→主盘；备份盘缺失回退主盘。"""
from __future__ import annotations

import json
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
         "confirm_before_library": False},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    yield context
    context.shutdown()


def _seed(ctx: AppContext, title: str, completion: str) -> str:
    lib = ctx.config.dir("library")
    folder = lib / title
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{title} - 佚名.txt"
    path.write_text(NOVEL, encoding="utf-8")

    from novelcloud.modules.identify import parse_filename
    from novelcloud.modules.parsers import parse_novel
    from novelcloud.modules.rules import RuleStore

    book_id = ctx.library.create_book(title, "佚名", "", completion)
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    file_id = ctx.library.add_file(
        content_id, parse_novel(path), parse_filename(path.name, RuleStore(Path("rules-empty.json"))),
        path, path.name, original_name=path.name, is_current=True,
    )
    ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="verified")
    return file_id


def test_router_picks_backup_for_finished(ctx):
    primary = ctx.accounts.add("主盘", "https://primary/dav", "u", "pw", role="primary")
    backup = ctx.accounts.add("备份盘", "https://backup/s3", "u", "pw",
                              role="backup", kind="s3")

    assert ctx.accounts.account_for_completion("已完结")["id"] == backup
    assert ctx.accounts.account_for_completion("未完结")["id"] == primary
    assert ctx.accounts.account_for_completion("未知")["id"] == primary
    assert ctx.accounts.account_for_completion(None)["id"] == primary


def test_finished_falls_back_to_primary_without_backup(ctx):
    primary = ctx.accounts.add("主盘", "https://primary/dav", "u", "pw", role="primary")
    assert ctx.accounts.account_for_completion("已完结")["id"] == primary


def test_enqueue_splits_by_completion(ctx):
    primary = ctx.accounts.add("主盘", "https://primary/dav", "u", "pw", role="primary")
    backup = ctx.accounts.add("备份盘", "https://backup/s3", "u", "pw",
                              role="backup", kind="s3")

    finished = _seed(ctx, "完结之书", "已完结")
    ongoing = _seed(ctx, "连载之书", "未完结")
    unknown = _seed(ctx, "未知之书", "未知")

    tasks = ctx.upload.enqueue([finished, ongoing, unknown])
    with ctx.db.session() as s:
        from novelcloud.db.models import TaskRecord
        payload = {}
        for tid in tasks:
            rec = s.get(TaskRecord, tid)
            body = json.loads(rec.payload)
            payload[body["file_id"]] = body["account_id"]

    assert payload[finished] == backup
    assert payload[ongoing] == primary
    assert payload[unknown] == primary


def test_enqueue_explicit_account_overrides_split(ctx):
    primary = ctx.accounts.add("主盘", "https://primary/dav", "u", "pw", role="primary")
    ctx.accounts.add("备份盘", "https://backup/s3", "u", "pw",
                      role="backup", kind="s3")
    finished = _seed(ctx, "完结之书", "已完结")

    tasks = ctx.upload.enqueue([finished], account_id=primary)
    with ctx.db.session() as s:
        from novelcloud.db.models import TaskRecord
        rec = s.get(TaskRecord, tasks[0])
        assert json.loads(rec.payload)["account_id"] == primary


def test_mark_verified_refreshes_account_on_reupload(ctx):
    """换盘重传命中同路径记录时，台账 account_id 刷新为本次落盘盘，不残留旧盘。"""
    primary = ctx.accounts.add("主盘", "https://primary/dav", "u", "pw", role="primary")
    backup = ctx.accounts.add("备份盘", "https://backup/s3", "u", "pw",
                              role="backup", kind="s3")
    file_id = _seed(ctx, "换盘之书", "已完结")
    # 旧云端记录落在主盘
    ctx.library.add_location(file_id, LocationKind.CLOUD, "/dir/换盘之书 - 佚名.txt",
                             state="verified", size=40, account_id=primary)

    ctx.upload_pipeline._mark_verified(backup, file_id, "/dir/换盘之书 - 佚名.txt",
                                       40, "sha-refresh", None)

    with ctx.db.session() as s:
        from novelcloud.db.models import FileLocation
        loc = (s.query(FileLocation)
               .filter_by(file_id=file_id, kind=LocationKind.CLOUD).first())
        assert loc.account_id == backup
