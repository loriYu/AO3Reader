"""UV-6 A1 监控目录扫描纯逻辑隔离测试。

覆盖任务书九项：正常扫描、未稳定不入队、稳定后生成记录、历史重复去重、
已有任务去重、不可读跳过、目录缺失 / 扫描失败 fail-closed、多次扫描结果一致、
不发生真实导入 / 正式库写入 / 云端操作。

隔离环境：临时目录 + 隔离 SQLite；不连云端、不写 books / book_files 正式资料表；
扫描器只登记 ``import-books`` 候选任务记录，不 confirm、不入队、不执行 handler。
"""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.library.ingest.watch_scanner import WatchScanner
from ncm2.library.orm import BookFileRow, BookRow
from ncm2.tasks import TaskRepository
from sqlalchemy import select


class _Clock:
    """可推进的注入时钟。"""

    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _env(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    repo = TaskRepository(db)
    return db, repo


def _touch(d: Path, name: str, body: str = "正文内容，铺陈情节展开。") -> Path:
    p = d / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body.encode("utf-8"))
    return p


def _count(db: Database, model: type) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


def _make_zip(path: Path) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("甲-山中来信.txt", "合集内正文内容。".encode("utf-8"))


# ------------------------------------------------------------------ 正向

def test_normal_file_scanned_and_registered(tmp_path: Path):
    """正常可受理文件：稳定后登记一条 import-books 候选记录。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "林晚照-河上月色.txt")

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])

    assert report.ok is True
    assert len(report.discovered) == 1
    assert report.skipped == ()
    records = repo.list()
    assert len(records) == 1
    rec = records[0]
    assert rec.task_type == "import-books"
    assert rec.source == "watch"
    assert Path(rec.params_json)  # params 持久化
    params = TaskRepository.params(rec)
    assert params["source_kind"] == "watch"
    assert Path(params["paths"][0]).name == "林晚照-河上月色.txt"
    # 候选记录未入队：仍为 PENDING。
    assert rec.status == "pending"


def test_stable_file_registers_record(tmp_path: Path):
    """大小稳定满阈值后放行并生成任务记录。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "顾清让-青峦旧闻.txt")

    clock = _Clock(1000.0)
    scanner = WatchScanner(repo, stable_seconds=30, time_func=clock)

    # 首次见：未稳定，不入队。
    first = scanner.scan([str(watch)])
    assert first.discovered == ()
    assert all(i.reason == "stabilizing" for i in first.skipped)
    assert len(repo.list()) == 0

    # 时钟推进满阈值：放行。
    clock.t = 1031.0
    second = scanner.scan([str(watch)])
    assert len(second.discovered) == 1
    assert len(repo.list()) == 1


# ------------------------------------------------------------------ 稳定性

def test_unstable_file_not_enqueued(tmp_path: Path):
    """大小未稳定期间不入队、不产生任务记录。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "待稳定-一本.txt")

    clock = _Clock(1000.0)
    scanner = WatchScanner(repo, stable_seconds=30, time_func=clock)

    first = scanner.scan([str(watch)])
    assert first.discovered == ()
    assert first.skipped[0].reason == "stabilizing"

    clock.t = 1010.0  # 仍未满 30 秒
    second = scanner.scan([str(watch)])
    assert second.discovered == ()
    assert second.skipped[0].reason == "stabilizing"
    assert len(repo.list()) == 0


# ------------------------------------------------------------------ 去重

def test_repeat_scan_history_no_duplicate(tmp_path: Path):
    """同一文件多次扫描：历史指纹去重，不重复入队。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "重复-一本.txt")

    scanner = WatchScanner(repo, stable_seconds=0)
    first = scanner.scan([str(watch)])
    assert len(first.discovered) == 1

    second = scanner.scan([str(watch)])
    assert second.discovered == ()
    assert any(i.reason == "already" for i in second.skipped)
    assert len(repo.list()) == 1


