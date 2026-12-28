"""C2-C5-R3 广告清洗 UI 装配与使用闭环隔离 E2E 测试。

装配说明：``tmp_path`` 隔离 SQLite + 隔离资料目录，装配**真实** AdCleanService /
AdCleanPage / MainWindow / 试用应用链，不使用 mock 服务、假数据或静态结果。

覆盖：
- 服务装配与导航条件挂载；未注入服务不挂清洗入口；
- 真实 TXT 导入后收尾只读诊断留痕，不改正文 / 简介；诊断失败不回滚导入；
- 单本 / 批量扫描、命中明细与差异预览、drop / keep / edit 裁决；
- 未确认 / 取消不写回；确认后正文 / 简介 / 指纹真实一致；
- 备份恢复回读核验；批量逐本独立结果；空 scope 拒绝；
- 隐私模式隐藏正文 / 路径 / 备份路径 / 敏感诊断；
- 刷新 / 重启重读真实记录；资料库与详情页入口定位到正确 book_id；
- 准入闸门未装配（unavailable）不放行写回。

边界：不连正式库、正式资料目录或真实云端；不触发上传 / 下载 / 删除 / 覆盖 /
迁移 / 对账 / 修复；生产授权挂账①保持未解除。
"""

from __future__ import annotations

import os
import time
from datetime import datetime
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402
from sqlalchemy import select  # noqa: E402

from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.core.path_guard import PathGuard  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library.ad_clean_service import AdCleanService  # noqa: E402
from ncm2.library.orm import (  # noqa: E402
    AD_SCAN_PREVIEWED,
    AD_SCAN_REJECTED,
    AD_SCAN_RESTORED,
    AD_SCAN_WRITTEN,
    AdScanRow,
    BookFileRow,
    BookRow,
)
from ncm2.library.reader import LibraryReader  # noqa: E402
from ncm2.library.tasks_reader import TaskReader  # noqa: E402
from ncm2.library.writer import LibraryWriter  # noqa: E402
from ncm2.rules.rule_store import AdRuleStore  # noqa: E402
from ncm2.rules.service import RuleDiagnosisService  # noqa: E402
from ncm2.security import DecisionStatus, LocalModeProvider, PolicyGate  # noqa: E402
from ncm2.security.entry_point import ProtectedOperationEntry  # noqa: E402
from ncm2.security.issuer import PermitIssuer  # noqa: E402
from ncm2.security.sec_context import SecurityContext  # noqa: E402
from ncm2.ui.main_window import MainWindow  # noqa: E402
from ncm2.ui.pages.ad_clean_page import AdCleanPage  # noqa: E402
from ncm2.ui.presentation import PresentationController  # noqa: E402

BODY = "\n".join([
    "第一章 正常开场",
    "这是一段正常的剧情正文，描写人物与场景，不含任何引流信息。",
    "加微信 vx: abcdefgh 加群领资源",
    "第二段继续推进剧情，人物对话自然推进故事。",
])
SUMMARY = "【快穿】这是作品简介，加群 QQ：123456789"

TERMINAL = {"succeeded", "failed"}


class _AllowedDecision:
    allowed = True
    status = DecisionStatus.ALLOWED
    is_denied = False
    reason = ""


class _AllowGate:
    """隔离测试用放行闸门：仅用于让 UI 写入口处于 enabled；服务层 fail-closed 不变。"""

    def decide(self, **_kwargs):  # noqa: ANN001
        return _AllowedDecision()


def _make_paths(tmp: Path) -> object:
    class P:
        root = tmp
        library = tmp / "library"
        archive = tmp / "archive"
        temp = tmp / "temp"
    P.library.mkdir(parents=True, exist_ok=True)
    P.archive.mkdir(parents=True, exist_ok=True)
    P.temp.mkdir(parents=True, exist_ok=True)
    return P()


def _make_entry(tmp: Path, db: Database) -> ProtectedOperationEntry:
    guard = PathGuard([tmp / "library", tmp / "archive", tmp / "temp"])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    return ProtectedOperationEntry(
        guard, hs, PermitIssuer(ctx), ctx, tmp / "archive",
        database=db, isolated_test=True,
    )


