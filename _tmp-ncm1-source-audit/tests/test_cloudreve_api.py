"""Cloudreve v4 后端直传客户端测试（假 Session，不起真实 HTTP）。

对照真机实测协议：刷新令牌 → 列目录 → 创建会话 → OneDrive 分片直传 →
回调完成 → 列目录回读校验。
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import urlparse

import pytest

from novelcloud.modules.cloudreve_api import (
    CloudreveAPI,
    CloudreveAPIError,
    CloudreveConflict,
)


class FakeResponse:
    def __init__(self, status_code: int, body=None):
        self.status_code = status_code
        self._body = body if isinstance(body, bytes) else (body or {})
        self._raw = body if isinstance(body, bytes) else None
        self.headers = {"Content-Type": "application/json"}
        self.text = self._raw.decode("utf-8", "replace") if self._raw is not None \
            else json.dumps(self._body, ensure_ascii=False)

    def json(self):
        return self._body

    def iter_content(self, chunk_size: int = 512 * 1024):
        if self._raw is None:
            return [b""]
        return [self._raw]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeSession:
    """按 (method, 路径前缀) 路由的假会话。"""

    def __init__(self):
        self.routes: list[tuple[str, str, callable]] = []
        self.calls: list[dict] = []
        self.od_puts: list[dict] = []
        self.headers = {}
        self.preexisting: list[dict] = []
        self.after_files: list[dict] = []
        self.upload_started = False

    def add(self, method: str, path_prefix: str, handler):
        self.routes.append((method.upper(), path_prefix, handler))

    def _route(self, method: str, url: str, **kwargs) -> FakeResponse:
        self.calls.append({"method": method, "url": url, "kwargs": kwargs})
        path = urlparse(url).path
        for m, prefix, handler in self.routes:
            if m == method.upper() and path.startswith(prefix):
                return handler(**kwargs)
        return FakeResponse(404, {"code": 404, "msg": "no route"})

    def request(self, method, url, **kwargs):
        return self._route(method, url, **kwargs)

    def post(self, url, **kwargs):
        return self._route("POST", url, **kwargs)

    def get(self, url, **kwargs):
        return self._route("GET", url, **kwargs)

    def put(self, url, **kwargs):
        self.od_puts.append({"url": url, "headers": kwargs.get("headers"),
                             "data": kwargs.get("data")})
        return self._route("PUT", url, **kwargs)

    def delete(self, url, **kwargs):
        return self._route("DELETE", url, **kwargs)


def _make_client(session: FakeSession, preexisting: list[dict] | None = None,
                 after: list[dict] | None = None) -> CloudreveAPI:
    future = int(time.time()) + 3600
    session.add("POST", "/api/v4/session/token/refresh",
                lambda **k: FakeResponse(200, {"code": 0, "data": {
                    "access_token": "at", "refresh_token": "rt",
                    "access_expires": future, "refresh_expires": future}}))

    session.preexisting = preexisting or []
    session.after_files = after or []

    def list_handler(params=None, **k):
        files = session.after_files if session.upload_started else session.preexisting
        return FakeResponse(200, {"code": 0, "data": {
            "files": files,
            "storage_policy": {"id": "KBUn", "type": "load_balance"},
        }})

    session.add("GET", "/api/v4/file", list_handler)
    session.add("POST", "/api/v4/file/create",
                lambda **k: FakeResponse(200, {"code": 0, "data": {"type": 1}}))
    return CloudreveAPI(
        "https://pan.example.cn", "u@example.com", "pw",
        refresh_token="rt", session=session,
    )


def test_upload_roundtrip(tmp_path: Path):
    session = FakeSession()
    client = _make_client(session, preexisting=[])

    payload = ("直传测试正文" * 50).encode("utf-8")
    local = tmp_path / "probe.txt"
    local.write_bytes(payload)
    size = len(payload)

    def create_handler(**k):
        session.upload_started = True
        return FakeResponse(200, {"code": 0, "data": {
            "session_id": "sid-1",
            "callback_secret": "sec-1",
            "chunk_size": 1024,
            "upload_urls": ["https://od.example/session-1"],
            "storage_policy": {"id": "ZMhM", "type": "onedrive"},
            "uri": "cloudreve://my/小说书库/未完结/probe.txt",
        }})

    session.add("PUT", "/api/v4/file/upload", create_handler)
    session.add("PUT", "/",
                lambda **k: FakeResponse(201, {"id": "item-1"}))
    session.add("POST", "/api/v4/callback/onedrive/sid-1/sec-1",
                lambda **k: FakeResponse(200, {"code": 0}))

    # 回读：会话创建后，父目录列表带上刚传的文件
    session.after_files.append({"type": 0, "name": "probe.txt", "size": size,
                                "path": "cloudreve://my/小说书库/未完结/probe.txt"})

    result = client.upload(local, "小说书库/未完结/probe.txt")
    assert result["verified"] is True
    assert result["size"] == size
    assert result["backend"] == "cloudreve_api"

    # 分片直传确实打到了 OneDrive 会话 URL，带 Content-Range
    assert len(session.od_puts) == 1
    put = session.od_puts[0]
    assert put["url"].startswith("https://od.example/")
    assert put["headers"]["Content-Range"] == f"bytes 0-{size - 1}/{size}"
    assert len(put["data"]) == size

    # 回调完成端点被调用
    assert any(c["url"].endswith("/callback/onedrive/sid-1/sec-1") for c in session.calls)


def test_refuses_overwrite_when_exists(tmp_path: Path):
    session = FakeSession()
    existing = [{"type": 0, "name": "同名.txt", "size": 999,
                 "path": "cloudreve://my/d/同名.txt"}]
    client = _make_client(session, preexisting=existing)

    local = tmp_path / "a.txt"
    local.write_bytes(b"A" * 100)
    with pytest.raises(CloudreveConflict):
        client.upload(local, "d/同名.txt")

    # 没创建会话、没直传
    assert not any(c["method"] == "PUT" and "/file/upload" in c["url"] for c in session.calls)
    assert session.od_puts == []


def test_list_dir_parses_files_and_dirs():
    session = FakeSession()
    items = [
        {"type": 1, "name": "已完结", "size": 0, "path": "cloudreve://my/已完结"},
        {"type": 0, "name": "书.txt", "size": 2048, "path": "cloudreve://my/已完结/书.txt"},
    ]
    client = _make_client(session, preexisting=items)

    listed = client.list_dir("")
    assert len(listed) == 2
    folder = next(i for i in listed if i.name == "已完结")
    book = next(i for i in listed if i.name == "书.txt")
    assert folder.is_dir is True
    assert book.is_dir is False
    assert book.size == 2048

    # stat 走列目录匹配
    assert client.stat("已完结/书.txt").size == 2048
    assert client.exists("已完结/书.txt") is True
    assert client.stat("已完结/不存在.txt") is None


def test_create_session_rejects_missing_fields():
    session = FakeSession()
    client = _make_client(session, preexisting=[])
    session.add("PUT", "/api/v4/file/upload",
                lambda **k: FakeResponse(200, {"code": 0, "data": {
                    "session_id": "", "callback_secret": "", "upload_urls": []}}))
    local = __import__("tempfile").NamedTemporaryFile(delete=False, suffix=".txt")
    local.write(b"x")
    local.close()
    with pytest.raises(CloudreveAPIError, match="字段不完整"):
        client.upload(Path(local.name), "d/x.txt")


def test_on_token_callback_receives_refreshed_token():
    session = FakeSession()
    future = int(time.time()) + 3600
    session.add("POST", "/api/v4/session/token/refresh",
                lambda **k: FakeResponse(200, {"code": 0, "data": {
                    "token": {"access_token": "at-new", "refresh_token": "rt-new",
                              "access_expires": future, "refresh_expires": future}}}))
    session.add("GET", "/api/v4/file",
                lambda **k: FakeResponse(200, {"code": 0, "data": {"files": []}}))

    collected: list[dict] = []
    client = CloudreveAPI(
        "https://pan.example.cn", "u@example.com", "pw",
        refresh_token="rt", session=session,
        on_token=lambda t: collected.append(t),
    )
    # 触发一次请求：无 access → 走 refresh → 回写令牌
    client.list_dir("")
    assert len(collected) == 1
    assert collected[0]["access_token"] == "at-new"
    assert collected[0]["refresh_token"] == "rt-new"
    assert collected[0]["access_expires"] == future


def test_move_sends_dst_parent_dir():
    session = FakeSession()
    client = _make_client(session, preexisting=[])
    session.add("POST", "/api/v4/file/move",
                lambda **k: FakeResponse(200, {"code": 0}))

    # 同名：只迁目录，不触发改名
    client.move("小说书库/未完结/a.txt", "小说书库/已完结/a.txt")

    move_call = next(c for c in session.calls if "/file/move" in c["url"])
    body = move_call["kwargs"]["json"]
    # v4 后端 dst 是目标目录 uri，文件名沿用源条目
    assert body["uris"] == ["cloudreve://my/小说书库/未完结/a.txt"]
    assert body["dst"] == "cloudreve://my/小说书库/已完结"
    assert body["copy"] is False
    assert not any("/file/rename" in c["url"] for c in session.calls)


def test_move_migrates_then_renames():
    session = FakeSession()
    client = _make_client(session, preexisting=[])
    session.add("POST", "/api/v4/file/move",
                lambda **k: FakeResponse(200, {"code": 0}))
    session.add("POST", "/api/v4/file/rename",
                lambda **k: FakeResponse(200, {"code": 0}))

    # 跨目录 + 改名：先 move 到目标目录，再 rename 成新名
    client.move("小说书库/未完结/旧名.txt", "小说书库/已完结/新名.txt")

    move_body = next(c for c in session.calls if "/file/move" in c["url"])["kwargs"]["json"]
    rename_call = next(c for c in session.calls if "/file/rename" in c["url"])
    rename_body = rename_call["kwargs"]["json"]
    assert move_body["uris"] == ["cloudreve://my/小说书库/未完结/旧名.txt"]
    assert move_body["dst"] == "cloudreve://my/小说书库/已完结"
    assert rename_body["uri"] == "cloudreve://my/小说书库/已完结/旧名.txt"
    assert rename_body["new_name"] == "新名.txt"


def test_rename_rejects_empty_name():
    session = FakeSession()
    client = _make_client(session, preexisting=[])
    with pytest.raises(CloudreveAPIError, match="新文件名不能为空"):
        client.rename("d/书.txt", "  / ")


def test_expires_parses_iso_string_and_epoch():
    epoch = CloudreveAPI._expires_epoch("2026-12-14T14:55:39.096761161+08:00")
    assert epoch > 1_700_000_000
    assert CloudreveAPI._expires_epoch(1_800_000_000) == 1_800_000_000
    assert CloudreveAPI._expires_epoch(None) == 0
    assert CloudreveAPI._expires_epoch("") == 0



def test_logout_revokes_refresh_token_and_clears_memory():
    session = FakeSession()
    client = _make_client(session, preexisting=[])
    revoked: list[dict] = []
    session.add("DELETE", "/api/v4/session/token",
                lambda **k: revoked.append(k["json"]) or
                FakeResponse(200, {"code": 0}))

    client.logout()

    assert revoked == [{"refresh_token": "rt"}]
    assert client._token.access_token == ""
    assert client._token.refresh_token == ""


def test_upload_multiple_chunks_streamed(tmp_path: Path):
    """大文件按会话 chunk_size 切多片：流式读片，区间连续、拼接与本地一致。"""
    session = FakeSession()
    client = _make_client(session, preexisting=[])

    # 700 字节，chunk_size=256 → 256 / 256 / 188 三片
    payload = (bytes(range(256)) * 3)[:700]
    local = tmp_path / "big.bin"
    local.write_bytes(payload)
    size = len(payload)

    def create_handler(**k):
        session.upload_started = True
        return FakeResponse(200, {"code": 0, "data": {
            "session_id": "sid-m",
            "callback_secret": "sec-m",
            "chunk_size": 256,
            "upload_urls": ["https://od.example/session-m"],
            "storage_policy": {"id": "ZMhM", "type": "onedrive"},
        }})

    session.add("PUT", "/api/v4/file/upload", create_handler)
    session.add("PUT", "/", lambda **k: FakeResponse(201, {"id": "item-m"}))
    session.add("POST", "/api/v4/callback/onedrive/sid-m/sec-m",
                lambda **k: FakeResponse(200, {"code": 0}))
    session.after_files.append({"type": 0, "name": "big.bin", "size": size,
                                "path": "cloudreve://my/d/big.bin"})

    result = client.upload(local, "d/big.bin")
    assert result["verified"] is True

    puts = session.od_puts
    assert len(puts) == 3

    expected_ranges = ["bytes 0-255/700", "bytes 256-511/700", "bytes 512-699/700"]
    for put, expected in zip(puts, expected_ranges):
        assert put["headers"]["Content-Range"] == expected

    # 三片拼接必须与本地字节完全一致（流式读片没串片、漏片、重复）
    assembled = b"".join(put["data"] for put in puts)
    assert assembled == payload
    assert len(assembled) == size


def test_upload_concurrent_chunks_assemble(tmp_path: Path):
    """并发分片：多区间线程池上传，区间覆盖完整、按序拼接与本地一致。"""
    session = FakeSession()
    client = _make_client(session, preexisting=[])

    # 700 字节，chunk_size=256 → 256 / 256 / 188 三片，3 路并发
    payload = (bytes(range(256)) * 3)[:700]
    local = tmp_path / "big_conc.bin"
    local.write_bytes(payload)
    size = len(payload)

    def create_handler(**k):
        session.upload_started = True
        return FakeResponse(200, {"code": 0, "data": {
            "session_id": "sid-c",
            "callback_secret": "sec-c",
            "chunk_size": 256,
            "upload_urls": ["https://od.example/session-c"],
            "storage_policy": {"id": "ZMhM", "type": "onedrive"},
        }})

    session.add("PUT", "/api/v4/file/upload", create_handler)
    session.add("PUT", "/", lambda **k: FakeResponse(201, {"id": "item-c"}))
    session.add("POST", "/api/v4/callback/onedrive/sid-c/sec-c",
                lambda **k: FakeResponse(200, {"code": 0}))
    session.after_files.append({"type": 0, "name": "big_conc.bin", "size": size,
                                "path": "cloudreve://my/d/big_conc.bin"})

    result = client.upload(local, "d/big_conc.bin", concurrency=3)
    assert result["verified"] is True

    puts = session.od_puts
    assert len(puts) == 3

    def _start(put: dict) -> int:
        rng = put["headers"]["Content-Range"]
        return int(rng.split(" ")[1].split("-")[0])

    # 并发完成顺序可能乱，按区间起点排序后再比对
    puts_sorted = sorted(puts, key=_start)
    expected_ranges = ["bytes 0-255/700", "bytes 256-511/700", "bytes 512-699/700"]
    for put, expected in zip(puts_sorted, expected_ranges):
        assert put["headers"]["Content-Range"] == expected

    assembled = b"".join(put["data"] for put in puts_sorted)
    assert assembled == payload
    assert len(assembled) == size


def test_base_url_strips_dav_suffix():
    # 兼容旧 WebDAV 过渡配置残留的 /dav 后缀：归一为站点根，请求走 /api/v4。
    session = FakeSession()
    future = int(time.time()) + 3600
    session.add("POST", "/api/v4/session/token/refresh",
                lambda **k: FakeResponse(200, {"code": 0, "data": {
                    "access_token": "at", "refresh_token": "rt",
                    "access_expires": future, "refresh_expires": future}}))
    session.add("GET", "/api/v4/file",
                lambda **k: FakeResponse(200, {"code": 0, "data": {"files": []}}))
    client = CloudreveAPI(
        "https://pan.example.cn/dav", "u@example.com", "pw",
        refresh_token="rt", session=session,
    )
    assert client.base_url == "https://pan.example.cn"
    client.list_dir("")
    called = [c["url"] for c in session.calls if c["method"] == "GET"]
    assert called and called[0] == "https://pan.example.cn/api/v4/file"
    assert "/dav/api" not in called[0]


def _stub_upload_session(session: FakeSession, name: str, size: int) -> None:
    """桩三段式直传会话：建会话 → OneDrive 直传 → 回调 → 回读列出文件。"""
    def create_handler(**k):
        session.upload_started = True
        return FakeResponse(200, {"code": 0, "data": {
            "session_id": "sid-h", "callback_secret": "sec-h",
            "chunk_size": 1024, "upload_urls": ["https://od.example/session-h"],
            "storage_policy": {"id": "ZMhM", "type": "onedrive"},
        }})

    session.add("PUT", "/api/v4/file/upload", create_handler)
    session.add("PUT", "/", lambda **k: FakeResponse(201, {"id": "item-h"}))
    session.add("POST", "/api/v4/callback/onedrive/sid-h/sec-h",
                lambda **k: FakeResponse(200, {"code": 0}))
    session.after_files.append({"type": 0, "name": name, "size": size,
                                "path": f"cloudreve://my/d/{name}"})


def test_upload_hash_matched_when_remote_matches_local(tmp_path: Path):
    """verify=hash：下载远端回算，与本地 SHA256 一致 → matched，verified。"""
    session = FakeSession()
    client = _make_client(session, preexisting=[])
    payload = ("哈希一致正文" * 40).encode("utf-8")
    local = tmp_path / "hash.txt"
    local.write_bytes(payload)

    _stub_upload_session(session, "hash.txt", len(payload))
    session.add("POST", "/api/v4/file/url",
                lambda **k: FakeResponse(200, {"code": 0, "data": {
                    "urls": [{"url": "https://od.example/dl/hash.txt"}]}}))
    session.add("GET", "/dl/hash.txt",
                lambda **k: FakeResponse(200, payload))

    result = client.upload(local, "d/hash.txt", verify="hash")
    assert result["hash_status"] == "matched"
    assert result["verified"] is True


def test_upload_hash_pending_when_remote_unavailable(tmp_path: Path):
    """远端哈希不可读：落 pending_hash，不冒充 verified，不抛失败。"""
    session = FakeSession()
    client = _make_client(session, preexisting=[])
    payload = ("哈希待复核正文" * 30).encode("utf-8")
    local = tmp_path / "pending.txt"
    local.write_bytes(payload)

    _stub_upload_session(session, "pending.txt", len(payload))
    # 下载地址不可用：返回空 urls，download 抛错，远端哈希不可算。
    session.add("POST", "/api/v4/file/url",
                lambda **k: FakeResponse(200, {"code": 0, "data": {"urls": []}}))

    result = client.upload(local, "d/pending.txt", verify="hash")
    assert result["hash_status"] == "pending_hash"
    assert result["verified"] is False


def test_upload_hash_mismatch_raises(tmp_path: Path):
    """远端内容与本地不同（同长度异内容）：哈希不一致必须报错，不能记成一致。"""
    session = FakeSession()
    client = _make_client(session, preexisting=[])
    payload = b"a" * 64
    remote = b"b" * 64
    local = tmp_path / "mismatch.txt"
    local.write_bytes(payload)

    _stub_upload_session(session, "mismatch.txt", len(payload))
    session.add("POST", "/api/v4/file/url",
                lambda **k: FakeResponse(200, {"code": 0, "data": {
                    "urls": [{"url": "https://od.example/dl/mismatch.txt"}]}}))
    session.add("GET", "/dl/mismatch.txt",
                lambda **k: FakeResponse(200, remote))

    with pytest.raises(CloudreveAPIError, match="SHA256 与本地不一致"):
        client.upload(local, "d/mismatch.txt", verify="hash")


def test_upload_creates_parent_before_exists_probe(tmp_path: Path):
    """全新父目录：须先 mkdirs 再做同名探测；不能在目录未建时列父目录触发 40016。

    桩模拟后端：父目录尚未创建时，列该目录返回 40016 Path not exist；
    创建后列目录返回空列表。回归“先建目录后探测”的顺序。
    """
    session = FakeSession()
    future = int(time.time()) + 3600
    session.add("POST", "/api/v4/session/token/refresh",
                lambda **k: FakeResponse(200, {"code": 0, "data": {
                    "access_token": "at", "refresh_token": "rt",
                    "access_expires": future, "refresh_expires": future}}))

    seq: list[str] = []
    state = {"created": False}

    def list_handler(params=None, **k):
        uri = (params or {}).get("uri", "")
        target = uri.endswith("/newdir")
        seq.append("GET/newdir" if target else "GET/root")
        if not state["created"] and target:
            return FakeResponse(200, {"code": 40016, "msg": "Path not exist"})
        files = []
        if getattr(session, "upload_started", False):
            files = [{"type": 0, "name": "probe.txt", "size": 200,
                      "path": "cloudreve://my/newdir/probe.txt"}]
        return FakeResponse(200, {"code": 0, "data": {
            "files": files, "storage_policy": {"id": "KBUn"}}})

    def create_handler(**k):
        seq.append("POST/create")
        state["created"] = True
        return FakeResponse(200, {"code": 0, "data": {"type": 1}})

    session.add("GET", "/api/v4/file", list_handler)
    session.add("POST", "/api/v4/file/create", create_handler)

    def upload_handler(**k):
        session.upload_started = True
        return FakeResponse(200, {"code": 0, "data": {
            "session_id": "sid-n", "callback_secret": "sec-n",
            "chunk_size": 1024, "upload_urls": ["https://od.example/s"],
            "storage_policy": {"id": "KBUn"}}})

    session.add("PUT", "/api/v4/file/upload", upload_handler)
    session.add("PUT", "/", lambda **k: FakeResponse(201, {"id": "item-n"}))
    session.add("POST", "/api/v4/callback/onedrive/sid-n/sec-n",
                lambda **k: FakeResponse(200, {"code": 0}))

    client = CloudreveAPI("https://pan.example.cn", "u@example.com", "pw",
                          refresh_token="rt", session=session)
    local = tmp_path / "probe.txt"
    local.write_bytes(b"x" * 200)

    result = client.upload(local, "newdir/probe.txt")
    assert result["size"] == 200
    # 建目录必须先于对新目录的同名探测 GET
    assert seq.index("POST/create") < seq.index("GET/newdir")


def test_list_dir_uses_page_size_and_follows_cursor():
    """列目录带 page_size=2000；遇 next_token 续取并聚合去重。"""
    session = FakeSession()
    future = int(time.time()) + 3600
    session.add("POST", "/api/v4/session/token/refresh",
                lambda **k: FakeResponse(200, {"code": 0, "data": {
                    "access_token": "at", "refresh_token": "rt",
                    "access_expires": future, "refresh_expires": future}}))

    pages = [
        {"files": [{"type": 0, "name": "a.txt", "size": 1, "path": "cloudreve://my/d/a.txt"},
                   {"type": 0, "name": "b.txt", "size": 2, "path": "cloudreve://my/d/b.txt"}],
         "pagination": {"next_token": "tok-2"}},
        {"files": [{"type": 0, "name": "c.txt", "size": 3, "path": "cloudreve://my/d/c.txt"},
                   {"type": 0, "name": "a.txt", "size": 1, "path": "cloudreve://my/d/a.txt"}],
         "pagination": {}},
    ]
    seen = {"i": 0}

    def list_handler(params=None, **k):
        params = params or {}
        assert params.get("page_size") == 2000
        page = pages[seen["i"]]
        seen["i"] += 1
        return FakeResponse(200, {"code": 0, "data": page})

    session.add("GET", "/api/v4/file", list_handler)
    client = CloudreveAPI("https://pan.example.cn", "u@example.com", "pw",
                          refresh_token="rt", session=session)

    items = client.list_dir("d")
    names = sorted(i.name for i in items)
    assert names == ["a.txt", "b.txt", "c.txt"]
    assert seen["i"] == 2  # 第二页带 token 续取
    list_calls = [c for c in session.calls if c["method"] == "GET" and "/file" in c["url"]]
    assert list_calls[1]["kwargs"]["params"].get("token") == "tok-2"


def test_upload_missing_remote_is_pending_hash_without_delete(tmp_path: Path):
    """回读在目录中匹配不到：保守落 pending_hash，不删远端、不标 verified。"""
    session = FakeSession()
    client = _make_client(session, preexisting=[])
    payload = ("回读未匹配正文" * 30).encode("utf-8")
    local = tmp_path / "miss.txt"
    local.write_bytes(payload)

    _stub_upload_session(session, "miss.txt", len(payload))
    # 桩把 after_files 清空：目录里没有同名文件
    session.after_files.clear()

    result = client.upload(local, "d/miss.txt", verify="hash")
    assert result["hash_status"] == "pending_hash"
    assert result["verified"] is False
    assert "未在目录中匹配" in result["note"]
    # 不得删除远端对象
    assert not any(c["method"] == "DELETE" for c in session.calls)


def test_upload_zero_size_remote_is_pending_hash_without_delete(tmp_path: Path):
    """新文件元数据未回填（大小暂为 0）：保守待复核，不删远端、不标 verified。"""
    session = FakeSession()
    client = _make_client(session, preexisting=[])
    payload = ("零大小待复核正文" * 30).encode("utf-8")
    local = tmp_path / "zero.txt"
    local.write_bytes(payload)

    _stub_upload_session(session, "zero.txt", len(payload))
    session.after_files[0]["size"] = 0

    result = client.upload(local, "d/zero.txt", verify="hash")
    assert result["hash_status"] == "pending_hash"
    assert result["verified"] is False
    assert "大小暂为 0" in result["note"]
    assert not any(c["method"] == "DELETE" for c in session.calls)

