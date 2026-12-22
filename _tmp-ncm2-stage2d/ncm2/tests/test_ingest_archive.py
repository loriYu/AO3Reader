"""D7-IN-2 压缩包安全受理与解压隔离测试。

覆盖：合法 ZIP 解压入库、嵌套目录 / sidecar 配对、跨包重复幂等；路径穿越 / 绝对路径 /
软链 / 加密 / 嵌套归档 / 条目数 / 单文件大小 / 总大小 / 压缩比限额；损坏归档失败留痕；
RAR / 7z / tar / gz 依赖边界；任务临时目录清理；被拒条目不落库；低可信产物仍待复核。

隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与真实云盘。
"""

from __future__ import annotations

import io
import json
import struct
import zipfile
import zlib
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
from ncm2.library.ingest import service as ingest_service
from ncm2.library.ingest.archive import (
    ExtractLimits,
    extract_zip,
    rar_backend_available,
    rar_unsupported_reason,
    resolve_member_target,
)
from ncm2.library.ingest.archive.safety import validate_member_name
from ncm2.library.ingest.archive.zip_extractor import ArchiveError, _EntryLimit, _remove_partial, _stream_extract
from ncm2.library.orm import BookFileRow, BookRow
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext
from ncm2.tasks import TaskRepository, TaskScheduler


def _manual_zip(
    name: str, data: bytes, compress_type: int = 0,
    crc_override: int | None = None, usize_override: int | None = None,
) -> bytes:
    """构造单条目手工 ZIP 字节（用于 CRC 不符 / 不支持算法等标准库无法写出的样本）。"""
    nb = name.encode()
    crc = crc_override if crc_override is not None else (zlib.crc32(data) & 0xFFFFFFFF)
    usize = usize_override if usize_override is not None else len(data)
    comp = data
    lh = struct.pack("<IHHHHHIIIHH", 0x04034b50, 20, 0, compress_type, 0, 0,
                     crc, len(comp), usize, len(nb), 0) + nb + comp
    cd = struct.pack("<IHHHHHHIIIHHHHHII", 0x02014b50, 20, 20, 0, compress_type, 0, 0,
                     crc, len(comp), usize, len(nb), 0, 0, 0, 0, 0, 0) + nb
    eocd = struct.pack("<IHHHHIIH", 0x06054b50, 0, 0, 1, 1, len(cd), len(lh), 0)
    return lh + cd + eocd


def _manual_zip_multi(members: dict[str, bytes], *, compress_type: int = 0) -> bytes:
    """构造多条目手工 ZIP 字节；条目名原样写入本地头与中央目录，不经标准库分隔符规范化。

    用于需要在文件名中真实保留反斜杠（``\\``）等 ``writestr`` 会规范化的样本；
    Linux / Windows 共用同一份原始字节，保证两侧夹具一致。
    """
    locals_: list[bytes] = []
    centrals: list[bytes] = []
    entries: list[tuple[bytes, bytes, int, int, int]] = []
    for name, data in members.items():
        nb = name.encode()
        crc = zlib.crc32(data) & 0xFFFFFFFF
        entries.append((nb, data, crc, len(data), len(data)))
    offset = 0
    for nb, comp, crc, usize, csize in entries:
        lh = struct.pack("<IHHHHHIIIHH", 0x04034b50, 20, 0, compress_type, 0, 0,
                         crc, csize, usize, len(nb), 0) + nb + comp
        locals_.append(lh)
        cd = struct.pack("<IHHHHHHIIIHHHHHII", 0x02014b50, 20, 20, 0, compress_type, 0, 0,
                         crc, csize, usize, len(nb), 0, 0, 0, 0, 0, offset) + nb
        centrals.append(cd)
        offset += len(lh)
    cd_bytes = b"".join(centrals)
    eocd = struct.pack("<IHHHHIIH", 0x06054b50, 0, 0, len(entries), len(entries),
                       len(cd_bytes), offset, 0)
    return b"".join(locals_) + cd_bytes + eocd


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
    assert "单文件上限" in rej.reason


