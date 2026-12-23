"""D7 批次 E4-R1.2：A06 Mock 重传后远端身份关联快照重新核验（隔离库 + Mock Adapter）。

复用既有 ``RemoteLinkIdentity`` / ``IdentitySnapshot`` / ``RemoteIdentityLinkRow``，
不另造身份体系。覆盖任务书二全部反例；断言以数据库实际持久化的快照与状态为准，
不只检查内存对象。

边界：仅 Mock Adapter、隔离数据库、临时目录；不连小蓝云盘 / 缤纷云 / 小蓝 S4；
不用真实凭据；不执行正式资料重传 / 覆盖 / 删除 / 迁移。Mock 结果不等于真实云端验证。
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
from ncm2.library.orm import (  # noqa: E402
    REL_INITIAL,
    REMOTE_LINK_MATCHED,
    REMOTE_LINK_MISMATCH,
    REMOTE_LINK_MISSING,
    REMOTE_LINK_READ_FAILED,
    VERSION_STATUS_CURRENT,
    BookRow,
    BookVersionRow,
)

BODY_A = "line1\r\nline2  \r\n\r\n\r\nline3"
PATH = "/lib/a.txt"
OTHER_SHA = HashService.hash_bytes(b"other-remote-body")


class MemReader:
    def __init__(self, data: dict[str, bytes]) -> None:
        self.data = dict(data)

    def read_bytes(self, path: str) -> bytes:
        if path not in self.data:
            raise OSError("missing")
        return self.data[path]


class MockRemoteAdapter(CleanAdapter):
    """隔离 Mock：``read_remote_object`` 返回受控远端身份 dict，不存在返回 None。"""

    def __init__(self) -> None:
        self.writes: list[dict[str, Any]] = []
        self.stored: dict[str, bytes] = {}
        self.remote: Optional[dict[str, Any]] = None
        self.raise_on_read = False

    def write_cleaned(self, *, source_path: str, cleaned_text: str,
                       sha256: str, size: int) -> str:
        self.writes.append({"path": source_path, "sha": sha256, "size": size})
        self.stored[source_path] = cleaned_text.encode("utf-8")
        return f"mock://{source_path}"

    def read_back(self, source_path: str) -> Optional[bytes]:
        return self.stored.get(source_path)

    def read_remote_object(self, source_path: str) -> Optional[dict[str, Any]]:
        if self.raise_on_read:
            raise RuntimeError("remote backend unavailable")
        return self.remote


def _snap(sha: str, size: int) -> IdentitySnapshot:
    return IdentitySnapshot(
        book=BookIdentity(book_id="b1"),
        file=FileIdentity(file_id="f1", source_path=PATH, sha256=sha, size=size),
        version=VersionIdentity(version_id="v1", sha256=sha, size=size),
    )


def _seed_current(db: Database, *, version_id: str, sha: str, size: int,
                  book_id: str = "b1", status: str = VERSION_STATUS_CURRENT) -> None:
    """播种本地权威当前版本行（R1.3：核验时重读版本表，不再读入队快照）。"""
    with db.session() as s:
        s.add(BookRow(book_id=book_id))
        s.add(BookVersionRow(
            version_id=version_id, book_id=book_id, source_path=PATH,
            sha256=sha, size=size, status=status, relation=REL_INITIAL,
            basis="R1.2 隔离夹具", parent_version_id="", original_name="",
        ))


def _closed_loop(svc: CleanService, adapter: MockRemoteAdapter) -> tuple[str, Any]:
    raw = BODY_A.encode("utf-8")
    sha = HashService.hash_bytes(raw)
    view = svc.enqueue(
        book_id="b1", file_id="f1", source_path=PATH,
        source_sha256=sha, source_size=len(raw), snapshot=_snap(sha, len(raw)),
    )
    view = svc.preview(view.task_id)
    view = svc.apply(view.task_id, adapter=adapter)
    _seed_current(svc._db, version_id="v1", sha=sha, size=len(raw))
    return view.task_id, view


def _remote(cleaned_sha: str, cleaned_size: int, *, version_id: str = "v1",
             fingerprint: Optional[str] = None, size: Optional[int] = -1,
             backend: str = "cloudreve", key: str = "novel/a.txt") -> dict[str, Any]:
    resolved_size = cleaned_size if size == -1 else size
    return {
        "backend": backend,
        "key": key,
        "fingerprint": fingerprint or cleaned_sha,
        "fingerprint_algorithm": "sha256",
        "size": resolved_size,
        "etag": "etag-1",
        "identity_confidence": "high",
        "local_version_id": version_id,
    }



def _make_db(tmp_path: Path) -> tuple[Database, CleanService, MemReader, MockRemoteAdapter]:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY_A.encode("utf-8")})
    svc = CleanService(db, reader=reader)
    adapter = MockRemoteAdapter()
    return db, svc, reader, adapter


# ------------------------------------------------------------ 正向


def test_first_reverify_creates_matched_link(tmp_path: Path) -> None:
    db, svc, _reader, adapter = _make_db(tmp_path)
    task_id, applied = _closed_loop(svc, adapter)
    adapter.remote = _remote(applied.cleaned_sha256, applied.cleaned_size)

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MATCHED

    links = svc.list_remote_links(task_id)
    assert len(links) == 1
    link = links[0]
    # 数据库实际持久化字段齐全，非内存对象。
    assert link.present is True
    assert link.link_state == REMOTE_LINK_MATCHED
    assert link.snapshot_version == 1
    assert link.backend == "cloudreve"
    assert link.object_key == "novel/a.txt"
    assert link.fingerprint == applied.cleaned_sha256
    assert link.fingerprint_algorithm == "sha256"
    assert link.size == applied.cleaned_size
    assert link.etag == "etag-1"
    assert link.version_id == "v1"
    assert link.captured_at is not None
    db.close()


def test_second_reverify_increments_snapshot_version(tmp_path: Path) -> None:
    db, svc, _reader, adapter = _make_db(tmp_path)
    task_id, applied = _closed_loop(svc, adapter)
    adapter.remote = _remote(applied.cleaned_sha256, applied.cleaned_size)

    svc.reverify_remote_link(task_id, adapter=adapter)
    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MATCHED

    links = svc.list_remote_links(task_id)
    assert [ln.snapshot_version for ln in links] == [1, 2]
    assert links[-1].link_state == REMOTE_LINK_MATCHED
    db.close()


def test_repeated_reverify_no_false_identity(tmp_path: Path) -> None:
    db, svc, _reader, adapter = _make_db(tmp_path)
    task_id, applied = _closed_loop(svc, adapter)
    adapter.remote = _remote(applied.cleaned_sha256, applied.cleaned_size)

    svc.reverify_remote_link(task_id, adapter=adapter)
    svc.reverify_remote_link(task_id, adapter=adapter)

    links = svc.list_remote_links(task_id)
    states = [ln.link_state for ln in links]
    # 重复执行不得产生虚假的 mismatch / missing / read_failed 当前身份。
    assert states == [REMOTE_LINK_MATCHED, REMOTE_LINK_MATCHED]
    assert all(ln.present for ln in links)
    db.close()


def test_history_snapshot_traceable_not_current(tmp_path: Path) -> None:
    db, svc, _reader, adapter = _make_db(tmp_path)
    task_id, applied = _closed_loop(svc, adapter)
    adapter.remote = _remote(applied.cleaned_sha256, applied.cleaned_size)

    svc.reverify_remote_link(task_id, adapter=adapter)
    # 第二次重传后远端指纹变化，再核验为 mismatch；旧快照仍可追溯，不得被当作当前事实。
    adapter.remote = _remote(OTHER_SHA, applied.cleaned_size)
    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH

    links = svc.list_remote_links(task_id)
    assert [ln.snapshot_version for ln in links] == [1, 2]
    assert links[0].fingerprint == applied.cleaned_sha256  # 旧快照保留
    assert links[-1].link_state == REMOTE_LINK_MISMATCH    # 当前事实为最新行
    db.close()


# ------------------------------------------------------------ 反例


def test_remote_fingerprint_change_rejected(tmp_path: Path) -> None:
    db, svc, _reader, adapter = _make_db(tmp_path)
    task_id, applied = _closed_loop(svc, adapter)
    adapter.remote = _remote(
        OTHER_SHA, applied.cleaned_size, fingerprint=OTHER_SHA,
    )

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH

    links = svc.list_remote_links(task_id)
    assert len(links) == 1
    assert links[0].present is True
    assert links[0].link_state == REMOTE_LINK_MISMATCH
    assert links[0].fingerprint == OTHER_SHA
    db.close()


def test_remote_size_missing_rejected(tmp_path: Path) -> None:
    db, svc, _reader, adapter = _make_db(tmp_path)
    task_id, applied = _closed_loop(svc, adapter)
    adapter.remote = _remote(applied.cleaned_sha256, applied.cleaned_size, size=None)

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH

    links = svc.list_remote_links(task_id)
    assert links[0].link_state == REMOTE_LINK_MISMATCH
    assert links[0].size is None
    db.close()


def test_remote_size_mismatch_not_success(tmp_path: Path) -> None:
    db, svc, _reader, adapter = _make_db(tmp_path)
    task_id, applied = _closed_loop(svc, adapter)
    adapter.remote = _remote(applied.cleaned_sha256, applied.cleaned_size, size=applied.cleaned_size + 99)

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH
    assert svc.list_remote_links(task_id)[0].link_state == REMOTE_LINK_MISMATCH
    db.close()


def test_remote_missing_present_false(tmp_path: Path) -> None:
    db, svc, _reader, adapter = _make_db(tmp_path)
    task_id, _applied = _closed_loop(svc, adapter)
    adapter.remote = None  # 远端对象不存在

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISSING

    links = svc.list_remote_links(task_id)
    assert len(links) == 1
    link = links[0]
    assert link.present is False
    assert link.link_state == REMOTE_LINK_MISSING
    assert link.backend == "" and link.object_key == ""
    assert link.fingerprint == ""
    db.close()


def test_remote_read_exception_fail_closed(tmp_path: Path) -> None:
    db, svc, _reader, adapter = _make_db(tmp_path)
    task_id, _applied = _closed_loop(svc, adapter)
    adapter.raise_on_read = True

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_READ_FAILED

    links = svc.list_remote_links(task_id)
    assert len(links) == 1
    assert links[0].present is False
    assert links[0].link_state == REMOTE_LINK_READ_FAILED
    db.close()


def test_stale_local_version_id_not_reused(tmp_path: Path) -> None:
    db, svc, _reader, adapter = _make_db(tmp_path)
    task_id, applied = _closed_loop(svc, adapter)
    # 远端快照携带陈旧 / 错误的 local_version_id，不得沿用。
    adapter.remote = _remote(applied.cleaned_sha256, applied.cleaned_size, version_id="v2")

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH

    links = svc.list_remote_links(task_id)
    assert links[0].link_state == REMOTE_LINK_MISMATCH
    # 落库版本标识指向本地当前版本，而非远端带回的旧值。
    assert links[0].version_id == "v1"
    db.close()


def test_link_persist_failure_not_faked(tmp_path: Path) -> None:
    db, svc, _reader, adapter = _make_db(tmp_path)
    task_id, applied = _closed_loop(svc, adapter)
    adapter.remote = _remote(applied.cleaned_sha256, applied.cleaned_size)

    def _boom(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("persist link failed")

    # 落库环节失败：服务层不得回传 matched，异常向上传播，库内不残留成功快照。
    svc._record_link = _boom  # type: ignore[assignment]
    with pytest.raises(OSError):
        svc.reverify_remote_link(task_id, adapter=adapter)
    assert svc.list_remote_links(task_id) == []
    db.close()


def test_reverify_before_completed_blocked(tmp_path: Path) -> None:
    db, svc, reader, _adapter = _make_db(tmp_path)
    raw = BODY_A.encode("utf-8")
    sha = HashService.hash_bytes(raw)
    view = svc.enqueue(
        book_id="b1", file_id="f1", source_path=PATH,
        source_sha256=sha, source_size=len(raw), snapshot=_snap(sha, len(raw)),
    )
    # 未完成写回即做远端核验：fail-closed，不产生远端关联结论。
    adapter = MockRemoteAdapter()
    result = svc.reverify_remote_link(view.task_id, adapter=adapter)
    assert result.stage == "aborted"
    assert result.error_kind == "remote_link_not_ready"
    assert svc.list_remote_links(view.task_id) == []
    db.close()
