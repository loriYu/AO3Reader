"""D8-3 / C1 本地导入页 offscreen 隔离测试。

覆盖：单文件 / 多文件 / 文件夹导入；ZIP 受理与穿越拒绝；成功 / 不支持 / 重复
幂等的真实任务结果展示；批次结果只读回看；空记录兜底；生产可信绑定未接通
fail-closed；隐私脱敏；刷新不写库。

口径：数据来自隔离 SQLite + 隔离临时目录，任务结果由既有 ``import-books``
handler / ``IngestService`` 真实落库；UI 不补造分组、状态或统计值。不连正式库、
正式资料目录或真实云盘。
"""

from __future__ import annotations

import os
import time
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from ncm2.config import Ncm2Paths, RUNTIME_PRODUCTION, RUNTIME_TRIAL  # noqa: E402
from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.core.path_guard import PathGuard  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library.ingest import IngestService, build_import_handler  # noqa: E402
from ncm2.library.orm import BookRow, BookFileRow  # noqa: E402
from ncm2.library.reader import LibraryReader  # noqa: E402
from ncm2.library.tasks_reader import TaskReader  # noqa: E402
from ncm2.security.entry_point import ProtectedOperationEntry  # noqa: E402
from ncm2.security.issuer import PermitIssuer  # noqa: E402
from ncm2.security.sec_context import SecurityContext  # noqa: E402
from ncm2.tasks import TaskRepository, TaskScheduler, TaskStatus  # noqa: E402
from ncm2.tasks.models import TaskRecord  # noqa: E402
from ncm2.ui.pages.import_page import IMPORT_TASK_TYPE, ImportPage  # noqa: E402
from sqlalchemy import select  # noqa: E402

BODY = "正文段落内容，铺陈情节与人物对话。" * 30
TERMINAL = {"succeeded", "failed"}


@pytest.fixture(scope="session")
def qapp():
    yield QApplication.instance() or QApplication([])


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("ncm2.ui.pages.import_page.QMessageBox.information", lambda *a, **k: None)
    monkeypatch.setattr("ncm2.ui.pages.import_page.QMessageBox.warning", lambda *a, **k: None)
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
    scheduler.register(IMPORT_TASK_TYPE, build_import_handler(svc, repo))
    scheduler.start()
    yield db, svc, repo, scheduler, paths
    scheduler.stop()
    db.close()


def _write(paths: Ncm2Paths, rel: str, text: str) -> Path:
    p = paths.library / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))
    return p


def _count(db: Database, model: type) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


def _wait(repo: TaskRepository, timeout: float = 3.0) -> object:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        tasks = repo.list(task_type=IMPORT_TASK_TYPE)
        if tasks and tasks[0].status in TERMINAL:
            return tasks[0]
        time.sleep(0.01)
    raise AssertionError("导入任务未进入终态")


def _make_page(reader: TaskReader, scheduler, paths, grant_tasks=None, pres=None,
               runtime_mode: str = RUNTIME_TRIAL) -> ImportPage:
    return ImportPage(
        reader, scheduler=scheduler, grant_tasks=grant_tasks,
        paths=paths, presentation=pres, runtime_mode=runtime_mode,
    )


# ---------------------------------------------------------------- 单文件 / 多文件 / 文件夹

def test_single_file_import_enqueues_and_persists(env, qapp):
    db, svc, repo, scheduler, paths = env
    _write(paths, "林晚照-河上月色.txt", BODY + "全文完")

    reader = TaskReader(db)
    page = _make_page(reader, scheduler, paths)
    page._submit_import([str(paths.library / "林晚照-河上月色.txt")])

    task = _wait(repo)
    page.refresh()

    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1
    assert reader.list_tasks(task_type=IMPORT_TASK_TYPE)[0].task_id == task.task_id
    assert page.table.rowCount() == 1

    result = reader.get_result(task.task_id)
    assert result is not None
    counts = result["detail"].get("counts") or {}
    assert counts.get("ingested") == 1
    states = {it.get("state") for it in result["detail"].get("results", [])}
    assert "ingested" in states