def _seed_book(db: Database, paths, *, book_id: str = "b1",
               body: str = BODY, summary: str = SUMMARY) -> str:
    fpath = paths.library / f"{book_id}.txt"
    raw = body.encode("utf-8")
    fpath.write_bytes(raw)
    sha = HashService.hash_bytes(raw)
    now = datetime.now()
    with db.session() as s:
        s.add(BookRow(
            book_id=book_id, title="测试书", author="佚名", sort_title="测试书",
            sort_author="佚名", summary=summary, tags="", series="",
            completion="未知", rating=0, confirmed=True, needs_confirm=False,
            source_platform="测试", body_cleaned=False, title_flagged=False,
            author_pending=False, created_at=now, updated_at=now,
        ))
        s.add(BookFileRow(
            file_id=f"{book_id}-f1", book_id=book_id,
            source_path=str(fpath), sha256=sha, size=len(raw),
            original_name=f"{book_id}.txt", chars=len(body), chapter_count=1,
            last_chapter="第一章", created_at=now, updated_at=now,
        ))
    return str(fpath)


@pytest.fixture(scope="session")
def qapp():
    yield QApplication.instance() or QApplication([])


@pytest.fixture()
def env(tmp_path: Path):
    db = Database(tmp_path / "r3.db")
    db.create_all()
    paths = _make_paths(tmp_path)
    entry = _make_entry(tmp_path, db)
    writer = LibraryWriter(db, entry)
    rule_store = AdRuleStore(db)
    diagnosis = RuleDiagnosisService(gateway=None, rule_store=rule_store)
    svc = AdCleanService(
        db, diagnosis_service=diagnosis, writer=writer,
        entry=entry, paths=paths, hash_service=HashService(),
    )
    pres = PresentationController(gate=_AllowGate())
    page = AdCleanPage(svc, presentation=pres)
    yield db, svc, rule_store, paths, page, pres
    db.close()


def _select_first(page: AdCleanPage) -> None:
    item = page.scan_list.item(0, 1)
    assert item is not None
    page._on_item_clicked(item)


def _scan_rows(db: Database) -> list[AdScanRow]:
    with db.session() as s:
        return list(s.scalars(select(AdScanRow)).all())


# ---------------------------------------------------------------- 装配 / 导航

def test_window_mounts_ad_clean_when_service_injected(qapp, env):
    db, svc, _, paths, _, _ = env
    _seed_book(db, paths)
    reader = LibraryReader(db)
    window = MainWindow(reader, TaskReader(db), ad_clean_service=svc)
    labels = [window.nav.item(i).text() for i in range(window.nav.count())]
    assert "广告清洗" in labels
    assert window.ad_clean_page is not None
    window.close()


def test_window_hides_ad_clean_when_service_none(qapp, tmp_path: Path):
    db = Database(tmp_path / "nav.db")
    db.create_all()
    window = MainWindow(LibraryReader(db), TaskReader(db))
    labels = [window.nav.item(i).text() for i in range(window.nav.count())]
    assert "广告清洗" not in labels
    assert window.ad_clean_page is None
    db.close()


def test_trial_assembles_ad_clean_page(qapp, tmp_path, monkeypatch):
    from ncm2.ui.trial_app import build_trial_application
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))
    app = build_trial_application([])
    try:
        assert app.ad_clean_service is not None
        assert app.window.ad_clean_page is not None
        labels = [app.window.nav.item(i).text() for i in range(app.window.nav.count())]
        assert "广告清洗" in labels
    finally:
        app.close()


# ---------------------------------------------------------------- 导入后只读诊断

def test_import_post_diagnosis_leaves_readonly_record(qapp, tmp_path, monkeypatch):
    from ncm2.ui.trial_app import build_trial_application
    from ncm2.ui.pages.import_page import IMPORT_TASK_TYPE
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))
    app = build_trial_application([])
    try:
        paths = app.paths
        paths.library.mkdir(parents=True, exist_ok=True)
        txt = paths.library / "导入诊断.txt"
        raw = BODY.encode("utf-8")
        txt.write_bytes(raw)

        app.window.import_page._submit_import([str(txt)])
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            tasks = app.repo.list(task_type=IMPORT_TASK_TYPE)
            if tasks and tasks[-1].status in TERMINAL:
                break
            time.sleep(0.01)
        else:
            raise AssertionError("导入任务未进入终态")
        task = tasks[-1]
        detail = app.task_reader.get_result(task.task_id)["detail"]
        results = detail["results"]
        book_id = next(it["book_id"] for it in results if it["state"] == "ingested")
        assert book_id

        # 收尾只读诊断留下扫描记录（previewed），没有写回 / 恢复记录。
        rows = _scan_rows(app.db)
        assert len(rows) == 1
        row = rows[0]
        assert row.book_id == book_id
        assert row.status == AD_SCAN_PREVIEWED
        assert row.backup_path in (None, "")  # 未写回 => 无备份

        # 正文与简介均未被自动修改：该 TXT 无简介元数据，ingest 落库 summary 为空，
        # 诊断只读留痕，不得把清洗建议写回简介。
        assert txt.read_bytes() == raw
        with app.db.session() as s:
            book = s.get(BookRow, book_id)
            assert book.summary == ""
    finally:
        app.close()


