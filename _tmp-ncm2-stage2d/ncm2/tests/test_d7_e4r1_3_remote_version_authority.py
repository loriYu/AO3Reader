"""D7 批次 E4-R1.3：本地当前版本权威重读 + 远端指纹 / 版本 ID 强校验（隔离库 + Mock）。

R1.2 独立复核指出三处缺口：
1. 本地当前版本曾从入队快照读取，核验时未重读权威版本表；
2. 远端指纹允许为空、算法未强制 sha256；
3. 远端 local_version_id 缺失时默认回退本地版本 ID，属伪造远端确认。

本文件覆盖任务书二全部反例；断言以数据库实际持久化的快照与状态为准，不只检查
内存返回值。边界：仅 Mock Adapter、隔离数据库、临时目录；不连小蓝云盘 / 缤纷云 /
小蓝 S4；不用真实凭据；Mock 结果不等于真实云端验证。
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
from sqlalchemy import select  # noqa: E402
from ncm2.library.orm import (  # noqa: E402
    REL_CHANGED,
    REL_INITIAL,
    REMOTE_LINK_MATCHED,
    REMOTE_LINK_MISMATCH,
    VERSION_STATUS_CURRENT,
    VERSION_STATUS_HISTORICAL,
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
        self.stored: dict[str, bytes] = {}
        self.remote: Optional[dict[str, Any]] = None

    def write_cleaned(self, *, source_path: str, cleaned_text: str,
                      sha256: str, size: int) -> str:
        self.stored[source_path] = cleaned_text.encode("utf-8")
        return f"mock://{source_path}"

    def read_back(self, source_path: str) -> Optional[bytes]:
        return self.stored.get(source_path)

    def read_remote_object(self, source_path: str) -> Optional[dict[str, Any]]:
        return self.remote


def _snap(sha: str, size: int) -> IdentitySnapshot:
    return IdentitySnapshot(
        book=BookIdentity(book_id="b1"),
        file=FileIdentity(file_id="f1", source_path=PATH, sha256=sha, size=size),
        version=VersionIdentity(version_id="v1", sha256=sha, size=size),
    )


def _seed_current(db: Database, *, version_id: str, sha: str, size: int,
                  book_id: str = "b1", status: str = VERSION_STATUS_CURRENT) -> None:
    """播种本地权威当前版本行；核验时由服务层重读本表，不读入队快照。"""
    with db.session() as s:
        s.add(BookRow(book_id=book_id))
        s.add(BookVersionRow(
            version_id=version_id, book_id=book_id, source_path=PATH,
            sha256=sha, size=size, status=status, relation=REL_INITIAL,
            basis="R1.3 隔离夹具", parent_version_id="", original_name="",
        ))


def _remote(cleaned_sha: str, cleaned_size: int) -> dict[str, Any]:
    """合法完整远端身份 dict；反例在返回后删键 / 置空字段。"""
    return {
        "backend": "cloudreve",
        "key": "novel/a.txt",
        "fingerprint": cleaned_sha,
        "fingerprint_algorithm": "sha256",
        "size": cleaned_size,
        "etag": "etag-1",
        "identity_confidence": "high",
        "local_version_id": "v1",
    }


def _closed_loop(svc: CleanService, adapter: MockRemoteAdapter) -> tuple[str, Any, str, int]:
    raw = BODY_A.encode("utf-8")
    source_sha = HashService.hash_bytes(raw)
    source_size = len(raw)
    view = svc.enqueue(
        book_id="b1", file_id="f1", source_path=PATH,
        source_sha256=source_sha, source_size=source_size,
        snapshot=_snap(source_sha, source_size),
    )
    view = svc.preview(view.task_id)
    view = svc.apply(view.task_id, adapter=adapter)
    return view.task_id, view, source_sha, source_size


def _make_db(tmp_path: Path) -> tuple[Database, CleanService, MockRemoteAdapter]:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    reader = MemReader({PATH: BODY_A.encode("utf-8")})
    svc = CleanService(db, reader=reader)
    adapter = MockRemoteAdapter()
    return db, svc, adapter


def _latest(svc: CleanService, task_id: str) -> Any:
    links = svc.list_remote_links(task_id)
    assert links, "库内应已持久化一条远端关联快照"
    return links[-1]


# ------------------------------------------------------------ 反例


def test_local_version_changed_after_enqueue_rejected(tmp_path: Path) -> None:
    db, svc, adapter = _make_db(tmp_path)
    task_id, applied, source_sha, source_size = _closed_loop(svc, adapter)
    # 先播种原始版本 v1（current），与任务入队原始身份一致。
    _seed_current(db, version_id="v1", sha=source_sha, size=source_size)

    # 版本推进：v1 转非 current（historical），v2 成为唯一一条 current；
    # v2 内容指纹 / 大小均不同于原任务原始身份。库内不得留下 v1、v2 同时 current。
    with db.session() as s:
        v1 = s.scalars(
            select(BookVersionRow).where(BookVersionRow.version_id == "v1")
        ).first()
        v1.status = VERSION_STATUS_HISTORICAL
        s.add(BookVersionRow(
            version_id="v2", book_id="b1", source_path=PATH,
            sha256=OTHER_SHA, size=source_size + 7, status=VERSION_STATUS_CURRENT,
            relation=REL_CHANGED, basis="R1.3.1 版本推进夹具",
            parent_version_id="v1", original_name="",
        ))

    # 远端声明当前版本为 v2（避免仅因远端版本 ID 不匹配被拒）；指纹仍指向旧任务清洗产物。
    adapter.remote = _remote(applied.cleaned_sha256, applied.cleaned_size)
    adapter.remote["local_version_id"] = "v2"

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH
    latest = _latest(svc, task_id)
    assert latest.link_state == REMOTE_LINK_MISMATCH
    assert latest.present is True
    # 库内只有一条 current（v2），v1 已转 historical；不得产生 matched 快照。
    with db.session() as s:
        currents = s.scalars(
            select(BookVersionRow).where(BookVersionRow.status == VERSION_STATUS_CURRENT)
        ).all()
        assert len(currents) == 1 and currents[0].version_id == "v2"
    db.close()


def test_no_current_version_fail_closed(tmp_path: Path) -> None:
    db, svc, adapter = _make_db(tmp_path)
    task_id, applied, _source_sha, _source_size = _closed_loop(svc, adapter)
    # 不播种任何当前版本行：本地当前版本身份不可信，必须 fail-closed，不得 matched。
    adapter.remote = _remote(applied.cleaned_sha256, applied.cleaned_size)

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH
    latest = _latest(svc, task_id)
    assert latest.link_state == REMOTE_LINK_MISMATCH
    assert latest.version_id == ""
    db.close()


def test_remote_fingerprint_missing_rejected(tmp_path: Path) -> None:
    db, svc, adapter = _make_db(tmp_path)
    task_id, applied, source_sha, source_size = _closed_loop(svc, adapter)
    _seed_current(db, version_id="v1", sha=source_sha, size=source_size)
    remote = _remote(applied.cleaned_sha256, applied.cleaned_size)
    del remote["fingerprint"]  # 缺键
    adapter.remote = remote

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH
    assert _latest(svc, task_id).link_state == REMOTE_LINK_MISMATCH
    db.close()


def test_remote_fingerprint_blank_rejected(tmp_path: Path) -> None:
    db, svc, adapter = _make_db(tmp_path)
    task_id, applied, source_sha, source_size = _closed_loop(svc, adapter)
    _seed_current(db, version_id="v1", sha=source_sha, size=source_size)
    remote = _remote(applied.cleaned_sha256, applied.cleaned_size)
    remote["fingerprint"] = ""
    adapter.remote = remote

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH
    assert _latest(svc, task_id).link_state == REMOTE_LINK_MISMATCH
    db.close()


def test_remote_fingerprint_invalid_rejected(tmp_path: Path) -> None:
    db, svc, adapter = _make_db(tmp_path)
    task_id, applied, source_sha, source_size = _closed_loop(svc, adapter)
    _seed_current(db, version_id="v1", sha=source_sha, size=source_size)
    remote = _remote(applied.cleaned_sha256, applied.cleaned_size)
    remote["fingerprint"] = "not-a-sha256"
    adapter.remote = remote

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH
    assert _latest(svc, task_id).link_state == REMOTE_LINK_MISMATCH
    db.close()


def test_remote_algorithm_missing_rejected(tmp_path: Path) -> None:
    db, svc, adapter = _make_db(tmp_path)
    task_id, applied, source_sha, source_size = _closed_loop(svc, adapter)
    _seed_current(db, version_id="v1", sha=source_sha, size=source_size)
    remote = _remote(applied.cleaned_sha256, applied.cleaned_size)
    del remote["fingerprint_algorithm"]  # 算法缺键
    adapter.remote = remote

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH
    assert _latest(svc, task_id).link_state == REMOTE_LINK_MISMATCH
    db.close()


def test_remote_algorithm_unsupported_rejected(tmp_path: Path) -> None:
    db, svc, adapter = _make_db(tmp_path)
    task_id, applied, source_sha, source_size = _closed_loop(svc, adapter)
    _seed_current(db, version_id="v1", sha=source_sha, size=source_size)
    remote = _remote(applied.cleaned_sha256, applied.cleaned_size)
    remote["fingerprint_algorithm"] = "md5"  # 不支持的算法
    adapter.remote = remote

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH
    assert _latest(svc, task_id).link_state == REMOTE_LINK_MISMATCH
    db.close()


def test_remote_version_id_missing_rejected(tmp_path: Path) -> None:
    db, svc, adapter = _make_db(tmp_path)
    task_id, applied, source_sha, source_size = _closed_loop(svc, adapter)
    _seed_current(db, version_id="v1", sha=source_sha, size=source_size)
    remote = _remote(applied.cleaned_sha256, applied.cleaned_size)
    del remote["local_version_id"]  # 远端未提供版本 ID
    adapter.remote = remote

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH
    latest = _latest(svc, task_id)
    assert latest.link_state == REMOTE_LINK_MISMATCH
    # 不得把本地版本 ID 复制成远端确认。
    assert latest.version_id == "v1"
    db.close()


def test_remote_version_id_blank_rejected(tmp_path: Path) -> None:
    db, svc, adapter = _make_db(tmp_path)
    task_id, applied, source_sha, source_size = _closed_loop(svc, adapter)
    _seed_current(db, version_id="v1", sha=source_sha, size=source_size)
    remote = _remote(applied.cleaned_sha256, applied.cleaned_size)
    remote["local_version_id"] = ""
    adapter.remote = remote

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH
    assert _latest(svc, task_id).link_state == REMOTE_LINK_MISMATCH
    db.close()


def test_multiple_current_versions_fail_closed(tmp_path: Path) -> None:
    db, svc, adapter = _make_db(tmp_path)
    task_id, applied, source_sha, source_size = _closed_loop(svc, adapter)
    # 两条 current 无法唯一判定当前版本：fail-closed，不得 matched。
    _seed_current(db, version_id="v1", sha=source_sha, size=source_size)
    with db.session() as s:
        s.add(BookVersionRow(
            version_id="v2", book_id="b1", source_path=PATH,
            sha256=OTHER_SHA, size=source_size, status=VERSION_STATUS_CURRENT,
            relation=REL_INITIAL, basis="R1.3 多候选夹具",
            parent_version_id="", original_name="",
        ))
    adapter.remote = _remote(applied.cleaned_sha256, applied.cleaned_size)

    view = svc.reverify_remote_link(task_id, adapter=adapter)
    assert view.remote_link_state == REMOTE_LINK_MISMATCH
    assert _latest(svc, task_id).link_state == REMOTE_LINK_MISMATCH
    db.close()


# ------------------------------------------------------------ 正向


def test_fully_valid_remote_matched(tmp_path: Path) -> None:
    db, svc, adapter = _make_db(tmp_path)
    task_id, applied, source_sha, source_size = _closed_loop(svc, adapter)
    _seed_current(db, version_id="v1", sha=source_sha, size=source_size)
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
    assert link.version_id == "v1"
    assert link.captured_at is not None
    db.close()
