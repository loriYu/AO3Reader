"""D7-IN-2 压缩包安全受理与解压隔离测试。

覆盖：合法 ZIP 解压入库、嵌套目录 / sidecar 配对、跨包重复幂等；路径穿越 / 绝对路径 /
软链 / 加密 / 嵌套归档 / 条目数 / 单文件大小 / 总大小 / 压缩比限额；损坏归档失败留痕；
RAR / 7z / tar / gz 依赖边界；任务临时目录清理；被拒条目不落库；低可信产物仍待复核。

隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与真实云盘。
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.ingest import (
    STATE_DUPLICATE,
    STATE_FAILED,
    STATE_INGESTED,
    STATE_SKIPPED,
    STATE_UNRELIABLE,
    STATE_UNSUPPORTED,
    IngestService,
)
from ncm2.library.ingest.archive import (
    ExtractLimits,
    extract_zip,
    rar_backend_available,
    rar_unsupported_reason,
    resolve_member_target,
)
from ncm2.library.ingest.archive.safety import validate_member_name
from ncm2.library.orm import BookFileRow, BookRow
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext
from ncm2.tasks import TaskRepository, TaskScheduler


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _body(tail: str = "") -> str:
    return "正文段落内容，铺陈情节与人物对话。" * 30 + tail


def _count(db: Database, model: type) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


def _make_zip(zip_path: Path, members: dict[str, bytes], *, symlink: bool = False,
              encrypted: bool = False) -> None:
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            info = zipfile.ZipInfo(name)
            if symlink:
                info.external_attr = (0o120000 << 16)
            if encrypted:
                info.flag_bits |= 0x1
            zf.writestr(info, data)


@pytest.fixture()
def env(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    entry = ProtectedOperationEntry(guard, hs, issuer, ctx, paths.temp, database=db, isolated_test=True)
    svc = IngestService(db, guard, paths, hash_service=hs)
    repo = TaskRepository(db)
    scheduler = TaskScheduler(repo, entry=entry)
    yield db, svc, repo, scheduler, paths
    scheduler.stop()
    db.close()


# ---- 合法 ZIP：解压入库 ----

def test_zip_normal_txt_imported(env):
    db, svc, _, _, paths = env
    members = {"林晚照-河上月色.txt": _body("全文完").encode("utf-8")}
    archive = paths.library / "合集.zip"
    _make_zip(archive, members)

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 1
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1
    row = next(it for it in report.items if it.state == STATE_INGESTED)
    assert row.source_path == "合集.zip::林晚照-河上月色.txt"
    assert row.original_name == "林晚照-河上月色.txt"


def test_zip_nested_directory_imported(env):
    db, svc, _, _, paths = env
    members = {"第一辑/沈既明-北岸来信.txt": _body("全文完").encode("utf-8")}
    _make_zip(paths.library / "嵌套.zip", members)

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 1
    assert _count(db, BookRow) == 1
    row = next(it for it in report.items if it.state == STATE_INGESTED)
    assert row.source_path == "嵌套.zip::第一辑/沈既明-北岸来信.txt"


def test_zip_two_txt_both_imported(env):
    db, svc, _, _, paths = env
    members = {
        "甲-一本.txt": _body("全文完").encode("utf-8"),
        "乙-二本.txt": _body("另一本内容不同。" * 30).encode("utf-8"),
    }
    _make_zip(paths.library / "两本.zip", members)

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 2
    assert _count(db, BookRow) == 2
    assert _count(db, BookFileRow) == 2


def test_zip_sidecar_json_paired_inside(env):
    db, svc, _, _, paths = env
    sidecar = {"title": "河上月色（修订版）", "author": "林晚照", "completion": "已完结"}
    members = {
        "林晚照-河上月色.txt": _body().encode("utf-8"),
        "林晚照-河上月色.json": json.dumps(sidecar, ensure_ascii=False).encode("utf-8"),
    }
    _make_zip(paths.library / "配对.zip", members)

    report = svc.import_paths([str(paths.library)])
    row = next(it for it in report.items if it.state == STATE_INGESTED)
    assert row.title == "河上月色（修订版）"
    assert row.completion == "已完结"


# ---- 重复 / 幂等 ----

def test_zip_reimport_is_idempotent(env):
    db, svc, _, _, paths = env
    members = {"甲-先成.txt": _body("全文完").encode("utf-8")}
    _make_zip(paths.library / "合集.zip", members)

    first = svc.import_paths([str(paths.library)])
    assert first.ingested == 1
    books_a = _count(db, BookRow)

    second = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == books_a
    assert any(it.state in (STATE_SKIPPED, STATE_DUPLICATE) for it in second.items)


def test_same_content_two_packages_duplicate(env):
    db, svc, _, _, paths = env
    content = _body("全文完").encode("utf-8")
    _make_zip(paths.library / "a.zip", {"甲-一本.txt": content})
    svc.import_paths([str(paths.library)])

    _make_zip(paths.library / "b.zip", {"副本-另一名.txt": content})
    report = svc.import_paths([str(paths.library)])
    assert report.duplicate == 1
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 2


# ---- 安全拒绝 ----

def test_zip_traversal_member_rejected(env, tmp_path: Path):
    db, svc, _, _, paths = env
    members = {"../../evil.txt": b"evil"}
    _make_zip(paths.library / "穿越.zip", members)

    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0
    rej = next(it for it in report.items if it.state == STATE_UNSUPPORTED)
    assert "穿越" in rej.reason or ".." in rej.reason
    # 逃逸目标不得落在 Library 或临时目录之外。
    assert not (tmp_path / "evil.txt").exists()


def test_zip_absolute_member_rejected(env):
    db, svc, _, _, paths = env
    members = {"/etc/evil.txt": b"evil"}
    _make_zip(paths.library / "绝对.zip", members)

    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    rej = next(it for it in report.items if it.state == STATE_UNSUPPORTED)
    assert "绝对路径" in rej.reason


def test_zip_symlink_member_rejected(env):
    db, svc, _, _, paths = env
    members = {"link.txt": b"target"}
    _make_zip(paths.library / "软链.zip", members, symlink=True)

    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    rej = next(it for it in report.items if it.state == STATE_UNSUPPORTED)
    assert "符号链接" in rej.reason


def test_encrypted_member_flag_detected():
    # 标准库 writestr 会重置加密标记，无法在内存构造真实加密 ZIP；
    # 此处以桩对象验证加密位判定逻辑（service 层对真实加密包按 skipped 处理）。
    from ncm2.library.ingest.archive.safety import is_encrypted_member, is_symlink_member

    class Stub:
        flag_bits = 0x1
        external_attr = 0

    assert is_encrypted_member(Stub()) is True

    class LinkStub:
        flag_bits = 0
        external_attr = (0o120000 << 16)

    assert is_symlink_member(LinkStub()) is True


def test_zip_nested_archive_not_recursed(env):
    db, svc, _, _, paths = env
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as inner:
        inner.writestr("内层.txt", _body("全文完"))
    members = {"外层.zip": buf.getvalue()}
    _make_zip(paths.library / "嵌套归档.zip", members)

    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    rej = next(it for it in report.items if it.state == STATE_UNSUPPORTED)
    assert "一层" in rej.reason or "二次解压" in rej.reason


def test_zip_entry_count_limit_aborts(env):
    db, svc, _, _, paths = env
    svc = IngestService(db, PathGuard([paths.library, paths.archive, paths.temp]), paths,
                        hash_service=HashService(),
                        limits=ExtractLimits(max_entries=1))
    members = {
        "甲-一本.txt": _body("全文完").encode("utf-8"),
        "乙-二本.txt": _body("另一本。" * 30).encode("utf-8"),
    }
    _make_zip(paths.library / "超限条目.zip", members)

    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    assert any(it.state == STATE_FAILED and "条目数" in it.reason for it in report.items)


def test_zip_entry_size_limit_skipped(env):
    big = b"x" * (ExtractLimits().max_entry_bytes + 1024)
    db, svc, _, _, paths = env
    small = _body("全文完").encode("utf-8")
    members = {"超大.txt": big, "正常.txt": small}
    _make_zip(paths.library / "大小.zip", members)

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 1
    assert _count(db, BookRow) == 1
    rej = next(it for it in report.items if it.state == STATE_UNSUPPORTED)
    assert "单文件大小" in rej.reason


def test_zip_total_size_limit_aborts(env):
    db, _, _, _, paths = env
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    svc = IngestService(db, guard, paths, hash_service=HashService(),
                        limits=ExtractLimits(max_total_bytes=64))
    members = {"甲-一本.txt": _body("全文完").encode("utf-8")}
    _make_zip(paths.library / "总量.zip", members)

    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    assert any(it.state == STATE_FAILED and "总大小" in it.reason for it in report.items)


def test_corrupt_zip_failed_no_rows(env):
    db, svc, _, _, paths = env
    (paths.library / "坏包.zip").write_bytes(b"not a zip at all" * 20)

    report = svc.import_paths([str(paths.library)])
    assert report.failed == 1
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0


def test_regexp_and_other_formats_unsupported_boundary(env):
    db, svc, _, _, paths = env
    (paths.library / "读物.rar").write_bytes(b"rar-fake")
    (paths.library / "包.7z").write_bytes(b"7z-fake")
    (paths.library / "包.tar").write_bytes(b"tar-fake")
    (paths.library / "包.gz").write_bytes(b"gz-fake")

    report = svc.import_paths([str(paths.library)])
    assert report.unsupported == 4
    assert _count(db, BookRow) == 0
    rar_item = next(it for it in report.items if it.source_path.endswith(".rar"))
    assert rar_item.state == STATE_UNSUPPORTED
    # 依赖边界显式留痕：不假装支持 RAR。
    assert rar_backend_available() is False
    assert "rarfile" in rar_unsupported_reason() or "unrar" in rar_unsupported_reason()


# ---- 临时目录隔离与清理 ----

def test_temp_dir_cleaned_after_success(env):
    db, svc, _, _, paths = env
    members = {"甲-一本.txt": _body("全文完").encode("utf-8")}
    _make_zip(paths.library / "合集.zip", members)
    svc.import_paths([str(paths.library)])

    extract_root = paths.temp / "ingest-extract"
    if extract_root.exists():
        assert not any(extract_root.iterdir())


def test_temp_dir_cleaned_after_failure(env):
    db, svc, _, _, paths = env
    (paths.library / "坏包.zip").write_bytes(b"bad")
    svc.import_paths([str(paths.library)])

    extract_root = paths.temp / "ingest-extract"
    if extract_root.exists():
        assert not any(extract_root.iterdir())


def test_rejected_members_produce_no_rows(env):
    db, svc, _, _, paths = env
    members = {
        "../../evil.txt": b"evil",
        "/etc/abs.txt": b"abs",
        "a\\b.txt": b"backslash",
    }
    _make_zip(paths.library / "混合.zip", members)
    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0
    assert all(it.state != STATE_INGESTED for it in report.items)


# ---- 编码可信度沿用既有门槛 ----

def test_zip_low_reliable_marked_unreliable(env):
    db, svc, _, _, paths = env
    # 合法 UTF-8 字节序列，但含大量 NUL，可读性不达门槛 → 待复核，不入库。
    data = ("正文段落内容。" * 20).encode("utf-8") + b"\x00" * 4000
    _make_zip(paths.library / "低可信.zip", {"甲-存疑.txt": data})

    report = svc.import_paths([str(paths.library)])
    assert report.unreliable == 1
    assert _count(db, BookRow) == 0
    item = next(it for it in report.items if it.state == STATE_UNRELIABLE)
    assert item.needs_confirm is True
    assert item.sha256 and item.size > 0
    assert item.source_path == "低可信.zip::甲-存疑.txt"


# ---- extractor / safety 单元级限额与边界 ----

def test_safety_rejects_traversal_absolute_illegal(tmp_path: Path):
    dest = tmp_path / "out"
    dest.mkdir()
    assert validate_member_name("a/b.txt")[0] == "a/b.txt"
    assert validate_member_name("../evil.txt")[0] is None
    assert validate_member_name("/etc/evil.txt")[0] is None
    assert validate_member_name("a<b.txt")[0] is None
    assert resolve_member_target("a/../../evil.txt", dest)[0] is None


def test_extractor_high_ratio_skipped(tmp_path: Path):
    import os
    dest = tmp_path / "out"
    dest.mkdir()
    archive = tmp_path / "ratio.zip"
    # 真随机不可压缩数据：压缩比≈1，不触发高压缩比门槛。
    plain = os.urandom(1600)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("正常.txt", plain)
    result = extract_zip(archive, dest, ExtractLimits(max_ratio=2.0))
    assert len(result.extracted) == 1

    # 高压缩比条目：重复字符 DEFLATE 后体积极小，压缩比极高，应被门槛跳过。
    big = b"z" * 200_000
    archive2 = tmp_path / "ratio2.zip"
    with zipfile.ZipFile(archive2, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("膨胀.txt", big)
    result2 = extract_zip(archive2, dest, ExtractLimits(max_ratio=2.0))
    assert len(result2.extracted) == 0
    assert "压缩比" in result2.skipped[0][1]
