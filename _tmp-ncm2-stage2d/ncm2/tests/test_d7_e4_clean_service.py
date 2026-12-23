"""D7 批次 E4：A06 本地清洗闭环隔离测试（隔离库 + 内存 reader / Mock Adapter）。

走 ``CleanService.enqueue → preview → apply → recover_pending`` 真实编排路径，不直接
测私有方法。覆盖任务书 A06 清单：正常闭环；重复执行幂等；身份变化 / 不完整停止；
清洗前后指纹大小变化；原始对象保持不变；中断恢复与身份重核验；核验失败停止；
审计失败无写入；无云端传输调用（本地事务，不连真实云盘）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library.clean_service import CleanService, CleanAdapter  # noqa: E402
from ncm2.library.identity import (  # noqa: E402
    BookIdentity,
    FileIdentity,
    IdentitySnapshot,
    VersionIdentity,
)
from ncm2.library.orm import CleanTaskRow  # noqa: E402

BODY = "line1\r\nline2  \r\n\r\n\r\nline3"
PATH = "/lib/a.txt"


class MemReader:
    """内存原始对象 reader；缺失 / 抛 OSError 模拟读取失败。"""

    def __init__(self, data: dict[str, bytes]) -> None:
        self.data = dict(data)

    def read_bytes(self, path: str) -> bytes:
        if path not in self.data:
            raise OSError("missing")
        return self.data[path]


class MockCleanAdapter(CleanAdapter):
    """隔离写回 Mock；记录写回调用，不接真实云端 / 正式资料。"""

    def __init__(self) -> None:
        self.writes: list[dict[str, Any]] = []
        self.stored: dict[str, bytes] = {}

    def write_cleaned(self, *, source_path: str, cleaned_text: str,
                      sha256: str, size: int) -> str:
        self.writes.append({
            "path": source_path, "sha": sha256, "size": size,
            "text": cleaned_text,
        })
        self.stored[source_path] = cleaned_text.encode("utf-8")
        return f"mock://{source_path}"

    def read_back(self, source_path: str) -> Optional[bytes]:
        return self.stored.get(source_path)


def _snap(sha: str, size: int, *, book_id: str = "b1", file_id: str = "f1",
          version_id: str = "v1") -> IdentitySnapshot:
    return IdentitySnapshot(
        book=BookIdentity(book_id=book_id),
        file=FileIdentity(file_id=file_id, source_path=PATH, sha256=sha, size=size),
        version=VersionIdentity(version_id=version_id, sha256=sha, size=size),
    )


def _make(db: Database, reader: MemReader, *, audit: Optional[Any] = None) -> CleanService:
    return CleanService(db, reader=reader, audit=audit)


def _enqueue_preview(svc: CleanService, *, body: str = BODY, sha: str = "", size: int = 0,
                     book_id: str = "b1") -> tuple[Any, str]:
    raw = body.encode("utf-8")
    actual_sha = sha or HashService.hash_bytes(raw)
    actual_size = size or len(raw)
    view = svc.enqueue(
        book_id=book_id, file_id="f1", source_path=PATH,
        source_sha256=actual_sha, source_size=actual_size,
        snapshot=_snap(actual_sha, actual_size, book_id=book_id),
    )
    view = svc.preview(view.task_id)
    return view, view.task_id


# ------------------------------------------------------------ 1. 正常闭环


def test_clean_closed_loop_completed_and_written_once(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY.encode("utf-8")})
    svc = _make(db, reader)
    view, task_id = _enqueue_preview(svc)
    assert view.stage == "previewed"
    assert view.cleaned_sha256 and view.cleaned_size is not None

    adapter = MockCleanAdapter()
    view = svc.apply(task_id, adapter=adapter)
    assert view.stage == "completed"
    assert view.verify_state == "matched"
    assert len(adapter.writes) == 1
    db.close()


def test_clean_before_after_fingerprint_and_size_differ(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY.encode("utf-8")})
    svc = _make(db, reader)
    view, task_id = _enqueue_preview(svc)
    # 清洗后指纹 / 大小与原始不同（换行归一压缩了空白）。
    assert view.cleaned_sha256 != view.source_sha256
    assert view.cleaned_size != view.source_size
    db.close()


# ------------------------------------------------------------ 2. 幂等


def test_clean_apply_idempotent_no_second_write(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY.encode("utf-8")})
    svc = _make(db, reader)
    _, task_id = _enqueue_preview(svc)
    adapter = MockCleanAdapter()
    svc.apply(task_id, adapter=adapter)
    view = svc.apply(task_id, adapter=adapter)
    assert view.stage == "completed"
    assert len(adapter.writes) == 1
    db.close()


def test_clean_repeat_enqueue_returns_existing_task(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY.encode("utf-8")})
    svc = _make(db, reader)
    raw = BODY.encode("utf-8")
    sha = HashService.hash_bytes(raw)
    size = len(raw)
    first = svc.enqueue(book_id="b1", file_id="f1", source_path=PATH,
                        source_sha256=sha, source_size=size, snapshot=_snap(sha, size))
    second = svc.enqueue(book_id="b1", file_id="f1", source_path=PATH,
                         source_sha256=sha, source_size=size, snapshot=_snap(sha, size))
    assert first.task_id == second.task_id
    db.close()


# ------------------------------------------------------------ 3. 身份停止


def test_clean_incomplete_identity_aborted_before_preview(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY.encode("utf-8")})
    svc = _make(db, reader)
    raw = BODY.encode("utf-8")
    sha = HashService.hash_bytes(raw)
    snap = _snap(sha, len(raw), book_id="")  # 缺 book_id
    view = svc.enqueue(book_id="", file_id="f1", source_path=PATH,
                       source_sha256=sha, source_size=len(raw), snapshot=snap)
    assert view.stage == "aborted"
    assert view.error_kind == "identity_incomplete"
    db.close()


def test_clean_identity_changed_aborted(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY.encode("utf-8")})
    svc = _make(db, reader)
    wrong_sha = HashService.hash_bytes(b"different-content")
    view = svc.enqueue(book_id="b1", file_id="f1", source_path=PATH,
                        source_sha256=wrong_sha, source_size=len(BODY.encode()),
                        snapshot=_snap(wrong_sha, len(BODY.encode())))
    view = svc.preview(view.task_id)
    assert view.stage == "aborted"
    assert view.error_kind == "identity_changed"
    db.close()


def test_clean_source_read_failure_aborted(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({})  # 空对象表，读取失败
    svc = _make(db, reader)
    raw = BODY.encode("utf-8")
    sha = HashService.hash_bytes(raw)
    view = svc.enqueue(book_id="b1", file_id="f1", source_path=PATH,
                       source_sha256=sha, source_size=len(raw), snapshot=_snap(sha, len(raw)))
    view = svc.preview(view.task_id)
    assert view.stage == "aborted"
    assert view.error_kind == "source_read_failed"
    db.close()


# ------------------------------------------------------------ 4. 核验失败停止


def test_clean_postwrite_verify_mismatch_stops_no_write(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY.encode("utf-8")})
    svc = _make(db, reader)
    _, task_id = _enqueue_preview(svc)
    # 篡改预览留存的清洗后指纹，模拟核验不一致。
    with db.session() as s:
        row = s.get(CleanTaskRow, task_id)
        row.cleaned_sha256 = HashService.hash_bytes(b"tampered")
    adapter = MockCleanAdapter()
    view = svc.apply(task_id, adapter=adapter)
    assert view.stage == "aborted"
    assert view.verify_state == "mismatch"
    assert adapter.writes == []
    db.close()


def test_clean_no_adapter_fail_closed(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY.encode("utf-8")})
    svc = _make(db, reader)
    _, task_id = _enqueue_preview(svc)
    view = svc.apply(task_id)  # 未装配 Adapter
    assert view.stage == "aborted"
    assert view.error_kind == "adapter_unavailable"
    db.close()


# ------------------------------------------------------------ 5. 原始对象不变


def test_clean_original_object_untouched(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    raw = BODY.encode("utf-8")
    reader = MemReader({PATH: raw})
    svc = _make(db, reader)
    _, task_id = _enqueue_preview(svc)
    adapter = MockCleanAdapter()
    svc.apply(task_id, adapter=adapter)
    # 原始 reader 字节保持原样；清洗后内容只进隔离 Mock。
    assert reader.data[PATH] == raw
    assert adapter.writes[0]["text"] != raw.decode("utf-8")
    db.close()


# ------------------------------------------------------------ 6. 中断恢复 / 重核验


def test_clean_recover_reverifies_consistent(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY.encode("utf-8")})
    svc = _make(db, reader)
    _, task_id = _enqueue_preview(svc)
    # 中断：任务留在 previewed，恢复时重新读取原始身份核验。
    views = svc.recover_pending()
    assert any(v.task_id == task_id for v in views)
    restored = next(v for v in views if v.task_id == task_id)
    assert restored.phase == "recover_reverified"
    db.close()


def test_clean_recover_conflict_when_original_changed(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY.encode("utf-8")})
    svc = _make(db, reader)
    _, task_id = _enqueue_preview(svc)
    # 原始对象在中断后被改动。
    reader.data[PATH] = b"completely different body"
    views = svc.recover_pending()
    restored = next(v for v in views if v.task_id == task_id)
    assert restored.stage == "aborted"
    assert restored.error_kind == "identity_changed"
    db.close()


# ------------------------------------------------------------ 7. 审计失败无写入


class _FailingAudit:
    """审计持久化失败桩：返回未持久化。"""

    def record_event(self, *args: Any, **kwargs: Any) -> tuple[str, bool]:
        return "", False


def test_clean_audit_persist_failure_blocks_write(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY.encode("utf-8")})
    svc = _make(db, reader, audit=_FailingAudit())
    _, task_id = _enqueue_preview(svc)
    adapter = MockCleanAdapter()
    view = svc.apply(task_id, adapter=adapter)
    assert view.stage == "aborted"
    assert view.error_kind == "audit_unavailable"
    assert adapter.writes == []
    db.close()


# ------------------------------------------------------------ 8. 无云端调用


def test_clean_local_path_has_no_cloud_transport(tmp_path: Path) -> None:
    """本地清洗不联网：服务未注入任何云端传输，写出口仅为隔离 Mock Adapter。"""
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY.encode("utf-8")})
    svc = _make(db, reader)
    _, task_id = _enqueue_preview(svc)
    adapter = MockCleanAdapter()
    view = svc.apply(task_id, adapter=adapter)
    assert view.stage == "completed"
    # 没有云端传输对象 / 凭据参与；唯一写回记录来自隔离 Mock。
    assert len(adapter.writes) == 1
    db.close()