def test_zip_total_size_limit_aborts(env):
    db, _, _, _, paths = env
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    svc = IngestService(db, guard, paths, hash_service=HashService(),
                        limits=ExtractLimits(max_total_bytes=64))
    members = {"甲-一本.txt": _body("全文完").encode("utf-8")}
    _make_zip(paths.library / "总量.zip", members)

    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    assert any(it.state == STATE_FAILED and "总量" in it.reason for it in report.items)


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
    # 手工构造原始 ZIP 字节：条目名（含反斜杠）在本地头与中央目录原样保留，
    # 不经 zipfile writestr 的分隔符规范化；Linux / Windows 共用同一份字节。
    (paths.library / "混合.zip").write_bytes(_manual_zip_multi(members))
    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0
    assert all(it.state != STATE_INGESTED for it in report.items)
    # 三类拒绝分别留痕：父目录穿越 / 绝对路径 / 反斜杠。
    reasons = [it.reason for it in report.items]
    assert any("父目录穿越" in r for r in reasons)
    assert any("绝对路径" in r for r in reasons)
    assert any("反斜杠" in r for r in reasons)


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
    assert validate_member_name("a\\b.txt")[0] is None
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


# ---- R1 补修：实际解压字节硬限制（分块累计，不一次性载入） ----

def test_stream_actual_entry_limit_aborts(tmp_path: Path):
    """真实 DEFLATE 条目流式逐块累计；实际输出超单文件上限即抛 _EntryLimit。

    句柄打开期间不删除目标文件（Windows 占用会 PermissionError）；半成品由调用方在
    句柄关闭后统一删除。
    """
    data = ("正文段落内容。" * 300).encode("utf-8")
    archive = tmp_path / "entry.zip"
    dest = tmp_path / "out"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("甲.txt", data)

    with zipfile.ZipFile(archive) as zf:
        info = zf.infolist()[0]
        target = dest / "甲.txt"
        with pytest.raises(_EntryLimit):
            _stream_extract(zf, info, target,
                            ExtractLimits(max_entry_bytes=64), 0)
        # _stream_extract 内部未删除；句柄随 with 退出关闭后由调用方清理。
        assert target.exists()


def test_stream_actual_total_limit_aborts(tmp_path: Path):
    """整包实际累计超限：传入接近上限的 running_total，当前条目实际输出触发整包限额。"""
    data = ("正文段落内容。" * 300).encode("utf-8")
    archive = tmp_path / "total.zip"
    dest = tmp_path / "out"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("甲.txt", data)

    limits = ExtractLimits(max_total_bytes=256)
    with zipfile.ZipFile(archive) as zf:
        info = zf.infolist()[0]
        target = dest / "甲.txt"
        with pytest.raises(_EntryLimit):
            _stream_extract(zf, info, target, limits, limits.max_total_bytes - 10)
        # 句柄打开期间未删除，半成品留待调用方关闭句柄后清理。
        assert target.exists()


def test_over_limit_package_no_rows_and_temp_cleanup(env):
    """超限整包不产生 BookRow / BookFileRow，临时目录无半成品残留。"""
    db, _, _, _, paths = env
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    svc = IngestService(db, guard, paths, hash_service=HashService(),
                        limits=ExtractLimits(max_entry_bytes=128, max_total_bytes=256))
    data = ("正文段落内容。" * 200).encode("utf-8")
    _make_zip(paths.library / "超限.zip", {"甲-一本.txt": data})

    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0
    extract_root = paths.temp / "ingest-extract"
    leftovers = list(extract_root.rglob("*")) if extract_root.exists() else []
    assert leftovers == []
    assert any(it.state in (STATE_FAILED, STATE_UNSUPPORTED) for it in report.items)


# ---- R4 补修：超限半成品清理跨平台语义（句柄关闭后由调用方删除） ----

