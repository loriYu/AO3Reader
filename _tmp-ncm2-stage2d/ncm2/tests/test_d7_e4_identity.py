"""D7 批次 E4：五级身份贯通隔离测试（按矩阵 07 原始口径，不重新发明层级）。

覆盖：五级完整贯通；必需字段缺失；文件↔版本指纹 / 大小冲突；指纹格式校验（ETag /
文件名不得冒充内容哈希）；副本 / 远端可选身份校验；版本推进冲突判定（同版 / 变化 /
不确定停止）；快照可重复（to_dict 往返后一致性仍成立）。
"""

from __future__ import annotations

from ncm2.core.hash_service import HashService
from ncm2.library.identity import (
    BookIdentity,
    CopyIdentity,
    FileIdentity,
    IdentitySnapshot,
    RemoteLinkIdentity,
    VersionIdentity,
    detect_conflict,
    verify_consistency,
)

SHA = HashService.hash_bytes(b"identity-body")
OTHER_SHA = HashService.hash_bytes(b"other-body")


def _snapshot(
    *,
    sha: str = SHA,
    size: int = 12,
    book_id: str = "b1",
    file_id: str = "f1",
    source_path: str = "/lib/a.txt",
    version_id: str = "v1",
    copy: object | None = None,
    remote: RemoteLinkIdentity | None = None,
) -> IdentitySnapshot:
    return IdentitySnapshot(
        book=BookIdentity(book_id=book_id, title_norm="书名", author_norm="作者", source_platform="ao3"),
        file=FileIdentity(file_id=file_id, source_path=source_path, sha256=sha, size=size),
        version=VersionIdentity(version_id=version_id, sha256=sha, size=size),
        copy=copy,  # type: ignore[arg-type]
        remote=remote or RemoteLinkIdentity(),
    )


# ------------------------------------------------------------ 正向贯通


def test_full_five_level_snapshot_consistent() -> None:
    copy = CopyIdentity(entry_id="arc-1", archive_path="/arc/a.zip", archive_sha256=SHA, size=12)
    remote = RemoteLinkIdentity(
        present=True, backend="cloudreve", key="novel/a.txt", fingerprint=SHA,
        fingerprint_algorithm="sha256", size=12, etag="etag-1",
        identity_confidence="high", local_version_id="v1", snapshot_version=1,
    )
    snap = _snapshot(copy=copy, remote=remote)
    ok, reasons = verify_consistency(snap)
    assert ok, reasons


def test_local_only_snapshot_without_remote_is_consistent() -> None:
    # 无远端身份：present=False 且字段留空，不伪造远端身份。
    snap = _snapshot()
    ok, reasons = verify_consistency(snap)
    assert ok, reasons
    assert snap.remote.present is False
    assert snap.remote.backend == "" and snap.remote.key == ""


# ------------------------------------------------------------ 必需字段缺失


def test_missing_book_id_rejected() -> None:
    snap = _snapshot(book_id="")
    ok, reasons = verify_consistency(snap)
    assert not ok and any("book_id" in r for r in reasons)


def test_missing_file_id_rejected() -> None:
    snap = _snapshot(file_id="")
    ok, reasons = verify_consistency(snap)
    assert not ok and any("file_id" in r for r in reasons)


def test_missing_source_path_rejected() -> None:
    snap = _snapshot(source_path="")
    ok, reasons = verify_consistency(snap)
    assert not ok and any("来源路径" in r for r in reasons)


def test_missing_version_id_rejected() -> None:
    snap = _snapshot(version_id="")
    ok, reasons = verify_consistency(snap)
    assert not ok and any("version_id" in r for r in reasons)


# ------------------------------------------------------------ 指纹 / 大小冲突


def test_file_version_fingerprint_mismatch_rejected() -> None:
    snap = IdentitySnapshot(
        book=BookIdentity(book_id="b1"),
        file=FileIdentity(file_id="f1", source_path="/lib/a.txt", sha256=SHA, size=12),
        version=VersionIdentity(version_id="v1", sha256=OTHER_SHA, size=12),
    )
    ok, reasons = verify_consistency(snap)
    assert not ok and any("指纹" in r for r in reasons)


