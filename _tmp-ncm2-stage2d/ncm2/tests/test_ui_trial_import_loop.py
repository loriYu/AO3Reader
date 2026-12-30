"""S-2 隔离试用形态：真实资料导入闭环 + 隔离 / fail-closed 证据。

链路与口径（不复用 seed 样例、不直插 BookRow、不直接构造任务结果）：
- 经 ``build_trial_application`` 装配隔离试用形态：独立 SQLite（``ncm2_trial.db``）、
  独立试用根目录；复用既有 ``IngestService`` / ``build_import_handler`` / 任务中心。
- 真实 TXT → 任务结果 → 库记录 → 列表 → 详情 → 元数据编辑保存 → 退出重建上下文重读。
- 隔离证据：越界路径、软链逃逸、非支持格式拒绝；同路径同哈希幂等；试用根目录外无写入。
- 生产形态 fail-closed：生产 ImportPage 拒绝提交；handler 注入生产 grant_tasks 即拒绝执行。

边界：隔离临时目录 + 隔离 SQLite；不连正式库、正式资料目录或真实云端；不触发上传 /
下载 / 删除 / 覆盖 / 迁移 / 对账 / 修复。
"""

from __future__ import annotations

import os
import time
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

from ncm2.config import RUNTIME_TRIAL, load_paths  # noqa: E402
from ncm2.context import AppContext  # noqa: E402
from ncm2.library.ingest.models import STATE_FAILED, STATE_INGESTED, STATE_SKIPPED, STATE_UNSUPPORTED  # noqa: E402
from ncm2.library.orm import BookRow  # noqa: E402
from ncm2.library.reader import LibraryReader  # noqa: E402
from ncm2.library.tasks_reader import TaskReader  # noqa: E402
from ncm2.tasks.grant_task_service import GrantTaskError  # noqa: E402
from ncm2.ui.dialogs import EditBookDialog  # noqa: E402
from ncm2.ui.pages.import_page import IMPORT_TASK_TYPE  # noqa: E402
from ncm2.ui.trial_app import build_trial_application  # noqa: E402
from symlink_seam import create_symlink_or_skip  # noqa: E402

BODY_A = "北山来信，铺陈情节与人物对话。" * 30 + "全文完"
BODY_B = "南山来信，另一组人物与情节。" * 30 + "全文完"
TERMINAL = {"succeeded", "failed"}


@pytest.fixture(scope="session")
def qapp():
    yield QApplication.instance() or QApplication([])


def _assemble_trial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(
        EditBookDialog, "exec",
        lambda self: QDialog.DialogCode.Accepted,
    )
    app = build_trial_application([])
    return app


def _wait_terminal(repo, timeout: float = 3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        tasks = repo.list(task_type=IMPORT_TASK_TYPE)
        if tasks and tasks[-1].status in TERMINAL:
            return tasks[-1]
        time.sleep(0.01)
    raise AssertionError("导入任务未进入终态")


def _results(task_reader, task):
    result = task_reader.get_result(task.task_id)
    assert result is not None
    return result["detail"].get("results", [])


# --------------------------------------------------------------------------- #
# 1. TXT 导入 → 详情 → 元数据编辑保存 → 退出重启重读
# --------------------------------------------------------------------------- #

def test_trial_txt_import_edit_restart_loop(qapp, tmp_path, monkeypatch):
    app = _assemble_trial(tmp_path, monkeypatch)
    try:
        paths = app.paths
        paths.library.mkdir(parents=True, exist_ok=True)
        txt = paths.library / "试用-北山来信.txt"
        txt.write_text(BODY_A, encoding="utf-8")

        assert app.reader.list_page()[1] == []
        app.window.import_page._submit_import([str(txt)])
        task = _wait_terminal(app.repo)
        items = _results(app.task_reader, task)
        ingested = [it for it in items if it["state"] == STATE_INGESTED]
        assert len(ingested) == 1
        book_id = ingested[0]["book_id"]
        assert book_id

        # 库记录：一本书。
        rows = app.reader.list_page()[1]
        assert len(rows) == 1 and rows[0].book_id == book_id

        # 详情入口打开 → 点击实际编辑按钮，触发 edit_requested → 主窗创建编辑对话框。
        app.window._open_detail(book_id)
        detail = app.window._current_detail
        assert detail is not None and detail.base.book_id == book_id
        app.window.detail_page.edit_btn.click()

        children = app.window.findChildren(EditBookDialog)
        assert children
        dialog = children[-1]
        dialog.title_edit.setText("试用闭环书名")
        dialog.author_edit.setText("试用闭环作者")
        dialog.summary_edit.setPlainText("试用闭环简介。")
        dialog.preview_btn.click()
        dialog.save_btn.click()

        # 退出详情回列表。
        app.window._back_to_library()

        # 退出试用装配，按同一隔离库路径重建上下文（模拟重启后重新读取）。
        app.close()

        reopen_ctx = AppContext(paths=load_paths(RUNTIME_TRIAL))
        reopen_db = reopen_ctx.attach_database()
        reopen_reader = LibraryReader(reopen_db)
        try:
            detail2 = reopen_reader.get_detail(book_id)
            rows2 = reopen_reader.list_page()[1]
            row2 = next(r for r in rows2 if r.book_id == book_id)
            assert detail2.base.title == row2.title == "试用闭环书名"
            assert detail2.base.author == row2.author == "试用闭环作者"
            assert detail2.summary == "试用闭环简介。"
        finally:
            reopen_ctx.close()
    finally:
        app.close()


# --------------------------------------------------------------------------- #
# 2. ZIP 与文件夹导入
# --------------------------------------------------------------------------- #

def test_trial_zip_and_folder_import(qapp, tmp_path, monkeypatch):
    app = _assemble_trial(tmp_path, monkeypatch)
    try:
        paths = app.paths
        paths.library.mkdir(parents=True, exist_ok=True)

        # 文件夹资料：一个子目录 + 一个 TXT。
        folder = paths.library / "文件夹资料"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "夹内正文.txt").write_text(BODY_B, encoding="utf-8")

        # ZIP 资料：包内一个 TXT。
        zpath = paths.library / "打包资料.zip"
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("包内正文.txt", BODY_A)

        app.window.import_page._submit_import([str(folder), str(zpath)])
        task = _wait_terminal(app.repo)
        items = _results(app.task_reader, task)
        ingested = [it for it in items if it["state"] == STATE_INGESTED]
        assert len(ingested) >= 2
        archive = [it for it in items if it["state"] == "archive"]
        assert archive, "ZIP 容器应有归档记账条目"
        # 失败条目不得被误报为成功。
        failed = [it for it in items if it["state"] == "failed"]
        assert failed == []
    finally:
        app.close()