def test_multiple_files_and_folder_import(env, qapp):
    db, svc, repo, scheduler, paths = env
    _write(paths, "子目录/甲-山中来信.txt", BODY + "山中来信情节。")
    _write(paths, "乙-北岸笔记.txt", BODY + "北岸笔记情节。")

    reader = TaskReader(db)
    page = _make_page(reader, scheduler, paths)
    # 以文件夹为单位提交，递归枚举两条。
    page._submit_import([str(paths.library)])

    task = _wait(repo)
    page.refresh()

    assert _count(db, BookRow) == 2
    result = reader.get_result(task.task_id)
    counts = result["detail"].get("counts") or {}
    assert counts.get("ingested") == 2
    assert page.table.rowCount() == 1  # 一个导入任务，批次两条


def test_unsupported_formats_recorded_not_ingested(env, qapp):
    db, svc, repo, scheduler, paths = env
    (paths.library / "读物.rar").write_bytes(b"fake-rar")
    (paths.library / "打包.7z").write_bytes(b"fake-7z")
    (paths.library / "杂志.epub").write_bytes(b"fake-epub")
    _write(paths, "正常-一本.txt", BODY)

    reader = TaskReader(db)
    page = _make_page(reader, scheduler, paths)
    page._submit_import([str(paths.library)])

    task = _wait(repo)
    page.refresh()

    # 正常 TXT 落库；RAR / 7z / EPUB 留痕不入库。
    assert _count(db, BookRow) == 1
    result = reader.get_result(task.task_id)
    counts = result["detail"].get("counts") or {}
    assert counts.get("ingested") == 1
    assert counts.get("unsupported") >= 3
    states = {it.get("state") for it in result["detail"].get("results", [])}
    assert "unsupported" in states


def test_duplicate_submission_idempotent(env, qapp):
    db, svc, repo, scheduler, paths = env
    p = _write(paths, "顾清让-青峦旧闻.txt", BODY + "全文完")

    reader = TaskReader(db)
    page = _make_page(reader, scheduler, paths)
    page._submit_import([str(p)])
    _wait(repo)

    # 第二次同路径同内容提交：幂等跳过 / 查重，不重复建书。
    page._submit_import([str(p)])
    _wait(repo)

    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1
    assert len(reader.list_tasks(task_type=IMPORT_TASK_TYPE)) == 2


# ---------------------------------------------------------------- ZIP 受理 / 穿越拒绝

def test_zip_import_ingested(env, qapp):
    db, svc, repo, scheduler, paths = env
    members = {"沈既明-北岸来信.txt": (BODY + "全文完").encode("utf-8")}
    archive = paths.library / "合集.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(zipfile.ZipInfo(name), data)

    reader = TaskReader(db)
    page = _make_page(reader, scheduler, paths)
    page._submit_import([str(archive)])
    _wait(repo)
    page.refresh()

    assert _count(db, BookRow) == 1
    result = reader.get_result(reader.list_tasks(task_type=IMPORT_TASK_TYPE)[0].task_id)
    counts = result["detail"].get("counts") or {}
    assert counts.get("ingested") == 1


def test_zip_traversal_member_rejected_no_escape(env, qapp, tmp_path: Path):
    db, svc, repo, scheduler, paths = env
    archive = paths.library / "穿越.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("../../evil.txt", b"evil")

    reader = TaskReader(db)
    page = _make_page(reader, scheduler, paths)
    page._submit_import([str(archive)])
    _wait(repo)

    assert _count(db, BookRow) == 0
    assert not (tmp_path / "evil.txt").exists()
    result = reader.get_result(reader.list_tasks(task_type=IMPORT_TASK_TYPE)[0].task_id)
    states = {it.get("state") for it in result["detail"].get("results", [])}
    assert states <= {"unsupported", "failed", "archive"}


# ---------------------------------------------------------------- 结果回看 / 兜底

