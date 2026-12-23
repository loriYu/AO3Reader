"""D7 批次 E4-R1：A06 写回前后身份核验定向测试（隔离库 + 内存 reader / Mock Adapter）。

覆盖任务书四：
- apply 写回前重新读取原始对象，重算原始 SHA-256 / 大小并与预览快照一致；
- 只改空白 / 换行等会被清洗规则归一化的原始字节，清洗结果仍相同但原始 SHA 已变，
  写回必须被拒绝；
- 写回后回读实际写入结果核对 SHA-256 / 大小；回读失败 / 指纹不符 / 大小不符不得
  标记完成；
- 不得以内存 cleaned_text 与预览一致替代实际写入核验；不覆盖原始对象、不删旧版。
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

BODY_A = "line1\r\nline2  \r\n\r\n\r\nline3"
# 去掉 \r 与行尾空格、保留连续空行：清洗归一化后结果与 BODY_A 相同，但原始字节不同。
BODY_B = "line1\nline2\n\n\nline3"
PATH = "/lib/a.txt"


class MemReader:
    def __init__(self, data: dict[str, bytes]) -> None:
        self.data = dict(data)

    def read_bytes(self, path: str) -> bytes:
        if path not in self.data:
            raise OSError("missing")
        return self.data[path]


class MockCleanAdapter(CleanAdapter):
    def __init__(self, *, read_back: str = "ok", corrupt: bool = False) -> None:
        self.writes: list[dict[str, Any]] = []
        self.stored: dict[str, bytes] = {}
        self._read_back_mode = read_back
        self._corrupt = corrupt

    def write_cleaned(self, *, source_path: str, cleaned_text: str,
                       sha256: str, size: int) -> str:
        self.writes.append({"path": source_path, "sha": sha256, "size": size})
        body = cleaned_text.encode("utf-8")
        if self._corrupt:
            body = body + b"tampered"
        self.stored[source_path] = body
        return f"mock://{source_path}"

    def read_back(self, source_path: str) -> Optional[bytes]:
        if self._read_back_mode == "none":
            return None
        return self.stored.get(source_path)


def _snap(sha: str, size: int) -> IdentitySnapshot:
    return IdentitySnapshot(
        book=BookIdentity(book_id="b1"),
        file=FileIdentity(file_id="f1", source_path=PATH, sha256=sha, size=size),
        version=VersionIdentity(version_id="v1", sha256=sha, size=size),
    )


def _enqueue_preview(svc: CleanService, body: str) -> tuple[Any, str]:
    raw = body.encode("utf-8")
    sha = HashService.hash_bytes(raw)
    view = svc.enqueue(
        book_id="b1", file_id="f1", source_path=PATH,
        source_sha256=sha, source_size=len(raw), snapshot=_snap(sha, len(raw)),
    )
    view = svc.preview(view.task_id)
    return view, view.task_id


def test_closed_loop_passes_postwrite_readback(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY_A.encode("utf-8")})
    svc = CleanService(db, reader=reader)
    _, task_id = _enqueue_preview(svc, BODY_A)
    adapter = MockCleanAdapter()
    view = svc.apply(task_id, adapter=adapter)
    assert view.stage == "completed"
    assert view.verify_state == "matched"
    assert len(adapter.writes) == 1
    db.close()


def test_normalized_whitespace_change_blocks_writeback_identity_changed(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY_A.encode("utf-8")})
    svc = CleanService(db, reader=reader)
    _, task_id = _enqueue_preview(svc, BODY_A)
    # 预览后只改空白 / 换行；清洗结果相同，但原始 SHA 已变。
    reader.data[PATH] = BODY_B.encode("utf-8")
    adapter = MockCleanAdapter()
    view = svc.apply(task_id, adapter=adapter)
    assert view.stage == "aborted"
    assert view.error_kind == "identity_changed"
    assert adapter.writes == []  # 未写回
    db.close()


def test_raw_size_change_blocks_writeback(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY_A.encode("utf-8")})
    svc = CleanService(db, reader=reader)
    _, task_id = _enqueue_preview(svc, BODY_A)
    reader.data[PATH] = b"completely different length content"
    adapter = MockCleanAdapter()
    view = svc.apply(task_id, adapter=adapter)
    assert view.stage == "aborted"
    assert view.error_kind in ("identity_changed", "size_changed")
    assert adapter.writes == []
    db.close()


def test_readback_failure_not_marked_completed(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY_A.encode("utf-8")})
    svc = CleanService(db, reader=reader)
    _, task_id = _enqueue_preview(svc, BODY_A)
    adapter = MockCleanAdapter(read_back="none")
    view = svc.apply(task_id, adapter=adapter)
    assert view.stage == "aborted"
    assert view.error_kind == "writeback_readback_failed"
    assert view.verify_state == "mismatch"
    db.close()


def test_readback_fingerprint_mismatch_not_marked_completed(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY_A.encode("utf-8")})
    svc = CleanService(db, reader=reader)
    _, task_id = _enqueue_preview(svc, BODY_A)
    adapter = MockCleanAdapter(corrupt=True)
    view = svc.apply(task_id, adapter=adapter)
    assert view.stage == "aborted"
    assert view.error_kind == "writeback_mismatch"
    assert view.verify_state == "mismatch"
    db.close()


def test_original_object_untouched_after_blocked_writeback(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    raw = BODY_A.encode("utf-8")
    reader = MemReader({PATH: raw})
    svc = CleanService(db, reader=reader)
    _, task_id = _enqueue_preview(svc, BODY_A)
    reader.data[PATH] = BODY_B.encode("utf-8")
    adapter = MockCleanAdapter()
    svc.apply(task_id, adapter=adapter)
    # 原始对象未被覆盖、未删除；未写入隔离 Mock。
    assert reader.data[PATH] == BODY_B.encode("utf-8")
    assert adapter.writes == []
    db.close()
