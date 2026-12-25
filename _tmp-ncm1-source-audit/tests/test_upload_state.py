"""上传状态机持久化离线测试（桩掉真实路由，不起 HTTP）。

覆盖：远端已写但台账登记失败 → registered；请求中断 → unknown；
重启后 list_unfinished_uploads 可检索 unknown/registered/uploading。
"""
from __future__ import annotations

import json
import sys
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
from novelcloud.modules import upload as upload_mod  # noqa: E402
from novelcloud.modules.upload import UploadPipeline, UploadService  # noqa: E402
from novelcloud.modules.webdav import WebDAVError  # noqa: E402


class FakeClient:
    def __init__(self, content: bytes):
        self.content = content

    def mkdirs(self, remote):
        return None

    def upload(self, local_path, remote_path, size, **kwargs):
        return {"size": size, "elapsed": 1, "speed_kbps": 1, "backend": "webdav"}

    def stat(self, remote):
        return SimpleNamespace(size=len(self.content))


class FakeRouter:
    content = b"fake-content"
    router_result: dict | None = None

    def __init__(self, ctx, account_id):
        self.webdav = FakeClient(self.content)

    def upload(self, local_path, remote_path, *, size, **kwargs):
        result = {"size": size, "elapsed": 1, "speed_kbps": 1, "backend": "webdav"}
        if self.router_result:
            result.update(self.router_result)
        return result


@pytest.fixture()
def env(tmp_path, monkeypatch):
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
    monkeypatch.setattr(upload_mod, "UploadRouter", FakeRouter)
    yield ctx
    db.close()


def _book(ctx, content: bytes, title="状态本", name="状态本.txt"):
    folder = Path(ctx.library_root) / "S"
    folder.mkdir(parents=True, exist_ok=True)
    local = folder / name
    local.write_bytes(content)
    with ctx.db.session() as s:
        book = Book(title=title, author="作者", completion="已完结", confirmed=True)
        s.add(book)
        s.flush()
        c = BookContent(book_id=book.book_id, kind=ContentKind.MAIN)
        s.add(c)
        s.flush()
        f = BookFile(content_id=c.content_id, format="txt", is_current=True,
                     current_name=name, original_name=name, size=len(content))
        s.add(f)
        s.flush()
        s.add(FileLocation(file_id=f.file_id, kind=LocationKind.LOCAL,
                           path=str(local), state="verified", size=len(content)))
        return book.book_id, f.file_id, content


def _cloud_loc(ctx, file_id):
    with ctx.db.session() as s:
        return s.query(FileLocation).filter(
            FileLocation.file_id == file_id,
            FileLocation.kind == LocationKind.CLOUD,
        ).first()


def test_registered_when_verify_mark_fails(env, monkeypatch):
    """场景5：上传成功、回读一致，但台账登记失败 → registered，待补登记。"""
    content = b"hello-upload-state"
    _, file_id, _ = _book(env, content)
    FakeRouter.content = content

    def _boom(*args, **kwargs):
        raise RuntimeError("登记写入失败")

    monkeypatch.setattr(env.upload_pipeline, "_mark_verified", _boom)

    with pytest.raises(RuntimeError, match="登记写入失败"):
        env.upload.upload_now(file_id, account_id=1)

    loc = _cloud_loc(env, file_id)
    assert loc is not None
    assert loc.upload_state == "registered"
    assert "register_failed" in loc.upload_state_detail


def test_unknown_when_request_aborted(env, monkeypatch):
    """场景6：上传请求发出后连接中断 → unknown，待核对远端。"""
    content = b"aborted-content-123"
    _, file_id, _ = _book(env, content)
    FakeRouter.content = content

    class _AbortRouter(FakeRouter):
        def upload(self, local_path, remote_path, *, size, **kwargs):
            import requests
            raise requests.ConnectionError("upload aborted")

    monkeypatch.setattr(upload_mod, "UploadRouter", _AbortRouter)

    with pytest.raises(Exception):
        env.upload.upload_now(file_id, account_id=1)

    loc = _cloud_loc(env, file_id)
    assert loc is not None
    assert loc.upload_state == "unknown"
    assert "readback" not in loc.upload_state_detail  # 中断在上传阶段
    assert '"phase": "upload"' in loc.upload_state_detail