def test_import_diagnosis_failure_does_not_rollback(qapp, tmp_path, monkeypatch):
    from ncm2.ui.trial_app import build_trial_application
    from ncm2.ui.pages.import_page import IMPORT_TASK_TYPE
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))
    app = build_trial_application([])
    try:
        def boom(_book_ids):
            raise RuntimeError("诊断留痕失败")

        app.ad_clean_service.scan_books = boom  # type: ignore[method-assign]
        paths = app.paths
        paths.library.mkdir(parents=True, exist_ok=True)
        txt = paths.library / "诊断失败.txt"
        txt.write_text(BODY, encoding="utf-8")

        app.window.import_page._submit_import([str(txt)])
        deadline = time.monotonic() + 3.0
        tasks = []
        while time.monotonic() < deadline:
            tasks = app.repo.list(task_type=IMPORT_TASK_TYPE)
            if tasks and tasks[-1].status in TERMINAL:
                break
            time.sleep(0.01)
        assert tasks and tasks[-1].status == "succeeded"
        detail = app.task_reader.get_result(tasks[-1].task_id)["detail"]
        diag = detail.get("ad_diagnosis")
        assert diag and diag["error"]  # 脱敏失败记录留痕
        # 导入仍然成功落库，未被诊断失败回滚。
        rows = app.reader.list_page()[1]
        assert len(rows) == 1
    finally:
        app.close()


# ---------------------------------------------------------------- 单本扫描 / 预览 / 裁决

def test_page_single_scan_preview_and_confirm_writes(qapp, env):
    db, svc, _, paths, page, _ = env
    path = _seed_book(db, paths)
    before = Path(path).read_bytes()

    page.book_id_edit.setText("b1")
    page.scan_single_btn.click()
    assert page.scan_count() == 1
    _select_first(page)
    assert page._preview is not None
    assert page.issues_table.rowCount() >= 1

    # 对首条命中用 drop 裁决。
    combo = page.issues_table.cellWidget(0, 6)
    combo.setCurrentText("drop")
    page.confirm_single_btn.click()

    results = page.batch_results()
    assert len(results) == 1
    assert results[0]["outcome"] == "success", results[0]["reason"]
    assert results[0]["changed"] is True

    raw = Path(path).read_bytes()
    assert raw != before  # 正文已真实写回
    with db.session() as s:
        book = s.get(BookRow, "b1")
        f = s.get(BookFileRow, "b1-f1")
        scan = s.get(AdScanRow, page.current_scan_id())
        assert f.sha256 == HashService.hash_bytes(raw)
        assert f.size == len(raw)
        assert scan.status == AD_SCAN_WRITTEN
        assert book.summary == scan.cleaned_summary
        assert book.summary != SUMMARY


def test_page_cancel_does_not_write(qapp, env):
    db, svc, _, paths, page, _ = env
    path = _seed_book(db, paths)
    before = Path(path).read_bytes()

    page.book_id_edit.setText("b1")
    page.scan_single_btn.click()
    _select_first(page)
    page.cancel_btn.click()

    results = page.batch_results()
    assert results[0]["outcome"] == "success"
    assert Path(path).read_bytes() == before
    with db.session() as s:
        row = s.get(AdScanRow, page.current_scan_id())
        assert row.status == AD_SCAN_REJECTED


