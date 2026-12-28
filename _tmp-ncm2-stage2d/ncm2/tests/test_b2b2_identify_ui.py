"""B2-b/2 UI 真实交互切片 offscreen 测试：识别 / 简介 / 完结扫描受控闭环。

装配隔离 SQLite + 虚构夹具，把真实 ``IdentifyService`` / ``CompletionBatchService`` /
``PendingService`` 注入真实 ``IdentifyPage`` 与 ``MainWindow``，经实际控件勾选、预览、
应用按钮走既有 writer / 准入 / 审计 / 乐观并发链路。不使用 seed_sample，不直插 BookRow
冒充业务链路，不连正式库 / 正式资料目录 / 云端。

覆盖：
- 三作用域只读建议展示；预览不改动原始数据；
- 勾选 → 预览 → 应用闭环，落库并在页面重读后保持；
- 未预览直接应用被拒绝，数据库不变、不产生成功记录；
- 简介 changed 候选受控回填；same / empty / still_ad 候选不可勾选；
- 完结扫描只读建议、受控回写、送入待整理；
- 主窗口装配识别整理页与导航项。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.core.path_guard import PathGuard  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library.completion_batch_service import CompletionBatchService  # noqa: E402
from ncm2.library.completion_scan_service import CompletionScanService  # noqa: E402
from ncm2.library.identify_service import IdentifyService  # noqa: E402
from ncm2.library.orm import BookFileRow, BookRow  # noqa: E402
from ncm2.library.pending_service import PendingService  # noqa: E402
from ncm2.library.preview_service import PreviewService  # noqa: E402
from ncm2.library.reader import HistoryReader, LibraryReader  # noqa: E402
from ncm2.library.tasks_reader import TaskReader  # noqa: E402
from ncm2.library.writer import LibraryWriter  # noqa: E402
from ncm2.security.audit_service import AuditService  # noqa: E402
from ncm2.security.entry_point import ProtectedOperationEntry  # noqa: E402
from ncm2.security.issuer import PermitIssuer  # noqa: E402
from ncm2.security.sec_context import SecurityContext  # noqa: E402
from ncm2.ui.main_window import MainWindow  # noqa: E402
from ncm2.ui.pages.identify_page import IdentifyPage  # noqa: E402
from ncm2.ui.pages.pending_page import PendingPage  # noqa: E402
from ncm2.ui.presentation import PresentationController  # noqa: E402

B1 = "a10000000000000000000000000001"
B2 = "a10000000000000000000000000002"


class _Paths:
    def __init__(self, root: Path):
        self.root = root
        self.library = root / "library"
        self.archive = root / "archive"
        self.temp = root / "temp"
        for p in (self.library, self.archive, self.temp):
            p.mkdir(parents=True, exist_ok=True)


@pytest.fixture(scope="session")
def qapp():
    yield QApplication.instance() or QApplication([])


def _make_entry(tmp: Path, db: Database) -> ProtectedOperationEntry:
    guard = PathGuard([tmp / "library", tmp / "archive", tmp / "temp"])
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(
        guard, HashService(), issuer, ctx, tmp / "archive",
        database=db, isolated_test=True,
    )


def _seed_book(db: Database, paths: _Paths, *, book_id: str, original_name: str,
               title: str, author: str, summary: str = "", completion: str = "未知",
               body: str = "第一章 开场\n这是一段足够长的剧情正文，描写人物与场景推进情节。",
               subdir: str | None = None) -> None:
    fdir = paths.library / subdir if subdir else paths.library
    fdir.mkdir(parents=True, exist_ok=True)
    fpath = fdir / f"{book_id}.txt"
    raw = body.encode("utf-8")
    fpath.write_bytes(raw)
    sha = HashService.hash_bytes(raw)
    now = datetime.now()
    with db.session() as s:
        s.add(BookRow(
            book_id=book_id, title=title, author=author, sort_title=title,
            sort_author=author, summary=summary, tags="", series="",
            completion=completion, rating=0, confirmed=True, needs_confirm=False,
            source_platform="测试", body_cleaned=False, title_flagged=False,
            author_pending=False, created_at=now, updated_at=now,
        ))
        s.add(BookFileRow(
            file_id=f"{book_id}-f1", book_id=book_id,
            source_path=str(fpath), sha256=sha, size=len(raw),
            original_name=original_name, chars=len(body), chapter_count=1,
            last_chapter="第一章", created_at=now, updated_at=now,
        ))


@pytest.fixture()
def env(tmp_path: Path, qapp):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    paths = _Paths(tmp_path)
    entry = _make_entry(tmp_path, db)
    writer = LibraryWriter(db, entry)
    preview = PreviewService(db, paths)
    identify = IdentifyService(db, writer, preview_service=preview)
    pending = PendingService(db, audit=AuditService(db))
    scan = CompletionScanService(db, paths)
    completion_batch = CompletionBatchService(db, pending, scan_service=scan)
    page = IdentifyPage(
        identify_service=identify, completion_batch=completion_batch,
        pending_service=pending,
    )
    yield db, paths, identify, pending, completion_batch, page
    db.close()


def _row(db: Database, book_id: str) -> BookRow:
    with db.session() as s:
        return s.get(BookRow, book_id)


def _check_ident(page: IdentifyPage, book_id: str, checked: bool = True) -> None:
    for row in range(page.ident_table.rowCount()):
        item = page.ident_table.item(row, 1)
        if item is not None and item.data(Qt.UserRole) == book_id:
            page.ident_table.cellWidget(row, 0).setChecked(checked)
            return
    raise AssertionError(f"识别表未找到 {book_id}")


def _check_summary(page: IdentifyPage, book_id: str) -> None:
    for row in range(page.summary_table.rowCount()):
        item = page.summary_table.item(row, 1)
        if item is not None and item.data(Qt.UserRole) == book_id:
            page.summary_table.cellWidget(row, 0).setChecked(True)
            return
    raise AssertionError(f"简介表未找到 {book_id}")


def _check_compl(page: IdentifyPage, book_id: str) -> None:
    for row in range(page.compl_table.rowCount()):
        item = page.compl_table.item(row, 1)
        if item is not None and item.data(Qt.UserRole) == book_id:
            page.compl_table.cellWidget(row, 0).setChecked(True)
            return
    raise AssertionError(f"完结表未找到 {book_id}")


from PySide6.QtCore import Qt  # noqa: E402


# ---- 识别命名只读 + 受控闭环 ----

def test_read_suggestions_readonly(env):
    db, paths, identify, pending, completion_batch, page = env
    _seed_book(db, paths, book_id=B1, original_name="三体 - 刘慈欣.txt", title="", author="")
    _seed_book(db, paths, book_id=B2, original_name="北岸来信.txt", title="Y", author="作者乙")
    page.read_btn.click()
    assert page.identify_count() == 2
    # 只读：原始行未被改动
    assert _row(db, B1).title == "" and _row(db, B1).author == ""


def test_identify_preview_then_apply_persisted(env):
    db, paths, identify, pending, completion_batch, page = env
    _seed_book(db, paths, book_id=B1, original_name="三体 - 刘慈欣.txt", title="", author="")
    page.read_btn.click()
    _check_ident(page, B1)
    page.ident_preview_btn.click()
    assert any(r["ok"] for r in page.batch_results())
    page.ident_apply_btn.click()
    row = _row(db, B1)
    assert row.title == "三体" and row.author == "刘慈欣"
    # 页面重读后保持
    page.refresh()
    row = _row(db, B1)
    assert row.title == "三体" and row.author == "刘慈欣"


def test_apply_without_preview_denied(env):
    db, paths, identify, pending, completion_batch, page = env
    _seed_book(db, paths, book_id=B1, original_name="三体 - 刘慈欣.txt", title="", author="")
    page.read_btn.click()
    _check_ident(page, B1)
    # 未先预览直接应用
    page.ident_apply_btn.click()
    row = _row(db, B1)
    assert row.title == "" and row.author == ""
    assert identify._writer.list_records(B1) == []
    assert "预览" in page.notice.text()


# ---- 简介重提取闭环 ----

def test_summary_changed_apply_persisted(env):
    db, paths, identify, pending, completion_batch, page = env
    body = "第一章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="", body=body)
    page.summary_read_btn.click()
    assert page.summary_count() == 1
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status == "changed"
    _check_summary(page, B1)
    page.summary_preview_btn.click()
    page.summary_apply_btn.click()
    assert _row(db, B1).summary == sug.new_summary
    page.refresh()
    assert _row(db, B1).summary == sug.new_summary


def test_summary_non_changed_not_checkable(env):
    db, paths, identify, pending, completion_batch, page = env
    body = "加微信 vx: abcdefgh 加群领资源\nQQ群：123456789 扫码进群"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="旧简介", body=body)
    page.summary_read_btn.click()
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status in ("still_ad", "empty", "same")
    # 非 changed 行勾选框禁用，不进入回填候选
    assert page.summary_table.cellWidget(0, 0).isEnabled() is False


def _summary_row(page: IdentifyPage, book_id: str) -> int:
    for row in range(page.summary_table.rowCount()):
        item = page.summary_table.item(row, 1)
        if item is not None and item.data(Qt.UserRole) == book_id:
            return row
    raise AssertionError(f"简介表未找到 {book_id}")


def test_summary_human_edited_safe_accepted_ui(env):
    """人工修改后的安全简介候选经勾选 → 预览 → 应用按钮链路落库。"""
    db, paths, identify, pending, completion_batch, page = env
    body = "第一章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="旧简介", body=body)
    page.summary_read_btn.click()
    assert page.summary_count() == 1
    row = _summary_row(page, B1)
    _check_summary(page, B1)
    edit = page.summary_table.cellWidget(row, 2)
    edited_text = "人工整理后的干净简介，概括主线人物与结局走向。"
    edit.setText(edited_text)
    page.summary_preview_btn.click()
    page.summary_apply_btn.click()
    assert _row(db, B1).summary == edited_text
    page.refresh()
    assert _row(db, B1).summary == edited_text


def test_summary_human_edited_ad_rejected_ui(env):
    """人工修改候选仍含广告 → 应用拒绝，不改简介、不产生成功记录。"""
    db, paths, identify, pending, completion_batch, page = env
    body = "第一章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="旧简介", body=body)
    page.summary_read_btn.click()
    row = _summary_row(page, B1)
    _check_summary(page, B1)
    page.summary_table.cellWidget(row, 2).setText("加微信 vx: abcdefgh 进群领资源 简介正文")
    page.summary_preview_btn.click()
    page.summary_apply_btn.click()
    assert _row(db, B1).summary == "旧简介"
    assert identify._writer.list_records(B1) == []


# ---- 完结扫描 + 送入待整理 ----

def test_completion_scan_apply_and_send_pending(env):
    db, paths, identify, pending, completion_batch, page = env
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               completion="未知")
    page.compl_read_btn.click()
    assert page.completion_count() == 1
    _check_compl(page, B1)
    # 目标状态改为已完结后受控回写
    combo = page.compl_table.cellWidget(0, 5)
    combo.setCurrentIndex(combo.findData("已完结"))
    page.compl_apply_btn.click()
    row = _row(db, B1)
    assert row.completion == "已完结" and row.confirmed is True

    # 送入待整理：翻转 needs_confirm，不改书名 / 简介
    page.compl_pending_btn.click()
    row = _row(db, B1)
    assert row.needs_confirm is True
    assert row.title == "书一" and row.author == "甲"


# ---- 三作用域 / 人工修改 / 多选 / 隐私脱敏 ----

def _ident_row(page: IdentifyPage, book_id: str) -> int:
    for row in range(page.ident_table.rowCount()):
        item = page.ident_table.item(row, 1)
        if item is not None and item.data(Qt.UserRole) == book_id:
            return row
    raise AssertionError(f"识别表未找到 {book_id}")


def test_scope_selected_reads_only_checked(env):
    db, paths, identify, pending, completion_batch, page = env
    _seed_book(db, paths, book_id=B1, original_name="三体 - 刘慈欣.txt", title="", author="")
    _seed_book(db, paths, book_id=B2, original_name="北岸来信.txt", title="Y", author="作者乙")
    page.read_btn.click()
    assert page.identify_count() == 2
    _check_ident(page, B1)
    page.scope_combo.setCurrentIndex(1)  # 当前勾选资料
    page.read_btn.click()
    assert page.identify_count() == 1
    assert B1 in page._ident and B2 not in page._ident


def test_scope_package_matches_real_subdir(env):
    db, paths, identify, pending, completion_batch, page = env
    _seed_book(db, paths, book_id=B1, original_name="pkg/三体.txt", title="", author="", subdir="pkg")
    _seed_book(db, paths, book_id=B2, original_name="root/北岸.txt", title="Y", author="作者乙")
    page.scope_combo.setCurrentIndex(2)  # 单个资料包
    page.package_edit.setText(str(paths.library / "pkg"))
    page.read_btn.click()
    assert set(page._ident.keys()) == {B1}


def test_manual_edit_and_multi_select_applied(env):
    db, paths, identify, pending, completion_batch, page = env
    _seed_book(db, paths, book_id=B1, original_name="三体 - 刘慈欣.txt", title="", author="")
    _seed_book(db, paths, book_id=B2, original_name="北岸来信 - 作者乙.txt", title="", author="")
    page.read_btn.click()
    row1 = _ident_row(page, B1)
    row2 = _ident_row(page, B2)
    page.ident_table.cellWidget(row1, 0).setChecked(True)
    page.ident_table.cellWidget(row2, 0).setChecked(True)
    # 人工改写 B1 建议书名
    page.ident_table.cellWidget(row1, 2).setText("自定义书名甲")
    page.ident_preview_btn.click()
    assert sum(1 for r in page.batch_results() if r["ok"]) == 2
    page.ident_apply_btn.click()
    assert _row(db, B1).title == "自定义书名甲"
    assert _row(db, B2).title == "北岸来信"


def test_privacy_mode_masks_and_locks_edit(env):
    db, paths, identify, pending, completion_batch, _ = env
    pres = PresentationController(privacy=True)
    page = IdentifyPage(
        identify_service=identify, completion_batch=completion_batch,
        pending_service=pending, presentation=pres,
    )
    _seed_book(db, paths, book_id=B1, original_name="三体 - 刘慈欣.txt", title="", author="")
    page.read_btn.click()
    title_edit = page.ident_table.cellWidget(0, 2)
    assert title_edit.isEnabled() is False
    assert "三体" not in title_edit.text()
    page.close()


def test_completion_conflict_override_marked(env):
    db, paths, identify, pending, completion_batch, page = env
    ongoing = "剧情持续推进，人物关系不断发展，伏笔尚未收束，后续章节仍将展开。" * 12 + "未完待续"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               completion="未知", body=ongoing)
    page.compl_read_btn.click()
    sug = list(page._completions.values())[0]
    assert sug.suggestion == "未完结"
    _check_compl(page, B1)
    combo = page.compl_table.cellWidget(0, 5)
    combo.setCurrentIndex(combo.findData("已完结"))
    page.compl_apply_btn.click()
    res = page.batch_results()[0]
    assert res["ok"] is True
    assert res.get("override") is True
    assert _row(db, B1).completion == "已完结"


def _long_body(tag: str) -> str:
    return f"第{tag}章 开场\n" + "人物与场景持续推进情节，伏笔逐步铺陈，主线关系在发展中变化。" * 10


def test_completion_scope_all_then_selected(env):
    """全量扫描覆盖全部资料；切到勾选范围后只扫选中资料，不改库。"""
    db, paths, identify, pending, completion_batch, page = env
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               completion="未知", body=_long_body("一"))
    _seed_book(db, paths, book_id=B2, original_name="b.txt", title="书二", author="乙",
               completion="未知", body=_long_body("二"))
    # 全部符合条件资料
    page.compl_scope_combo.setCurrentIndex(0)
    page.compl_read_btn.click()
    assert page.completion_count() == 2
    # 勾选 B1，切到当前勾选范围
    _check_compl(page, B1)
    page.compl_scope_combo.setCurrentIndex(1)
    page.compl_read_btn.click()
    assert page.completion_count() == 1
    assert B1 in page._completions and B2 not in page._completions
    # 扫描只读：完结状态仍为未知
    assert _row(db, B1).completion == "未知" and _row(db, B2).completion == "未知"


def test_completion_scope_selected_multi(env):
    """勾选多本时选中范围扫描覆盖全部勾选项。"""
    db, paths, identify, pending, completion_batch, page = env
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               completion="未知", body=_long_body("一"))
    _seed_book(db, paths, book_id=B2, original_name="b.txt", title="书二", author="乙",
               completion="未知", body=_long_body("二"))
    page.compl_scope_combo.setCurrentIndex(0)
    page.compl_read_btn.click()
    _check_compl(page, B1)
    _check_compl(page, B2)
    page.compl_scope_combo.setCurrentIndex(1)
    page.compl_read_btn.click()
    assert page.completion_count() == 2
    assert B1 in page._completions and B2 in page._completions


def test_completion_scope_selected_empty_rejected(env):
    """选中范围但无勾选 → 提示用户，不得退化为扫描全部资料。"""
    db, paths, identify, pending, completion_batch, page = env
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               completion="未知", body=_long_body("一"))
    _seed_book(db, paths, book_id=B2, original_name="b.txt", title="书二", author="乙",
               completion="未知", body=_long_body("二"))
    page.compl_scope_combo.setCurrentIndex(0)
    page.compl_read_btn.click()
    assert page.completion_count() == 2
    # 全部取消勾选，切到选中范围
    for row in range(page.compl_table.rowCount()):
        page.compl_table.cellWidget(row, 0).setChecked(False)
    page.compl_scope_combo.setCurrentIndex(1)
    page.compl_read_btn.click()
    assert page.completion_count() == 0
    assert "勾选" in page.notice.text()
    # 未扫描任何资料，状态保持未知
    assert _row(db, B1).completion == "未知" and _row(db, B2).completion == "未知"


# ---- 待整理九类归类筛选接线 ----

def test_pending_category_filter_wired(env, qapp):
    db, paths, identify, pending, completion_batch, page = env
    now = datetime.now()
    with db.session() as s:
        s.add(BookRow(
            book_id=B1, title="书一", author="甲", sort_title="书一", sort_author="甲",
            summary="", tags="", series="", completion="未知", rating=0, confirmed=False,
            needs_confirm=True, source_platform="测试", body_cleaned=False,
            title_flagged=True, author_pending=False, created_at=now, updated_at=now,
        ))
    pending_page = PendingPage(pending)
    # 九类归类选项与“全部归类”共 10 项
    assert pending_page.category_combo.count() == 1 + 9
    # 未筛选时命中该条目
    assert pending_page.list_widget.count() == 1
    # 选“书名待定”归类仍命中
    idx = pending_page.category_combo.findData("书名待定")
    pending_page.category_combo.setCurrentIndex(idx)
    assert pending_page.list_widget.count() == 1
    # 选“作者缺失”归类应滤掉该条目
    other = pending_page.category_combo.findData("作者缺失")
    pending_page.category_combo.setCurrentIndex(other)
    assert pending_page.list_widget.count() == 0


# ---- 主窗口装配 ----

def test_main_window_wires_identify_page(env, qapp):
    db, paths, identify, pending, completion_batch, page = env
    window = MainWindow(
        LibraryReader(db), TaskReader(db),
        identify_service=identify, completion_batch=completion_batch,
        pending_service=pending, preview_service=None,
    )
    assert window.identify_page is not None
    labels = [window.nav.item(i).text() for i in range(window.nav.count())]
    assert "识别整理" in labels
    window.close()
