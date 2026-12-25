"""云端上传链路测试：用内存 WebDAV 服务器模拟真实网关的已知怪癖。

模拟的真实行为（来自实测）：
* HEAD 不返回属性（405），属性只能靠 PROPFIND；
* PUT 忽略 Overwrite 头（会覆盖），所以覆盖保护必须客户端自己做；
* 支持 Range 读。
"""
from __future__ import annotations

import hashlib
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest

from novelcloud.config import Config
from novelcloud.constants import Completion, TaskStatus
from novelcloud.modules.webdav import WebDAVClient, WebDAVConflict, WebDAVTooLarge


class FakeDAV:
    """内存版 WebDAV。"""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.dirs: set[str] = {"/dav/"}
        self.lock = threading.Lock()


def make_handler(state: FakeDAV):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *args):  # 静音
            pass

        def _path(self) -> str:
            return unquote(urlparse(self.path).path)

        def _send(self, code: int, body: bytes = b"", headers: dict | None = None):
            self.send_response(code)
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)

        def do_OPTIONS(self):  # noqa: N802
            self._send(200, headers={
                "Allow": "OPTIONS, DELETE, MOVE, COPY, PROPFIND, LOCK, UNLOCK, PROPPATCH",
                "DAV": "1, 2",
            })

        def do_HEAD(self):  # noqa: N802
            self._send(405)   # 真实网关 HEAD 会 302，这里直接不支持

        def _xml_item(self, path: str) -> str:
            is_dir = path in state.dirs
            size = "" if is_dir else str(len(state.files.get(path, b"")))
            type_xml = "<d:collection/>" if is_dir else ""
            length = f"<d:getcontentlength>{size}</d:getcontentlength>" if not is_dir else ""
            return (
                "<d:response>"
                f"<d:href>{path}</d:href>"
                f"<d:propstat><d:prop><d:resourcetype>{type_xml}</d:resourcetype>"
                f"{length}<d:getetag>\"x{hashlib.md5(path.encode()).hexdigest()[:8]}\"</d:getetag>"
                "<d:quota-available-bytes>100000000</d:quota-available-bytes>"
                "<d:quota-used-bytes>1000</d:quota-used-bytes>"
                "</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
            )

        def do_PROPFIND(self):  # noqa: N802
            path = self._path()
            if not (path in state.dirs or path in state.files):
                self._send(404)
                return
            depth = self.headers.get("Depth", "0")
            items = [self._xml_item(path)]
            if depth == "1" and path in state.dirs:
                prefix = path
                for child in sorted(state.dirs):
                    if child != prefix and child.startswith(prefix) and child[len(prefix):].strip("/").count("/") == 0:
                        items.append(self._xml_item(child))
                for child in sorted(state.files):
                    if child.startswith(prefix) and child[len(prefix):].count("/") == 0:
                        items.append(self._xml_item(child))
            body = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<d:multistatus xmlns:d="DAV:">' + "".join(items) + "</d:multistatus>"
            ).encode()
            self._send(207, body, {"Content-Type": "text/xml; charset=utf-8"})

        def do_MKCOL(self):  # noqa: N802
            path = self._path()
            with state.lock:
                if path in state.dirs:
                    self._send(405)
                    return
                state.dirs.add(path)
            self._send(201)

        def do_PUT(self):  # noqa: N802
            path = self._path()
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            with state.lock:
                parent = path.rsplit("/", 1)[0] + "/"
                if parent not in state.dirs and parent.rstrip("/") not in state.dirs:
                    state.dirs.add(parent)
                state.files[path] = body    # 故意忽略 Overwrite 头（与真实网关一致）
            self._send(201)

        def do_GET(self):  # noqa: N802
            path = self._path()
            if path in state.files:
                data = state.files[path]
                start = 0
                if self.headers.get("Range"):
                    rng = self.headers["Range"].split("=")[1]
                    start_s, _, end_s = rng.partition("-")
                    start = int(start_s)
                    end = int(end_s) if end_s else len(data) - 1
                    chunk = data[start:end + 1]
                    self._send(206, chunk, {"Content-Range": f"bytes {start}-{end}/{len(state.files[path])}"})
                    return
                self._send(200, data, {"Content-Type": "text/plain"})
                return
            if path in state.dirs:
                self._send(200, b"")
                return
            self._send(404)

        def do_DELETE(self):  # noqa: N802
            path = self._path()
            with state.lock:
                state.files.pop(path, None)
                for child in [p for p in state.files if p.startswith(path)]:
                    state.files.pop(child, None)
                state.dirs.discard(path)
            self._send(204)

        def do_MOVE(self):  # noqa: N802
            src = self._path()
            dst = unquote(urlparse(self.headers.get("Destination", "")).path)
            with state.lock:
                if src in state.files:
                    state.files[dst] = state.files.pop(src)
                elif src in state.dirs:
                    state.dirs.add(dst)
            self._send(201)

    return Handler