def test_page_batch_independent_results(qapp, env):
    db, svc, _, paths, page, _ = env
    _seed_book(db, paths, book_id="b1")
    _seed_book(db, paths, book_id="b2")

    page.scan_all_btn.click()
    assert page.scan_count() == 2
    # 逐本打开预览，纳入批量白名单。
    for row in range(page.scan_list.rowCount()):
        page._on_item_clicked(page.scan_list.item(row, 1))
    assert len(page.previewed_scan_ids()) == 2
    # 勾选两本纳入批量。
    for row in range(page.scan_list.rowCount()):
        page.scan_list.cellWidget(row, 0).setChecked(True)

    page.confirm_batch_btn.click()
    results = page.batch_results()
    assert len(results) == 2
    outcomes = {r["outcome"] for r in results}
    assert outcomes == {"success"}  # 两本均成功；逐本独立结果
    for r in results:
        assert r["book_id"] in {"b1", "b2"}
    with db.session() as s:
        rows = list(s.scalars(select(AdScanRow).where(AdScanRow.status == AD_SCAN_WRITTEN)))
        assert len(rows) == 2


def test_page_batch_empty_scope_rejected(qapp, env):
    db, svc, _, paths, page, _ = env
    _seed_book(db, paths, book_id="b1")
    page.scan_all_btn.click()
    # 不勾选任何记录 => 空 scope，整批拒绝，不写回。
    page.confirm_batch_btn.click()
    results = page.batch_results()
    assert results == []
    with db.session() as s:
        rows = list(s.scalars(select(AdScanRow)))
        assert all(r.status == AD_SCAN_PREVIEWED for r in rows)


def test_page_restore_readback_consistent(qapp, env):
    db, svc, _, paths, page, _ = env
    path = _seed_book(db, paths)
    original = Path(path).read_bytes()

    page.book_id_edit.setText("b1")
    page.scan_single_btn.click()
    _select_first(page)
    page.confirm_single_btn.click()
    assert Path(path).read_bytes() != original

    page.restore_btn.click()
    results = page.batch_results()
    assert results[0]["outcome"] == "success", results[0]["reason"]

    restored = Path(path).read_bytes()
    assert restored == original
    with db.session() as s:
        scan = s.get(AdScanRow, page.current_scan_id())
        f = s.get(BookFileRow, "b1-f1")
        assert scan.status == AD_SCAN_RESTORED
        assert f.sha256 == HashService.hash_bytes(original)
        assert f.size == len(original)


def test_page_privacy_masks_body_paths(qapp, env):
    db, svc, _, paths, page, pres = env
    _seed_book(db, paths)
    page.book_id_edit.setText("b1")
    page.scan_single_btn.click()
    _select_first(page)

    pres.set_privacy_mode(True)
    page.refresh_presentation()

    body_hidden = pres.preview_hidden()
    assert page.original_body_view.toPlainText() == body_hidden
    assert page.cleaned_body_view.toPlainText() == body_hidden
    # 备份路径 / 正文广告原文不出现在页面任何文本里。
    all_text = " ".join([
        page.backup_label.text(), page.book_label.text(), page.status_label.text(),
        page.original_summary_view.toPlainText(), page.cleaned_summary_view.toPlainText(),
    ])
    assert "abcdefgh" not in all_text
    for row in range(page.issues_table.rowCount()):
        for col in (4, 5):
            item = page.issues_table.item(row, col)
            assert item is None or "abcdefgh" not in item.text()


def test_page_open_book_locates_latest(qapp, env):
    db, svc, _, paths, page, _ = env
    _seed_book(db, paths)
    page.book_id_edit.setText("b1")
    page.scan_single_btn.click()
    latest = svc.latest_scan_for_book("b1")
    assert latest is not None

    page.open_book("b1")
    assert page.current_scan_id() == latest["scan_id"]


def test_page_refresh_rereads_real_state(qapp, env):
    db, svc, _, paths, page, _ = env
    _seed_book(db, paths)
    page.book_id_edit.setText("b1")
    page.scan_single_btn.click()
    assert page.scan_count() == 1
    # 页面内存清空后 refresh 从服务真实重读。
    page._scans.clear()
    page.refresh()
    assert page.scan_count() == 1