def test_existing_task_source_not_repeated(tmp_path: Path):
    """已有任务记录登记过的源路径，不重复生成候选。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    p = _touch(watch, "已有任务-一本.txt")

    # 先登记一条既有任务记录（模拟此前已入队 / 在表中的记录）。
    repo.create(
        task_type="import-books",
        name="既有任务",
        params={"paths": [str(p)], "source_kind": "manual"},
    )

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])

    assert report.discovered == ()
    assert any(i.reason == "active" for i in report.skipped)
    # 未新增候选记录。
    assert len(repo.list()) == 1


# ------------------------------------------------------------------ 可读 / 格式

def test_inaccessible_file_skipped(tmp_path: Path):
    """不可读文件安全跳过，不生成记录；测试结束恢复权限。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    p = _touch(watch, "被占用-一本.txt")
    os.chmod(p, 0o000)
    try:
        scanner = WatchScanner(repo, stable_seconds=0)
        report = scanner.scan([str(watch)])
        assert report.discovered == ()
        assert any(i.reason == "busy" for i in report.skipped)
        assert len(repo.list()) == 0
    finally:
        os.chmod(p, 0o644)


def test_unsupported_and_sidecar_and_ignored_skipped(tmp_path: Path):
    """未支持格式、sidecar、忽略目录均跳过，不生成候选。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "读物.rar")
    _touch(watch, "打包.7z")
    _touch(watch, "林晚照-河上月色.json")  # sidecar
    nested = watch / "__macosx"
    _touch(nested, "忽略目录里.txt")
    _touch(watch, "正常-一本.txt")

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])

    reasons = {i.original_name: i.reason for i in report.skipped}
    assert reasons["读物.rar"] == "unsupported"
    assert reasons["打包.7z"] == "unsupported"
    assert reasons["林晚照-河上月色.json"] == "sidecar"
    assert reasons["忽略目录里.txt"] == "ignored"
    assert len(report.discovered) == 1
    assert report.discovered[0].original_name == "正常-一本.txt"


def test_zip_accepted(tmp_path: Path):
    """ZIP 属当前受理格式，进入候选。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    archive = watch / "合集.zip"
    _make_zip(archive)

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])

    assert len(report.discovered) == 1
    assert report.discovered[0].original_name == "合集.zip"


# ------------------------------------------------------------------ 失败闭环

def test_missing_directory_reports_failure(tmp_path: Path):
    """监控目录不存在：明确返回失败，不伪装成扫描成功。"""
    db, repo = _env(tmp_path)
    scanner = WatchScanner(repo, stable_seconds=0)

    report = scanner.scan([str(tmp_path / "no_such_dir")])

    assert report.ok is False
    assert report.errors
    assert report.discovered == ()
    assert len(repo.list()) == 0


def test_repeat_scan_results_consistent(tmp_path: Path):
    """多次扫描结果一致：候选不重复，跳过分类稳定。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "甲-一本.txt")
    _make_zip(watch / "乙-合集.zip")
    _touch(watch, "丙-跳过.rar")

    scanner = WatchScanner(repo, stable_seconds=0)
    first = scanner.scan([str(watch)])
    assert len(first.discovered) == 2

    second = scanner.scan([str(watch)])
    assert second.discovered == ()
    assert len(repo.list()) == 2
    reasons = {i.original_name: i.reason for i in second.skipped}
    assert reasons["甲-一本.txt"] == "already"
    assert reasons["乙-合集.zip"] == "already"
    assert reasons["丙-跳过.rar"] == "unsupported"


# ------------------------------------------------------------------ 不触碰正式资料

def test_no_real_ingest_no_formal_db_write(tmp_path: Path):
    """扫描只登记候选任务记录，不产生正式资料入库、不连云端。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "未入库-一本.txt")

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])
    assert len(report.discovered) == 1

    # 正式资料表无写入。
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0
    # 任务表仅候选记录，类型与来源受控。
    records = repo.list()
    assert all(r.task_type == "import-books" and r.source == "watch" for r in records)