def test_list_unfinished_uploads_restart_visible(env):
    """重启后可检索 unknown / registered / uploading，verified 不返回。"""
    c1, f1, _ = _book(env, b"one", name="一本.txt")
    c2, f2, _ = _book(env, b"two", name="二本.txt")
    c3, f3, _ = _book(env, b"three", name="三本.txt")

    with env.db.session() as s:
        for fid, state in ((f1, "unknown"), (f2, "registered"), (f3, "verified")):
            s.add(FileLocation(file_id=fid, kind=LocationKind.CLOUD,
                               path=f"小说书库/已完结/S/{fid}.txt",
                               state="pending", upload_state=state, account_id=1))

    unfinished = env.upload.list_unfinished_uploads()
    states = {u["file_id"]: u["state"] for u in unfinished}
    assert states[f1] == "unknown"
    assert states[f2] == "registered"
    assert f3 not in states


def test_pending_hash_when_remote_hash_unavailable(env, monkeypatch):
    """远端哈希不可读：落 pending_hash，台账不置 verified，本地文件保留。"""
    content = b"hash-pending-123"
    _, file_id, _ = _book(env, content)
    FakeRouter.content = content
    FakeRouter.router_result = {"hash_status": "pending_hash",
                                "note": "远端哈希暂不可读"}
    monkeypatch.setattr(upload_mod, "UploadRouter", FakeRouter)

    result = env.upload.upload_now(file_id, account_id=1)

    loc = _cloud_loc(env, file_id)
    assert loc is not None
    assert loc.upload_state == "pending_hash"
    assert loc.state != "verified"
    assert result["hash_status"] == "pending_hash"
    # 本地位置未被清理、本地文件仍在
    with env.db.session() as s:
        local = s.query(FileLocation).filter(
            FileLocation.file_id == file_id,
            FileLocation.kind == LocationKind.LOCAL,
        ).first()
        assert local is not None
        assert Path(local.path).exists()

    # 重置类属性，避免跨用例残留
    FakeRouter.router_result = None


def test_matched_hash_registers_verified(env, monkeypatch):
    """远端哈希回算一致：走既有 _mark_verified，置 verified。"""
    content = b"hash-matched-456"
    _, file_id, _ = _book(env, content)
    FakeRouter.content = content
    FakeRouter.router_result = {"hash_status": "matched"}
    monkeypatch.setattr(upload_mod, "UploadRouter", FakeRouter)

    env.upload.upload_now(file_id, account_id=1)

    loc = _cloud_loc(env, file_id)
    assert loc.upload_state == "verified"
    assert loc.state == "verified"
    FakeRouter.router_result = None


def test_reconcile_classifies_remote_state_without_reupload(env):
    """unknown/registered 记录核查远端：按真实远端状态分派结论，不自动重传/切后端。"""
    expected = 10
    paths = {
        "missing.txt": None,
        "same.txt": expected,
        "mismatch.txt": 999,
    }
    # 预插三条可核查记录 + 一条连接失败记录
    with env.db.session() as s:
        for name, remote_size in paths.items():
            book = Book(title=name, author="作者", completion="未完结", confirmed=True)
            s.add(book)
            s.flush()
            c = BookContent(book_id=book.book_id, kind=ContentKind.MAIN)
            s.add(c)
            s.flush()
            f = BookFile(content_id=c.content_id, format="txt", is_current=True,
                         current_name=name, original_name=name, size=expected)
            s.add(f)
            s.flush()
            s.add(FileLocation(file_id=f.file_id, kind=LocationKind.CLOUD,
                               path=f"小说书库/未完结/S/{name}", state="pending",
                               upload_state="unknown", size=expected, account_id=1))
        fail_book = Book(title="fail.txt", author="作者", completion="未完结", confirmed=True)
        s.add(fail_book)
        s.flush()
        fail_c = BookContent(book_id=fail_book.book_id, kind=ContentKind.MAIN)
        s.add(fail_c)
        s.flush()
        fail = BookFile(content_id=fail_c.content_id, format="txt", is_current=True,
                        current_name="fail.txt", original_name="fail.txt", size=expected)
        s.add(fail)
        s.flush()
        s.add(FileLocation(file_id=fail.file_id, kind=LocationKind.CLOUD,
                           path="小说书库/未完结/S/fail.txt", state="pending",
                           upload_state="unknown", size=expected, account_id=1))

    class _StatClient:
        def stat(self, remote_path):
            if remote_path.endswith("fail.txt"):
                raise RuntimeError("connection down")
            if remote_path.endswith("missing.txt"):
                return None
            if remote_path.endswith("same.txt"):
                return SimpleNamespace(size=expected)
            return SimpleNamespace(size=999)

    class _Accounts:
        def client(self, account_id, max_bytes=None):
            return _StatClient()

    env.accounts = _Accounts()

    results = env.upload.reconcile_unfinished_uploads()
    by_name = {r["path"].rsplit("/", 1)[-1]: r for r in results}

    assert by_name["missing.txt"]["conclusion"] == "missing"
    assert by_name["same.txt"]["conclusion"] == "same_size"
    assert by_name["mismatch.txt"]["conclusion"] == "size_mismatch"
    assert by_name["fail.txt"]["conclusion"] == "check_failed"

    # 诊断写回了状态细节；原 upload_state 未被自动改写
    with env.db.session() as s:
        for name in paths:
            loc = next(l for l in s.query(FileLocation).all()
                       if l.path.endswith(name))
            detail = json.loads(loc.upload_state_detail)
            assert "check_conclusion" in detail
            assert loc.upload_state == "unknown"
        fail_loc = next(l for l in s.query(FileLocation).all()
                        if l.path.endswith("fail.txt"))
        assert "check_error" in json.loads(fail_loc.upload_state_detail)


