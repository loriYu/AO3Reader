"""S3（缤纷云 S4）客户端离线测试（假 Session，不起真实 HTTP）。

覆盖：V4 签名头拼装、预签名 URL、上传闭环与回读校验、冲突/超限分支、
HEAD 404 判定、列表 XML 解析、复制后删除。
"""
from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

import pytest

from novelcloud.modules.s3 import (
    S3Client,
    S3Error,
    S3Conflict,
    S3TooLarge,
    PROBE_BYTES,
)


class FakeResponse:
    def __init__(self, status_code: int, body: bytes = b"",
                 content_type: str = "application/octet-stream", size: int | None = None,
                 etag: str = "abc123"):
        self.status_code = status_code
        self.content = body
        self.headers = {
            "Content-Type": content_type,
            "Content-Length": str(size if size is not None else len(body)),
            "ETag": f'"{etag}"' if etag else "",
            "Last-Modified": "2026-12-15T04:00:00.000Z",
        }
        self.text = body.decode("utf-8", "replace")

    def iter_content(self, chunk: int = 512 * 1024):
        yield self.content


class FakeSession:
    """记录请求并按方法/路径返回桩响应。"""

    def __init__(self):
        self.calls: list[dict] = []
        self.headers: dict = {}
        self.responder = lambda method, url, kwargs: FakeResponse(200, b"ok")

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, "kwargs": kwargs})
        return self.responder(method, url, kwargs)

    def head(self, url, **kwargs):
        return self.request("HEAD", url, **kwargs)

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def put(self, url, **kwargs):
        return self.request("PUT", url, **kwargs)

    def delete(self, url, **kwargs):
        return self.request("DELETE", url, **kwargs)


def _make(session: FakeSession, **kw) -> S3Client:
    return S3Client(
        "https://s3.bitiful.net", "AKTEST", "SECRETTEST",
        bucket="ncm-archive", region="cn-east-1", session=session, **kw,
    )


def test_signature_headers_and_url():
    session = FakeSession()
    client = _make(session)
    # 直接发一次签名 PUT，校验头与路径
    key = "小说书库/测试.txt"
    client._request("PUT", key, body=b"hello")
    call = session.calls[-1]
    headers = call["kwargs"]["headers"]
    assert headers["host"] == "s3.bitiful.net"
    assert headers["x-amz-date"]
    assert headers["x-amz-content-sha256"]
    assert headers["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKTEST/")
    assert "Signature=" in headers["Authorization"]
    parsed = urlparse(call["url"])
    assert parsed.path == "/ncm-archive/小说书库/测试.txt" or "/ncm-archive/" in parsed.path