# --------------------------------------------------------------------------- #
# 3. 隔离与守卫证据
# --------------------------------------------------------------------------- #

def test_trial_isolation_guards(qapp, tmp_path, monkeypatch):
    app = _assemble_trial(tmp_path, monkeypatch)
    try:
        paths = app.paths
        paths.library.mkdir(parents=True, exist_ok=True)

        # 3.1 试用根目录之外的普通 TXT：wide 口径允许作为只读来源导入。
        outside = tmp_path / "outside"
        outside.mkdir(parents=True, exist_ok=True)
        outside_file = outside / "外来-北山来信.txt"
        outside_file.write_text(BODY_A, encoding="utf-8")

        # 3.2 软链逃逸：库内软链指向库外，必须拒绝不跟随（path_blocked）。
        link = paths.library / "逃逸软链"
        create_symlink_or_skip(link, outside, target_is_directory=True)

        # 3.3 非支持格式（EPUB / RAR）必须拒绝（format_unsupported）。
        epub = paths.library / "电子书.epub"
        epub.write_text(BODY_A, encoding="utf-8")
        rar = paths.library / "压缩包.rar"
        rar.write_bytes(BODY_A.encode("utf-8"))

        app.window.import_page._submit_import(
            [str(outside_file), str(link), str(epub), str(rar)]
        )
        task = _wait_terminal(app.repo)
        items = _results(app.task_reader, task)

        ingested = [it for it in items if it["state"] == STATE_INGESTED]
        assert len(ingested) == 1
        assert ingested[0]["source_path"] == str(outside_file)

        rejected = [it for it in items if it["state"] == STATE_UNSUPPORTED]
        assert len(rejected) == 3
        link_hit = next(it for it in rejected if "逃逸软链" in it["source_path"])
        assert link_hit["reject_kind"] == "path_blocked"
        for it in rejected:
            assert it.get("reason")
        for it in rejected:
            if it["reject_kind"] == "format_unsupported":
                assert it["original_name"].endswith((".epub", ".rar"))

        # 试用根目录外不产生新写入：outside 内仍只有 planted 的外来文件。
        outside_after = sorted(p.name for p in outside.iterdir())
        assert outside_after == ["外来-北山来信.txt"]

        # 3.4 同路径同哈希幂等：同一 TXT 第二次导入应为 skipped。
        txt = paths.library / "幂等.txt"
        txt.write_text(BODY_B, encoding="utf-8")
        app.window.import_page._submit_import([str(txt)])
        t1 = _wait_terminal(app.repo)
        first = [it for it in _results(app.task_reader, t1) if it["source_path"] == str(txt)]
        assert first and first[0]["state"] == STATE_INGESTED

        app.window.import_page._submit_import([str(txt)])
        t2 = _wait_terminal(app.repo)
        second = [it for it in _results(app.task_reader, t2) if it["source_path"] == str(txt)]
        assert second and second[0]["state"] == STATE_SKIPPED
    finally:
        app.close()