def test_restart_reload_keeps_written_state(qapp, env, tmp_path):
    db, svc, _, paths, page, _ = env
    path = _seed_book(db, paths)
    original = Path(path).read_bytes()
    page.book_id_edit.setText("b1")
    page.scan_single_btn.click()
    _select_first(page)
    page.confirm_single_btn.click()
    assert Path(path).read_bytes() != original

    db.close()
    # 同一隔离库 / 同一目录重新装配（模拟重启），重读真实状态。
    reopen_db = Database(tmp_path / "r3.db")
    reopen_paths = _make_paths(tmp_path)
    reopen_entry = _make_entry(tmp_path, reopen_db)
    reopen_writer = LibraryWriter(reopen_db, reopen_entry)
    reopen_store = AdRuleStore(reopen_db)
    reopen_diag = RuleDiagnosisService(gateway=None, rule_store=reopen_store)
    reopen_svc = AdCleanService(
        reopen_db, diagnosis_service=reopen_diag, writer=reopen_writer,
        entry=reopen_entry, paths=reopen_paths, hash_service=HashService(),
    )
    latest = reopen_svc.latest_scan_for_book("b1")
    assert latest is not None
    assert latest["status"] == AD_SCAN_WRITTEN
    reopen_db.close()


# ---------------------------------------------------------------- 入口贯通

def test_library_and_detail_entry_targets_book(qapp, env):
    db, svc, _, paths, _, _ = env
    _seed_book(db, paths, book_id="b1")
    svc.scan_books(["b1"])  # 先产生既有诊断记录
    reader = LibraryReader(db)
    window = MainWindow(reader, TaskReader(db), ad_clean_service=svc)
    try:
        # 详情页入口。
        window._open_detail("b1")
        assert window._current_detail.base.book_id == "b1"
        window.detail_page.ad_clean_btn.click()
        assert window.ad_clean_page.current_scan_id() is not None
        latest = svc.latest_scan_for_book("b1")
        assert latest is not None
        assert window.ad_clean_page.current_scan_id() == latest["scan_id"]
    finally:
        window.close()


# ---------------------------------------------------------------- 准入闸门

def test_unavailable_admission_blocks_write(qapp, tmp_path):
    db = Database(tmp_path / "unavailable.db")
    db.create_all()
    paths = _make_paths(tmp_path)
    entry = _make_entry(tmp_path, db)
    writer = LibraryWriter(db, entry)
    store = AdRuleStore(db)
    diagnosis = RuleDiagnosisService(gateway=None, rule_store=store)
    svc = AdCleanService(
        db, diagnosis_service=diagnosis, writer=writer,
        entry=entry, paths=paths, hash_service=HashService(),
    )
    # 默认 PresentationController：闸门未装配 => unavailable，不放行写回。
    page = AdCleanPage(svc, presentation=PresentationController())
    assert page._action_allowed() is False
    assert not page.confirm_single_btn.isEnabled()
    assert not page.confirm_batch_btn.isEnabled()
    db.close()


# ---------------------------------------------------------------- 裁决输出

def test_decisions_drop_keep_edit_outputs(qapp, env):
    import json
    db, svc, _, paths, page, _ = env
    _seed_book(db, paths, book_id="b1")
    page.book_id_edit.setText("b1")
    page.scan_single_btn.click()
    _select_first(page)
    issues = page._preview["body_issues"]
    assert issues

    combo = page.issues_table.cellWidget(0, 6)
    edit_edit = page.issues_table.cellWidget(0, 7)
    line_no = int(issues[0]["line_no"])

    # keep：保留夹缝片段，裁决收集为 keep（正文清洗口径由服务层 R1 用例覆盖）。
    combo.setCurrentText("keep")
    decisions = page._collect_decisions(page.current_scan_id())
    assert decisions[line_no] == {"action": "keep", "text": ""}

    # edit：裁决文本随确认落库。
    combo.setCurrentText("edit")
    edit_edit.setText("替换后的保留行")
    decisions = page._collect_decisions(page.current_scan_id())
    assert decisions[line_no] == {"action": "edit", "text": "替换后的保留行"}

    page.confirm_single_btn.click()
    res = page.batch_results()[0]
    assert res["outcome"] == "success", res["reason"]

    # 裁决随扫描记录留痕：edit 动作与裁决文本落库。
    with db.session() as s:
        scan = s.get(AdScanRow, page.current_scan_id())
        stored = json.loads(scan.decision_json)
    assert stored[str(line_no)]["action"] == "edit"
    assert stored[str(line_no)]["text"] == "替换后的保留行"


# ---------------------------------------------------------------- R3-R1 准入装配与批量白名单