def test_result_review_groups_match_real_report(env, qapp):
    db, svc, repo, scheduler, paths = env
    _write(paths, "甲-一本.txt", BODY + "全文完")
    (paths.library / "附.rar").write_bytes(b"fake-rar")

    reader = TaskReader(db)
    page = _make_page(reader, scheduler, paths)
    page._submit_import([str(paths.library)])
    _wait(repo)

    task = reader.list_tasks(task_type=IMPORT_TASK_TYPE)[0]
    result = reader.get_result(task.task_id)
    assert result is not None
    items = result["detail"].get("results", [])
    states = {it.get("state") for it in items}
    assert "ingested" in states and "unsupported" in states

    # 只读回看弹窗由真实结果构造，不补造条目。
    from PySide6.QtWidgets import QLabel
    from ncm2.ui.pages.import_page import ImportResultDialog
    dialog = ImportResultDialog(result, presentation=None)
    body_text = " ".join(label.text() for label in dialog.findChildren(QLabel))
    assert "甲-一本.txt" in body_text


def test_empty_import_record_guard(env, qapp):
    db, svc, repo, scheduler, paths = env
    reader = TaskReader(db)
    page = _make_page(reader, scheduler, paths)
    page.refresh()
    assert page.table.rowCount() == 0
    # 无记录时点回看：兜底提示，不抛异常、不造数据。
    page._show_last_result()
    assert page.table.rowCount() == 0


# ---------------------------------------------------------------- 生产绑定 / 隐私 / 只读

def test_production_binding_missing_fails_closed(env, qapp):
    db, svc, repo, scheduler, paths = env
    _write(paths, "待绑定-一本.txt", BODY)

    reader = TaskReader(db)
    # 生产形态注入 grant_tasks（非 None）：挂账①未接通，不在无授权绑定下创建入库任务。
    page = _make_page(reader, scheduler, paths, grant_tasks=object(),
                      runtime_mode=RUNTIME_PRODUCTION)
    page._submit_import([str(paths.library / "待绑定-一本.txt")])

    # 未入队：无导入任务、无落库记录。
    assert reader.list_tasks(task_type=IMPORT_TASK_TYPE) == []
    assert _count(db, BookRow) == 0


def test_privacy_redaction_on_import_list(env, qapp):
    from ncm2.ui.presentation import PresentationController
    db, svc, repo, scheduler, paths = env
    _write(paths, "隐私-北岸来信.txt", BODY + "全文完")

    pres = PresentationController(privacy=True)
    reader = TaskReader(db)
    page = _make_page(reader, scheduler, paths, pres=pres)
    page._submit_import([str(paths.library / "隐私-北岸来信.txt")])
    _wait(repo)
    page.refresh()

    assert page.table.rowCount() == 1
    # 隐私模式下任务名 / 摘要走脱敏，不把原始书名明文塞进展示层。
    row_text = " ".join(page.table.item(0, c).text() for c in range(page.table.columnCount()))
    assert "北岸来信" not in row_text
    assert "资料整理任务" in row_text


def test_refresh_does_not_write_database(env, qapp):
    db, svc, repo, scheduler, paths = env
    _write(paths, "刷新-一本.txt", BODY)

    reader = TaskReader(db)
    page = _make_page(reader, scheduler, paths)
    page._submit_import([str(paths.library)])
    _wait(repo)
    before = _count(db, BookRow)
    page.refresh()
    page.refresh_presentation()
    after = _count(db, BookRow)
    assert before == after


# ---------------------------------------------------------------- R1：未知状态 / 最近任务确定化

def _register_task(repo, db, name, created_at, detail=None):
    """直接落一条导入任务记录（不跑 handler）；可控制创建时间与终态结果。"""
    rec = repo.create(task_type=IMPORT_TASK_TYPE, name=name, params={"paths": []})
    with db.session() as s:
        row = s.get(TaskRecord, rec.task_id)
        row.created_at = created_at
    if detail is not None:
        repo.transition(rec.task_id, TaskStatus.QUEUED)
        repo.transition(rec.task_id, TaskStatus.RUNNING)
        repo.finalize(
            rec.task_id, TaskStatus.SUCCEEDED, "succeeded",
            summary=name, detail=detail,
        )
    return rec