def test_presigned_get_url_has_no_secret():
    session = FakeSession()
    client = _make(session)
    url = client.presigned_get("a/b.txt", expires=1800)
    q = parse_qs(urlparse(url).query)
    assert q["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
    assert q["X-Amz-Expires"] == ["1800"]
    assert q["X-Amz-SignedHeaders"] == ["host"]
    assert q["X-Amz-Signature"]
    assert "SECRETTEST" not in url
    assert url.startswith("https://s3.bitiful.net/ncm-archive/a/b.txt?")


def test_upload_ok_roundtrip(tmp_path: Path):
    local = tmp_path / "书.txt"
    local.write_bytes(("内容" * 100).encode("utf-8"))
    session = FakeSession()
    head_count = {"n": 0}

    def responder(method, url, kwargs):
        if method == "HEAD":
            head_count["n"] += 1
            # 第一次是上传前存在性探测：404；第二次是回读校验：200
            if head_count["n"] == 1:
                return FakeResponse(404)
            return FakeResponse(200, size=local.stat().st_size)
        return FakeResponse(200, b"", size=local.stat().st_size)

    session.responder = responder
    client = _make(session)
    result = client.upload(local, "目录/书.txt")
    assert result["size"] == local.stat().st_size
    assert result["verified"] is True
    assert result["backend"] == "s3"
    assert result["elapsed"] >= 0 and result["speed_kbps"] >= 0


def test_upload_conflict_without_overwrite(tmp_path: Path):
    local = tmp_path / "a.txt"
    local.write_bytes(b"abc")
    session = FakeSession()
    session.responder = lambda m, u, k: FakeResponse(200, size=3)
    client = _make(session)
    with pytest.raises(S3Conflict):
        client.upload(local, "已存在.txt", overwrite=False)


def test_stat_404_is_none():
    session = FakeSession()
    session.responder = lambda m, u, k: FakeResponse(404)
    client = _make(session)
    assert client.stat("missing.txt") is None
    assert client.exists("missing.txt") is False


def test_list_dir_parses_xml():
    session = FakeSession()
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        '<Contents><Key>小说书库/已完结/A.txt</Key><Size>2048</Size>'
        '<ETag>"ee"</ETag><LastModified>2026-12-15T04:00:00.000Z</LastModified></Contents>'
        '</ListBucketResult>'
    ).encode()
    session.responder = lambda m, u, k: FakeResponse(200, xml, size=len(xml))
    client = _make(session)
    items = client.list_dir("小说书库/已完结")
    assert len(items) == 1
    assert items[0].name == "A.txt"
    assert items[0].size == 2048
    assert items[0].etag == "ee"
    # prefix 在 query 里，其中的 "/" 必须编码成 %2F（保留 safe 不能含 "/"），
    # 否则带目录前缀列举签名与服务端不一致 → SignatureDoesNotMatch / 403。
    raw_qs = urlparse(session.calls[0]["url"]).query
    assert "%2F" in raw_qs
    assert "小说书库/已完结" not in raw_qs


def test_too_large(tmp_path: Path):
    local = tmp_path / "big.txt"
    local.write_bytes(b"x" * 10)
    session = FakeSession()
    client = _make(session, max_bytes=5)
    with pytest.raises(S3TooLarge):
        client.upload(local, "big.txt")


def test_multipart_upload_split_and_complete(tmp_path: Path):
    from novelcloud.modules.s3 import PART_SIZE
    local = tmp_path / "大索引.html"
    size = PART_SIZE + 1
    local.write_bytes(b"x" * size)
    session = FakeSession()
    calls: list[dict] = []
    head_count = {"n": 0}

    def responder(method, url, kwargs):
        calls.append(method)
        if method == "HEAD":
            head_count["n"] += 1
            # 第一次是存在性探测：404；第二次是分片完成后的回读校验：200
            return FakeResponse(404) if head_count["n"] == 1 else FakeResponse(200, size=size)
        if method == "POST" and "uploads" in url:
            xml = (b'<?xml version="1.0" encoding="UTF-8"?>'
                   b"<InitiateMultipartUploadResult><UploadId>UPID123</UploadId>"
                   b"</InitiateMultipartUploadResult>")
            return FakeResponse(200, xml, size=len(xml))
        if method == "PUT" and "partNumber" in url:
            return FakeResponse(200, b"", size=PART_SIZE)
        if method == "POST" and "uploadId" in url:
            body = kwargs.get("data") or b""
            assert b"<PartNumber>1</PartNumber>" in body
            assert b"<PartNumber>2</PartNumber>" in body
            return FakeResponse(200, b"")
        return FakeResponse(200, b"")

    session.responder = responder
    client = _make(session)
    result = client.upload(local, "小说书库/书库索引.html")
    assert result["size"] == size
    assert result["verified"] is True
    assert result["note"] == "分片 2 片"
    # 顺序：存在性探测 HEAD → 初始化 POST → 两片 PUT → 完成 POST → 回读 HEAD
    methods = [c["method"] for c in session.calls]
    assert methods[0] == "HEAD"
    assert methods[1] == "POST"
    assert methods[2] == "PUT" and methods[3] == "PUT"
    assert methods[4] == "POST"
    assert methods[5] == "HEAD"
    # 完成请求带 uploadId
    complete = next(c for c in session.calls if c["method"] == "POST" and "uploadId" in c["url"])
    assert "uploadId=UPID123" in complete["url"]