def test_main_window_propagates_policy_gate_to_presentation(tmp_path: Path):
    """MainWindow 接收真实 policy_gate 后，PresentationController 必须持有同一个闸门。"""
    db = Database(tmp_path / "gate.db")
    db.create_all()
    gate = PolicyGate(LocalModeProvider(mode="home", authorization="rw", available=True))
    window = MainWindow(
        LibraryReader(db), TaskReader(db), policy_gate=gate,
        ad_clean_service=None,
    )
    try:
        assert window._pres._gate is gate
    finally:
        window.close()
        db.close()


def test_gate_decision_drives_ad_page_admission(qapp, env):
    """允许 => 启用；无闸门 unavailable / 只读 denied => 不放行。"""
    db, svc, _, _, _, _ = env

    allowed = PresentationController(
        PolicyGate(LocalModeProvider(mode="home", authorization="rw", available=True))
    )
    page_ok = AdCleanPage(svc, presentation=allowed)
    assert page_ok._action_allowed() is True

    no_gate = PresentationController()  # 闸门未装配 => unavailable
    page_unavail = AdCleanPage(svc, presentation=no_gate)
    assert page_unavail._action_allowed() is False

    ro_gate = PolicyGate(
        LocalModeProvider(mode="home", authorization="ro", available=True)
    )
    page_ro = AdCleanPage(svc, presentation=PresentationController(ro_gate))
    assert page_ro._action_allowed() is False


def test_batch_rejected_when_not_all_previewed(qapp, env):
    """两本勾选，仅打开第一本预览 => 整批拒绝，两本正文均不得变化。"""
    db, svc, _, paths, page, _ = env
    _seed_book(db, paths, book_id="b1")
    _seed_book(db, paths, book_id="b2")
    page.scan_all_btn.click()
    assert page.scan_count() == 2

    before = {
        row: (paths.library / f"{row}.txt").read_bytes()
        for row in ("b1", "b2")
    }
    # 只打开第一本预览。
    first = page.scan_list.item(0, 1)
    page._on_item_clicked(first)
    assert page.previewed_scan_ids() == {first.data(Qt.UserRole)}

    for row in range(page.scan_list.rowCount()):
        page.scan_list.cellWidget(row, 0).setChecked(True)
    page.confirm_batch_btn.click()

    results = page.batch_results()
    assert results == []
    for row in ("b1", "b2"):
        assert (paths.library / f"{row}.txt").read_bytes() == before[row]
    with db.session() as s:
        rows = list(s.scalars(select(AdScanRow)))
        assert all(r.status == AD_SCAN_PREVIEWED for r in rows)


def test_batch_allowed_after_all_previewed(qapp, env):
    """第二本补开预览后，两本均在白名单内，批量确认才执行成功。"""
    db, svc, _, paths, page, _ = env
    _seed_book(db, paths, book_id="b1")
    _seed_book(db, paths, book_id="b2")
    page.scan_all_btn.click()
    assert page.scan_count() == 2

    # 先只开第一本，批量拒绝。
    page._on_item_clicked(page.scan_list.item(0, 1))
    for row in range(page.scan_list.rowCount()):
        page.scan_list.cellWidget(row, 0).setChecked(True)
    page.confirm_batch_btn.click()
    assert page.batch_results() == []

    # 再打开第二本预览。
    page._on_item_clicked(page.scan_list.item(1, 1))
    assert len(page.previewed_scan_ids()) == 2
    page.confirm_batch_btn.click()

    results = page.batch_results()
    assert len(results) == 2
    assert {r["outcome"] for r in results} == {"success"}
    with db.session() as s:
        rows = list(s.scalars(select(AdScanRow).where(AdScanRow.status == AD_SCAN_WRITTEN)))
        assert len(rows) == 2


def test_refresh_does_not_grant_preview_eligibility(qapp, env):
    """刷新重读 / 重建页面后，仅从库读取的记录不自动获得预览资格。"""
    db, svc, _, paths, page, _ = env
    _seed_book(db, paths, book_id="b1")
    _seed_book(db, paths, book_id="b2")
    page.scan_all_btn.click()
    # 只打开第一本。
    page._on_item_clicked(page.scan_list.item(0, 1))
    previewed = set(page.previewed_scan_ids())
    assert len(previewed) == 1

    page.refresh()
    assert set(page.previewed_scan_ids()) == previewed

    # 重建一个新页面（模拟重开应用），白名单为空，不继承任何已读资格。
    fresh_page = AdCleanPage(svc, presentation=PresentationController())
    assert fresh_page.previewed_scan_ids() == set()