# ---------------- 批量链路 __call__ 的 pending_hash / 成功 / 失败 ----------------

class _BatchClient:
    def __init__(self, existing=None, remote_sha=None):
        self._existing = existing
        self._remote_sha = remote_sha

    def mkdirs(self, remote):
        return None

    def stat(self, remote):
        return self._existing

    def remote_sha256(self, remote):
        return self._remote_sha


class _BatchRouter:
    result: dict = {}
    fail = False
    existing = None
    remote_sha = None
    supports_hash = True

    def __init__(self, ctx, account_id):
        if self.supports_hash:
            self.webdav = _BatchClient(self.existing, self.remote_sha)
        else:
            class _NoHash:
                def __init__(self, existing, remote_sha):
                    self._existing = existing
                def mkdirs(self, remote):
                    return None
                def stat(self, remote):
                    return self._existing
            self.webdav = _NoHash(self.existing, self.remote_sha)
        self.account_kind = "cloudreve"
        self.api = None
        self.webdav_limit = 10 * 1024 * 1024

    def should_use_mount(self, size, batch_count=1):
        return False

    def upload(self, local_path, remote_path, *, size, **kwargs):
        if self.fail:
            raise WebDAVError("upload down")
        return dict(self.result)


class _BatchTask:
    def __init__(self, payload):
        self.task_id = "batch-test"
        self.payload = dict(payload)
        self.logs: list[str] = []
        self.progresses: list[tuple] = []

    def progress(self, percent, message=""):
        self.progresses.append((percent, message))

    def patch(self, **kwargs):
        self.payload.update(kwargs)

    def log(self, message, action="", level="INFO"):
        self.logs.append(message)

    def wait(self, status, message, **kwargs):
        raise AssertionError("批量链路不该进入人工确认等待")


def _run_batch(env, file_id, monkeypatch, result=None, fail=False,
               existing=None, remote_sha=None, supports_hash=True):
    _BatchRouter.result = result or {}
    _BatchRouter.fail = fail
    _BatchRouter.existing = existing
    _BatchRouter.remote_sha = remote_sha
    _BatchRouter.supports_hash = supports_hash
    monkeypatch.setattr(upload_mod, "UploadRouter", _BatchRouter)
    task = _BatchTask({"file_id": file_id, "account_id": 1, "batch_count": 1})
    env.upload_pipeline(task)
    return task


def test_batch_success_matched_registers_verified(env, monkeypatch):
    content = b"batch-matched-123"
    _, file_id, _ = _book(env, content)
    result = {"hash_status": "matched", "size": len(content),
              "elapsed": 1, "speed_kbps": 1, "backend": "cloudreve_api"}
    _run_batch(env, file_id, monkeypatch, result=result)
    loc = _cloud_loc(env, file_id)
    assert loc.upload_state == "verified"
    assert loc.state == "verified"


def test_batch_pending_hash_not_verified_and_keeps_local(env, monkeypatch):
    content = b"batch-pending-456"
    _, file_id, _ = _book(env, content)
    result = {"hash_status": "pending_hash", "note": "远端哈希暂不可读",
              "size": len(content), "elapsed": 1, "speed_kbps": 1,
              "backend": "cloudreve_api"}
    _run_batch(env, file_id, monkeypatch, result=result)
    loc = _cloud_loc(env, file_id)
    assert loc.upload_state == "pending_hash"
    assert loc.state != "verified"
    # 本地位置与本地文件保留
    with env.db.session() as s:
        local = s.query(FileLocation).filter(
            FileLocation.file_id == file_id,
            FileLocation.kind == LocationKind.LOCAL,
        ).first()
        assert local is not None and Path(local.path).exists()