def test_small_file_keeps_single_put(tmp_path: Path):
    local = tmp_path / "小.txt"
    local.write_bytes(b"abc")
    session = FakeSession()
    head_count = {"n": 0}

    def responder(method, url, kwargs):
        if method == "HEAD":
            head_count["n"] += 1
            return FakeResponse(404) if head_count["n"] == 1 else FakeResponse(200, size=3)
        return FakeResponse(200, b"", size=3)

    session.responder = responder
    client = _make(session)
    client.upload(local, "小.txt")
    assert not any("uploads" in c["url"] for c in session.calls)
    assert next(c for c in session.calls if c["method"] == "PUT")


class MemoryS3:
    """内存对象存储桩：key -> {"body": bytes, "etag": str}，记录请求头/query，模拟条件 412。"""

    def __init__(self, bucket="ncm-archive"):
        self.bucket = bucket
        self.objects: dict[str, dict] = {}
        self.deleted: list[str] = []
        self.calls: list[dict] = []
        self.on_copy = None  # 可选钩子：(src_key, dst_key) -> None，可篡改目标
        self.readback_fail_prefix: str = ""  # GET 键前缀命中则抛连接中断

    def put(self, key: str, body: bytes, etag: str = "etag-orig") -> None:
        self.objects[key] = {"body": body, "etag": etag}

    def _key(self, url: str) -> str:
        pre = f"/{self.bucket}/"
        path = urlparse(url).path
        if path.startswith(pre):
            path = path[len(pre):]
        return unquote(path)

    def handle(self, method, url, kwargs):
        key = self._key(url)
        headers = kwargs.get("headers", {}) or {}
        query = kwargs.get("query") or {}
        self.calls.append({"method": method, "key": key, "headers": dict(headers),
                           "query": dict(query)})
        if method == "HEAD":
            if key in self.objects:
                obj = self.objects[key]
                return FakeResponse(200, obj["body"], size=len(obj["body"]), etag=obj["etag"])
            return FakeResponse(404)
        if method == "GET":
            if self.readback_fail_prefix and key.startswith(self.readback_fail_prefix):
                import requests
                raise requests.ConnectionError("readback aborted")
            if key not in self.objects:
                return FakeResponse(404)
            return FakeResponse(200, self.objects[key]["body"], etag=self.objects[key]["etag"])
        if method == "PUT":
            # 条件创建：仅当不存在才写；目标已存在时模拟 412。
            if headers.get("If-None-Match") == "*" and key in self.objects:
                return FakeResponse(412, b"", size=0)
            src = headers.get("x-amz-copy-source", "")
            src_key = unquote(src.split("/", 2)[-1]) if "/" in src else src
            src_obj = self.objects[src_key]
            self.objects[key] = {"body": src_obj["body"], "etag": src_obj["etag"]}
            if self.on_copy:
                self.on_copy(src_key, key)
            return FakeResponse(200, b"")
        if method == "DELETE":
            # 条件删除：If-Match 与当前对象 ETag 不符时模拟 412。
            if "If-Match" in headers and key in self.objects:
                if headers["If-Match"].strip('"') != self.objects[key]["etag"]:
                    return FakeResponse(412, b"", size=0)
            self.deleted.append(key)
            self.objects.pop(key, None)
            return FakeResponse(204)
        return FakeResponse(404)


def _memory_session(store: MemoryS3) -> FakeSession:
    session = FakeSession()
    session.responder = lambda method, url, kwargs: store.handle(method, url, kwargs)
    return session


def _enable_conditional(monkeypatch):
    """模拟后端条件删除/条件创建能力已在隔离环境确认。"""
    import novelcloud.modules.s3 as s3mod
    monkeypatch.setattr(s3mod, "CONDITIONAL_DELETE_SUPPORTED", True)
    monkeypatch.setattr(s3mod, "CONDITIONAL_CREATE_SUPPORTED", True)