def test_remove_partial_swallows_delete_failure(monkeypatch, tmp_path: Path):
    """删除失败（模拟 Windows 占用 PermissionError）不得向上抛、不得覆盖上层归类。"""
    target = tmp_path / "半成品.txt"
    target.write_bytes(b"partial")

    def _boom(*a, **k):
        raise PermissionError("being used by another process")

    monkeypatch.setattr(Path, "unlink", _boom)
    # 不抛异常即通过：OSError 被吞，半成品由临时目录 rmtree 兜底清理。
    _remove_partial(target)
    assert target.exists()  # 删除未成功，文件仍在，不冒充已清理


def test_total_limit_excludes_already_extracted_valid_entry(env):
    """整包超限中止：先前已解压的合规条目同样不进入入库流水线。"""
    db, _, _, _, paths = env
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    svc = IngestService(db, guard, paths, hash_service=HashService(),
                        limits=ExtractLimits(max_entry_bytes=10 * 1024 * 1024,
                                             max_total_bytes=128))
    small = "合规正文第一段。".encode("utf-8")
    big = ("超限正文段落内容。" * 200).encode("utf-8")
    _make_zip(paths.library / "混合.zip", {"乙-合规.txt": small, "丙-超限.txt": big})

    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0
    extract_root = paths.temp / "ingest-extract"
    leftovers = list(extract_root.rglob("*")) if extract_root.exists() else []
    assert leftovers == []
    # 整包按限额中止留痕；合规条目不被单独记为已入库。
    assert all(it.state != STATE_INGESTED for it in report.items)


def test_declared_size_mismatch_treated_as_failed(tmp_path: Path):
    """声明大小与实际不符（元数据造假）：解压层 CRC/一致性校验失败，条目记 failed、不落地。"""
    data = b"0123456789" * 50
    raw = _manual_zip("甲.txt", data, usize_override=10)
    archive = tmp_path / "mismatch.zip"
    archive.write_bytes(raw)
    res = extract_zip(archive, tmp_path / "out", ExtractLimits())
    assert len(res.failed) == 1
    assert res.extracted == ()


# ---- R2 补修：条目级 / 整包级异常分类收口 ----

def test_crc_error_member_failed(tmp_path: Path):
    """中央目录可读，但条目 CRC 不符 → 条目级 failed，不伪装成功。"""
    raw = _manual_zip("甲.txt", b"0123456789" * 20, crc_override=123)
    archive = tmp_path / "crc.zip"
    archive.write_bytes(raw)
    res = extract_zip(archive, tmp_path / "out", ExtractLimits())
    assert len(res.failed) == 1
    assert "CRC" in res.failed[0][1]
    assert res.extracted == ()


def test_unsupported_algorithm_member_failed(tmp_path: Path):
    """压缩算法不支持（method=99）→ 条目级 failed，明确记录算法原因。"""
    raw = _manual_zip("甲.txt", b"hello world", compress_type=99)
    archive = tmp_path / "algo.zip"
    archive.write_bytes(raw)
    res = extract_zip(archive, tmp_path / "out", ExtractLimits())
    assert len(res.failed) == 1
    assert "算法" in res.failed[0][1]
    assert res.extracted == ()


def _flip_deflate_byte(archive: Path, index: int) -> None:
    """翻转第 index 个条目压缩流首字节，制造 deflate 流损坏 / 截断样本。"""
    with zipfile.ZipFile(archive) as zf:
        info = zf.infolist()[index]
    raw = bytearray(archive.read_bytes())
    header_fixed = 30 + len(info.filename.encode()) + len(info.extra)
    offset = info.header_offset + header_fixed
    raw[offset] ^= 0xFF
    archive.write_bytes(raw)


def test_deflate_corruption_member_failed(tmp_path: Path):
    """DEFLATE 压缩流损坏 → 条目级 failed（解压流错误）。"""
    archive = tmp_path / "deflate.zip"
    _make_zip(archive, {"坏.txt": b"def" * 50})
    _flip_deflate_byte(archive, 0)
    res = extract_zip(archive, tmp_path / "out", ExtractLimits())
    assert len(res.failed) == 1
    assert res.extracted == ()


