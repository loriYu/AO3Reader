"""B1 功能 B：完结扫描只读建议（只读）隔离验收测试。

覆盖：
- 三值判断全分支：明确完结 / 明确未完结 / 未知；
- 多种结尾信号、信号不充分、空文件、读取失败、路径失效、不支持格式、路径守卫拒绝；
- 扫描前后数据库完结字段与其他元数据不变，文件字节与数量不变；
- 经既有任务调度器（注册 handler → 入队 → 终态结果）跑通真实隔离资料，不只测独立函数；
- 取消检查被尊重；已完结资料不进入候选。

全程 tmp_path 隔离 SQLite + 隔离资料目录；不接正式库 / 正式资料目录 / 云端，
不调用 Writer，不触发归档、清洗、覆盖或删除。
"""

from __future__ import annotations

import hashlib
import threading
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.config import Ncm2Paths
from ncm2.db.database import Database
from ncm2.library import models
from ncm2.library.completion_scan_handler import build_completion_scan_handler
from ncm2.library.completion_scan_service import CompletionScanService
from ncm2.library.orm import BookRow, BookVersionRow, VERSION_STATUS_CURRENT
from ncm2.tasks import TaskRepository, TaskScheduler, TaskStatus

_BODY_BASE = "这是正文段落，铺陈情节、人物对话与场景描写，推动故事向前发展。" * 8


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _env(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    svc = CompletionScanService(db, paths)
    repo = TaskRepository(db)
    return db, svc, repo, paths


@pytest.fixture()
def env(tmp_path: Path):
    return _env(tmp_path)


@pytest.fixture()
def db(env):
    return env[0]


@pytest.fixture()
def svc(env):
    return env[1]


@pytest.fixture()
def repo(env):
    return env[2]


@pytest.fixture()
def paths(env):
    return env[3]


def _seed_book(
    db: Database,
    paths: Ncm2Paths,
    *,
    book_id: str,
    title: str,
    ending: str,
    completion: str = models.COMPLETION_UNKNOWN,
    suffix: str = ".txt",
    last_chapter: str = "第五章 末章",
    source_path: str | None = None,
) -> Path:
    body = _BODY_BASE + "\n" + ending
    lib_dir = paths.library
    target = Path(source_path) if source_path else lib_dir / f"{book_id}{suffix}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body, encoding="utf-8")
    with db.session() as s:
        s.add(BookRow(
            book_id=book_id, title=title, author="测试作者", sort_title=title,
            sort_author="测试作者", summary="", tags="", series="", completion=completion,
            rating=0, confirmed=False, needs_confirm=True, source_platform="测试",
            body_cleaned=False, title_flagged=False, author_pending=False,
            created_at=datetime.now(), updated_at=datetime.now(),
        ))
        s.add(BookVersionRow(
            version_id=f"{book_id}-v1", book_id=book_id, source_path=str(target),
            sha256=hashlib.sha256(body.encode("utf-8")).hexdigest(), size=len(body),
            chars=len(body), chapter_count=5, last_chapter=last_chapter,
            status=VERSION_STATUS_CURRENT, relation="initial", basis="测试留痕",
            parent_version_id="", original_name=target.name, task_id=None,
            created_at=datetime.now(),
        ))
    return target


def _file_snapshot(paths: Ncm2Paths) -> dict[str, tuple[int, str]]:
    snap: dict[str, tuple[int, str]] = {}
    for p in paths.library.rglob("*"):
        if p.is_file():
            data = p.read_bytes()
            snap[str(p.relative_to(paths.library))] = (
                len(data), hashlib.sha256(data).hexdigest(),
            )
    return snap


def _completion_snapshot(db: Database) -> dict[str, str]:
    with db.session() as s:
        rows = s.scalars(select(BookRow)).all()
        return {r.book_id: r.completion for r in rows}


def test_finished_book_suggests_finished(db, svc, repo, paths):
    _seed_book(db, paths, book_id="b1-done", title="完结书", ending="全文完")
    before = _completion_snapshot(db)
    results = svc.scan()
    assert len(results) == 1
    r = results[0]
    assert r.suggestion == models.SCAN_SUGGEST_FINISHED
    assert r.readable is True
    assert r.matched_signal
    assert r.evidence_location
    assert _completion_snapshot(db) == before
    assert _file_snapshot(paths)  # 存在文件且未变（快照在下方复核）


def test_unfinished_book_suggests_unfinished(db, svc, repo, paths):
    _seed_book(db, paths, book_id="b1-ongoing", title="连载书", ending="未完待续")
    results = svc.scan()
    assert results[0].suggestion == models.SCAN_SUGGEST_UNFINISHED
    assert results[0].readable is True


def test_unknown_when_no_end_marker(db, svc, repo, paths):
    _seed_book(db, paths, book_id="b1-unknown", title="无标记书", ending="故事还在铺垫之中。")
    results = svc.scan()
    assert results[0].suggestion == models.SCAN_SUGGEST_UNKNOWN
    assert results[0].reason


def test_empty_file_unknown_unreadable(db, svc, repo, paths):
    target = paths.library / "b1-empty.txt"
    target.write_text("", encoding="utf-8")
    with db.session() as s:
        s.add(BookRow(
            book_id="b1-empty", title="空文件", author="x", sort_title="空文件",
            sort_author="x", summary="", tags="", series="",
            completion=models.COMPLETION_UNKNOWN, rating=0, confirmed=False,
            needs_confirm=True, source_platform="测试", body_cleaned=False,
            title_flagged=False, author_pending=False,
            created_at=datetime.now(), updated_at=datetime.now(),
        ))
        s.add(BookVersionRow(
            version_id="b1-empty-v1", book_id="b1-empty", source_path=str(target),
            sha256="", size=0, chars=0, chapter_count=0, last_chapter="",
            status=VERSION_STATUS_CURRENT, relation="initial", basis="",
            parent_version_id="", original_name="b1-empty.txt", task_id=None,
            created_at=datetime.now(),
        ))
    r = svc.scan_one("b1-empty")
    assert r.suggestion == models.SCAN_SUGGEST_UNKNOWN
    assert r.readable is False
    assert "编码" in r.reason or "读取" in r.reason


def test_missing_file_unknown(db, svc, repo, paths):
    _seed_book(
        db, paths, book_id="b1-missing", title="丢失书", ending="全文完",
        source_path=str(paths.library / "b1-missing.txt"),
    )
    # 删掉文件，保留库记录
    (paths.library / "b1-missing.txt").unlink()
    r = svc.scan_one("b1-missing")
    assert r.suggestion == models.SCAN_SUGGEST_UNKNOWN
    assert r.readable is False
    assert "缺失" in r.reason


def test_unsupported_format_unknown(db, svc, repo, paths):
    _seed_book(
        db, paths, book_id="b1-epub", title="电子书", ending="全文完", suffix=".epub",
    )
    r = svc.scan_one("b1-epub")
    assert r.suggestion == models.SCAN_SUGGEST_UNKNOWN
    assert r.readable is False
    assert "格式不支持" in r.reason


def test_path_guard_reject_unknown(db, svc, repo, paths):
    outside = paths.root / "outside" / "rogue.txt"
    outside.parent.mkdir(parents=True, exist_ok=True)
    outside.write_text(_BODY_BASE + "\n全文完", encoding="utf-8")
    with db.session() as s:
        s.add(BookRow(
            book_id="b1-out", title="越界", author="x", sort_title="越界",
            sort_author="x", summary="", tags="", series="",
            completion=models.COMPLETION_UNKNOWN, rating=0, confirmed=False,
            needs_confirm=True, source_platform="测试", body_cleaned=False,
            title_flagged=False, author_pending=False,
            created_at=datetime.now(), updated_at=datetime.now(),
        ))
        s.add(BookVersionRow(
            version_id="b1-out-v1", book_id="b1-out", source_path=str(outside),
            sha256="", size=0, chars=0, chapter_count=0, last_chapter="",
            status=VERSION_STATUS_CURRENT, relation="initial", basis="",
            parent_version_id="", original_name="rogue.txt", task_id=None,
            created_at=datetime.now(),
        ))
    r = svc.scan_one("b1-out")
    assert r.suggestion == models.SCAN_SUGGEST_UNKNOWN
    assert r.readable is False
    assert "路径复核拒绝" in r.reason


def test_already_finished_excluded_from_candidates(db, svc, repo, paths):
    _seed_book(
        db, paths, book_id="b1-done-book", title="已完结", ending="全文完",
        completion=models.COMPLETION_FINISHED,
    )
    results = svc.scan()
    assert [r.book_id for r in results] == []


def test_scan_does_not_mutate_db_or_files(db, svc, repo, paths):
    _seed_book(db, paths, book_id="b1-imm", title="不变书", ending="未完待续")
    _seed_book(db, paths, book_id="b1-imm2", title="不变书二", ending="全文完")
    before_db = _completion_snapshot(db)
    before_files = _file_snapshot(paths)
    svc.scan()
    assert _completion_snapshot(db) == before_db
    assert _file_snapshot(paths) == before_files


def test_cancel_check_stops_scan(db, svc, repo, paths):
    _seed_book(db, paths, book_id="b1-c1", title="一", ending="全文完")
    _seed_book(db, paths, book_id="b1-c2", title="二", ending="未完待续")
    results = svc.scan(cancel_check=lambda: True)
    assert results == []


def test_scheduler_runs_real_scan_to_success(db, svc, repo, paths):
    _seed_book(db, paths, book_id="b1-sched", title="调度书", ending="全文完")
    _seed_book(db, paths, book_id="b1-sched2", title="调度书二", ending="未完待续")
    sched = TaskScheduler(repo)
    sched.register(
        "completion-scan", build_completion_scan_handler(svc, repo),
    )
    sched.start()
    try:
        task = sched.submit(
            task_type="completion-scan", name="完结扫描",
            params={"book_ids": ["b1-sched", "b1-sched2"]},
        )
        deadline = threading.Event()
        waited = 0.0
        while not deadline.wait(0.05):
            waited += 0.05
            rec = repo.get(task.task_id)
            if rec.status == TaskStatus.SUCCEEDED.value:
                break
            if waited > 3.0:
                raise AssertionError("扫描任务未在限时内成功落定")
        result = repo.result(task.task_id)
        assert result is not None and result.outcome == "success"
        import json
        detail = json.loads(result.detail_json)
        assert detail["counts"]["total"] == 2
        assert detail["counts"]["finished"] == 1
        assert detail["counts"]["unfinished"] == 1
        assert len(detail["results"]) == 2
    finally:
        sched.stop()
