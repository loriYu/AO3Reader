"""正文广告批量清洗服务：dry_run 不写回，实写回删广告行并同步哈希。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import ContentKind, LocationKind  # noqa: E402
from novelcloud.core.safety import Safety  # noqa: E402
from novelcloud.db.models import Book, BookContent, BookFile, FileLocation  # noqa: E402
from novelcloud.db.session import Database  # noqa: E402
from novelcloud.modules.body_clean import BodyCleanService  # noqa: E402
from novelcloud.modules.library import LibraryService  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402

AD_BODY = (
    "第一章 开端\n"
    "他推开门，外面正下着瓢泼大雨，屋檐下挂着成串的水珠。\n"
    "群⑥⑧45⑦⑥4⑨5更多好看小说\n"
    "次日清晨，山间薄雾还没散尽，他已动身启程。\n"
)
PLAIN_BODY = "夜色渐深，万籁俱寂，唯有窗前一盏孤灯还亮着。\n他合上书卷，沉沉睡去。\n"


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
    yield ctx
    db.close()


def _add_book(ctx, title: str, body: str) -> dict:
    folder = Path(ctx.library_root) / "刑侦"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{title}-作者.txt"
    path = folder / name
    path.write_text(body, encoding="utf-8")
    with ctx.db.session() as s:
        book = Book(title=title, author="作者", completion="已完结", confirmed=True)
        s.add(book)
        s.flush()
        content = BookContent(book_id=book.book_id, kind=ContentKind.MAIN)
        s.add(content)
        s.flush()
        file_row = BookFile(
            content_id=content.content_id, format="txt", is_current=True,
            current_name=name, original_name=name, size=path.stat().st_size,
        )
        s.add(file_row)
        s.flush()
        s.add(FileLocation(
            file_id=file_row.file_id, kind=LocationKind.LOCAL,
            path=str(path), state="local", size=file_row.size,
        ))
        return {"book_id": book.book_id, "file_id": file_row.file_id, "path": path}


def test_dry_run_does_not_touch_file(env):
    item = _add_book(env, "八零年代", AD_BODY)
    service = BodyCleanService(env)
    report = service.run(dry_run=True)
    assert report["scanned"] == 1
    assert report["books_with_ad"] == 1
    assert report["removed_lines"] == 1
    # 预览不改文件
    assert item["path"].read_text(encoding="utf-8") == AD_BODY


def test_clean_writes_back_and_keeps_story(env):
    item = _add_book(env, "刑侦档案", AD_BODY)
    service = BodyCleanService(env)
    report = service.run(dry_run=False)
    assert report["changed"] == 1
    assert report["removed_lines"] == 1

    cleaned = item["path"].read_text(encoding="utf-8")
    assert "群⑥⑧45⑦⑥4⑨5" not in cleaned
    assert "他推开门" in cleaned and "次日清晨" in cleaned

    # 备份目录留有原件
    backups = list(env.config.dir("backup").glob("body_clean-*/*"))
    assert backups, "应备份原件"

    # DB 哈希/大小已随正文更新
    with env.db.session() as s:
        row = s.get(BookFile, item["file_id"])
        assert row.size == item["path"].stat().st_size
        assert row.sha256


def test_plain_story_has_no_hit(env):
    _add_book(env, " Plain", PLAIN_BODY)
    service = BodyCleanService(env)
    report = service.run(dry_run=False)
    assert report["books_with_ad"] == 0
    assert report["changed"] == 0


def test_book_ids_filter_limits_scope(env):
    a = _add_book(env, "甲书", AD_BODY)
    b = _add_book(env, "乙书", AD_BODY)
    service = BodyCleanService(env)
    report = service.run(dry_run=False, book_ids=[a["book_id"]])
    # 只处理选中的那一本
    assert report["scanned"] == 1
    assert report["changed"] == 1
    # 未选中的书原样保留
    assert "群⑥⑧45⑦⑥4⑨5" in b["path"].read_text(encoding="utf-8")


class _StubUpload:
    """桩掉真实云端：记录重传，不真的联网。"""

    def __init__(self):
        self.uploaded: list[tuple[str, object]] = []

    def upload_now(self, file_id, account_id=None):
        self.uploaded.append((file_id, account_id))
        return {"remote_path": f"/cloud/{file_id}.txt"}

    def fetch_from_cloud(self, file_id):
        raise AssertionError("本地缺失时才应取回，这个场景不该调用")

    def _primary_id(self):
        return None


class _StubArchive:
    """桩掉真实归档包：记录条目替换。"""

    def __init__(self):
        self.replaced: list[str] = []

    def restore_to_local(self, book_id):
        return None

    def book_archive_row(self, book_id):
        return {"files": [{"exists": True}]}

    def replace_book_entry(self, book_id, row):
        self.replaced.append(book_id)


def test_clean_and_sync_uploads_and_replaces(env):
    env.upload = _StubUpload()
    env.archive = _StubArchive()
    env.accounts = None
    item = _add_book(env, "同步本", AD_BODY)
    service = BodyCleanService(env)

    result = service.clean_and_sync(item["book_id"])

    assert result["ok"] and result["cleaned"]
    assert len(env.upload.uploaded) == 1
    # 闭环默认不指定账户：交由 upload_now 按完结状态分流（已完结→缤纷云，未完结/未知→小蓝）
    assert env.upload.uploaded[0][1] is None
    assert len(env.archive.replaced) == 1
    cleaned = item["path"].read_text(encoding="utf-8")
    assert "群⑥⑧45⑦⑥4⑨5" not in cleaned
    assert "他推开门" in cleaned


def test_clean_and_sync_no_ad_skips_upload(env):
    env.upload = _StubUpload()
    env.archive = _StubArchive()
    env.accounts = None
    item = _add_book(env, "干净本", PLAIN_BODY)
    service = BodyCleanService(env)

    result = service.clean_and_sync(item["book_id"])

    assert result["ok"] and not result["cleaned"]
    assert env.upload.uploaded == []
    assert env.archive.replaced == []


def test_clean_and_sync_archive_failure_keeps_going(env):
    """归档包替换失败：新云端仍上传，记录归档错误，继续不中断。"""
    env.upload = _StubUpload()

    class _BrokenArchive(_StubArchive):
        def replace_book_entry(self, book_id, row):
            raise RuntimeError("包不可写")

    env.archive = _BrokenArchive()
    env.accounts = None
    item = _add_book(env, "归档坏本", AD_BODY)
    service = BodyCleanService(env)

    result = service.clean_and_sync(item["book_id"])

    assert result["ok"] and result["cleaned"]
    assert len(env.upload.uploaded) == 1
    assert result["archive_replaced"] is False
    assert result["archive_error"]


def test_clean_and_sync_fetch_failure_returns_failure(env):
    """本地缺失、归档与云端都取不到：返回失败，不上传不替换。"""
    env.upload = _StubUpload()
    env.archive = _StubArchive()
    env.accounts = None
    item = _add_book(env, "取不到本", AD_BODY)
    item["path"].unlink()

    def _fetch(_file_id):
        raise ValueError("云端离线")

    env.upload.fetch_from_cloud = _fetch
    service = BodyCleanService(env)

    result = service.clean_and_sync(item["book_id"])

    assert result["ok"] is False
    assert "取不到" in result["reason"]
    assert env.upload.uploaded == []


def test_clean_sync_many_collects_results(env):
    """多选逐本闭环：汇总清洗完成 / 未改动 / 失败计数，单本失败不中断其余。"""
    env.upload = _StubUpload()
    env.archive = _StubArchive()
    env.accounts = None
    a = _add_book(env, "甲书", AD_BODY)
    b = _add_book(env, "乙书", PLAIN_BODY)
    service = BodyCleanService(env)

    result = service.clean_and_sync_many([a["book_id"], b["book_id"]])

    assert result["total"] == 2
    assert result["cleaned"] == 1
    assert result["skipped"] == 1
    assert result["failed"] == 0
    assert len(result["results"]) == 2


def test_clean_sync_many_isolates_upload_failure(env):
    """单本上传异常：远端结果未知标 unknown，隔离后继续下一本，不中断整批。"""
    env.upload = _StubUpload()
    env.archive = _StubArchive()
    env.accounts = None
    a = _add_book(env, "坏上传", AD_BODY)
    b = _add_book(env, "正常本", AD_BODY)

    class _BrokenUpload(_StubUpload):
        def upload_now(self, file_id, account_id=None):
            if file_id == a["file_id"]:
                raise RuntimeError("network down")
            return super().upload_now(file_id, account_id)

    env.upload = _BrokenUpload()
    service = BodyCleanService(env)

    result = service.clean_and_sync_many([a["book_id"], b["book_id"]])

    assert result["total"] == 2
    assert result["failed"] == 1
    assert result["cleaned"] == 1
    failed = next(r for r in result["results"] if not r["ok"])
    assert failed["upload_state"] == "unknown"
    assert "远端结果未知" in failed["reason"]
    # 正常本仍走完上传闭环
    assert len(env.upload.uploaded) == 1


def test_apply_review_rebuilds_by_decision():
    """人工裁决重建：drop 删行、keep 保留、edit 替换，未裁决保留原文。"""
    text = "甲行\n乙行\n丙行"
    decisions = {"1": "drop", 2: "keep", "3": {"edit": "改后行"}}
    out = BodyCleanService.apply_review(text, decisions)
    lines = out.splitlines()
    assert "甲行" not in lines
    assert "乙行" in lines
    assert "改后行" in lines


def test_clean_one_applies_decisions_before_machine(env):
    """闭环先应用人工裁决：drop 行删除、edit 行替换，再走机器打底。"""
    body = "正文一句\n广告群号 12345\n另一正文\n"
    item = _add_book(env, "裁决本", body)
    service = BodyCleanService(env)
    decisions = {"2": "drop", 3: {"edit": "替换后的第三行"}}
    out = service._clean_one(
        {"book_id": item["book_id"], "title": "裁决本", "author": "甲",
         "path": item["path"], "file_id": item["file_id"]},
        dry_run=True, backup_dir=env.config.dir("backup"), sample_cap=20,
        decisions=decisions)
    assert out["status"] != "failed"


def test_review_preview_falls_back_to_archive(env):
    """本地正本已删：预览从归档 ZIP 临时解压出对照，不登记台账。"""
    item = _add_book(env, "归档回退", AD_BODY)
    item["path"].unlink()
    archived = env.config.dir("archive") / "book.txt"
    archived.write_text(AD_BODY, encoding="utf-8")
    pkg = env.config.dir("archive") / "pkg.zip"
    pkg.write_bytes(b"PK")

    class _Arch:
        def lookup_book(self, _bid):
            return {"archive": "pkg.zip", "files": [{"inner_name": "book.txt"}]}

        def root(self):
            return env.config.dir("archive")

        def materialize(self, _package, _inner, _cache_dir):
            return archived

    env.archive = _Arch()
    service = BodyCleanService(env)

    rep = service.review_preview(book_ids=[item["book_id"]])
    assert rep["total"] == 1
    sample = rep["samples"][0]
    assert sample["status"] in ("changed", "clean")
    assert sample["orig_chars"] > 0


def test_review_preview_missing_when_nowhere(env):
    """本地、归档都取不到：标 missing，不崩溃、字数为 0。"""
    item = _add_book(env, "取不到本", AD_BODY)
    item["path"].unlink()

    class _Arch:
        def lookup_book(self, _bid):
            return None

    env.archive = _Arch()
    service = BodyCleanService(env)

    rep = service.review_preview(book_ids=[item["book_id"]])
    sample = rep["samples"][0]
    assert sample["status"] == "missing"
    assert sample["orig_chars"] == 0


def test_cleanup_deletes_old_cloud_after_verified_upload(env):
    """新正本上传校验通过后，自动清理其他盘上的旧云端副本并删台账旧记录。"""
    item = _add_book(env, "删旧副本", AD_BODY)
    old_path = "小说书库/已完结/#/删旧副本-作者.txt"
    with env.db.session() as s:
        s.add(FileLocation(
            file_id=item["file_id"], kind=LocationKind.CLOUD, path=old_path,
            state="verified", size=53259, account_id=1,
        ))

    class _StubCloud:
        def __init__(self):
            self.deleted: list[str] = []

        def stat(self, _p):
            return object()

        def delete(self, p):
            self.deleted.append(p)

    class _StubAccounts:
        def __init__(self):
            self.cloud = _StubCloud()

        def client(self, _account_id, **_kw):
            return self.cloud

    class _StubUpload:
        def upload_now(self, file_id, account_id=None):
            return {"remote_path": "/new/已完结/x.txt", "size": 40}

        def fetch_from_cloud(self, file_id):
            return None

        def _primary_id(self):
            return 1

    class _StubArchive:
        def restore_to_local(self, _bid):
            return None

        def book_archive_row(self, _bid):
            return {"files": [{"exists": True}]}

        def replace_book_entry(self, _bid, _row):
            pass

    env.upload = _StubUpload()
    env.archive = _StubArchive()
    env.accounts = _StubAccounts()
    service = BodyCleanService(env)

    result = service.clean_and_sync(item["book_id"])

    assert result["ok"] and result["cleaned"]
    assert result["cloud_deleted"] == [old_path]
    assert env.accounts.cloud.deleted == [old_path]
    with env.db.session() as s:
        leftover = (s.query(FileLocation)
                    .filter_by(file_id=item["file_id"], kind=LocationKind.CLOUD).count())
        assert leftover == 0


def _entry(item):
    return {"book_id": item["book_id"], "title": "还原本", "author": "作者",
            "path": item["path"], "file_id": item["file_id"]}


def test_restore_after_hash_failure_verifies(env, monkeypatch):
    """场景7：正本替换后台账提交失败，从备份还原且复核哈希/大小一致。"""
    import novelcloud.modules.body_clean as bc
    item = _add_book(env, "还原本", AD_BODY)
    orig = item["path"].read_bytes()
    service = BodyCleanService(env)

    def _boom(_file_id, _sha, _size):
        raise OSError("台账提交失败（模拟崩溃前中断）")

    monkeypatch.setattr(service, "_refresh_hash", _boom)
    out = service._clean_one(
        _entry(item), dry_run=False, backup_dir=env.config.dir("backup"), sample_cap=20,
    )

    assert out["status"] == "failed"
    assert "校验通过" in out["note"]
    # 正本已回退为原件内容，未丢失唯一正本
    assert item["path"].read_bytes() == orig
    # 备份原件保留在备份目录
    backups = [p for p in Path(env.config.dir("backup")).rglob("*") if p.is_file()]
    assert backups


def test_restore_failure_keeps_backup(env, monkeypatch):
    """场景8：还原过程再次中断，备份原件不被清理，标注需手动核对。"""
    import novelcloud.modules.body_clean as bc
    item = _add_book(env, "还原中断本", AD_BODY)
    service = BodyCleanService(env)

    real_copy2 = bc.shutil.copy2
    calls = {"n": 0}

    def _copy2(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:  # 第二次是失败后的还原复制
            raise OSError("还原过程中断")
        return real_copy2(src, dst)

    def _hash_fail(_file_id, _sha, _size):
        raise OSError("台账失败")

    monkeypatch.setattr(bc.shutil, "copy2", _copy2)
    monkeypatch.setattr(service, "_refresh_hash", _hash_fail)

    out = service._clean_one(
        _entry(item), dry_run=False, backup_dir=env.config.dir("backup"), sample_cap=20,
    )

    assert out["status"] == "failed"
    assert "未能自动还原" in out["note"]
    # 备份原件（第一次复制成功）仍在，未被当成临时文件删掉
    backups = [p for p in Path(env.config.dir("backup")).rglob("*") if p.is_file()]
    assert backups

