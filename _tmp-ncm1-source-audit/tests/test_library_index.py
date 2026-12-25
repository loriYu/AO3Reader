# -*- coding: utf-8 -*-
"""书库索引 HTML 生成测试：压缩内嵌、字段、只导正式书库、可写本地文件。"""
import base64
import gzip
import json
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from novelcloud.modules.library_index import LibraryIndexService, _tags_of
import novelcloud.modules.library_index as library_index_module


def _make_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE books (
            book_id INTEGER PRIMARY KEY, title TEXT, author TEXT, completion TEXT,
            updated_at TEXT, update_seq INTEGER, tags TEXT, summary TEXT,
            deleted_at TEXT, needs_confirm INTEGER, rating INTEGER DEFAULT 0,
            rating_reason TEXT DEFAULT '', body_cleaned INTEGER DEFAULT 0,
            body_cleaned_at TEXT
        );
        CREATE TABLE book_contents (content_id INTEGER PRIMARY KEY, book_id INTEGER, kind TEXT);
        CREATE TABLE book_files (
            file_id INTEGER PRIMARY KEY, content_id INTEGER, is_current INTEGER,
            current_name TEXT, original_name TEXT, format TEXT, size INTEGER,
            chars INTEGER, chapter_count INTEGER, last_chapter TEXT, head_sample TEXT
        );
        CREATE TABLE accounts (
            id INTEGER PRIMARY KEY, name TEXT, kind TEXT, role TEXT
        );
        CREATE TABLE file_locations (
            file_id INTEGER, kind TEXT, state TEXT, path TEXT, account_id INTEGER
        );
        """
    )
    con.executemany(
        "INSERT INTO accounts VALUES (?,?,?,?)",
        [(1, "小蓝云盘", "webdav", "primary"), (2, "缤纷云备份盘", "s3", "backup")],
    )
    tags = json.dumps([{"g": "设定", "t": "双性"}, {"g": "风格", "t": "甜宠"}], ensure_ascii=False)
    con.execute(
        "INSERT INTO books (book_id,title,author,completion,updated_at,update_seq,tags,summary,deleted_at,needs_confirm)"
        " VALUES (1,'测试书','作者甲','已完结','2026-11-27 10:00:00',58,?, '这是简介' ,NULL,0)",
        (tags,),
    )
    con.execute(
        "INSERT INTO books (book_id,title,author,completion,updated_at,update_seq,tags,summary,deleted_at,needs_confirm)"
        " VALUES (2,'待确认书','作者乙','未完结','2026-11-27 11:00:00',0,NULL,NULL,NULL,1)"
    )
    con.execute("INSERT INTO book_contents VALUES (11,1,'main')")
    con.execute(
        "INSERT INTO book_files VALUES (21,11,1,'测试书 - 作者甲.txt','原始书名.txt','txt',2048,12345,20,'更58','内容标签：双性 甜宠\n文案：这是简介')"
    )
    con.execute("INSERT INTO file_locations VALUES (21,'cloud','verified','小说书库/已完结/C/测试书 - 作者甲.txt',1)")
    con.commit()
    con.close()


def _ctx(tmp: Path):
    data_root = tmp / "data"
    data_root.mkdir()
    db_path = data_root / "library.db"
    _make_db(db_path)

    class Accounts:
        @staticmethod
        def primary():
            return {"id": 1, "base_url": "https://dav.example/dav", "root_path": ""}

    config = SimpleNamespace(
        data_root=data_root,
        get=lambda key, default=None: 1.9 if key == "webdav_max_mb" else default,
    )
    return SimpleNamespace(config=config, db=SimpleNamespace(db_path=db_path), accounts=Accounts())


def test_render_excludes_pending_and_embeds_compressed_data(tmp_path):
    svc = LibraryIndexService(_ctx(tmp_path))
    html, info = svc.render()

    assert info["books"] == 1
    assert info["dav"] == "https://dav.example/dav"
    assert "待确认书" not in html  # 只导正式书库
    assert "书库索引" in html

    match = re.search(r'const DATA_B64 = "([^"]*)"', html)
    assert match
    raw = gzip.decompress(base64.b64decode(match.group(1))).decode("utf-8")
    books = json.loads(raw)
    assert len(books) == 1
    assert all(b["t"] != "待确认书" for b in books)
    assert books[0]["t"] == "测试书"
    assert books[0]["tg"] == ["双性", "甜宠"]
    assert books[0]["sm"] == "这是简介"
    assert books[0]["p"] == "小说书库/已完结/C/测试书 - 作者甲.txt"
    assert 'const WEB = "https://dav.example"' in html
    assert "cloudreve://my/" in html
    assert "__WEB__" not in html


def test_mobile_index_contains_intro_and_cloud_fields(tmp_path):
    svc = LibraryIndexService(_ctx(tmp_path))
    data, info = svc.render_mobile()

    assert info["books"] == 1
    assert info["skipped_no_cloud"] == 0
    lines = [json.loads(x) for x in gzip.decompress(data).decode("utf-8").splitlines()]
    assert lines[0]["v"] == 1
    assert lines[0]["count"] == 1
    item = lines[1]
    assert item["t"] == "测试书"
    assert item["c"] == "已完结"          # 云端分类
    assert item["s"] == "已完结"          # 完结状态
    assert item["i"] == "这是简介"
    assert item["p"] == "小说书库/已完结/C/测试书 - 作者甲.txt"


def test_s3_book_carries_s3_disk_label(tmp_path):
    ctx = _ctx(tmp_path)
    con = sqlite3.connect(ctx.db.db_path)
    con.execute(
        "INSERT INTO books (book_id,title,author,completion,updated_at,update_seq,tags,summary,deleted_at,needs_confirm)"
        " VALUES (3,'缤纷之书','作者丙','已完结','2026-11-27 12:00:00',0,NULL,NULL,NULL,0)"
    )
    con.execute("INSERT INTO book_contents VALUES (13,3,'main')")
    con.execute(
        "INSERT INTO book_files VALUES (23,13,1,'缤纷之书 - 作者丙.txt','原始.txt','txt',1024,5000,10,'','')"
    )
    con.execute(
        "INSERT INTO file_locations VALUES (23,'cloud','verified','小说书库/已完结/B/缤纷之书 - 作者丙.txt',2)"
    )
    con.commit()
    con.close()

    svc = LibraryIndexService(ctx)
    data, info = svc.render_mobile()
    lines = [json.loads(x) for x in gzip.decompress(data).decode("utf-8").splitlines()]
    s3_item = next(x for x in lines[1:] if x["t"] == "缤纷之书")
    assert s3_item["d"] == "s3"

    html, _ = svc.render(max_html_bytes=1_800_000)
    rows = json.loads(gzip.decompress(base64.b64decode(re.search(r'const DATA_B64 = "([^"]*)"', html).group(1))).decode("utf-8"))
    s3_row = next(r for r in rows if r[0] == "缤纷之书")
    assert s3_row[12] == "s3"


def test_mobile_index_excludes_books_not_uploaded_to_cloud(tmp_path):
    """安卓索引只放云端已验证的书：未上传的本地书没有可下载地址，不能混进去。"""
    ctx = _ctx(tmp_path)
    con = sqlite3.connect(ctx.db.db_path)
    con.execute(
        "INSERT INTO books (book_id,title,author,completion,updated_at,update_seq,tags,summary,deleted_at,needs_confirm)"
        " VALUES (3,'本地未传','作者丙','未完结','2026-11-27 12:00:00',0,NULL,NULL,NULL,0)"
    )
    con.execute("INSERT INTO book_contents VALUES (13,3,'main')")
    con.execute(
        "INSERT INTO book_files VALUES (23,13,1,'本地未传 - 作者丙.txt','原始.txt','txt',1024,5000,10,'','')"
    )
    con.commit()
    con.close()

    data, info = LibraryIndexService(ctx).render_mobile()
    lines = [json.loads(x) for x in gzip.decompress(data).decode("utf-8").splitlines()]
    assert info["books"] == 1
    assert info["skipped_no_cloud"] == 1
    assert info["no_cloud_path"] == 0
    assert lines[0]["count"] == 1
    assert lines[0]["no_cloud_path"] == 0
    assert lines[0]["skipped_no_cloud"] == 1
    assert [x["t"] for x in lines[1:]] == ["测试书"]
    assert lines[1]["p"] == "小说书库/已完结/C/测试书 - 作者甲.txt"


def test_mobile_index_is_empty_when_nothing_uploaded(tmp_path):
    ctx = _ctx(tmp_path)
    con = sqlite3.connect(ctx.db.db_path)
    con.execute("DELETE FROM file_locations")
    con.commit()
    con.close()

    data, info = LibraryIndexService(ctx).render_mobile()
    lines = [json.loads(x) for x in gzip.decompress(data).decode("utf-8").splitlines()]
    assert info["books"] == 0
    assert info["skipped_no_cloud"] == 1
    assert lines == [lines[0]]
    assert lines[0]["count"] == 0


def test_render_upload_version_uses_compact_rows_and_fits_limit(tmp_path):
    svc = LibraryIndexService(_ctx(tmp_path))
    html, info = svc.render(max_html_bytes=1_800_000)
    assert info["size"] < 1_800_000

    match = re.search(r'const DATA_B64 = "([^"]*)"', html)
    assert match
    rows = json.loads(gzip.decompress(base64.b64decode(match.group(1))).decode("utf-8"))
    assert isinstance(rows[0], list) and len(rows[0]) == 15
    assert rows[0][0] == "测试书"
    assert rows[0][3] == "" or rows[0][3].endswith(".txt")
    assert rows[0][10] == "已完结/C/测试书 - 作者甲.txt", "路径应去掉固定的 小说书库/ 前缀"
    assert rows[0][12] == "webdav", "盘标识：默认主盘 webdav"
    assert rows[0][13] == 0, "星级：未评"
    assert rows[0][14] is False, "已洗：未洗"
    assert "const FIELDS" in html


def test_export_without_push_writes_local_html(tmp_path):
    svc = LibraryIndexService(_ctx(tmp_path))
    ok, message, info = svc.export(push=False)

    assert ok, message
    assert info["local"].exists()
    assert info["local"].read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def test_export_push_passes_setting_to_webdav_client(tmp_path):
    ctx = _ctx(tmp_path)
    ctx.config.get = lambda key, default=None: 10.3 if key == "webdav_max_mb" else default
    seen = {}

    class Client:
        max_bytes = int(10.3 * 1024 * 1024)

        def mkdirs(self, path):
            seen["dir"] = path

        def upload(self, local, remote, overwrite=False):
            seen["upload"] = (str(local), remote, overwrite)

    class Accounts:
        @staticmethod
        def primary():
            return {"id": 1, "base_url": "https://dav.example/dav", "root_path": ""}

        @staticmethod
        def client(account_id, max_bytes=None):
            seen["max_bytes"] = max_bytes
            return Client()

    ctx.accounts = Accounts()
    svc = LibraryIndexService(ctx)
    ok, message, info = svc.export(push=True)

    assert ok, message
    assert seen["max_bytes"] == int(10.3 * 1024 * 1024)
    assert seen["dir"] == "小说书库"
    assert seen["upload"][1] == "小说书库/书库索引.html"
    assert seen["upload"][2] is True


def test_upload_retries_on_transient_424(tmp_path, monkeypatch):
    monkeypatch.setattr(library_index_module, "RETRY_DELAYS", (0.0,))
    ctx = _ctx(tmp_path)
    ctx.config.get = lambda key, default=None: 10.3 if key == "webdav_max_mb" else default
    calls = []

    class Client:
        max_bytes = int(10.3 * 1024 * 1024)

        def mkdirs(self, path):
            pass

        def upload(self, local, remote, overwrite=False):
            calls.append(overwrite)
            if len(calls) == 1:
                raise library_index_module.WebDAVError("上传失败：HTTP 424", 424)
            return {"size": Path(local).stat().st_size}

    class Accounts:
        @staticmethod
        def primary():
            return {"id": 1, "base_url": "https://dav.example/dav", "root_path": ""}

        @staticmethod
        def client(account_id, max_bytes=None):
            return Client()

    ctx.accounts = Accounts()
    ok, message, info = LibraryIndexService(ctx).export(push=True)

    assert ok, message
    assert len(calls) == 2
    assert all(x is True for x in calls)


def test_mobile_index_carries_rating_and_cleaned(tmp_path):
    """台账 rating/body_cleaned 要带出 mobile 索引的 rt/cl（Reader 显示星级/已洗依赖）。"""
    ctx = _ctx(tmp_path)
    con = sqlite3.connect(ctx.db.db_path)
    con.execute("UPDATE books SET rating=2, body_cleaned=1 WHERE book_id=1")
    con.commit()
    con.close()

    data, info = LibraryIndexService(ctx).render_mobile()
    lines = [json.loads(x) for x in gzip.decompress(data).decode("utf-8").splitlines()]
    item = next(x for x in lines[1:] if x["t"] == "测试书")
    assert item["rt"] == 2
    assert item["cl"] is True

    html, _ = LibraryIndexService(ctx).render(max_html_bytes=1_800_000)
    rows = json.loads(gzip.decompress(base64.b64decode(re.search(r'const DATA_B64 = "([^"]*)"', html).group(1))).decode("utf-8"))
    row = next(r for r in rows if r[0] == "测试书")
    assert row[13] == 2, "compact 第 13 位=星级 rt"
    assert row[14] is True, "compact 第 14 位=已洗 cl"


def test_tags_of_accepts_json_and_strings():
    tags, groups = _tags_of(json.dumps([{"g": "设定", "t": "双性"}, "甜宠", {"t": "双性"}]))
    assert tags == ["双性", "甜宠"]
    assert groups == "设定·双性"