def test_move_conflicts_when_target_exists():
    """场景：正式目标已存在他任务对象 → 预检冲突，禁止覆盖，源与目标都保留。"""
    store = MemoryS3()
    store.put("src/a.txt", b"source-content-1")
    store.put("dst/b.txt", b"other-task-object")  # 他任务已写入

    client = _make(_memory_session(store))
    with pytest.raises(S3Conflict, match="禁止覆盖"):
        client.move("src/a.txt", "dst/b.txt")

    assert store.objects["src/a.txt"]["body"] == b"source-content-1"
    assert store.objects["dst/b.txt"]["body"] == b"other-task-object"
    assert store.deleted == []


def test_move_holds_upgrade_without_conditional_create(monkeypatch):
    """场景6：条件创建未确认 → 不自动提升正式目标，源保留，正式目标未写。"""
    import novelcloud.modules.s3 as s3mod
    assert s3mod.CONDITIONAL_CREATE_SUPPORTED is False
    store = MemoryS3()
    body = b"hello-world-ncm-content"
    store.put("src/a.txt", body)
    client = _make(_memory_session(store))

    with pytest.raises(S3Conflict, match="条件创建|原子互斥|停止自动提升"):
        client.move("src/a.txt", "dst/b.txt")

    # 源保留；正式目标从未被写入；源对象未被 DELETE（允许清理本次自建临时键）
    assert store.objects["src/a.txt"]["body"] == body
    assert "dst/b.txt" not in store.objects
    assert "src/a.txt" not in store.deleted
    assert not any(k.startswith("dst/b.txt.tmp-move-") for k in store.objects)


def test_move_keeps_source_without_conditional_delete(monkeypatch):
    """场景5：条件删除未确认 → 提升后仍保留源，不执行无条件 DELETE。"""
    import novelcloud.modules.s3 as s3mod
    monkeypatch.setattr(s3mod, "CONDITIONAL_CREATE_SUPPORTED", True)
    monkeypatch.setattr(s3mod, "CONDITIONAL_DELETE_SUPPORTED", False)
    store = MemoryS3()
    body = b"hello-world-ncm-content"
    store.put("src/a.txt", body)
    client = _make(_memory_session(store))

    with pytest.raises(S3Error, match="条件删除能力未确认|保留源对象"):
        client.move("src/a.txt", "dst/b.txt")

    # 中间状态：正式目标已提升、源仍保留（双份留存）。模块不返回成功、不更新台账；
    # 再次执行由调用方 exists 预检 + move 开头目标预检识别已存在目标，不覆盖。
    assert store.objects["dst/b.txt"]["body"] == body
    assert store.objects["src/a.txt"]["body"] == body
    assert "src/a.txt" not in store.deleted


def test_move_full_path_passes_conditional_headers(monkeypatch):
    """能力开启：完整路径；提升 COPY 带 If-None-Match，删除带 If-Match。"""
    _enable_conditional(monkeypatch)
    store = MemoryS3()
    body = b"hello-world-ncm-content"
    store.put("src/a.txt", body, etag="etag-orig")
    client = _make(_memory_session(store))

    assert client.move("src/a.txt", "dst/b.txt") is True

    assert store.objects["dst/b.txt"]["body"] == body
    assert "src/a.txt" not in store.objects
    # 提升到正式目标的 PUT 携带条件创建头
    promote = [c for c in store.calls
               if c["method"] == "PUT" and c["key"] == "dst/b.txt"]
    assert promote and promote[0]["headers"].get("If-None-Match") == "*"
    # 删除源的 DELETE 携带 If-Match（快照 ETag）
    del_call = [c for c in store.calls
                if c["method"] == "DELETE" and c["key"] == "src/a.txt"]
    assert del_call and del_call[0]["headers"].get("If-Match") == "etag-orig"