# --------------------------------------------------------------------------- #
# 3b. wide 口径：外部目录 / 文件夹 / ZIP 正常读取
# --------------------------------------------------------------------------- #

def test_trial_wide_external_txt_folder_zip(qapp, tmp_path, monkeypatch):
    app = _assemble_trial(tmp_path, monkeypatch)
    try:
        downloads = tmp_path / "downloads"
        downloads.mkdir(parents=True, exist_ok=True)
        ext_txt = downloads / "外来-北山来信.txt"
        ext_txt.write_text(BODY_A, encoding="utf-8")

        folder = downloads / "夹内资料"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "夹内正文.txt").write_text(BODY_B, encoding="utf-8")

        zpath = downloads / "外来打包.zip"
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("包内正文.txt", "包内独立正文。" * 30 + "全文完")

        app.window.import_page._submit_import([str(ext_txt), str(folder), str(zpath)])
        task = _wait_terminal(app.repo)
        items = _results(app.task_reader, task)

        ingested = [it for it in items if it["state"] == STATE_INGESTED]
        assert len(ingested) >= 3
        archive = [it for it in items if it["state"] == "archive"]
        assert archive, "ZIP 容器应有归档记账条目"
        failed = [it for it in items if it["state"] == STATE_FAILED]
        assert failed == []
    finally:
        app.close()


# --------------------------------------------------------------------------- #
# 4. 生产形态 fail-closed：页面拒绝提交；handler 注入生产绑定即拒绝执行
# --------------------------------------------------------------------------- #

def test_production_import_failclosed(qapp, tmp_path, monkeypatch):
    ctx = AppContext(paths=load_paths(RUNTIME_TRIAL), isolated_test=True)
    db = ctx.attach_database()
    ctx.attach_protected_entry(db, isolated_test=True)
    reader = LibraryReader(db)
    task_reader = TaskReader(db)

    submitted: list[dict] = []
    fake_scheduler = type("FakeScheduler", (), {
        "submit": lambda self, **params: submitted.append(params),
    })()

    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        lambda *a, **k: warnings.append(a[2] if len(a) > 2 else a[-1]),
    )

    from ncm2.ui.pages.import_page import ImportPage
    page = ImportPage(
        task_reader, scheduler=fake_scheduler,
        grant_tasks=object(), paths=ctx.paths,
        runtime_mode="production",
    )
    page._submit_import(["/some/生产/路径.txt"])

    # 生产形态：不得创建入库任务，且给出授权绑定未接通提示。
    assert submitted == []
    assert any("授权绑定" in w for w in warnings)

    # handler 注入生产 grant_tasks 时拒绝执行入库写库（fail-closed）。
    from ncm2.library.ingest.service import IngestService
    from ncm2.library.ingest.handler import build_import_handler
    from ncm2.core.path_guard import PathGuard
    guard = PathGuard([ctx.paths.library, ctx.paths.archive, ctx.paths.temp])
    svc = IngestService(db, guard, ctx.paths)
    repo = app_repo = None
    from ncm2.tasks import TaskRepository
    repo = TaskRepository(db)
    handler = build_import_handler(svc, repo, grant_tasks=object())

    class _Task:
        task_id = "t-1"
        params_json = '{"paths": ["/x.txt"]}'

    with pytest.raises(GrantTaskError):
        handler(_Task(), None)
    ctx.close()


# --------------------------------------------------------------------------- #
# 5. 隐私脱敏：试用装配内隐私模式开启后，详情路径 / 文件名不外泄
# --------------------------------------------------------------------------- #

def test_trial_privacy_masking(qapp, tmp_path, monkeypatch):
    app = _assemble_trial(tmp_path, monkeypatch)
    try:
        paths = app.paths
        paths.library.mkdir(parents=True, exist_ok=True)
        txt = paths.library / "隐私-正文.txt"
        txt.write_text(BODY_A, encoding="utf-8")

        app.window.import_page._submit_import([str(txt)])
        task = _wait_terminal(app.repo)
        items = _results(app.task_reader, task)
        book_id = next(it["book_id"] for it in items if it["state"] == STATE_INGESTED)

        pres = app.window._pres
        pres.set_privacy_mode(True)
        assert pres.privacy_enabled

        app.window._open_detail(book_id)
        detail = app.window._current_detail
        # 隐私模式下路径 / 文件名经 presentation 脱敏，版本历史条目不出现库内绝对路径。
        detail_view = app.window.detail_page
        version_text = " ".join(
            detail_view.version_list.item(i).text()
            for i in range(detail_view.version_list.count())
        )
        assert str(paths.library) not in version_text
    finally:
        app.close()
