"""来源读取根放宽（wide）与四分类隔离测试。

口径：
- wide 试用形态允许用户自选本机普通目录作为只读来源；正式 / 生产目录、软链 /
  junction、UNC / 设备名仍排除；写入 / 解压 / 临时 / 库 / 归档仍守试用根。
- reject_kind 四类：path_blocked / format_unsupported / corrupt / access_denied；
  既有状态机与计数口径不变。

隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与真实云端。
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from symlink_seam import create_symlink_or_skip  # noqa: E402
from ncm2.library.ingest import IngestService
from ncm2.library.ingest.models import (
    REJECT_ACCESS_DENIED,
    REJECT_CORRUPT,
    REJECT_FORMAT_UNSUPPORTED,
    REJECT_PATH_BLOCKED,
    STATE_FAILED,
    STATE_INGESTED,
    STATE_UNSUPPORTED,
)
from ncm2.library.ingest.source_policy import SourcePolicy, SourcePolicyError
from ncm2.library.orm import BookRow

BODY = "正文段落内容，铺陈情节与人物对话。" * 30 + "全文完"


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


@pytest.fixture()
def env(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    svc = IngestService(
        db, guard, paths, hash_service=HashService(),
        source_read_mode="wide", excluded_roots=[tmp_path / "prod"],
    )
    yield db, svc, paths, tmp_path
    db.close()


def _count(db: Database, model: type) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


# ---- wide 来源正常读取 ----

def test_wide_external_txt_ingested(env):
    db, svc, paths, tmp = env
    ext = tmp / "downloads"
    ext.mkdir()
    f = ext / "外来-北山来信.txt"
    f.write_text(BODY, encoding="utf-8")

    report = svc.import_paths([str(f)])
    assert report.ingested == 1
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.reject_kind == ""
    assert _count(db, BookRow) == 1
    # 试用根之外不产生新写入：ext 内仍只有 planted 文件。
    assert sorted(p.name for p in ext.iterdir()) == ["外来-北山来信.txt"]


def test_wide_external_folder_and_zip(env, tmp_path: Path):
    db, svc, paths, tmp = env
    ext = tmp / "downloads"
    ext.mkdir()
    folder = ext / "夹内资料"
    folder.mkdir()
    (folder / "夹内正文.txt").write_text(BODY, encoding="utf-8")
    zp = ext / "外来打包.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("包内正文.txt", "包内独立正文。" * 30 + "全文完")

    report = svc.import_paths([str(folder), str(zp)])
    assert report.ingested >= 2
    assert any(it.state == "archive" for it in report.items)
    assert report.failed == 0


def test_wide_external_encodings_gbk_utf16(env):
    db, svc, paths, tmp = env
    ext = tmp / "downloads"
    ext.mkdir()
    gbk = ext / "甲-gbk.txt"
    gbk.write_bytes(BODY.encode("gb18030"))
    u16 = ext / "甲-utf16.txt"
    u16.write_bytes(BODY.encode("utf-16"))

    report = svc.import_paths([str(gbk), str(u16)])
    assert report.ingested == 2
    encs = {it.encoding for it in report.items}
    assert "gb18030" in encs and "utf-16" in encs


# ---- 四分类落点 ----

def test_format_unsupported_kind(env):
    db, svc, paths, tmp = env
    ext = tmp / "downloads"
    ext.mkdir()
    epub = ext / "读物.epub"
    epub.write_bytes(b"fake-epub")
    rar = ext / "读物.rar"
    rar.write_bytes(b"fake-rar")
    seven = ext / "读物.7z"
    seven.write_bytes(b"fake-7z")

    report = svc.import_paths([str(epub), str(rar), str(seven)])
    assert report.ingested == 0
    kinds = {it.original_name: it.reject_kind for it in report.items}
    assert kinds[str(epub.name)] == REJECT_FORMAT_UNSUPPORTED
    assert kinds[str(rar.name)] == REJECT_FORMAT_UNSUPPORTED
    assert kinds[str(seven.name)] == REJECT_FORMAT_UNSUPPORTED
    assert all(it.state == STATE_UNSUPPORTED for it in report.items)


def test_path_blocked_symlink_unc_device_excluded(env):
    db, svc, paths, tmp = env
    ext = tmp / "downloads"
    ext.mkdir()
    target = ext / "真实正文.txt"
    target.write_text(BODY, encoding="utf-8")
    link = ext / "软链正文.txt"
    create_symlink_or_skip(link, target)

    prod = tmp / "prod"
    prod.mkdir()
    prod_file = prod / "正式目录内.txt"
    prod_file.write_text(BODY, encoding="utf-8")

    report = svc.import_paths([
        str(link),
        str(prod_file),
        r"\\server\share\网络目录\书.txt",
        str(ext / "CON.txt"),
    ])
    assert report.ingested == 0
    for it in report.items:
        assert it.reject_kind == REJECT_PATH_BLOCKED, it.reason


def test_corrupt_kind_bad_zip_and_empty_file(env):
    db, svc, paths, tmp = env
    ext = tmp / "downloads"
    ext.mkdir()
    bad_zip = ext / "打包.zip"
    bad_zip.write_bytes(b"PK\x03\x04-fake-not-a-zip")
    empty = ext / "空文件.txt"
    empty.write_bytes(b"")

    report = svc.import_paths([str(bad_zip), str(empty)])
    corrupt = [it for it in report.items if it.reject_kind == REJECT_CORRUPT]
    assert len(corrupt) == 2
    assert all(it.state == STATE_FAILED for it in corrupt)


def test_access_denied_missing_file(env):
    db, svc, paths, tmp = env
    missing = tmp / "downloads" / "不存在.txt"
    report = svc.import_paths([str(missing)])
    assert report.ingested == 0
    it = report.items[0]
    assert it.reject_kind == REJECT_ACCESS_DENIED


# ---- TOCTOU 身份快照复核 ----

def test_snapshot_rejects_replacement(env, tmp_path: Path):
    policy = SourcePolicy("wide", excluded_roots=[tmp_path / "prod"])
    ext = tmp_path / "downloads"
    ext.mkdir()
    f = ext / "替换我.txt"
    f.write_text("第一版内容。" * 20, encoding="utf-8")
    snap = policy.snapshot(policy.resolve_source(f))

    f.write_text("第二版完全不同内容。" * 20, encoding="utf-8")
    with pytest.raises(SourcePolicyError) as exc:
        policy.verify(f, snap)
    assert exc.value.kind == REJECT_ACCESS_DENIED


def test_snapshot_rejects_reparse_after_snapshot(env, tmp_path: Path):
    policy = SourcePolicy("wide")
    ext = tmp_path / "downloads"
    ext.mkdir()
    target = ext / "目标.txt"
    target.write_text(BODY, encoding="utf-8")
    f = ext / "普通文件.txt"
    f.write_text(BODY, encoding="utf-8")
    snap = policy.snapshot(policy.resolve_source(f))
    f.unlink()
    create_symlink_or_skip(f, target)
    with pytest.raises(SourcePolicyError):
        policy.verify(f, snap)


# ---- 写侧边界：来源目录不被写入 ----

def test_no_write_outside_trial_root(env):
    db, svc, paths, tmp = env
    ext = tmp / "downloads"
    ext.mkdir()
    f = ext / "外来-北山来信.txt"
    f.write_text(BODY, encoding="utf-8")
    before = {p.name: p.stat().st_size for p in ext.iterdir()}

    report = svc.import_paths([str(f)])
    assert report.ingested == 1
    after = {p.name: p.stat().st_size for p in ext.iterdir()}
    assert before == after
    # 临时解压产物全部在试用 Temp 内；来源目录未被写入。
    leftovers = [p for p in paths.temp.rglob("*") if p.is_file()]
    assert all(paths.temp in p.parents for p in leftovers)