def test_corrupt_member_keeps_valid_one(tmp_path: Path):
    """单条目损坏不阻断同包其他合规条目（安全可继续时逐条降级）。"""
    archive = tmp_path / "mix.zip"
    _make_zip(archive, {
        "好.txt": _body("全文完").encode("utf-8"),
        "坏.txt": b"def" * 50,
    })
    _flip_deflate_byte(archive, 1)
    res = extract_zip(archive, tmp_path / "out", ExtractLimits())
    assert len(res.failed) == 1
    assert len(res.extracted) == 1


def test_truncated_central_directory_is_package_failure(tmp_path: Path):
    """中央目录 / EOCD 损坏 → 整包级 ArchiveError，整包失败不入库。"""
    good = tmp_path / "g.zip"
    _make_zip(good, {"a.txt": _body().encode("utf-8")})
    raw = good.read_bytes()[: max(0, len(good.read_bytes()) - 40)]
    bad = tmp_path / "cut.zip"
    bad.write_bytes(raw)
    with pytest.raises(ArchiveError):
        extract_zip(bad, tmp_path / "out", ExtractLimits())


def test_bad_archive_does_not_block_next_package(env):
    """批次内一个坏包失败不阻断后续其他 ZIP 受理与入库。"""
    db, svc, _, _, paths = env
    (paths.library / "坏包.zip").write_bytes(b"not a zip at all" * 20)
    _make_zip(paths.library / "好包.zip", {"乙-一本.txt": _body("全文完").encode("utf-8")})

    report = svc.import_paths([str(paths.library)])
    failed = [it for it in report.items if it.state == STATE_FAILED]
    ingested = [it for it in report.items if it.state == STATE_INGESTED]
    assert any("坏包" in it.source_path for it in failed)
    assert any("好包" in it.source_path for it in ingested)
    assert _count(db, BookRow) == 1


# ---- R3 补修：归档内重复目标路径拒绝（不静默覆盖） ----

def test_duplicate_exact_name_rejected(tmp_path: Path):
    """完全重复条目名：只保留首条，重复条目录入 skipped，前一条内容不被替换。"""
    archive = tmp_path / "dup.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("甲.txt", b"FIRST")
        zf.writestr("甲.txt", b"SECOND")
    res = extract_zip(archive, tmp_path / "out", ExtractLimits())
    assert len(res.extracted) == 1
    assert res.extracted[0][0].read_bytes() == b"FIRST"
    assert any("重复" in r[1] for r in res.skipped)


def test_dot_normalized_path_collision_rejected(tmp_path: Path):
    """``./甲.txt`` 与 ``甲.txt`` 规范化后指向同一目标 → 拒绝后者。"""
    archive = tmp_path / "dot.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("./甲.txt", b"FIRST")
        zf.writestr("甲.txt", b"SECOND")
    res = extract_zip(archive, tmp_path / "out", ExtractLimits())
    assert len(res.extracted) == 1
    assert res.extracted[0][0].read_bytes() == b"FIRST"
    assert any("重复" in r[1] for r in res.skipped)


def test_case_fold_collision_rejected(tmp_path: Path):
    """大小写折叠冲突（A.txt / a.txt）→ 拒绝后者，不共用落地文件。"""
    archive = tmp_path / "case.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("A.txt", b"FIRST")
        zf.writestr("a.txt", b"SECOND")
    res = extract_zip(archive, tmp_path / "out", ExtractLimits())
    assert len(res.extracted) == 1
    assert res.extracted[0][0].read_bytes() == b"FIRST"
    assert any("重复" in r[1] for r in res.skipped)


# ---- R5 补修：临时目录清理失败留痕 ----

