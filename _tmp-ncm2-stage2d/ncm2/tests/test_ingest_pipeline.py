"""D7-IN-1 本地入库流水线端到端隔离测试。

覆盖链路：文件 / 文件夹受理 → 路径守卫校验 → 编码探测回收 → 元数据提取（文件名 +
同名 JSON 配对）→ 正文 / 简介规整 → 完结识别 → 哈希 / 题名作者查重 → 幂等落库
（books + book_files），以及 M6 任务中心 handler 全流程。

隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与真实云盘。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.ingest import (
    STATE_CANDIDATE,
    STATE_DUPLICATE,
    STATE_FAILED,
    STATE_INGESTED,
    STATE_SKIPPED,
    STATE_UNSUPPORTED,
    IngestService,
    build_import_handler,
)
from ncm2.library.orm import BookFileRow, BookRow
from ncm2.library.reader import BookQuery, LibraryReader
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext
from ncm2.tasks import TaskRepository, TaskScheduler, TaskStatus


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _write(paths: Ncm2Paths, rel: str, text: str | bytes, encoding: str = "utf-8") -> Path:
    p = paths.library / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode(encoding) if isinstance(text, str) else text
    p.write_bytes(data)
    return p


def _body(tail: str = "") -> str:
    return "正文段落内容，铺陈情节与人物对话。" * 30 + tail


def _wait(repo: TaskRepository, task_id: str, status: TaskStatus, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if repo.get(task_id).status == status.value:
            return
        time.sleep(0.01)
    raise AssertionError(f"任务 {task_id} 未进入 {status.value}")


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
    scheduler.register("import-books", build_import_handler(svc, repo))
    yield db, svc, repo, scheduler, paths
    scheduler.stop()
    db.close()


def _count(db: Database, model: type) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


# ---- 新资料入库 ----

def test_ingest_new_txt_file(env):
    db, svc, _, _, paths = env
    _write(paths, "林晚照-河上月色.txt", _body("全文完"))

    report = svc.import_paths([str(paths.library)])
    assert report.total == 1
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.title == "河上月色"
    assert it.author == "林晚照"
    assert it.completion == "已完结"
    assert it.sha256 and it.size > 0
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1

    hits = LibraryReader(db).search(BookQuery(keyword="河上月色"))
    assert len(hits) == 1
    assert hits[0].author == "林晚照"


def test_ingest_directory_recursive(env):
    db, svc, _, _, paths = env
    _write(paths, "子目录/深层/甲-山中来信.txt", _body("山中来信情节展开。"))
    _write(paths, "乙-北岸笔记.txt", _body("北岸笔记情节展开。"))

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 2
    assert _count(db, BookRow) == 2


# ---- 编码探测回收 ----

def test_ingest_gbk_encoding_recovered(env):
    db, svc, _, _, paths = env
    _write(paths, "林晚照-河上月色.txt", _body("全文完"), encoding="gb18030")

    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.encoding == "gb18030"
    assert it.encoding_resolved is True
    assert it.title == "河上月色"
    assert it.author == "林晚照"
    assert _count(db, BookRow) == 1


# ---- 同名 JSON 配对覆盖 ----

def test_ingest_sidecar_json_pairing(env):
    db, svc, _, _, paths = env
    rel_txt = "林晚照-河上月色.txt"
    _write(paths, rel_txt, _body())
    sidecar = {
        "title": "河上月色（修订版）",
        "author": "林晚照",
        "summary": "一段月色下的往事",
        "tags": "古风 言情",
        "series": "山居集",
        "source_platform": "长佩",
        "completion": "已完结",
    }
    (paths.library / "林晚照-河上月色.json").write_text(
        json.dumps(sidecar, ensure_ascii=False), encoding="utf-8"
    )

    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.title == "河上月色（修订版）"
    assert it.completion == "已完结"

    with db.session() as s:
        row = s.scalars(select(BookRow)).first()
    assert row.summary == "一段月色下的往事"
    assert row.tags == "古风 言情"
    assert row.series == "山居集"
    assert row.source_platform == "长佩"


# ---- 内容哈希重复：幂等跳过，不重复建书 ----

def test_duplicate_same_hash_marked(env):
    db, svc, _, _, paths = env
    content = _body("全文完")
    _write(paths, "甲-第一本.txt", content)
    _write(paths, "副本-另一名.txt", content)

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 1
    assert report.duplicate == 1
    assert _count(db, BookRow) == 1


# ---- 同名同作者不同内容：候选待确认 ----

def test_candidate_same_title_author_diff_hash(env):
    db, svc, _, _, paths = env
    _write(paths, "沈既明-北岸来信.txt", _body("第一章内容不同甲。" * 30))
    report_a = svc.import_paths([str(paths.library)])
    book_a = report_a.items[0].book_id

    _write(paths, "二稿/沈既明-北岸来信.txt", _body("第二章内容不同乙。" * 30))
    report_b = svc.import_paths([str(paths.library)])
    cand = report_b.items[0]
    assert cand.state == STATE_CANDIDATE
    assert cand.candidate_of == book_a
    assert _count(db, BookRow) == 2

    with db.session() as s:
        row_b = s.get(BookRow, cand.book_id)
    assert row_b.needs_confirm is True
    assert row_b.title_flagged is True


# ---- 路径级幂等：重复导入同一文件 ----

def test_path_level_idempotent_reimport(env):
    db, svc, _, _, paths = env
    p = _write(paths, "顾清让-青峦旧闻.txt", _body("全文完"))

    first = svc.import_paths([str(p)])
    assert first.ingested == 1
    second = svc.import_paths([str(p)])
    assert second.skipped == 1
    assert _count(db, BookRow) == 1


# ---- 单条失败不阻断其余条目 ----

def test_failure_does_not_block_others(env):
    db, svc, _, _, paths = env
    (paths.library / "空文件.txt").write_bytes(b"")
    _write(paths, "正常-一本.txt", _body())

    report = svc.import_paths([str(paths.library)])
    assert report.failed == 1
    assert report.ingested == 1
    failed = report.by_state(STATE_FAILED)[0]
    assert "空" in failed.reason or "解码" in failed.reason
    assert _count(db, BookRow) == 1


# ---- 压缩包 / 不支持类型：留痕 unsupported，不受理 ----

def test_unsupported_archive_and_other(env):
    db, svc, _, _, paths = env
    (paths.library / "打包.zip").write_bytes(b"PK\x03\x04-fake")
    (paths.library / "读物.epub").write_bytes(b"fake-epub")
    _write(paths, "正常-一本.txt", _body())

    report = svc.import_paths([str(paths.library)])
    assert report.unsupported == 2
    assert report.ingested == 1
    assert _count(db, BookRow) == 1


# ---- 路径越界拒绝：根外路径不入库 ----

def test_path_guard_rejects_outside_root(env, tmp_path: Path):
    db, svc, _, _, paths = env
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "外来.txt").write_bytes(_body().encode("utf-8"))

    report = svc.import_paths([str(outside)])
    assert report.ingested == 0
    assert _count(db, BookRow) == 0
    assert all(it.state in (STATE_UNSUPPORTED, STATE_FAILED) for it in report.items)


# ---- M6 任务中心 handler 端到端 ----

def test_import_handler_end_to_end(env):
    db, svc, repo, scheduler, paths = env
    p1 = _write(paths, "陆则安-霜下松声.txt", _body("全文完"))
    p2 = _write(paths, "谢知秋-云栖小集.txt", _body())

    task = scheduler.submit(
        task_type="import-books", name="批量本地入库",
        params={"paths": [str(p1), str(p2)]},
    )
    scheduler.start()
    _wait(repo, task.task_id, TaskStatus.SUCCEEDED)

    result = repo.result(task.task_id)
    assert result.outcome == "success"
    assert "入库 2" in result.summary
    detail = json.loads(result.detail_json)
    assert detail["counts"]["ingested"] == 2
    assert len(detail["results"]) == 2
    assert _count(db, BookRow) == 2