@pytest.fixture()
def dav_server():
    state = FakeDAV()
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    yield f"http://127.0.0.1:{port}/dav/", state
    server.shutdown()
    thread.join(timeout=3)


def test_client_basic_roundtrip(dav_server, tmp_path):
    base, state = dav_server
    client = WebDAVClient(base, "u", "p", max_bytes=4 * 1024 * 1024)
    client.mkdirs("小说书库/已完结")
    local = tmp_path / "三体 - 刘慈欣.txt"
    local.write_text("正文" * 100, encoding="utf-8")

    result = client.upload(local, "小说书库/已完结/三体 - 刘慈欣.txt")
    assert result["verified"] is True
    assert client.exists("小说书库/已完结/三体 - 刘慈欣.txt")

    item = client.stat("小说书库/已完结/三体 - 刘慈欣.txt")
    assert item.size == local.stat().st_size

    target = tmp_path / "downloaded.txt"
    client.download("小说书库/已完结/三体 - 刘慈欣.txt", target)
    assert hashlib.sha256(target.read_bytes()).hexdigest() == hashlib.sha256(local.read_bytes()).hexdigest()

    assert client.move("小说书库/已完结/三体 - 刘慈欣.txt", "小说书库/未完结/三体 - 刘慈欣.txt") is True
    assert client.exists("小说书库/未完结/三体 - 刘慈欣.txt")
    assert client.delete("小说书库/未完结/三体 - 刘慈欣.txt") is True


def test_client_refuses_overwrite_even_if_server_ignores_header(dav_server, tmp_path):
    base, state = dav_server
    client = WebDAVClient(base, "u", "p")
    client.mkdir("d")
    first = tmp_path / "a.txt"
    first.write_text("A" * 100, encoding="utf-8")
    client.upload(first, "d/同名.txt")

    second = tmp_path / "b.txt"
    second.write_text("B" * 200, encoding="utf-8")
    with pytest.raises(WebDAVConflict):
        client.upload(second, "d/同名.txt")
    # 云端内容必须没被改动
    assert len(state.files["/dav/d/同名.txt"]) == 100

    result = client.upload(second, "d/同名.txt", overwrite=True)
    assert result["verified"] is True
    assert len(state.files["/dav/d/同名.txt"]) == 200


def test_client_rejects_too_large_before_upload(dav_server, tmp_path):
    base, _ = dav_server
    client = WebDAVClient(base, "u", "p", max_bytes=1024)
    local = tmp_path / "big.txt"
    local.write_bytes(b"x" * 2048)
    with pytest.raises(WebDAVTooLarge):
        client.upload(local, "big.txt")


def test_range_support_detected(dav_server):
    base, state = dav_server
    client = WebDAVClient(base, "u", "p")
    client.mkdir("r")
    local = Path(".")
    state.files["/dav/r/x.txt"] = b"0123456789" * 10
    import requests

    resp = requests.get(client.url_for("r/x.txt"), headers={"Range": "bytes=0-9"}, timeout=5)
    assert resp.status_code == 206
    assert resp.content == b"0123456789"


# ---------------- 上传流水线与清理 ----------------


def _build_ctx(tmp_path, base_url: str):
    from novelcloud.app import AppContext

    config = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.2, "upload_max_mb": 3.0, "webdav_max_mb": 3.0},
        path=tmp_path / "config.json",
    )
    ctx = AppContext(config)
    if not ctx.vault.initialized():
        ctx.vault.initialize("master123")
    else:
        ctx.vault.unlock("master123")
    account = ctx.accounts.add("测试网盘", base_url, "u", "p", role="primary")
    return ctx, account


