"""D7 批次 F · F1 本地完整入库链集成补测（隔离环境，不连真实云盘）。

本批只编排既有 ``IngestService`` / 版本留痕 / 读者回读，不新增业务实现。
覆盖跨模块串联：受理 → 路径安全 → 编码 / 元数据 → 查重 / 版本留痕 → 正式落库 →
读者回读身份一致；重复提交不产生重复正式记录；未支持格式显式留痕不落库；
生产可信绑定未接通时 fail-closed（挂账① + 新入库对象授权快照模型未定型）。

断言以数据库实际持久化结果为准，不只看返回值。隔离临时目录 + 隔离 SQLite；
不触正式库、正式资料目录与真实云盘。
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
from ncm2.library.ingest import IngestService, build_import_handler
from ncm2.library.orm import BookFileRow, BookRow, BookVersionRow, VERSION_STATUS_CURRENT
from ncm2.library.reader import BookQuery, LibraryReader
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext
from ncm2.tasks import TaskRepository, TaskScheduler
from ncm2.tasks.grant_task_service import GrantTaskError

BODY = "正文段落内容，铺陈情节与人物对话。" * 30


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
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    entry = ProtectedOperationEntry(guard, hs, issuer, ctx, paths.temp,
                                   database=db, isolated_test=True)
    svc = IngestService(db, guard, paths, hash_service=hs)
    repo = TaskRepository(db)
    scheduler = TaskScheduler(repo, entry=entry)
    scheduler.register("import-books", build_import_handler(svc, repo))
    yield db, svc, repo, scheduler, paths
    scheduler.stop()
    db.close()


def _count(db: Database, model: type) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


def _write(paths: Ncm2Paths, rel: str, text: str) -> Path:
    p = paths.library / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))
    return p


# ---------------------------------------------------------------- 正向串联

def test_f1_ingest_persists_book_file_version_identity(env):
    """入库全链落库：books / book_files / book_versions 身份一致，读者可回读。"""
    db, svc, _, _, paths = env
    _write(paths, "林晚照-河上月色.txt", BODY + "全文完")

    report = svc.import_paths([str(paths.library)])
    assert report.total == 1
    it = report.items[0]
    assert it.sha256 and it.size > 0

    # 数据库实际持久化：各一行。
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1
    assert _count(db, BookVersionRow) == 1

    with db.session() as s:
        book = s.scalars(select(BookRow)).first()
        file_row = s.scalars(select(BookFileRow)).first()
        version = s.scalars(select(BookVersionRow)).first()

    # 文件指纹与正文 SHA-256 一致；版本当前唯一且指纹对齐文件身份。
    assert file_row.sha256 == it.sha256
    assert file_row.size == it.size
    assert version.status == "current"
    assert version.sha256 == file_row.sha256
    assert version.book_id == book.book_id == file_row.book_id

    # 读者回读命中，题名 / 作者与入库身份一致。
    hits = LibraryReader(db).search(BookQuery(keyword="河上月色"))
    assert len(hits) == 1
    assert hits[0].author == "林晚照"


def test_f1_repeated_submission_no_duplicate_book(env):
    """同一资料重复提交：不产生第二条正式记录（查重 / 路径幂等）。"""
    db, svc, _, _, paths = env
    p = _write(paths, "顾清让-青峦旧闻.txt", BODY + "全文完")

    first = svc.import_paths([str(p)])
    assert first.ingested == 1
    assert _count(db, BookRow) == 1

    second = svc.import_paths([str(p)])
    # 第二次为幂等跳过 / 查重，书数不增。
    assert second.skipped + second.duplicate >= 1
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1


def test_f1_directory_batch_persists_each(env):
    """文件夹批量入库：多条各自落库，身份指纹对齐。"""
    db, svc, _, _, paths = env
    _write(paths, "子目录/甲-山中来信.txt", BODY + "山中来信情节展开。")
    _write(paths, "乙-北岸笔记.txt", BODY + "北岸笔记情节展开。")

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 2
    assert _count(db, BookRow) == 2
    assert _count(db, BookFileRow) == 2

    with db.session() as s:
        files = s.scalars(select(BookFileRow)).all()
    for fr in files:
        assert fr.sha256 and fr.size > 0


# ---------------------------------------------------------------- 未支持格式

def test_f1_unsupported_formats_not_ingested(env):
    """RAR / 7z / tar / gz 等未支持格式显式留痕，不落正式记录。"""
    db, svc, _, _, paths = env
    (paths.library / "读物.rar").write_bytes(b"fake-rar")
    (paths.library / "打包.7z").write_bytes(b"fake-7z")
    (paths.library / "归档.tar").write_bytes(b"fake-tar")
    (paths.library / "资料.gz").write_bytes(b"fake-gz")
    _write(paths, "正常-一本.txt", BODY)

    report = svc.import_paths([str(paths.library)])
    # 未支持格式不进入正式入库；正常 TXT 落库。
    assert report.unsupported >= 1
    assert report.ingested == 1
    assert _count(db, BookRow) == 1


# ---------------------------------------------------------------- 生产绑定 fail-closed

def test_f1_production_binding_missing_fails_closed(env):
    """生产形态注入 grant_tasks：入库可信绑定未接通，handler fail-closed，不写库。

    挂账①（ModeRegistry / 上下文提供者 / PolicyGate 生产链未接线）+ 新入库对象授权
    快照模型未定型；本批不在无授权绑定下执行入库写库。此为既有源码事实，不伪造
    授权链入库成功。
    """
    db, svc, repo, scheduler, paths = env
    _write(paths, "待绑定-一本.txt", BODY)

    # 构造生产形态 handler：注入 grant_tasks（非 None）即触发 fail-closed 分支。
    real_handler = build_import_handler(svc, repo, grant_tasks=object())

    # 直接调用 handler；应抛 GrantTaskError，而不是落库。handler 内部不使用 entry。
    task = repo.create(task_type="import-books", name="绑定核验",
                        params={"paths": [str(paths.library / "待绑定-一本.txt")]})
    with pytest.raises(GrantTaskError):
        real_handler(task, None)

    # 数据库无正式入库记录。
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0


# ---------------------------------------------------------------- ZIP 完整入库链

def _make_zip(zip_path: Path, members: dict[str, bytes]) -> None:
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(zipfile.ZipInfo(name), data)


def _current_version_count(db: Database) -> int:
    with db.session() as s:
        return len(s.scalars(
            select(BookVersionRow).where(BookVersionRow.status == VERSION_STATUS_CURRENT)
        ).all())


def test_f1_zip_full_chain_persists_three_layer_identity(env):
    """虚构 ZIP 走受理→解压→路径安全→识别→查重→版本留痕→正式入库。

    断言 books / book_files / book_versions 三层身份一致，current 版本唯一，指纹对齐；
    解压产物不逃逸受控目录。
    """
    db, svc, _, _, paths = env
    members = {"沈既明-北岸来信.txt": (BODY + "全文完").encode("utf-8")}
    archive = paths.library / "合集.zip"
    _make_zip(archive, members)

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 1

    # 三层各落一行。
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1
    assert _count(db, BookVersionRow) == 1

    with db.session() as s:
        book = s.scalars(select(BookRow)).first()
        file_row = s.scalars(select(BookFileRow)).first()
        version = s.scalars(select(BookVersionRow)).first()

    # 版本当前唯一，指纹与文件身份对齐，book_id 三层贯通。
    assert _current_version_count(db) == 1
    assert version.status == VERSION_STATUS_CURRENT
    assert version.sha256 == file_row.sha256
    assert version.size == file_row.size
    assert version.book_id == book.book_id == file_row.book_id

    # 解压受控：库目录内无穿越残留，临时目录不外泄正式正文。
    leftovers = [p for p in paths.library.rglob("*") if p.is_file()]
    assert all(".." not in p.name for p in leftovers)


def test_f1_zip_reimport_no_duplicate_record(env):
    """同一 ZIP 重复提交：不产生重复正式记录（book / file / version 均不增）。"""
    db, svc, _, _, paths = env
    members = {"顾清让-青峦旧闻.txt": (BODY + "全文完").encode("utf-8")}
    archive = paths.library / "合集.zip"
    _make_zip(archive, members)

    first = svc.import_paths([str(paths.library)])
    assert first.ingested == 1
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1
    assert _count(db, BookVersionRow) == 1

    second = svc.import_paths([str(paths.library)])
    assert second.skipped + second.duplicate >= 1
    # 重复提交不产生第二条正式记录，版本记录也不重复。
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1
    assert _count(db, BookVersionRow) == 1
    assert _current_version_count(db) == 1


def test_f1_zip_traversal_member_rejected_no_escape(env, tmp_path: Path):
    """ZIP 内穿越成员被路径安全规则拒绝，产物不落到受控目录之外。"""
    db, svc, _, _, paths = env
    members = {"../../evil.txt": b"evil"}
    archive = paths.library / "穿越.zip"
    _make_zip(archive, members)

    report = svc.import_paths([str(paths.library)])
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0
    assert _count(db, BookVersionRow) == 0
    # 逃逸目标不得落在临时根或库目录之外。
    assert not (tmp_path / "evil.txt").exists()