def test_move_source_replaced_after_last_stat_not_deleted(monkeypatch):
    """场景1：最后 stat(src) 通过后、DELETE 前源被替换 → 条件删除 412，新源保留。"""
    _enable_conditional(monkeypatch)
    store = MemoryS3()
    store.put("src/a.txt", b"original-source", etag="etag-orig")
    client = _make(_memory_session(store))

    real_delete = client.delete

    def _conditional_delete(path, **kw):
        if path == "src/a.txt":
            # DELETE 到达后端时归属已变更（任务 B 已换新 ETag），后端条件删除 412 拒绝。
            store.objects["src/a.txt"]["etag"] = "etag-B-new"
            raise S3Error("条件删除未通过：对象归属已变更，保留不删", 412, "PreconditionFailed")
        # 本次自建临时键走真实清理，不走源对象条件删除。
        return real_delete(path, **kw)

    monkeypatch.setattr(client, "delete", _conditional_delete)

    with pytest.raises(S3Error, match="条件删除未通过|归属已变更"):
        client.move("src/a.txt", "dst/b.txt")

    # 任务 B 新写入的源对象未被删除
    assert store.objects["src/a.txt"]["etag"] == "etag-B-new"
    assert "src/a.txt" not in store.deleted


def test_move_target_created_after_last_stat_not_overwritten(monkeypatch):
    """场景3：stat(dst) 空检后、提升 COPY 前他任务创建 dst → 条件创建 412，不覆盖。"""
    _enable_conditional(monkeypatch)
    store = MemoryS3()
    store.put("src/a.txt", b"source-body")
    client = _make(_memory_session(store))

    def _external_touch(_src, dst_key):
        # 临时键复制完成、正式目标尚未提升：模拟他任务此刻创建正式目标。
        if dst_key.startswith("dst/b.txt.tmp-move-"):
            store.put("dst/b.txt", b"other-task-object", etag="etag-other")

    store.on_copy = _external_touch
    with pytest.raises(S3Conflict, match="条件创建未通过|禁止覆盖"):
        client.move("src/a.txt", "dst/b.txt")

    # 他任务对象保留，未被本次 COPY 覆盖；源保留
    assert store.objects["dst/b.txt"]["body"] == b"other-task-object"
    assert store.objects["src/a.txt"]["body"] == b"source-body"
    assert "dst/b.txt" not in store.deleted


def test_two_moves_do_not_overwrite(monkeypatch):
    """场景4：两个 move 先后发现 dst 空 → 第二个预检冲突，不覆盖第一个的对象。"""
    _enable_conditional(monkeypatch)
    store = MemoryS3()
    store.put("src/a.txt", b"first-version")
    client_a = _make(_memory_session(store))
    assert client_a.move("src/a.txt", "dst/b.txt") is True

    # 第二个任务：另一本源，目标同名
    store.put("src/c.txt", b"second-version")
    client_b = _make(_memory_session(store))
    with pytest.raises(S3Conflict, match="禁止覆盖"):
        client_b.move("src/c.txt", "dst/b.txt")

    assert store.objects["dst/b.txt"]["body"] == b"first-version"
    assert store.objects["src/c.txt"]["body"] == b"second-version"


def test_move_source_same_size_weak_identity_not_deleted(monkeypatch):
    """场景2：弱身份（ETag 空）同大小替换；条件删除未确认时不删源。"""
    import novelcloud.modules.s3 as s3mod
    assert s3mod.CONDITIONAL_DELETE_SUPPORTED is False
    store = MemoryS3()
    # 源与替换对象 ETag 均为空（弱身份），大小相同
    store.put("src/a.txt", b"same-size-body", etag="")
    client = _make(_memory_session(store))

    with pytest.raises(S3Conflict, match="条件创建|停止自动提升"):
        client.move("src/a.txt", "dst/b.txt")

    assert store.objects["src/a.txt"]["body"] == b"same-size-body"
    assert "src/a.txt" not in store.deleted


