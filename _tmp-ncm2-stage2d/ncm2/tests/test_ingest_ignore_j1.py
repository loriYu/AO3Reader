"""P02-J.1 导入忽略目录 / 文件名清单隔离测试。

对齐 NCM1 v0.4.207 固定六项规则（目录 ``__macosx``/``.git``/``.svn``，文件
``thumbs.db``/``desktop.ini``/``.ds_store``）：

- 谓词单测：六项正反向、大小写、多层目录组件、相似子串、空值 / 异常输入；
- 文件夹递归导入：忽略目录整棵子树不进入扫描，忽略文件不污染结果与 unsupported；
- ZIP 导入：条目提取前按目录 / 文件名过滤，垃圾条目不进产物 / 拒绝 / 失败任一分类，
  路径穿越等恶意名称仍由既有安全校验拒绝，不因命中忽略规则被放行。

隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与真实云盘。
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
from ncm2.library.ingest import (
    STATE_FAILED,
    STATE_INGESTED,
    STATE_UNSUPPORTED,
    IngestService,
)
from ncm2.library.ingest.archive import extract_zip
from ncm2.library.ingest.ignore import (
    IGNORED_DIR_NAMES,
    IGNORED_FILE_NAMES,
    is_ignored_dir_component,
    is_ignored_file_name,
    is_ignored_member,
    is_ignored_path,
)
from ncm2.library.orm import BookFileRow, BookRow
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext


DIR_NAMES = ("__macosx", ".git", ".svn")
FILE_NAMES = ("thumbs.db", "desktop.ini", ".ds_store")

#: 与忽略项名称相似但不应忽略的普通名称 / 路径。
SIMILAR_OK = (
    ".gitignore",
    ".svnignore",
    "__MACOSX Backup",
    "thumbs.db.txt",
    "desktop.ini.bak",
    "ds_store.txt",
    "git",
    "svn",
    "Thumbs.dbx",
    "Desktop.ini~",
)


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _body(seed: str) -> str:
    # 每本书正文带独有句段，避免内容哈希相同被幂等去重。
    return "正文段落内容，铺陈情节与人物对话。" * 30 + f" 独有情节段落{seed}，结局收束。"


def _write(paths: Ncm2Paths, rel: str, text: str | bytes) -> Path:
    p = paths.library / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8") if isinstance(text, str) else text
    p.write_bytes(data)
    return p


def _count(db: Database, model: type) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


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
    yield db, svc, paths
    db.close()


# ---- 谓词单元测试 ----

def test_dir_names_positive():
    for name in DIR_NAMES:
        assert name in IGNORED_DIR_NAMES
        assert is_ignored_dir_component(name)
        assert is_ignored_path(f"x/{name}/chapter.txt")
        assert is_ignored_member(f"x/{name}/chapter.txt")


def test_file_names_positive():
    for name in FILE_NAMES:
        assert name in IGNORED_FILE_NAMES
        assert is_ignored_file_name(name)
        assert is_ignored_path(f"x/{name}")
        assert is_ignored_member(f"x/{name}")


def test_case_insensitive():
    variants = (
        "__MACOSX", ".GIT", ".SVN",
        "THUMBS.DB", "Desktop.ini", ".DS_STORE",
    )
    for name in variants:
        assert is_ignored_path(Path(f"x/{name}")), name
        assert is_ignored_member(f"x/{name}"), name


def test_similar_names_not_ignored():
    for name in SIMILAR_OK:
        assert not is_ignored_file_name(name), name
        assert not is_ignored_dir_component(name), name
    # 相似子串出现在普通文件名 / 目录名里不得误判。
    assert not is_ignored_path("笔记/__MACOSX Backup/笔记.txt")
    assert not is_ignored_member("笔记/__MACOSX Backup/笔记.txt")
    assert not is_ignored_path("书稿/thumbs.db.txt")
    assert not is_ignored_member("书稿/thumbs.db.txt")


def test_multilevel_dir_component():
    assert is_ignored_path("a/.git/b/c.txt")
    assert is_ignored_member("a/.git/b/c.txt")
    assert is_ignored_path("a/b/.svn/c.txt")
    assert is_ignored_member("a/b/.svn/c.txt")


def test_member_separator_parsing():
    assert not is_ignored_member("第一辑/沈既明-北岸来信.txt")
    # 文件名命中 / 目录组件命中两种形态。
    assert is_ignored_member("a/b/.DS_Store")
    assert is_ignored_member("__macosx/._封面.txt")


def test_abnormal_input_safe():
    assert not is_ignored_path(None)
    assert not is_ignored_path("")
    assert not is_ignored_path(Path(""))
    assert not is_ignored_member(None)
    assert not is_ignored_member("")
    assert not is_ignored_file_name(None)
    assert not is_ignored_dir_component(None)


# ---- 文件夹递归导入集成 ----

def test_folder_junk_pruned(env):
    db, svc, paths = env
    # 正常文件（含多层目录）。
    _write(paths, "沈既明-北岸来信.txt", _body("甲"))
    _write(paths, "第一辑/番外-旧梦.txt", _body("乙"))
    # 相似但不应忽略的普通文件。
    _write(paths, "书稿/thumbs.db.txt", _body("丙"))
    _write(paths, "笔记/__MACOSX Backup/笔记.txt", _body("丁"))
    # 忽略目录及其内部文件。
    _write(paths, "__MACOSX/._沈既明-北岸来信.txt", b"junk")
    _write(paths, ".git/objects/pack.txt", b"junk")
    _write(paths, ".svn/props.txt", b"junk")
    # 忽略文件。
    for name in FILE_NAMES:
        _write(paths, name, b"junk")

    report = svc.import_paths([str(paths.library)])

    # 正常 TXT 全部入库；垃圾目录内部文件不入库。
    assert report.ingested == 4
    assert _count(db, BookRow) == 4
    assert _count(db, BookFileRow) == 4

    junk_names = set(DIR_NAMES) | set(FILE_NAMES)
    surfaced = [it for it in report.items if it.state in (STATE_UNSUPPORTED, STATE_FAILED)]
    for item in surfaced:
        assert Path(item.source_path).name not in junk_names, item.source_path

    # 垃圾条目不得出现在产物路径里。
    produced = [it.source_path for it in report.items if it.state == STATE_INGESTED]
    for path in produced:
        parts = Path(path).parts
        assert not any(p.lower() in junk_names for p in parts), path


def test_folder_similar_normal_files_not_dropped(env):
    db, svc, paths = env
    _write(paths, "书稿/thumbs.db.txt", _body("丙"))
    _write(paths, "笔记/__MACOSX Backup/笔记.txt", _body("丁"))

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 2
    names = [Path(it.original_name) for it in report.by_state(STATE_INGESTED)]
    assert "thumbs.db.txt" in [n.name for n in names]
    assert "笔记.txt" in [n.name for n in names]


# ---- ZIP 导入集成 ----

def _make_zip(zip_path: Path, members: dict[str, bytes]) -> None:
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(zipfile.ZipInfo(name), data)


def test_zip_junk_entries_filtered_before_extract(env, tmp_path: Path):
    db, svc, paths = env
    normal = {
        "沈既明-北岸来信.txt": _body("甲").encode("utf-8"),
        "第一辑/番外-旧梦.txt": _body("乙").encode("utf-8"),
        "书稿/thumbs.db.txt": _body("丙").encode("utf-8"),
    }
    junk = {
        "__MACOSX/._沈既明-北岸来信.txt": b"junk",
        ".git/objects/pack.txt": b"junk",
        ".svn/props.txt": b"junk",
        "Thumbs.db": b"junk",
        "desktop.ini": b"junk",
        ".DS_Store": b"junk",
    }
    archive = paths.library / "合集.zip"
    _make_zip(archive, {**normal, **junk})

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir(parents=True, exist_ok=True)
    res = extract_zip(archive, extract_dir)

    # 产物只含正常 TXT；垃圾条目进 ignored，不进 skipped / failed。
    extracted_names = [rel for _, rel in res.extracted]
    assert sorted(extracted_names) == sorted(normal.keys())
    ignored_names = [name for name, _ in res.ignored]
    for name in junk:
        assert name in ignored_names
    for name, _ in res.skipped:
        assert name not in junk
    for name, _ in res.failed:
        assert name not in junk

    # 服务层报告：垃圾条目不进 unsupported / failed。
    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 3
    assert _count(db, BookRow) == 3
    surfaced = [it for it in report.items if it.state in (STATE_UNSUPPORTED, STATE_FAILED)]
    for item in surfaced:
        assert Path(item.source_path).name not in set(junk), item.source_path


def test_zip_traversal_still_rejected_after_ignore(env, tmp_path: Path):
    """恶意路径不得因名称命中忽略规则而绕过安全拒绝逻辑。"""
    db, svc, paths = env
    members = {
        "../../escape.txt": b"evil",
        "__MACOSX/../evil.txt": b"evil",
        "正常-一本书.txt": _body("甲").encode("utf-8"),
    }
    archive = paths.library / "穿越.zip"
    _make_zip(archive, members)

    report = svc.import_paths([str(paths.library)])
    # 穿越条目仍被安全校验拒绝（unsupported），不得被静默忽略放行。
    rejected = [it for it in report.items if it.state == STATE_UNSUPPORTED]
    assert rejected, "穿越条目未被拒绝"
    for item in rejected:
        assert ".." in item.reason or "穿越" in item.reason or "越出" in item.reason
    # 正常条目仍入库。
    assert report.ingested == 1
    assert not (tmp_path / "escape.txt").exists()


# ---- 直选入口（import_paths 单条直接输入）忽略判定 ----

def test_direct_ignored_files_skipped(env):
    """六项忽略名作为直接输入：三个忽略文件直接跳过，不进任一分类。"""
    db, svc, paths = env
    for name in FILE_NAMES:
        _write(paths, name, b"junk")
        report = svc.import_paths([str(paths.library / name)])
        # 不进入 imported / unsupported / failed 任一分类，也不产生占位条目。
        assert report.total == 0, name
        assert report.ingested == 0 and report.unsupported == 0 and report.failed == 0
        assert _count(db, BookRow) == 0
        assert _count(db, BookFileRow) == 0


def test_direct_file_inside_ignored_dir_skipped(env):
    """位于忽略目录内的文件作为直接输入，按路径组件命中并跳过，不入库。"""
    db, svc, paths = env
    inner = ".git/objects/pack.txt"
    _write(paths, inner, b"junk")
    report = svc.import_paths([str(paths.library / inner)])
    assert report.total == 0
    assert report.ingested == 0 and report.unsupported == 0 and report.failed == 0
    assert _count(db, BookRow) == 0


def test_direct_ignored_dir_not_scanned(env):
    """忽略目录本身作为直接输入，整棵目录不扫描，内部文件不入库。"""
    db, svc, paths = env
    _write(paths, ".svn/props.txt", b"junk")
    _write(paths, ".svn/entries", b"junk")
    report = svc.import_paths([str(paths.library / ".svn")])
    assert report.total == 0
    assert report.ingested == 0 and report.unsupported == 0 and report.failed == 0
    assert _count(db, BookRow) == 0


def test_direct_normal_txt_still_imported(env):
    """普通 TXT 作为直接输入仍正常导入。"""
    db, svc, paths = env
    target = _write(paths, "沈既明-北岸来信.txt", _body("甲"))
    report = svc.import_paths([str(target)])
    assert report.ingested == 1
    assert _count(db, BookRow) == 1


def test_direct_normal_zip_still_imported(env, tmp_path: Path):
    """普通 ZIP 作为直接输入仍走 ZIP 导入流程。"""
    db, svc, paths = env
    archive = paths.library / "合集.zip"
    _make_zip(archive, {"第一辑/番外-旧梦.txt": _body("乙").encode("utf-8")})
    report = svc.import_paths([str(archive)])
    assert report.ingested == 1
    assert _count(db, BookRow) == 1

