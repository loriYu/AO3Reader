"""改书名后，网盘文件名必须跟着变：旧名副本不能挡住重新上传，上传后旧记录要标成旧名副本。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import LocationKind  # noqa: E402
from novelcloud.core.util import sha256_file  # noqa: E402

NOVEL = """第一章 夜航
风从舷边掠过，灯火在水面上拉出一条细线。
"""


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


def seed(ctx: AppContext, title: str = "改名之书") -> tuple[str, Path, str]:
    lib_root = ctx.config.dir("library")
    folder = lib_root / title
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{title} - 佚名.txt"
    path.write_text(NOVEL, encoding="utf-8")

    from novelcloud.modules.identify import parse_filename
    from novelcloud.modules.parsers import parse_novel

    parse = parse_novel(path)
    ident = parse_filename(path.name, ctx.rules)
    book_id = ctx.library.create_book(title, "佚名", "", "已完结")
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    file_id = ctx.library.add_file(content_id, parse, ident, path, path.name,
                                   original_name=path.name, is_current=True)
    sha = sha256_file(path)
    ctx.library.set_file_sha(file_id, sha, path.stat().st_size)
    ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="verified",
                             size=path.stat().st_size, sha256=sha)
    # 旧名字的云端副本，已校验
    ctx.library.add_location(file_id, LocationKind.CLOUD,
                             f"小说书库/已完结/{path.name}", state="verified",
                             size=path.stat().st_size)
    return book_id, path, file_id


def test_cloud_copy_with_same_name_skips_upload(ctx):
    book_id, path, _ = seed(ctx)
    assert not any(f["book_id"] == book_id for f in ctx.upload.pending_files()), \
        "云端有同名副本时不该重复排队"


def test_renamed_book_goes_back_to_upload_queue(ctx):
    book_id, path, _ = seed(ctx)
    ctx.library.update_book_info(book_id, "改名之后的书名", "佚名", "已完结",
                                safety=ctx.safety, rename_local=True)
    files = ctx.upload.pending_files(book_id)
    assert files, "书改了名、云端还是旧名副本，必须重新排进待上传"
    assert files[0]["name"] == "改名之后的书名 - 佚名.txt", files[0]
    assert Path(files[0]["local_path"]).name == files[0]["name"]


def test_new_upload_marks_old_cloud_copy_stale(ctx):
    from types import SimpleNamespace

    from novelcloud.db.models import FileLocation

    book_id, path, file_id = seed(ctx)
    ctx.library.update_book_info(book_id, "改名之后的书名", "佚名", "已完结",
                                safety=ctx.safety, rename_local=True)
    local = next(p for p in Path(ctx.config.dir("library")).rglob("改名之后的书名*"))
    ctx.upload_pipeline._mark_verified(
        1, file_id, f"小说书库/已完结/{local.name}",
        local.stat().st_size, sha256_file(local), SimpleNamespace(task_id="t-test"),
    )
    with ctx.db.session() as s:
        states = {
            loc.path: loc.state
            for loc in s.query(FileLocation).filter(
                FileLocation.file_id == file_id, FileLocation.kind == LocationKind.CLOUD
            )
        }
    assert states[f"小说书库/已完结/{local.name}"] == "verified"
    assert states["小说书库/已完结/改名之书 - 佚名.txt"] == "stale", states
    # 新名字的副本已校验，就不再排队
    assert not any(f["book_id"] == book_id for f in ctx.upload.pending_files())


def test_enqueue_writes_all_tasks_in_one_go(ctx):
    """一次入队只提交一条事务：以前一个文件一次 submit，八千多个文件界面要卡几分钟。"""
    import json

    from novelcloud.db.models import FileLocation, TaskRecord

    book_id, path, file_id = seed(ctx)
    with ctx.db.session() as s:
        s.query(FileLocation).filter(FileLocation.kind == LocationKind.CLOUD).delete()
    files = ctx.upload.pending_files(book_id)
    assert [f["file_id"] for f in files] == [file_id]
    tasks = ctx.upload.enqueue([f["file_id"] for f in files], account_id=1)
    assert len(tasks) == 1
    with ctx.db.session() as s:
        record = s.get(TaskRecord, tasks[0])
        assert record.type == "upload" and record.status == "pending"
        assert json.loads(record.payload)["file_id"] == file_id


def test_enqueue_overwrite_flag_written_to_payload(ctx):
    """勾选「覆盖云端旧版」时 overwrite 写进任务 payload；默认 False，保留逐本确认。"""
    import json

    from novelcloud.db.models import FileLocation, TaskRecord

    book_id, path, file_id = seed(ctx)
    with ctx.db.session() as s:
        s.query(FileLocation).filter(FileLocation.kind == LocationKind.CLOUD).delete()

    tasks_no = ctx.upload.enqueue([file_id], account_id=1, overwrite=False)
    with ctx.db.session() as s:
        rec = s.get(TaskRecord, tasks_no[0])
        assert json.loads(rec.payload)["overwrite"] is False

    tasks_yes = ctx.upload.enqueue([file_id], account_id=1, overwrite=True)
    with ctx.db.session() as s:
        rec = s.get(TaskRecord, tasks_yes[0])
        assert json.loads(rec.payload)["overwrite"] is True