def test_failed_preview_not_whitelisted(qapp, env):
    """预览异常或不存在的 scan_id 不得进入白名单。"""
    db, svc, _, paths, page, _ = env
    _seed_book(db, paths, book_id="b1")
    page.book_id_edit.setText("b1")
    page.scan_single_btn.click()

    # 不存在的 scan_id。
    page._load_preview("no-such-scan")
    assert "no-such-scan" not in page.previewed_scan_ids()

    # 预览抛异常。
    original = svc.preview
    def boom(_scan_id):
        raise RuntimeError("读取诊断失败")
    svc.preview = boom  # type: ignore[method-assign]
    try:
        missing = next(iter(page._scans.keys()))
        page._load_preview(missing)
        assert missing not in page.previewed_scan_ids()
    finally:
        svc.preview = original


def test_library_entry_targets_latest_scan(qapp, env):
    """资料库入口按 book_id 定位该书最新扫描记录。"""
    db, svc, _, paths, _, _ = env
    _seed_book(db, paths, book_id="b1")
    svc.scan_books(["b1"])
    reader = LibraryReader(db)
    window = MainWindow(reader, TaskReader(db), ad_clean_service=svc)
    try:
        page = window.library_page
        # 选中 b1 行后触发资料库广告清洗入口。
        page.table.setCurrentCell(0, 0)
        page._on_ad_clean()
        latest = svc.latest_scan_for_book("b1")
        assert latest is not None
        assert window.ad_clean_page.current_scan_id() == latest["scan_id"]
    finally:
        window.close()


def test_trial_real_clean_and_restore_via_build_trial(qapp, tmp_path, monkeypatch):
    """build_trial_application 真实贯通：导入 → 诊断留痕 → 确认清洗 → 备份恢复。"""
    from ncm2.ui.trial_app import build_trial_application
    from ncm2.ui.pages.import_page import IMPORT_TASK_TYPE
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))

    app = build_trial_application([])
    try:
        paths = app.paths
        paths.library.mkdir(parents=True, exist_ok=True)
        raw = BODY.encode("utf-8")
        txt = paths.library / "试用清洗.txt"
        txt.write_bytes(raw)

        app.window.import_page._submit_import([str(txt)])
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            tasks = app.repo.list(task_type=IMPORT_TASK_TYPE)
            if tasks and tasks[-1].status in TERMINAL:
                break
            time.sleep(0.05)
        tasks = app.repo.list(task_type=IMPORT_TASK_TYPE)
        assert tasks and tasks[-1].status == "succeeded"

        scans = app.ad_clean_service.list_scans()
        assert scans, "导入收尾诊断未留下扫描记录"
        book_id = scans[0]["book_id"]

        page = app.window.ad_clean_page
        page.refresh()
        page._on_item_clicked(page.scan_list.item(0, 1))
        assert page.current_scan_id() == scans[0]["scan_id"]

        # drop 裁决清洗广告行。
        issues = page._preview["body_issues"]
        assert issues
        combo = page.issues_table.cellWidget(0, 6)
        combo.setCurrentText("drop")
        page.confirm_single_btn.click()
        res = page.batch_results()[0]
        assert res["outcome"] == "success", res["reason"]

        cleaned = txt.read_bytes()
        assert cleaned != raw
        with app.db.session() as s:
            file_rows = list(s.scalars(
                select(BookFileRow).where(BookFileRow.book_id == book_id)
            ))
            f = file_rows[-1]
            scan = s.get(AdScanRow, page.current_scan_id())
            assert scan.status == AD_SCAN_WRITTEN
            assert f.sha256 == HashService.hash_bytes(cleaned)
            assert f.size == len(cleaned)

        # 备份恢复：真实还原原件并核对 SHA256 / size。
        page.restore_btn.click()
        res = page.batch_results()[0]
        assert res["outcome"] == "success", res["reason"]
        restored = txt.read_bytes()
        assert restored == raw
        with app.db.session() as s:
            file_rows = list(s.scalars(
                select(BookFileRow).where(BookFileRow.book_id == book_id)
            ))
            f = file_rows[-1]
            scan = s.get(AdScanRow, page.current_scan_id())
            assert scan.status == AD_SCAN_RESTORED
            assert f.sha256 == HashService.hash_bytes(raw)
            assert f.size == len(raw)
    finally:
        app.close()