def test_batch_upload_failure_goes_unknown_keeps_record(env, monkeypatch):
    content = b"batch-fail-789"
    _, file_id, _ = _book(env, content)
    with pytest.raises(WebDAVError):
        _run_batch(env, file_id, monkeypatch, fail=True)
    loc = _cloud_loc(env, file_id)
    assert loc.upload_state == "unknown"
    assert loc.state != "verified"
    assert "error" in json.loads(loc.upload_state_detail)


def test_batch_reuse_matched_hash_registers_verified(env, monkeypatch):
    """远端早已存在且大小一致：必须过哈希核验，matched 才幂等登记 verified。"""
    content = b"batch-reuse-aaa"
    _, file_id, _ = _book(env, content)
    local_sha = "reuse-sha-001"
    with env.db.session() as s:
        f = s.get(BookFile, file_id)
        f.sha256 = local_sha
    existing = SimpleNamespace(size=len(content))
    _run_batch(env, file_id, monkeypatch, existing=existing, remote_sha=local_sha)
    loc = _cloud_loc(env, file_id)
    assert loc.upload_state == "verified"
    assert loc.state == "verified"


def test_batch_reuse_same_size_only_not_verified_without_hash(env, monkeypatch):
    """same_size 但远端哈希不可算：落 pending_hash，不能仅凭大小标 verified。"""
    content = b"batch-reuse-pending"
    _, file_id, _ = _book(env, content)
    with env.db.session() as s:
        f = s.get(BookFile, file_id)
        f.sha256 = "some-local-sha"
    existing = SimpleNamespace(size=len(content))
    _run_batch(env, file_id, monkeypatch, existing=existing, remote_sha=None)
    loc = _cloud_loc(env, file_id)
    assert loc.upload_state == "pending_hash"
    assert loc.state != "verified"


def test_batch_reuse_hash_mismatch_goes_conflict_not_unknown(env, monkeypatch):
    """哈希明确不一致：归 conflict，不能被通用 except 当成 unknown，也不能标 verified。"""
    content = b"batch-reuse-mismatch"
    _, file_id, _ = _book(env, content)
    with env.db.session() as s:
        f = s.get(BookFile, file_id)
        f.sha256 = "local-sha-mm"
    existing = SimpleNamespace(size=len(content))
    with pytest.raises(WebDAVError):
        _run_batch(env, file_id, monkeypatch, existing=existing, remote_sha="remote-sha-mm")
    loc = _cloud_loc(env, file_id)
    assert loc.upload_state == "conflict"
    assert loc.upload_state != "unknown"
    assert loc.state != "verified"


def test_batch_reuse_unsupported_size_only_keeps_compat(env, monkeypatch):
    """后端无远端哈希能力：对齐既有大小回读兼容登记，detail 标注 size_only，不冒充 SHA256。"""
    content = b"batch-reuse-unsupported"
    _, file_id, _ = _book(env, content)
    with env.db.session() as s:
        f = s.get(BookFile, file_id)
        f.sha256 = "local-sha-size"
    existing = SimpleNamespace(size=len(content))
    _run_batch(env, file_id, monkeypatch, existing=existing, supports_hash=False)
    loc = _cloud_loc(env, file_id)
    assert loc.state == "verified"
    detail = json.loads(loc.upload_state_detail)
    assert detail["phase"] == "reuse_verified_size_only"
    assert detail["hash_check"] == "size_only"


# ---------------- same_size 幂等补登记入口 ----------------

class _ReverifyAccounts:
    def __init__(self, remote_sha=None, existing_size=None, supports_hash=True):
        self._remote_sha = remote_sha
        self._existing_size = existing_size
        self._supports_hash = supports_hash

    def client(self, account_id, max_bytes=None):
        class _C:
            def stat(self, remote):
                if self._size is None:
                    return None
                return SimpleNamespace(size=self._size)
            def remote_sha256(self, remote):
                return self._sha
        c = _C()
        c._size = self._existing_size
        c._sha = self._remote_sha
        if not self._supports_hash:
            del _C.remote_sha256
        return c