def test_file_version_size_mismatch_rejected() -> None:
    snap = IdentitySnapshot(
        book=BookIdentity(book_id="b1"),
        file=FileIdentity(file_id="f1", source_path="/lib/a.txt", sha256=SHA, size=12),
        version=VersionIdentity(version_id="v1", sha256=SHA, size=99),
    )
    ok, reasons = verify_consistency(snap)
    assert not ok and any("大小" in r for r in reasons)


def test_etag_cannot_masquerade_as_content_hash() -> None:
    # ETag 不是合法 SHA-256，不得被当作内容哈希。
    snap = _snapshot(sha="etag-abc123")
    ok, reasons = verify_consistency(snap)
    assert not ok and any("SHA-256" in r for r in reasons)


# ------------------------------------------------------------ 副本 / 远端


def test_copy_missing_entry_id_rejected() -> None:
    copy = CopyIdentity(entry_id="", archive_path="/arc/a.zip", archive_sha256=SHA, size=12)
    snap = _snapshot(copy=copy)
    ok, reasons = verify_consistency(snap)
    assert not ok and any("entry_id" in r for r in reasons)


def test_copy_archive_fingerprint_invalid_rejected() -> None:
    copy = CopyIdentity(entry_id="arc-1", archive_path="/arc/a.zip", archive_sha256="not-a-hash")
    snap = _snapshot(copy=copy)
    ok, reasons = verify_consistency(snap)
    assert not ok and any("副本归档指纹" in r for r in reasons)


def test_remote_present_missing_backend_or_key_rejected() -> None:
    remote = RemoteLinkIdentity(present=True, backend="", key="", fingerprint=SHA,
                                fingerprint_algorithm="sha256", size=12)
    snap = _snapshot(remote=remote)
    ok, reasons = verify_consistency(snap)
    assert not ok and any("后端" in r for r in reasons)


def test_remote_fingerprint_marked_sha256_but_invalid_rejected() -> None:
    remote = RemoteLinkIdentity(present=True, backend="cloudreve", key="k",
                                fingerprint="etag-zz", fingerprint_algorithm="sha256", size=12)
    snap = _snapshot(remote=remote)
    ok, reasons = verify_consistency(snap)
    assert not ok and any("远端指纹" in r for r in reasons)


# ------------------------------------------------------------ 冲突判定


def test_conflict_same_content_not_conflict() -> None:
    current = VersionIdentity(version_id="v1", sha256=SHA, size=12)
    candidate = VersionIdentity(version_id="v2", sha256=SHA, size=12)
    conflict, reason = detect_conflict(current_version=current, candidate=candidate)
    assert not conflict and "同内容" in reason


def test_conflict_content_change_should_new_version() -> None:
    current = VersionIdentity(version_id="v1", sha256=SHA, size=12)
    candidate = VersionIdentity(version_id="v2", sha256=OTHER_SHA, size=13)
    conflict, reason = detect_conflict(current_version=current, candidate=candidate)
    assert not conflict and "新版本" in reason


def test_conflict_uncertain_candidate_stops() -> None:
    candidate = VersionIdentity(version_id="v2", sha256=OTHER_SHA, size=13,
                                relation="uncertain")
    conflict, reason = detect_conflict(current_version=None, candidate=candidate)
    assert conflict and "不确定" in reason


def test_no_current_version_first_registration() -> None:
    candidate = VersionIdentity(version_id="v1", sha256=SHA, size=12)
    conflict, reason = detect_conflict(current_version=None, candidate=candidate)
    assert not conflict and "首次登记" in reason


# ------------------------------------------------------------ 可重复


def test_snapshot_roundtrip_to_dict_reverifies() -> None:
    snap = _snapshot()
    data = snap.to_dict()
    restored = IdentitySnapshot(
        book=BookIdentity(**data["book"]),
        file=FileIdentity(**data["file"]),
        version=VersionIdentity(**data["version"]),
        remote=RemoteLinkIdentity(**data["remote"]),
    )
    ok, reasons = verify_consistency(restored)
    assert ok, reasons