def test_cleanup_failure_recorded_on_success_path(monkeypatch, env):
    """清理失败被正确记录（路径 / 异常 / 任务标识），不冒充已清理成功。"""
    db, svc, _, _, paths = env
    _make_zip(paths.library / "合规.zip", {"甲-一本.txt": _body("全文完").encode("utf-8")})

    def _boom(*a, **k):
        raise OSError("cleanup boom: 目录占用")

    monkeypatch.setattr(ingest_service.shutil, "rmtree", _boom)

    report = svc.import_paths([str(paths.library)])
    assert len(svc.cleanup_failures) == 1
    rec = svc.cleanup_failures[0]
    assert rec["path"] and "ingest-extract" in rec["path"]
    assert "cleanup boom" in rec["error"]
    assert rec["task_id"] == ""
    # 清理失败以 FAILED 留痕条目出现，不被吞掉。
    cleanup_items = [it for it in report.items if "临时目录清理失败" in it.reason]
    assert len(cleanup_items) == 1
    assert cleanup_items[0].state == STATE_FAILED


def test_cleanup_failure_keeps_over_limit_archive_failed(monkeypatch, env):
    """清理失败不改变超限整包不入库语义；整包仍保持失败，无 BookRow/FileRow。"""
    db, _, _, _, paths = env
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    svc = IngestService(db, guard, paths, hash_service=HashService(),
                        limits=ExtractLimits(max_entry_bytes=10 * 1024 * 1024,
                                             max_total_bytes=128))
    small = "合规正文第一段。".encode("utf-8")
    big = ("超限正文段落内容。" * 200).encode("utf-8")
    _make_zip(paths.library / "混合.zip", {"乙-合规.txt": small, "丙-超限.txt": big})

    def _boom(*a, **k):
        raise OSError("cleanup boom: 目录占用")

    monkeypatch.setattr(ingest_service.shutil, "rmtree", _boom)

    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0
    assert all(it.state != STATE_INGESTED for it in report.items)
    # 超限整包仍按失败留痕，清理失败也被记录；清理失败不把整包改成成功。
    assert any(it.state == STATE_FAILED and "限额中止" in it.reason for it in report.items)
    assert len(svc.cleanup_failures) == 1


# ---- R6 补修：提前返回路径下清理失败记录不得丢失 ----

def test_corrupt_archive_cleanup_failure_recorded(monkeypatch, env):
    """损坏 ZIP（整包 ArchiveError）+ 清理失败：归档失败与清理失败都须进入调用方结果。"""
    db, svc, _, _, paths = env
    (paths.library / "坏包.zip").write_bytes(b"bad")

    def _boom(*a, **k):
        raise OSError("cleanup boom: 目录占用")

    monkeypatch.setattr(ingest_service.shutil, "rmtree", _boom)

    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0
    # 归档损坏失败留痕未被提前返回吞掉。
    assert any(it.state == STATE_FAILED and "归档损坏或不可读" in it.reason for it in report.items)
    # 清理失败记录进入调用方结果，不丢失。
    cleanup_items = [it for it in report.items if "临时目录清理失败" in it.reason]
    assert len(cleanup_items) == 1
    assert cleanup_items[0].state == STATE_FAILED
    assert len(svc.cleanup_failures) == 1


def test_unexpected_exception_cleanup_failure_recorded(monkeypatch, env):
    """非 ArchiveError 的意外解压异常 + 清理失败：异常失败与清理失败都须进入调用方结果。"""
    db, svc, _, _, paths = env
    _make_zip(paths.library / "意外.zip", {"甲-一本.txt": _body("全文完").encode("utf-8")})

    def _unexpected(*a, **k):
        raise RuntimeError("意外解压流异常")

    monkeypatch.setattr(ingest_service, "extract_zip", _unexpected)

    def _boom(*a, **k):
        raise OSError("cleanup boom: 目录占用")

    monkeypatch.setattr(ingest_service.shutil, "rmtree", _boom)

    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0
    # 未预期异常失败留痕未被提前返回吞掉。
    assert any(it.state == STATE_FAILED and "未预期异常" in it.reason for it in report.items)
    cleanup_items = [it for it in report.items if "临时目录清理失败" in it.reason]
    assert len(cleanup_items) == 1
    assert cleanup_items[0].state == STATE_FAILED
    assert len(svc.cleanup_failures) == 1