def test_upload_pipeline_end_to_end(dav_server, tmp_path):
    base, state = dav_server
    ctx, account_id = _build_ctx(tmp_path, base)
    ctx.task_center.start(workers=1)

    book_id = ctx.library.create_book("斗破苍穹", "天蚕土豆", completion=Completion.FINISHED)
    content_id = ctx.library.ensure_content(book_id, "main")
    local = ctx.config.dir("library") / "斗破苍穹" / "斗破苍穹 - 天蚕土豆.txt"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_text("第一章 测试\n正文" * 50, encoding="utf-8")

    from novelcloud.modules.parsers.base import ParseResult

    parse = ParseResult(ok=True, fmt="txt", encoding="utf-8",
                        chars=len(local.read_text(encoding="utf-8")), chapter_count=1,
                        first_chapter="第一章 测试", last_chapter="第一章 测试")
    from novelcloud.modules.identify import Identity

    ident = Identity(title="斗破苍穹", author="天蚕土豆", kind="main")
    file_id = ctx.library.add_file(content_id, parse, ident, local, local.name, original_name=local.name)
    ctx.library.set_file_sha(file_id, hashlib.sha256(local.read_bytes()).hexdigest(), local.stat().st_size)
    ctx.library.add_location(file_id, "local", str(local), state="pending", size=local.stat().st_size,
                             sha256=hashlib.sha256(local.read_bytes()).hexdigest())

    task_id = ctx.upload.enqueue([file_id], account_id)[0]
    deadline = time.time() + 20
    status = None
    while time.time() < deadline:
        info = ctx.task_center.get_task(task_id)
        status = info["status"]
        if status in (TaskStatus.SUCCESS, TaskStatus.FAILED, TaskStatus.WAITING_CONFIRM):
            break
        time.sleep(0.3)

    assert status == TaskStatus.SUCCESS, ctx.task_center.get_task(task_id)
    remote = "小说书库/已完结/D/斗破苍穹 - 天蚕土豆.txt"
    assert f"/dav/{remote}" in state.files

    info = ctx.task_center.get_task(task_id)
    assert info["payload"].get("remote_path", "").endswith("斗破苍穹 - 天蚕土豆.txt")

    cloud = ctx.upload.cloud_locations()
    assert any(loc["path"] == remote and loc["state"] == "verified" for loc in cloud)

    # 清理：保留期未到 → 拒绝
    cand = [c for c in ctx.cleanup.candidates() if c["file_id"] == file_id][0]
    assert cand["cloud_verified"] is True
    assert cand["due"] is False
    ok, message = ctx.cleanup.clean(cand["location_id"])
    assert ok is False and "未到保留期" in message

    # 把保留期改到过去 → 允许清理
    import datetime as _dt

    with ctx.db.session() as s:
        from novelcloud.db.models import FileLocation

        loc = s.query(FileLocation).filter(FileLocation.location_id == cand["location_id"]).first()
        loc.retain_until = _dt.datetime(2000, 1, 1)
    ok, message = ctx.cleanup.clean(cand["location_id"])
    assert ok is False and "还没进本地 ZIP 归档" in message, message

    # 归档进 ZIP 之后才允许清（否则本地一清就只剩云端一份）
    ctx.archive.archive_books([book_id])
    with ctx.db.session() as s:  # 归档会给本地重新设 3 天保留期，这里再拨回过去
        from novelcloud.db.models import FileLocation

        loc = s.query(FileLocation).filter(FileLocation.location_id == cand["location_id"]).first()
        loc.retain_until = _dt.datetime(2000, 1, 1)
    ok, message = ctx.cleanup.clean(cand["location_id"])
    assert ok is True, message
    assert not local.exists()

    ctx.task_center.stop()


def test_unknown_completion_goes_unknown_folder(dav_server, tmp_path):
    base, state = dav_server
    ctx, account_id = _build_ctx(tmp_path, base)
    ctx.task_center.start(workers=1)

    book_id = ctx.library.create_book("某未完结书", "某人", completion=Completion.UNKNOWN)
    content_id = ctx.library.ensure_content(book_id, "main")
    local = ctx.config.dir("library") / "某未完结书" / "某未完结书 - 某人.txt"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_text("正文" * 30, encoding="utf-8")

    from novelcloud.modules.identify import Identity
    from novelcloud.modules.parsers.base import ParseResult

    parse = ParseResult(ok=True, fmt="txt", encoding="utf-8", chars=60, chinese_chars=60)
    ident = Identity(title="某未完结书", author="某人", kind="main")
    file_id = ctx.library.add_file(content_id, parse, ident, local, local.name, original_name=local.name)
    sha = hashlib.sha256(local.read_bytes()).hexdigest()
    ctx.library.set_file_sha(file_id, sha, local.stat().st_size)
    ctx.library.add_location(file_id, "local", str(local), state="pending", size=local.stat().st_size, sha256=sha)

    task_id = ctx.upload.enqueue([file_id], account_id)[0]
    deadline = time.time() + 15
    while time.time() < deadline:
        if ctx.task_center.get_task(task_id)["status"] in (TaskStatus.SUCCESS, TaskStatus.FAILED):
            break
        time.sleep(0.3)
    info = ctx.task_center.get_task(task_id)
    assert info["status"] == TaskStatus.SUCCESS, info
    assert "/dav/小说书库/完结未知/M/某未完结书 - 某人.txt" in state.files
    ctx.task_center.stop()