def _seed_pending_hash(env, content: bytes, local_sha: str) -> str:
    _, file_id, _ = _book(env, content)
    with env.db.session() as s:
        f = s.get(BookFile, file_id)
        f.sha256 = local_sha
        s.add(FileLocation(file_id=file_id, kind=LocationKind.CLOUD,
                           path=f"小说书库/未完结/S/{file_id}.txt",
                           state="pending", upload_state="pending_hash",
                           size=len(content), account_id=1))
    with env.db.session() as s:
        loc = s.query(FileLocation).filter(
            FileLocation.file_id == file_id,
            FileLocation.kind == LocationKind.CLOUD,
        ).first()
        return loc.location_id


def test_reverify_matched_is_idempotent(env):
    content = b"reverify-matched"
    local_sha = "reverify-sha-1"
    loc_id = _seed_pending_hash(env, content, local_sha)
    env.accounts = _ReverifyAccounts(remote_sha=local_sha,
                                      existing_size=len(content))

    first = env.upload.reverify_unfinished(loc_id)
    assert first["conclusion"] == "verified"
    assert first["hash_status"] == "matched"

    # 重复执行：直接 already_verified，不新增云记录
    cloud_before = env.upload.cloud_locations()
    second = env.upload.reverify_unfinished(loc_id)
    assert second["conclusion"] == "already_verified"
    assert len(env.upload.cloud_locations()) == len(cloud_before)


def test_reverify_pending_hash_when_remote_unavailable(env):
    content = b"reverify-pending"
    loc_id = _seed_pending_hash(env, content, "sha-pending")
    env.accounts = _ReverifyAccounts(remote_sha=None, existing_size=len(content))

    res = env.upload.reverify_unfinished(loc_id)
    assert res["conclusion"] == "pending_hash"
    with env.db.session() as s:
        loc = s.get(FileLocation, loc_id)
        assert loc.upload_state == "pending_hash"
        assert loc.state != "verified"


def test_reverify_hash_mismatch_not_registered(env):
    content = b"reverify-mismatch"
    loc_id = _seed_pending_hash(env, content, "local-sha-x")
    env.accounts = _ReverifyAccounts(remote_sha="remote-sha-y",
                                      existing_size=len(content))

    res = env.upload.reverify_unfinished(loc_id)
    assert res["conclusion"] == "hash_mismatch"
    with env.db.session() as s:
        loc = s.get(FileLocation, loc_id)
        # 明确冲突：落 conflict，既不是 unknown（结果未知），也不是 verified。
        assert loc.upload_state == "conflict"
        assert loc.upload_state != "unknown"
        assert loc.state != "verified"


def test_reverify_unsupported_size_only_keeps_compat(env):
    """后端不提供远端 SHA256：对齐既有大小回读兼容补登记，但标注 size_only，不冒充 SHA256 verified。"""
    content = b"reverify-unsupported"
    loc_id = _seed_pending_hash(env, content, "local-sha-size-only")
    env.accounts = _ReverifyAccounts(existing_size=len(content), supports_hash=False)

    res = env.upload.reverify_unfinished(loc_id)
    assert res["conclusion"] == "verified_size_only"
    assert res["hash_status"] == "unsupported"
    with env.db.session() as s:
        loc = s.get(FileLocation, loc_id)
        assert loc.upload_state == "verified"
        detail = json.loads(loc.upload_state_detail)
        assert detail["hash_check"] == "size_only"
        assert detail["phase"] == "reverify_verified_size_only"


# ---------------- 复核待核验聚合入口 ----------------

def test_review_matched_same_size_gets_verified(env):
    content = b"review-matched"
    loc_id = _seed_pending_hash(env, content, "review-sha-1")
    env.accounts = _ReverifyAccounts(remote_sha="review-sha-1",
                                      existing_size=len(content))

    res = env.upload.review_unfinished_uploads()
    assert res["total"] == 1
    assert res["by_conclusion"].get("verified") == 1

    # 幂等：已 verified 不再进待核验清单，重复复核不新增云记录。
    before = len(env.upload.cloud_locations())
    again = env.upload.review_unfinished_uploads()
    assert len(env.upload.cloud_locations()) == before
    assert again["total"] == 0


def test_review_missing_not_reregistered(env):
    content = b"review-missing"
    loc_id = _seed_pending_hash(env, content, "review-sha-m")
    env.accounts = _ReverifyAccounts(existing_size=None)  # stat 返回 None → missing

    res = env.upload.review_unfinished_uploads()
    assert res["by_conclusion"].get("missing") == 1
    with env.db.session() as s:
        loc = s.get(FileLocation, loc_id)
        assert loc.state != "verified"
