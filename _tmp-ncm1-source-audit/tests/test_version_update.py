"""完结/连载版本更新：上传（本例无网盘）、ZIP 替换、定版、删旧版。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import LocationKind  # noqa: E402
from novelcloud.core.util import sha256_file  # noqa: E402
from novelcloud.db.models import Book, BookContent, BookFile, FileLocation  # noqa: E402
from novelcloud.modules.version_update import VersionUpdatePipeline  # noqa: E402
from novelcloud.modules.pipeline import ImportPipeline  # noqa: E402

OLD = "第一章 开端\n旧版正文。\n"
NEW = "第一章 开端\n新版正文。\n第二章 结局\n完结。\n"
IMPORTED = NEW + "第三章 后记\n导入的完结版。\n"


class Task:
    task_id = "test-version-update"
    payload: dict = {}

    def progress(self, percent: int, message: str = "") -> None:
        self.percent = percent

    def log(self, message: str, action: str = "", level: str = "INFO") -> None:
        self.logs = getattr(self, "logs", []) + [message]

    def patch(self, **kwargs) -> None:
        self.payload.update(kwargs)

    def checkpoint(self) -> None:
        return None


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.2, "retain_local_days": 3},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    yield context
    context.shutdown()


def seed(ctx, completion: str = "未完结"):
    home = Path(ctx.library_root) / "测试书"
    home.mkdir(parents=True, exist_ok=True)
    old_path = home / "测试书 - 作者.txt"
    old_path.write_text(OLD, encoding="utf-8")
    new_dir = home / "待确认版本"
    new_dir.mkdir(parents=True, exist_ok=True)
    new_path = new_dir / "测试书 - 作者（完结）.txt"
    new_path.write_text(NEW, encoding="utf-8")

    with ctx.db.session() as s:
        book = Book(title="测试书", author="作者", completion=completion, confirmed=True)
        s.add(book)
        s.flush()
        content = BookContent(book_id=book.book_id, kind="main")
        s.add(content)
        s.flush()
        old = BookFile(
            content_id=content.content_id, format="txt", is_current=True,
            current_name=old_path.name, original_name=old_path.name,
            size=old_path.stat().st_size, sha256=sha256_file(old_path), chars=100,
        )
        s.add(old)
        s.flush()
        s.add(FileLocation(
            file_id=old.file_id, kind=LocationKind.LOCAL, path=str(old_path),
            state="verified", size=old_path.stat().st_size,
            sha256=old.sha256,
        ))
        new = BookFile(
            content_id=content.content_id, format="txt", is_current=False,
            current_name=new_path.name, original_name=new_path.name,
            size=new_path.stat().st_size, sha256=sha256_file(new_path), chars=200,
        )
        s.add(new)
        s.flush()
        s.add(FileLocation(
            file_id=new.file_id, kind=LocationKind.LOCAL, path=str(new_path),
            state="pending", size=new_path.stat().st_size, sha256=new.sha256,
        ))
        book_id, old_id, new_id = book.book_id, old.file_id, new.file_id

    # 先把旧版正常归档到 未完结 包，模拟“已上传并归档”的存量书
    ctx.archive.archive_books([book_id])
    old_entry = ctx.archive.lookup_book(book_id)
    return {"book_id": book_id, "old_id": old_id, "new_id": new_id,
            "old_path": old_path, "new_path": new_path,
            "old_archive": (old_entry or {}).get("archive", "")}


def test_force_mount_uses_client_for_small_version_file():
    from novelcloud.modules.upload import UploadRouter

    class Cfg:
        def get(self, key, default=None):
            return "auto" if key == "upload_backend" else default

    class WebDAV:
        def upload(self, *args, **kwargs):
            raise AssertionError("force_mount 不该走 WebDAV")

    class Mount:
        def upload(self, *args, **kwargs):
            return {"size": 1}

    router = UploadRouter.__new__(UploadRouter)
    router.ctx = type("Ctx", (), {"config": Cfg()})()
    router.webdav = WebDAV()
    router.mount = Mount()
    router.webdav_limit = 2 * 1024 * 1024
    result = router.upload(
        Path("a.txt"), "小说书库/未完结/C/a.txt", size=1024 * 1024,
        overwrite=True, force_mount=True,
    )
    assert result["size"] == 1


def test_mount_overwrite_replaces_same_size_cache(tmp_path, monkeypatch):
    from novelcloud.modules.cloudreve_mount import CloudreveMountClient

    root = tmp_path / "mount"
    (root / "小说书库").mkdir(parents=True)
    local = tmp_path / "new.txt"
    local.write_text("NEW!", encoding="utf-8")
    target = root / "小说书库" / "未完结" / "C" / "a.txt"
    target.parent.mkdir(parents=True)
    target.write_text("OLD!", encoding="utf-8")

    class Verifier:
        def stat(self, remote_path):
            return type("Item", (), {"size": target.stat().st_size})()

    client = CloudreveMountClient(root, Verifier(), verify_timeout_seconds=30, poll_seconds=1)
    monkeypatch.setattr(client, "process_running", lambda: True)
    result = client.upload(local, "小说书库/未完结/C/a.txt", overwrite=True)
    assert result["verified"] is True
    assert target.read_text(encoding="utf-8") == "NEW!"


def test_version_update_moves_completion_and_replaces_archive(ctx):
    data = seed(ctx)
    task = Task()
    task.payload = {
        "book_id": data["book_id"],
        "keep_file_id": data["new_id"],
        "drop_file_id": data["old_id"],
        "completion": "已完结",
        "account_id": 0,
    }
    VersionUpdatePipeline(ctx)(task)

    with ctx.db.session() as s:
        book = s.get(Book, data["book_id"])
        files = [f for c in book.contents for f in c.files]
        assert book.completion == "已完结"
        assert len(files) == 1 and files[0].file_id == data["new_id"] and files[0].is_current
        assert s.get(BookFile, data["old_id"]) is None
        home = Path(ctx.library_root) / "测试书"
        assert (home / "测试书 - 作者.txt").read_text(encoding="utf-8").replace("\r\n", "\n") == NEW
        assert not (home / "测试书 - 作者 (1).txt").exists()
        assert not (home / "测试书 - 作者（完结）.txt").exists()

    entry = ctx.archive.lookup_book(data["book_id"])
    assert entry is not None
    assert entry["archive"].startswith("已完结/")
    assert entry["files"][0]["file_id"] == data["new_id"]
    root = Path(ctx.config.dir("archive"))
    # 旧包如果只剩这一本，应该被删掉；新包只保留规范名，不带 Safety 的 (1)
    assert not (root / data["old_archive"]).exists()
    with __import__("zipfile").ZipFile(root / entry["archive"]) as zf:
        names = zf.namelist()
        assert zf.read("测试书 - 作者.txt").decode("utf-8").replace("\r\n", "\n") == NEW
    assert "测试书 - 作者.txt" in names
    assert "测试书 - 作者 (1).txt" not in names
    assert "测试书 - 作者（完结）.txt" not in names


def test_version_update_same_archive_package_replaces_old_entry(ctx):
    data = seed(ctx, "未完结")
    task = Task()
    task.payload = {
        "book_id": data["book_id"],
        "keep_file_id": data["new_id"],
        "drop_file_id": data["old_id"],
        "completion": "未完结",
        "account_id": 0,
    }
    VersionUpdatePipeline(ctx)(task)

    entry = ctx.archive.lookup_book(data["book_id"])
    assert entry is not None
    assert entry["archive"] == data["old_archive"]
    package = Path(ctx.config.dir("archive")) / entry["archive"]
    assert package.is_file()
    with __import__("zipfile").ZipFile(package) as zf:
        names = zf.namelist()
        assert zf.read("测试书 - 作者.txt").decode("utf-8").replace("\r\n", "\n") == NEW
    assert names.count("测试书 - 作者.txt") == 1
    assert "测试书 - 作者 (1).txt" not in names
    assert "测试书 - 作者（完结）.txt" not in names


def test_version_update_local_only_defers_cloud(ctx):
    """仅本地模式不建云端连接；旧云端路径挂 stale，本地标 cloud_pending。"""
    data = seed(ctx, "未完结")
    with ctx.db.session() as s:
        old = s.get(BookFile, data["old_id"])
        old.locations.append(FileLocation(
            file_id=old.file_id, kind=LocationKind.CLOUD,
            path="小说书库/未完结/C/测试书 - 作者.txt", state="verified",
            size=old.size or 10, account_id=1,
        ))
        book = s.get(Book, data["book_id"])
        book.needs_confirm = True
        book.confirm_reason = "版本差异：新版字数明显更多"

    task = Task()
    task.payload = {
        "book_id": data["book_id"],
        "keep_file_id": data["new_id"],
        "drop_file_id": data["old_id"],
        "completion": "未完结",
        "account_id": 0,
        "skip_cloud": True,
    }
    VersionUpdatePipeline(ctx)(task)

    with ctx.db.session() as s:
        book = s.get(Book, data["book_id"])
        keep = s.get(BookFile, data["new_id"])
        assert book.needs_confirm is False
        assert keep.is_current
        local = next(loc for loc in keep.locations if loc.kind == LocationKind.LOCAL)
        assert local.state == "cloud_pending"
        stale = [loc for loc in keep.locations if loc.kind == LocationKind.CLOUD
                 and loc.state == "stale"]
        assert stale and stale[0].path.endswith("测试书 - 作者.txt")
    assert ctx.upload.pending_files(data["book_id"]), "仅本地处理完必须进入待上传列表"
    assert task.payload.get("cloud_deferred") is True
    assert task.payload.get("cloud_ok") is False


def test_version_update_keep_archived_version_materializes_from_zip(ctx):
    """保留的版本只剩 ZIP 归档时，先从归档临时解出，不能直接报“文件不存在”。"""
    data = seed(ctx, "未完结")
    Path(data["old_path"]).unlink()
    with ctx.db.session() as s:
        old = s.get(BookFile, data["old_id"])
        for loc in old.locations:
            if loc.kind == LocationKind.LOCAL:
                loc.state = "archived_deleted"

    task = Task()
    task.payload = {
        "book_id": data["book_id"],
        "keep_file_id": data["old_id"],
        "drop_file_id": data["new_id"],
        "completion": "未完结",
        "account_id": 0,
    }
    VersionUpdatePipeline(ctx)(task)

    with ctx.db.session() as s:
        book = s.get(Book, data["book_id"])
        files = [f for c in book.contents for f in c.files]
        assert len(files) == 1 and files[0].file_id == data["old_id"] and files[0].is_current
        assert s.get(BookFile, data["new_id"]) is None
        assert any(loc.kind == LocationKind.LOCAL and Path(loc.path).is_file()
                   for loc in files[0].locations)

    home = Path(ctx.library_root) / "测试书"
    current = home / "测试书 - 作者.txt"
    assert current.is_file()
    assert current.read_text(encoding="utf-8").replace("\r\n", "\n") == OLD


class FakeStat:
    def __init__(self, size: int, etag: str = "etag-x",
                 modified: str = "2026-12-15T04:00:00.000Z"):
        self.size = size
        self.etag = etag
        self.modified = modified


class FakeClient:
    def __init__(self):
        # files: path -> (size, etag, modified)；etag/modified 为空模拟身份不足
        self.files: dict[str, tuple[int, str, str]] = {}
        self.deleted: list[str] = []

    def mkdirs(self, path: str) -> None:
        return None

    def stat(self, path: str):
        if path not in self.files:
            return None
        size, etag, modified = self.files[path]
        return FakeStat(size, etag=etag, modified=modified)

    def delete(self, path: str) -> None:
        self.deleted.append(path)
        self.files.pop(path, None)


class FakeRouter:
    def __init__(self, ctx, account_id):
        self.ctx = ctx
        self.account_id = account_id
        self.webdav = FakeClient()
        # 预置台账已有云端位置，模拟远端对象存在，供删除前身份核对。
        with ctx.db.session() as s:
            for loc in s.query(FileLocation).filter(
                FileLocation.kind == LocationKind.CLOUD
            ).all():
                self.webdav.files[loc.path] = (loc.size or 0, "etag-x",
                                               "2026-12-15T04:00:00.000Z")

    def upload(self, local_path, remote_path, *, size, batch_count=1, task=None,
               overwrite=False, force_mount=False):
        self.webdav.files[remote_path] = (int(size), "etag-x",
                                          "2026-12-15T04:00:00.000Z")
        return {"size": int(size), "elapsed": 1, "speed_kbps": 1}


def test_discard_candidate_deletes_new_version_only(ctx):
    data = seed(ctx)
    result = ctx.version_update.discard_candidate(data["new_id"])
    assert result["deleted"] is True
    assert not data["new_path"].exists()
    with ctx.db.session() as s:
        assert s.get(BookFile, data["new_id"]) is None
        old = s.get(BookFile, data["old_id"])
        assert old is not None and old.is_current
        book = s.get(Book, data["book_id"])
        assert book is not None and book.completion == "未完结"


def test_version_update_deletes_multiple_drops(ctx):
    data = seed(ctx)
    ctx.library.flag_confirm(data["book_id"], "版本差异待比对：未完结·无更号 → 已完结·无更号")
    extra_path = data["new_path"].parent / "测试书 - 作者（完结·更2）.txt"
    extra_path.write_text(IMPORTED + "第二份旧候选。\n", encoding="utf-8")
    with ctx.db.session() as s:
        new_row = s.get(BookFile, data["new_id"])
        content = s.get(BookContent, new_row.content_id)
        extra = BookFile(
            content_id=content.content_id, format="txt", is_current=False,
            current_name=extra_path.name, original_name=extra_path.name,
            size=extra_path.stat().st_size, sha256=sha256_file(extra_path), chars=10,
        )
        s.add(extra)
        s.flush()
        s.add(FileLocation(
            file_id=extra.file_id, kind=LocationKind.LOCAL, path=str(extra_path),
            state="verified", size=extra_path.stat().st_size, sha256=extra.sha256,
        ))
        extra_id = extra.file_id

    task = Task()
    task.payload = {
        "book_id": data["book_id"],
        "keep_file_id": data["new_id"],
        "drop_file_id": data["old_id"],
        "drop_file_ids": [data["old_id"], extra_id],
        "completion": "已完结",
        "account_id": 0,
    }
    VersionUpdatePipeline(ctx)(task)

    assert data["old_path"].is_file()
    assert data["old_path"].read_text(encoding="utf-8").replace("\r\n", "\n") == NEW
    assert not extra_path.exists()
    with ctx.db.session() as s:
        assert s.get(BookFile, data["old_id"]) is None
        assert s.get(BookFile, extra_id) is None
        assert s.get(BookFile, data["new_id"]).is_current
        book = s.get(Book, data["book_id"])
        assert book.needs_confirm is False
        assert "版本差异" not in (book.confirm_reason or "")


def test_version_pending_mark_lands_in_confirm_and_version_compare(ctx):
    from novelcloud.ui.main_window import MainWindow

    data = seed(ctx)
    reason = MainWindow._version_pending_reason({
        "cur_completion": "未完结", "cur_seq": 0,
        "new_completion": "已完结", "new_seq": 0,
        "summary": "新文件字数明显少于现有版本",
    })
    ctx.library.flag_confirm(data["book_id"], reason)
    pending = {b["book_id"]: b for b in ctx.library.pending_books(fresh=True)}
    assert data["book_id"] in pending
    assert "版本差异" in pending[data["book_id"]]["confirm_reason"]
    books = {b["book_id"]: b for b in ctx.library.version_pending_books()}
    assert data["book_id"] in books
    assert len(books[data["book_id"]]["files"]) >= 2


def test_import_completion_version_registers_pending_update(ctx, tmp_path):
    data = seed(ctx)
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    new_file = incoming / "测试书 - 作者（完结）.txt"
    new_file.write_text(IMPORTED, encoding="utf-8")

    task = Task()
    task.payload = {"novels": [str(new_file)], "contexts": {}}
    ImportPipeline(ctx)._phase_parse(task)

    updates = task.payload.get("serial_updates") or []
    assert len(updates) == 1
    item = updates[0]
    assert item["book_id"] == data["book_id"]
    assert item["new_completion"] == "已完结"
    assert item["is_completion_update"] is True
    assert item["new_file_id"]
    with ctx.db.session() as s:
        book = s.get(Book, data["book_id"])
        assert book.completion == "未完结"  # 只登记待确认，不擅自改分类
        new_row = s.get(BookFile, item["new_file_id"])
        assert new_row is not None and not new_row.is_current


def test_version_update_guardrail_holds_old_cloud(ctx, monkeypatch):
    """临时闸门：fencing 未完成前，旧云对象保留为 stale，不被自动删除。"""
    import novelcloud.modules.version_update as vu

    data = seed(ctx)
    old_cloud = "小说书库/未完结/C/测试书 - 作者.txt"
    with ctx.db.session() as s:
        s.add(FileLocation(
            file_id=data["old_id"], kind=LocationKind.CLOUD, path=old_cloud,
            state="verified", size=data["old_path"].stat().st_size, account_id=1,
        ))
    routers: list[FakeRouter] = []

    class _CapturingRouter(FakeRouter):
        def __init__(self, ctx, account_id):
            super().__init__(ctx, account_id)
            routers.append(self)

    monkeypatch.setattr(vu, "UploadRouter", _CapturingRouter)
    task = Task()
    task.payload = {
        "book_id": data["book_id"],
        "keep_file_id": data["new_id"],
        "drop_file_id": data["old_id"],
        "completion": "已完结",
        "account_id": 999,
    }
    VersionUpdatePipeline(ctx)(task)

    # 闸门关闭：整个版本更新链路不得调用远端 delete，deleted 必须为空。
    assert all(r.webdav.deleted == [] for r in routers)
    entry = ctx.archive.lookup_book(data["book_id"])
    assert entry["archive"].startswith("已完结/")
    with ctx.db.session() as s:
        keep = s.get(BookFile, data["new_id"])
        clouds = {loc.path: loc.state for loc in keep.locations
                  if loc.kind == LocationKind.CLOUD}
        # 旧云保留 stale（删除成功才会清掉这条 stale 记录）
        assert clouds[old_cloud] == "stale"
        assert any("/已完结/" in p and state == "verified"
                   for p, state in clouds.items())


def test_version_update_skips_when_no_second_identity(ctx, monkeypatch):
    """场景：远端缺第二身份（ETag/修改时间均空），归属无法确认，保留不删。"""
    import novelcloud.modules.version_update as vu

    data = seed(ctx)
    old_cloud = "小说书库/未完结/C/测试书 - 作者.txt"
    with ctx.db.session() as s:
        s.add(FileLocation(
            file_id=data["old_id"], kind=LocationKind.CLOUD, path=old_cloud,
            state="verified", size=data["old_path"].stat().st_size, account_id=1,
        ))

    class _NoIdentityRouter(FakeRouter):
        def __init__(self, ctx, account_id):
            super().__init__(ctx, account_id)
            size = data["old_path"].stat().st_size
            self.webdav.files[old_cloud] = (size, "", "")

    monkeypatch.setattr(vu, "UploadRouter", _NoIdentityRouter)
    task = Task()
    task.payload = {
        "book_id": data["book_id"],
        "keep_file_id": data["new_id"],
        "drop_file_id": data["old_id"],
        "completion": "已完结",
        "account_id": 999,
    }
    VersionUpdatePipeline(ctx)(task)

    with ctx.db.session() as s:
        keep = s.get(BookFile, data["new_id"])
        clouds = {loc.path: loc.state for loc in keep.locations
                  if loc.kind == LocationKind.CLOUD}
        assert clouds[old_cloud] == "stale"



def test_version_update_keeps_stale_tag_if_old_cloud_delete_fails(ctx, monkeypatch):
    import novelcloud.modules.version_update as vu

    data = seed(ctx)
    old_cloud = "小说书库/未完结/C/测试书 - 作者.txt"
    with ctx.db.session() as s:
        s.add(FileLocation(
            file_id=data["old_id"], kind=LocationKind.CLOUD, path=old_cloud,
            state="verified", size=data["old_path"].stat().st_size, account_id=1,
        ))
    monkeypatch.setattr(vu, "UploadRouter", FakeRouter)

    original_delete = FakeClient.delete

    def broken_delete(self, path):
        raise RuntimeError("network down")

    monkeypatch.setattr(FakeClient, "delete", broken_delete)
    task = Task()
    task.payload = {
        "book_id": data["book_id"],
        "keep_file_id": data["new_id"],
        "drop_file_id": data["old_id"],
        "completion": "已完结",
        "account_id": 999,
    }
    try:
        VersionUpdatePipeline(ctx)(task)
    finally:
        monkeypatch.setattr(FakeClient, "delete", original_delete)

    with ctx.db.session() as s:
        keep = s.get(BookFile, data["new_id"])
        clouds = {loc.path: loc.state for loc in keep.locations if loc.kind == LocationKind.CLOUD}
        assert clouds[old_cloud] == "stale"
        assert any("/已完结/" in path and path.endswith("测试书 - 作者.txt")
                   and state == "verified" for path, state in clouds.items())
