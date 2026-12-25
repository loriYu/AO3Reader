"""本地缺失但云端有记录：编辑信息后自动取回、重传、删旧云端、换 ZIP 条目。"""
from __future__ import annotations

import sys
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import ContentKind, LocationKind  # noqa: E402
from novelcloud.core.safety import Safety  # noqa: E402
from novelcloud.db.models import Book, BookContent, BookFile, FileLocation  # noqa: E402
from novelcloud.db.session import Database  # noqa: E402
from novelcloud.modules.library import LibraryService  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402
from novelcloud.modules.upload import UploadPipeline, UploadService  # noqa: E402


class FakeCloudClient:
    def __init__(self, files):
        self.files = dict(files)
        self.deleted = []

    def download(self, remote, target: Path):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.files[remote])

    def mkdirs(self, remote):
        return None

    def stat(self, remote):
        if remote not in self.files:
            return None
        return SimpleNamespace(size=len(self.files[remote]))

    def delete(self, remote):
        self.deleted.append(remote)
        self.files.pop(remote, None)


class FakeArchive:
    def __init__(self, row):
        self.row = row
        self.replaced = []

    def lookup_book(self, book_id):
        return {"book_id": book_id, "archive": "已完结/F.zip"}

    def book_archive_row(self, book_id):
        return dict(self.row)

    def replace_book_entry(self, book_id, row):
        self.replaced.append((book_id, dict(row)))
        return {"ok": True}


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
    ctx.upload = UploadService(ctx)
    ctx.upload_pipeline = UploadPipeline(ctx)
    yield ctx
    db.close()


def _book(ctx, title="浮浪真心", author="绿柠檬不酸", old_name="浮浪真心.txt"):
    content = b"first line\n\x00\x01binary-looking\n"
    with ctx.db.session() as s:
        book = Book(title=title, author=author, completion="已完结", confirmed=True)
        s.add(book)
        s.flush()
        c = BookContent(book_id=book.book_id, kind=ContentKind.MAIN)
        s.add(c)
        s.flush()
        f = BookFile(content_id=c.content_id, format="txt", is_current=True,
                     current_name=old_name, original_name=old_name, size=len(content))
        s.add(f)
        s.flush()
        s.add(FileLocation(file_id=f.file_id, kind=LocationKind.CLOUD,
                           path=f"小说书库/已完结/F/{old_name}", state="verified",
                           size=len(content), account_id=1))
        return book.book_id, f.file_id, content


def test_edit_missing_resync_replaces_archive_and_deletes_old_cloud(env, monkeypatch):
    book_id, file_id, content = _book(env)
    old_remote = "小说书库/已完结/F/浮浪真心.txt"
    new_remote = "小说书库/已完结/F/浮浪真心 - 绿柠檬不酸.txt"
    client = FakeCloudClient({old_remote: content})
    monkeypatch.setattr(env, "accounts", SimpleNamespace(client=lambda *a, **k: client), raising=False)

    archive_row = {
        "book_id": book_id, "archive": "已完结/F.zip",
        "files": [{"name": "浮浪真心 - 绿柠檬不酸.txt", "size": len(content)}],
    }
    archive = FakeArchive(archive_row)
    env.archive = archive

    order = []

    def fake_upload_now(fid, account_id=None, force_mount=True, status=None):
        order.append("upload")
        env.upload_pipeline._mark_verified(
            1, fid, new_remote, len(content), sha256(content).hexdigest(), None,
        )
        return {"remote_path": new_remote, "size": len(content), "account_id": 1}

    monkeypatch.setattr(env.upload, "upload_now", fake_upload_now)

    result = env.upload.sync_edited_book(
        book_id, "浮浪真心", "绿柠檬不酸", "已完结", safety=env.safety,
        status=lambda text: order.append(text),
    )

    assert result["uploaded"][0]["remote_path"] == new_remote
    assert result["archive_replaced"] == 1
    assert result["cloud_deleted"] == [old_remote]
    assert client.deleted == [old_remote]
    assert archive.replaced and archive.replaced[0][1]["archive"] == "已完结/F.zip"

    with env.db.session() as s:
        book = s.get(Book, book_id)
        assert book.author == "绿柠檬不酸"
        f = s.get(BookFile, file_id)
        assert f.current_name == "浮浪真心 - 绿柠檬不酸.txt"
        cloud = s.query(FileLocation).filter(
            FileLocation.file_id == file_id, FileLocation.kind == LocationKind.CLOUD
        ).all()
        assert [c.path for c in cloud] == [new_remote]
        local = s.query(FileLocation).filter(
            FileLocation.file_id == file_id, FileLocation.kind == LocationKind.LOCAL
        ).one()
        assert Path(local.path).exists()
        assert Path(local.path).name == f.current_name

    # 取回 → 改信息 → 换 ZIP → 上传 → 删旧云端
    assert any("取回" in x or "下载" in x for x in order if isinstance(x, str))
    assert order.index("upload") < len(order)
    assert result["cloud_skipped"] == []
    assert result["cloud_delete_failed"] == []


def test_upload_now_marks_cloud_verified(env, monkeypatch):
    book_id, file_id, content = _book(env, title="测试书", author="作者", old_name="测试书.txt")
    path = Path(env.library_root) / "测试书" / "测试书.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    with env.db.session() as s:
        f = s.get(BookFile, file_id)
        f.size = len(content)
        s.add(FileLocation(file_id=file_id, kind=LocationKind.LOCAL, path=str(path),
                           state="local", size=len(content)))

    remote = "小说书库/已完结/C/测试书.txt"
    client = FakeCloudClient({remote: content})
    monkeypatch.setattr(env, "accounts", SimpleNamespace(client=lambda *a, **k: client), raising=False)

    class FakeRouter:
        def __init__(self, ctx, account_id):
            self.webdav = client

        def upload(self, local_path, remote_path, force_mount=False, overwrite=False, **kwargs):
            client.files[remote_path] = Path(local_path).read_bytes()
            return {"backend": "fake", "remote_path": remote_path}

    monkeypatch.setattr("novelcloud.modules.upload.UploadRouter", FakeRouter)
    result = env.upload.upload_now(file_id, account_id=1)

    assert result["remote_path"] == remote
    with env.db.session() as s:
        locs = s.query(FileLocation).filter(
            FileLocation.file_id == file_id, FileLocation.kind == LocationKind.CLOUD
        ).all()
        assert any(loc.path == remote and loc.state == "verified" and loc.account_id == 1
                   for loc in locs)