def test_move_aborts_when_temp_content_mismatch():
    """场景：临时件复制后内容与源不一致 → 校验中止，清理临时件，源保留，正式目标未写。"""
    store = MemoryS3()
    src_body = b"same-size-aaa"
    store.put("src/a.txt", src_body)

    def _tamper(_src, dst_key):
        if dst_key.startswith("dst/b.txt.tmp-move-"):
            store.objects[dst_key] = {"body": b"same-size-bbb", "etag": "x"}

    store.on_copy = _tamper
    client = _make(_memory_session(store))

    with pytest.raises(S3Error, match="内容校验不符"):
        client.move("src/a.txt", "dst/b.txt")

    assert store.objects["src/a.txt"]["body"] == src_body
    assert "dst/b.txt" not in store.objects
    assert not any(k.startswith("dst/b.txt.tmp-move-") for k in store.objects)


def test_move_keeps_source_when_temp_readback_fails():
    """场景：复制成功但临时件回读（GET 内容）中断，结果未知 → 保留源，不删源。"""
    store = MemoryS3()
    src_body = b"0123456789abcdef"
    store.put("src/a.txt", src_body)
    store.readback_fail_prefix = "dst/b.txt.tmp-move-"
    client = _make(_memory_session(store))

    with pytest.raises(S3Error, match="回读中断|结果未知|保留源"):
        client.move("src/a.txt", "dst/b.txt")

    assert store.objects["src/a.txt"]["body"] == src_body
    assert not any(d == "src/a.txt" for d in store.deleted)


def test_move_keeps_source_when_copy_request_aborted():
    """场景：复制请求中断，远端是否写入未知，保留源对象。"""
    import requests
    session = FakeSession()

    def responder(method, url, kwargs):
        if method == "PUT":
            raise requests.ConnectionError("copy aborted")
        if method == "DELETE":
            return FakeResponse(204)
        if method == "HEAD":
            return FakeResponse(200, size=10)
        return FakeResponse(200, b"0123456789")

    session.responder = responder
    client = _make(session)
    with pytest.raises(S3Error):
        client.move("src/a.txt", "dst/b.txt")
    assert not any(c["method"] == "DELETE" for c in session.calls)


def test_safe_delete_failure_leaves_trace(monkeypatch):
    """自建临时键清理失败必须留痕（WARNING），不得静默残留无人管理。"""
    store = MemoryS3()
    store.put("src/a.txt", b"x")
    client = _make(_memory_session(store))

    warnings: list[tuple] = []
    monkeypatch.setattr(client.log, "warning", lambda *a, **k: warnings.append(a))

    real_delete = client.delete

    def _del(path, **kw):
        if ".tmp-move-" in path:
            raise S3Error("cleanup failed", 500, "InternalError")
        return real_delete(path, **kw)

    monkeypatch.setattr(client, "delete", _del)
    client._safe_delete("dst/b.txt.tmp-move-abc123")

    assert warnings and "残留" in warnings[0][0]
    assert "dst/b.txt.tmp-move-abc123" in warnings[0]


def test_probe_real_roundtrip():
    session = FakeSession()
    body = (b"ncm s3 probe " * (PROBE_BYTES // 13 + 1))[:PROBE_BYTES]

    def responder(method, url, kwargs):
        if method == "GET" and "list-type" in url:
            xml = (b'<?xml version="1.0" encoding="UTF-8"?>'
                   b'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"></ListBucketResult>')
            return FakeResponse(200, xml, size=len(xml))
        if method == "HEAD":
            return FakeResponse(200, b"", size=PROBE_BYTES)
        if method == "GET":
            return FakeResponse(200, body, size=len(body))
        if method == "DELETE":
            return FakeResponse(204)
        return FakeResponse(200, b"", size=len(body))

    session.responder = responder
    client = _make(session)
    report = client.probe()
    assert report["auth"] and report["list"] and report["upload"]
    assert report["verify_size"] and report["download"] and report["move"]
    assert report["speed_kbps"] is not None
    # 探针对象与复制副本都应被清理
    dels = [c for c in session.calls if c["method"] == "DELETE"]
    assert len(dels) >= 2