def test_unknown_state_group_shown_with_raw_value(env, qapp):
    db, svc, repo, scheduler, paths = env
    reader = TaskReader(db)
    result = {
        "outcome": "succeeded", "summary": "一批",
        "detail": {"results": [
            {"state": "ingested", "original_name": "甲-一本.txt", "title": "山中来信", "author": "林晚照", "reason": ""},
            {"state": "custom_unknown", "original_name": "乙-杂项.txt", "title": "待定集", "author": "佚名", "reason": "未知归类"},
        ]},
    }
    from ncm2.ui.pages.import_page import ImportResultDialog
    dialog = ImportResultDialog(result, presentation=None)
    labels = [lab.text() for lab in dialog.findChildren(QLabel)]
    text = " ".join(labels)

    # 未知真实状态原样展示，含原始状态值与真实条目内容；未被映射成已知状态。
    assert "custom_unknown" in text
    assert "乙-杂项.txt" in text
    # 已知状态标签仍在，且排在未知状态之前。
    assert "已入库（1）" in text
    known_idx = next(i for i, t in enumerate(labels) if t.startswith("已入库"))
    unknown_idx = next(i for i, t in enumerate(labels) if "custom_unknown" in t)
    assert known_idx < unknown_idx


def test_unknown_state_redacted_in_privacy(env, qapp):
    db, svc, repo, scheduler, paths = env
    reader = TaskReader(db)
    result = {
        "outcome": "succeeded", "summary": "一批",
        "detail": {"results": [
            {"state": "custom_unknown", "original_name": "乙-杂项.txt", "title": "待定集", "author": "佚名", "reason": "未知归类"},
        ]},
    }
    from ncm2.ui.presentation import PresentationController
    from ncm2.ui.pages.import_page import ImportResultDialog
    pres = PresentationController(privacy=True)
    dialog = ImportResultDialog(result, presentation=pres)
    text = " ".join(lab.text() for lab in dialog.findChildren(QLabel))

    # 隐私模式下条目名称 / 标题 / 作者被脱敏；状态原值保留。
    assert "乙-杂项" not in text
    assert "待定集" not in text
    assert "custom_unknown" in text


def test_last_result_picks_most_recent_no_fallback(env, qapp):
    db, svc, repo, scheduler, paths = env
    t1 = _register_task(
        repo, db, "早批次", datetime(2026, 1, 1, 9, 0, 0),
        detail={"results": [{"state": "ingested", "original_name": "早-一本.txt"}]},
    )
    # 最晚任务尚无终态结果。
    t2 = _register_task(repo, db, "晚批次", datetime(2026, 1, 1, 10, 0, 0), detail=None)

    reader = TaskReader(db)
    ordered = ImportPage._ordered_tasks(reader.list_tasks(task_type=IMPORT_TASK_TYPE))
    assert ordered[-1].task_id == t2.task_id
    assert reader.get_result(t1.task_id) is not None
    assert reader.get_result(t2.task_id) is None

    # 最新任务无结果时不回退到更早批次：不打开任何结果弹窗。
    import ncm2.ui.pages.import_page as ip
    opened = []

    class _Cap:
        def __init__(self, result, presentation=None, parent=None):
            opened.append(result)

    orig = ip.ImportResultDialog
    ip.ImportResultDialog = _Cap
    try:
        page = _make_page(reader, scheduler, paths)
        page._show_last_result()
    finally:
        ip.ImportResultDialog = orig
    assert opened == []


def test_same_timestamp_tasks_stable_order(env, qapp):
    db, svc, repo, scheduler, paths = env
    ts = datetime(2026, 1, 1, 10, 0, 0)
    a = _register_task(
        repo, db, "甲", ts,
        detail={"results": [{"state": "ingested", "original_name": "甲.txt"}]},
    )
    b = _register_task(
        repo, db, "乙", ts,
        detail={"results": [{"state": "ingested", "original_name": "乙.txt"}]},
    )

    reader = TaskReader(db)
    r1 = [t.task_id for t in ImportPage._ordered_tasks(reader.list_tasks(task_type=IMPORT_TASK_TYPE))]
    r2 = [t.task_id for t in ImportPage._ordered_tasks(reader.list_tasks(task_type=IMPORT_TASK_TYPE))]
    # 重复查询结果一致；同刻以 task_id 稳定兜底。
    assert r1 == r2
    assert r1[-1] == sorted([a.task_id, b.task_id])[-1]
