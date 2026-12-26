"""A26-R2 历史标题标签恢复 · 只读预览 UI 与人工确认流程隔离测试。

装配说明：``tmp_path`` 隔离 SQLite + 虚构夹具，装配**真实生产服务**
``TagRecoveryService`` 与**真实 UI 页面** ``TagRecoveryPage``（非测试内模拟服务）。

边界（严格只读）：
- 页面上的勾选 / 排除只在内存中形成预览选择，不写数据库；不调用 Writer 写回 / 撤销；
  不修改 title / author / summary / tags；不连正式库 / 正式资料目录 / 云端。
- 历史版 / 待核实 / 歧义候选只在明细展示，不可勾选进入当前简介预览。

覆盖：单本 / 批次浏览、当前版可预览与历史 / 待核实 / 歧义分桶、明细字段、
内存排除并刷新预览、历史版独有标签保持原简介、原简介空白换行特殊字符逐字节保留、
预览前后书籍记录与操作记录不变、异常隔离、主窗口导航接线。
"""

from __future__ import annotations

import hashlib
import zipfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library import models, orm
from ncm2.library.orm import BookFileRow, BookRow, MetadataOpRecord
from ncm2.library.tag_recovery_service import TagRecoveryService
from ncm2.library.legacy_sources import ArchiveL5Verifier, LegacySourceRecord
from ncm2.library.tag_recovery_writer import TagRecoveryWriter
from ncm2.library.tasks_reader import TaskReader
from ncm2.library.writer import LibraryWriter
from ncm2.security import AuditService, DecisionStatus
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext
from ncm2.ui.main_window import MainWindow
from ncm2.ui.presentation import PresentationController
from ncm2.ui.pages.tag_recovery_page import TagRecoveryPage

# 复用 R1 已验证的隔离夹具与种子数据（b1–b11），保证 UI 与服务层同一套身份口径。
from test_tag_recovery_service import _make_db, _seed  # noqa: E402


def _make_entry(root: Path, db: Database, *, isolated_test: bool = True,
                audit_service=None, grant_service=None) -> ProtectedOperationEntry:
    guard = PathGuard([root])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(
        guard, hs, issuer, ctx, root / "stage", database=db,
        grant_service=grant_service, audit_service=audit_service,
        isolated_test=isolated_test,
    )


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture()
def assembled(tmp_path: Path):
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    page = TagRecoveryPage(svc)
    yield db, svc, page


def _row_checkbox(page: TagRecoveryPage, row: int):
    return page.candidates_table.cellWidget(row, 0)


def _rows_by_tag(page: TagRecoveryPage) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in range(page.candidates_table.rowCount()):
        item = page.candidates_table.item(row, 1)
        if item is not None:
            out[item.text()] = row
    return out


# ---------------------------------------------------------------- 单本 / 分桶

def test_single_book_shows_current_only_in_preview(assembled, qapp):
    db, svc, page = assembled
    page.load_single("b1")
    entry = page.current_entry()
    assert entry is not None
    assert entry.status == models.TAG_PREVIEW_OK

    rows = _rows_by_tag(page)
    # 明细含当前版瓶邪与历史版 H1 / 重填文。
    assert set(rows) == {"瓶邪", "H1", "重填文"}

    # 明细保留 file_id / 原始文件名 / 版本归属。
    detail = {c.tag: c for c in entry.candidates}
    assert detail["瓶邪"].file_id == "f1"
    assert detail["瓶邪"].version == models.TAG_VERSION_CURRENT
    assert detail["瓶邪"].original_name == "【瓶邪】当前版书名 - 文九.txt"
    assert detail["H1"].file_id == "f2"
    assert detail["H1"].version == models.TAG_VERSION_HISTORICAL
    assert detail["重填文"].version == models.TAG_VERSION_HISTORICAL

    # 当前预览标签只含瓶邪；历史版 H1 / 重填文不进拟恢复简介。
    assert page.active_tags_for("b1") == ["瓶邪"]
    proposed = page.preview_summary_for("b1")
    assert "H1" not in proposed and "重填文" not in proposed
    assert proposed.startswith("瓶邪")

    # 明细展示文件来源（原始文件名）与人工确认状态；拟恢复标签单列展示。
    rows = _rows_by_tag(page)
    src_col = page.candidates_table.item(rows["瓶邪"], 6).text()
    review_col = page.candidates_table.item(rows["瓶邪"], 12).text()
    assert src_col == "原始文件名"
    assert review_col == "待人工确认"
    assert "瓶邪" in page.proposed_tags_label.text()


def test_batch_loads_all_books(assembled, qapp):
    db, svc, page = assembled
    page.load_batch()
    assert page.book_list.count() == 11
    # 逐本切换不崩；每本独立展示候选与风险。
    for row in range(page.book_list.count()):
        page.book_list.setCurrentRow(row)
        assert page.current_entry() is not None


def test_history_unverified_ambiguous_not_excludable(assembled, qapp):
    db, svc, page = assembled

    # b2：无版本留痕 → unverified，缓读不进预览。
    page.load_single("b2")
    assert page.active_tags_for("b2") == []
    assert "缓读" in [c.tag for c in page.current_entry().candidates]
    assert "缓读" not in page.preview_summary_for("b2")

    # b3：relation=uncertain → 高效文不进预览。
    page.load_single("b3")
    assert page.active_tags_for("b3") == []
    assert "高效文" not in page.preview_summary_for("b3")

    # b5：指纹 / 路径都不匹配 → CP向不进预览。
    page.load_single("b5")
    assert page.active_tags_for("b5") == []
    assert "CP向" not in page.preview_summary_for("b5")

    # b7：歧义（逗号）→ 留明细带原因，不进预览，勾选框禁用。
    page.load_single("b7")
    entry7 = page.current_entry()
    assert page.active_tags_for("b7") == []
    assert entry7.candidates and entry7.candidates[0].ambiguous
    rows = _rows_by_tag(page)
    for row in rows.values():
        assert _row_checkbox(page, row).isEnabled() is False


def test_history_only_keeps_original_summary(assembled, qapp):
    db, svc, page = assembled
    page.load_single("b6")
    entry = page.current_entry()
    # 当前版无候选；历史版旧标签只在明细。
    assert any(c.version == models.TAG_VERSION_HISTORICAL for c in entry.candidates)
    assert page.active_tags_for("b6") == []
    # 拟恢复简介保持原简介逐字节不变。
    assert page.preview_summary_for("b6") == entry.original_summary
    assert entry.original_summary == "原有一段简介，保持不动。"


# ---------------------------------------------------------------- 排除 / 刷新

def test_exclude_current_tag_removes_it_from_preview(assembled, qapp):
    db, svc, page = assembled
    page.load_single("b1")
    rows = _rows_by_tag(page)
    box = _row_checkbox(page, rows["瓶邪"])
    assert box.isEnabled() and box.isChecked()

    # 取消勾选：内存中排除瓶邪，预览回到原简介。
    box.setChecked(False)
    assert page.active_tags_for("b1") == []
    assert page.preview_summary_for("b1") == page.current_entry().original_summary
    assert "瓶邪" in page.excluded_tags("b1")

    # 重新勾选：标签恢复进预览。
    box.setChecked(True)
    assert page.active_tags_for("b1") == ["瓶邪"]
    assert page.preview_summary_for("b1").startswith("瓶邪")


# ---------------------------------------------------------------- 简介保留

def test_original_summary_whitespace_and_newlines_preserved(assembled, qapp):
    db, svc, page = assembled
    page.load_single("b4")
    entry = page.current_entry()
    expected = "  首行带前导空格\n\n第二段换行后， 尾部留两行换行。\n\n"
    assert entry.original_summary == expected
    # 原简介只读区逐字节保留。
    assert page.original_summary_view.toPlainText() == expected
    # 拟恢复简介在原简介前加标签首行，原简介部分仍逐字节在后。
    proposed = page.preview_summary_for("b4")
    assert proposed.endswith(expected)
    assert proposed.startswith("黑花")


def test_missing_book_is_not_found_no_crash(assembled, qapp):
    db, svc, page = assembled
    page.load_single("不存在的书")
    entry = page.current_entry()
    assert entry.status == models.TAG_PREVIEW_NOT_FOUND
    assert page.active_tags_for("不存在的书") == []


# ---------------------------------------------------------------- 只读边界

def _book_records(db: Database) -> list[tuple[str, str, str, str]]:
    with db.session() as s:
        rows = s.query(BookRow).order_by(BookRow.book_id).all()
        return [(r.book_id, r.title, r.author, r.summary) for r in rows]


def _op_record_count(db: Database) -> int:
    with db.session() as s:
        return s.query(MetadataOpRecord).count()


def test_preview_does_not_mutate_book_records(assembled, qapp):
    db, svc, page = assembled
    before = _book_records(db)
    before_ops = _op_record_count(db)

    page.load_batch()
    for row in range(page.book_list.count()):
        page.book_list.setCurrentRow(row)
        page.active_tags_for(page.current_entry().book_id)
    # 取消 / 重新勾选当前版候选。
    page.load_single("b1")
    rows = _rows_by_tag(page)
    box = _row_checkbox(page, rows["瓶邪"])
    box.setChecked(False)
    box.setChecked(True)

    after = _book_records(db)
    after_ops = _op_record_count(db)
    assert before == after
    assert before_ops == after_ops


def test_page_has_no_writer_or_undo(assembled, qapp):
    _, _, page = assembled
    # 未装配 Writer 时页面保持只读：无写回服务、回填 / 撤销按钮禁用。
    assert page.has_writer() is False
    assert not page.apply_single_btn.isEnabled()
    assert not page.apply_batch_btn.isEnabled()
    assert not page.undo_btn.isEnabled()


# ---------------------------------------------------------------- 主窗口接线

def test_window_assembly_shows_nav_when_service_injected(tmp_path: Path, qapp, monkeypatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    from ncm2.context import AppContext
    from ncm2.library.reader import LibraryReader
    from ncm2.library.seed import seed_sample

    ctx = AppContext()
    db = ctx.attach_database()
    seed_sample(db)
    svc = TagRecoveryService(db)
    window = MainWindow(LibraryReader(db), TaskReader(db), tag_recovery_service=svc)
    try:
        assert window.tag_recovery_page is not None
        labels = [window.nav.item(i).text() for i in range(window.nav.count())]
        assert "标签恢复" in labels
        # 导航可切到标签恢复页。
        idx = next(i for i in range(window.nav.count()) if window.nav.item(i).text() == "标签恢复")
        window.nav.setCurrentRow(idx)
        assert window.stack.currentWidget() is window.tag_recovery_page
    finally:
        ctx.close()


def test_window_hides_nav_when_service_missing(tmp_path: Path, qapp, monkeypatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    from ncm2.context import AppContext
    from ncm2.library.reader import LibraryReader
    from ncm2.library.seed import seed_sample
    from ncm2.library.tasks_reader import TaskReader

    ctx = AppContext()
    db = ctx.attach_database()
    seed_sample(db)
    window = MainWindow(LibraryReader(db), TaskReader(db))
    try:
        assert window.tag_recovery_page is None
        labels = [window.nav.item(i).text() for i in range(window.nav.count())]
        assert "标签恢复" not in labels
    finally:
        ctx.close()


def test_batch_single_error_does_not_crash(assembled, qapp, monkeypatch):
    db, svc, page = assembled

    def boom(_book_id):
        raise RuntimeError("模拟单本读取异常")

    monkeypatch.setattr(svc, "preview_for_book", boom)
    page.load_single("b1")  # 兜底不崩
    assert "异常" in page.status_label.text() or page.status_label.text()


# ---------------------------------------------------------------- 隐私脱敏

@pytest.fixture()
def assembled_pres(tmp_path: Path):
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    pres = PresentationController(privacy=False)
    page = TagRecoveryPage(svc, presentation=pres)
    yield db, svc, pres, page


def test_original_summary_plain_when_privacy_off(assembled_pres, qapp):
    _, _, _, page = assembled_pres
    page.load_single("b1")
    entry = page.current_entry()
    # 隐私关闭：原简介逐字节原样展示，内存条目不被改写。
    assert page.original_summary_view.toPlainText() == entry.original_summary
    assert entry.original_summary == "一段围绕快递展开的故事。"


def test_original_summary_redacted_when_privacy_on(assembled_pres, qapp):
    _, _, pres, page = assembled_pres
    pres.set_privacy_mode(True)
    page.load_single("b1")
    entry = page.current_entry()
    # 展示层经过现有脱敏；原简介明文不进入视图。
    assert "快递" not in page.original_summary_view.toPlainText()
    # 内存条目与库内原简介仍保留原始内容，脱敏不反写业务对象。
    assert entry.original_summary == "一段围绕快递展开的故事。"


def test_proposed_summary_and_tags_redacted_when_privacy_on(assembled_pres, qapp):
    _, _, pres, page = assembled_pres
    pres.set_privacy_mode(True)
    page.load_single("b1")
    entry = page.current_entry()
    # 拟恢复简介与标签列表均经现有脱敏；标签与原简介明文不进入展示层。
    assert "瓶邪" not in page.proposed_tags_label.text()
    assert "瓶邪" not in page.proposed_summary_view.toPlainText()
    assert "快递" not in page.proposed_summary_view.toPlainText()
    # 内存业务对象仍是原始计算结果。
    assert page.active_tags_for("b1") == ["瓶邪"]
    assert page.preview_summary_for("b1").startswith("瓶邪")


def test_toggling_privacy_back_restores_plain(assembled_pres, qapp):
    _, _, pres, page = assembled_pres
    page.load_single("b1")
    entry = page.current_entry()

    pres.set_privacy_mode(True)
    page.refresh_presentation()
    assert "快递" not in page.original_summary_view.toPlainText()

    # 切回关闭：展示恢复为原始完整内容，空格 / 换行 / 特殊字符不丢失。
    pres.set_privacy_mode(False)
    page.refresh_presentation()
    assert page.original_summary_view.toPlainText() == entry.original_summary
    assert page.proposed_summary_view.toPlainText() == page.preview_summary_for("b1")
    assert "瓶邪" in page.proposed_tags_label.text()


def test_privacy_switch_does_not_mutate_db(assembled_pres, qapp):
    db, _, pres, page = assembled_pres
    before = _book_records(db)
    before_ops = _op_record_count(db)

    page.load_single("b1")
    pres.set_privacy_mode(True)
    page.refresh_presentation()
    pres.set_privacy_mode(False)
    page.refresh_presentation()

    after = _book_records(db)
    after_ops = _op_record_count(db)
    assert before == after
    assert before_ops == after_ops


def test_toggle_syncs_tags_label_and_summary(assembled_pres, qapp):
    _, _, _, page = assembled_pres
    page.load_single("b1")
    rows = _rows_by_tag(page)
    box = _row_checkbox(page, rows["瓶邪"])

    # 初始：标签列表与拟恢复简介同时含当前版标签。
    assert "瓶邪" in page.proposed_tags_label.text()
    assert "瓶邪" in page.proposed_summary_view.toPlainText()

    # 取消勾选：两处同时移除该标签，拟恢复简介回到原简介。
    box.setChecked(False)
    assert "瓶邪" not in page.proposed_tags_label.text()
    assert "瓶邪" not in page.proposed_summary_view.toPlainText()
    assert page.proposed_summary_view.toPlainText() == page.current_entry().original_summary

    # 重新勾选：两处同时恢复该标签。
    box.setChecked(True)
    assert "瓶邪" in page.proposed_tags_label.text()
    assert "瓶邪" in page.proposed_summary_view.toPlainText()


# ---------------------------------------------------------------- 清空残留

def _assert_cleared(page: TagRecoveryPage) -> None:
    """断言清空后所有展示控件与内存状态均无残留。"""
    assert page.title_label.text() == ""
    assert page.author_label.text() == ""
    assert page.proposed_tags_label.text() == ""
    assert page.original_summary_view.toPlainText() == ""
    assert page.proposed_summary_view.toPlainText() == ""
    assert page.candidates_table.rowCount() == 0
    assert page.book_list.count() == 0
    assert page.summary_label.text() == ""
    assert page.status_label.text() == ""
    assert page._entries == {}
    assert page._excluded == {}
    assert page._current_id is None


def test_clear_button_resets_all_views(assembled, qapp):
    db, _, page = assembled
    page.load_single("b1")

    # 加载后各展示控件确有内容。
    assert page.title_label.text() != ""
    assert page.author_label.text() != ""
    assert "瓶邪" in page.proposed_tags_label.text()
    assert page.original_summary_view.toPlainText() != ""
    assert page.proposed_summary_view.toPlainText() != ""
    assert page.candidates_table.rowCount() > 0

    before = _book_records(db)
    before_ops = _op_record_count(db)

    # 通过真实“清空”按钮触发（非直接调用内部 _clear）。
    page.clear_btn.click()

    _assert_cleared(page)

    after = _book_records(db)
    after_ops = _op_record_count(db)
    assert before == after
    assert before_ops == after_ops


def test_clear_button_resets_all_views_privacy_on(assembled_pres, qapp):
    db, _, pres, page = assembled_pres
    pres.set_privacy_mode(True)
    page.load_single("b1")

    assert page.title_label.text() != ""
    assert page.author_label.text() != ""
    assert page.original_summary_view.toPlainText() != ""
    assert page.proposed_summary_view.toPlainText() != ""
    assert page.candidates_table.rowCount() > 0

    before = _book_records(db)
    before_ops = _op_record_count(db)

    page.clear_btn.click()

    _assert_cleared(page)

    after = _book_records(db)
    after_ops = _op_record_count(db)
    assert before == after
    assert before_ops == after_ops



# =====================================================================
# A26-R4：受控回填 / 撤销 UI 接入（真实 Writer / Entry / 隔离 SQLite）
# =====================================================================


@pytest.fixture()
def writer_env(tmp_path: Path):
    db = _make_db(tmp_path)
    _seed(db)
    entry = _make_entry(tmp_path, db)
    writer = LibraryWriter(db, entry)
    recovery = TagRecoveryService(db)
    rw = TagRecoveryWriter(db, recovery, entry=entry, writer=writer)
    pres = PresentationController(gate=_StubGate.allowed(), privacy=False)
    page = TagRecoveryPage(recovery, presentation=pres, writer=rw)
    yield db, entry, recovery, rw, writer, page
    db.close()


class _StubDecision:
    """仅实现 evaluate_entry 访问的准入结论字段的轻量桩。"""

    def __init__(self, status: DecisionStatus, allowed: bool, is_denied: bool = False):
        self.status = status
        self.allowed = allowed
        self.is_denied = is_denied


class _StubGate:
    """按构造结论固定返回准入决策；decision=None 表示决策不可取得。"""

    def __init__(self, decision):
        self._decision = decision

    def decide(self, **kwargs):
        return self._decision

    @classmethod
    def allowed(cls) -> "_StubGate":
        return cls(_StubDecision(DecisionStatus.ALLOWED, True))

    @classmethod
    def denied(cls) -> "_StubGate":
        return cls(_StubDecision(DecisionStatus.DENIED, False, is_denied=True))

    @classmethod
    def restricted(cls) -> "_StubGate":
        return cls(_StubDecision(DecisionStatus.RESTRICTED, False))

    @classmethod
    def unavailable(cls) -> "_StubGate":
        return cls(None)


def _summary(db: Database, book_id: str) -> str:
    with db.session() as s:
        row = s.get(BookRow, book_id)
        return "" if row is None else (row.summary or "")


def _tag_recovery_record_count(db: Database) -> int:
    with db.session() as s:
        return s.query(MetadataOpRecord).filter(
            MetadataOpRecord.op_type == models.OP_TAG_RECOVERY
        ).count()


def _stub_confirm(monkeypatch, answer: QMessageBox.StandardButton) -> None:
    monkeypatch.setattr(
        QMessageBox, "question",
        staticmethod(lambda *a, **k: answer),
    )
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: None))


def _result_rows(page: TagRecoveryPage) -> list[dict]:
    return page.batch_results()


# ---- 1. 单本预览与标签选择 ----

def test_r4_single_preview_selects_tags(writer_env, qapp):
    db, _e, _r, _rw, _w, page = writer_env
    page.load_single("b1")
    assert page.active_tags_for("b1") == ["瓶邪"]
    proposed = page.preview_summary_for("b1")
    assert proposed.startswith("瓶邪")
    assert "H1" not in proposed and "重填文" not in proposed


# ---- 2. 单本确认后成功回填 ----

def test_r4_single_confirm_apply_writes_tag(writer_env, qapp, monkeypatch):
    db, _e, _r, _rw, _w, page = writer_env
    page.load_single("b1")
    before = _summary(db, "b1")
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.Yes)

    page.apply_single_btn.click()

    after = _summary(db, "b1")
    assert after == "瓶邪\n\n" + before
    rows = _result_rows(page)
    assert len(rows) == 1 and rows[0]["ok"] is True and rows[0]["changed"] is True
    assert _tag_recovery_record_count(db) == 1
    # 身份字段不变。
    with db.session() as s:
        row = s.get(BookRow, "b1")
        assert row.title == "当前版书名" and row.author == "文九" and row.tags == ""


# ---- 3. 取消确认不产生写入 ----

def test_r4_cancel_confirm_writes_nothing(writer_env, qapp, monkeypatch):
    db, _e, _r, _rw, _w, page = writer_env
    page.load_single("b1")
    before = _summary(db, "b1")
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.No)

    page.apply_single_btn.click()

    assert _summary(db, "b1") == before
    assert _result_rows(page) == []
    assert _tag_recovery_record_count(db) == 0


# ---- 4. 预览后原简介被修改 → 拒绝写入 ----

def test_r4_conflicting_summary_change_denied(writer_env, qapp, monkeypatch):
    db, _e, _r, _rw, _w, page = writer_env
    page.load_single("b1")
    with db.session() as s:
        s.get(BookRow, "b1").summary = "预览后被改掉的简介。"
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.Yes)

    page.apply_single_btn.click()

    assert _summary(db, "b1") == "预览后被改掉的简介。"
    rows = _result_rows(page)
    assert rows and rows[0]["ok"] is False and rows[0]["outcome"] == "denied"
    assert _tag_recovery_record_count(db) == 0


# ---- 5. 预览后更新时间变化 → 拒绝写入 ----

def test_r4_conflicting_updated_at_denied(writer_env, qapp, monkeypatch):
    from datetime import datetime, timedelta
    db, _e, _r, _rw, _w, page = writer_env
    page.load_single("b1")
    with db.session() as s:
        s.get(BookRow, "b1").updated_at = datetime.now() + timedelta(hours=1)
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.Yes)

    page.apply_single_btn.click()

    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    rows = _result_rows(page)
    assert rows and rows[0]["ok"] is False
    assert _tag_recovery_record_count(db) == 0


# ---- 6. 批量每本使用各自独立快照 ----

def test_r4_batch_uses_independent_snapshots(writer_env, qapp, monkeypatch):
    db, _e, _r, _rw, _w, page = writer_env
    page.load_batch()
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.Yes)

    page.apply_batch_btn.click()

    assert _summary(db, "b1").startswith("瓶邪")
    assert _summary(db, "b4").startswith("黑花")
    by = {r["book_id"]: r for r in _result_rows(page)}
    assert by["b1"]["ok"] is True
    assert by["b4"]["ok"] is True


# ---- 7. 批量部分成功逐本独立展示，不伪装整批成功 ----

def test_r4_batch_partial_success_shown_independently(writer_env, qapp, monkeypatch):
    db, _e, _r, _rw, _w, page = writer_env
    page.load_batch()
    # b4 在批量快照生成后被改简介，批量回填时 b4 冲突拒绝，b1 正常成功。
    with db.session() as s:
        s.get(BookRow, "b4").summary = "b4 预览后被改动。"
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.Yes)

    page.apply_batch_btn.click()

    by = {r["book_id"]: r for r in _result_rows(page)}
    assert by["b1"]["ok"] is True
    assert by["b4"]["ok"] is False and by["b4"]["outcome"] == "denied"
    # 不把部分成功当成整批成功。
    assert any(not r["ok"] for r in _result_rows(page))


# ---- 8. 批量失败不自动重试、失败本不留记录 ----

def test_r4_batch_failure_not_retried(writer_env, qapp, monkeypatch):
    db, _e, _r, _rw, _w, page = writer_env
    page.load_batch()
    with db.session() as s:
        s.get(BookRow, "b4").summary = "b4 预览后被改动。"
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.Yes)

    page.apply_batch_btn.click()

    changed = sum(1 for r in _result_rows(page) if r["changed"])
    assert _tag_recovery_record_count(db) == changed  # 失败本不产生第二条重试记录


# ---- 9. 历史 / 待核实 / 歧义候选不进入批量回填范围 ----

def test_r4_history_unverified_ambiguous_not_in_batch(writer_env, qapp):
    db, _e, _r, _rw, _w, page = writer_env
    page.load_batch()
    choices, scope, _lines = page._collect_batch_targets()  # noqa: SLF001
    # b3 待核实、b7 歧义、b2/b5 未核实均不进入回填范围。
    for banned in ("b2", "b3", "b5", "b7"):
        assert banned not in choices
        assert banned not in scope
    # 允许候选仍在范围内。
    assert "b1" in choices and "b4" in choices


# ---- 10. 隐私开关下结果与记录脱敏 ----

def test_r4_privacy_redacts_result_and_record(writer_env, qapp, monkeypatch):
    db, _e, _r, _rw, _w, pres_page = writer_env
    pres = pres_page._pres  # noqa: SLF001
    pres.set_privacy_mode(True)
    pres_page.load_single("b1")
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.Yes)
    pres_page.apply_single_btn.click()

    # 展示层不含标签 / 简介明文；内存业务对象保留原值。
    record_text = " ".join(
        pres_page.records_table.item(r, c).text()
        for r in range(pres_page.records_table.rowCount())
        for c in range(pres_page.records_table.columnCount())
    )
    assert "瓶邪" not in record_text
    assert "快递" not in record_text
    assert pres_page.active_tags_for("b1") == ["瓶邪"]


# ---- 11. 成功回填后可撤销 ----

def test_r4_undo_restores_summary(writer_env, qapp, monkeypatch):
    db, _e, _r, _rw, _w, page = writer_env
    page.load_single("b1")
    original = _summary(db, "b1")
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.Yes)
    page.apply_single_btn.click()
    assert _summary(db, "b1") != original

    page._refresh_records()  # noqa: SLF001
    page.records_table.selectRow(0)
    page._on_undo_record()  # noqa: SLF001

    assert _summary(db, "b1") == original


# ---- 12. 撤销遇后续修改拒绝覆盖 ----

def test_r4_undo_blocked_after_later_change(writer_env, qapp, monkeypatch):
    db, _e, _r, _rw, w, page = writer_env
    page.load_single("b1")
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.Yes)
    page.apply_single_btn.click()

    # 撤销前又做了一次新的简介修改。
    w.apply_edit("b1", {"summary": "第二轮被改掉的简介。"})
    page._refresh_records()  # noqa: SLF001
    page.records_table.selectRow(0)
    page._on_undo_record()  # noqa: SLF001

    assert _summary(db, "b1") == "第二轮被改掉的简介。"


# ---- 13. 授权屏障未通过：UI 不绕过、不显示成功 ----

def test_r4_authorization_missing_does_not_bypass(tmp_path: Path, qapp, monkeypatch):
    db = _make_db(tmp_path)
    _seed(db)
    entry = _make_entry(tmp_path, db, isolated_test=False, audit_service=AuditService(db), grant_service=None)
    writer = LibraryWriter(db, entry)
    recovery = TagRecoveryService(db)
    rw = TagRecoveryWriter(db, recovery, entry=entry, writer=writer)
    page = TagRecoveryPage(recovery, presentation=PresentationController(gate=_StubGate.allowed(), privacy=False), writer=rw)

    page.load_single("b1")
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.Yes)
    page.apply_single_btn.click()

    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    rows = _result_rows(page)
    assert rows and rows[0]["ok"] is False
    assert _tag_recovery_record_count(db) == 0
    db.close()


# ---- 14. 审计记录不可用：UI 不显示成功 ----

def test_r4_audit_failure_does_not_show_success(tmp_path: Path, qapp, monkeypatch):
    db = _make_db(tmp_path)
    _seed(db)
    entry = _make_entry(tmp_path, db, isolated_test=False, audit_service=None, grant_service=None)
    writer = LibraryWriter(db, entry)
    recovery = TagRecoveryService(db)
    rw = TagRecoveryWriter(db, recovery, entry=entry, writer=writer)
    page = TagRecoveryPage(recovery, presentation=PresentationController(gate=_StubGate.allowed(), privacy=False), writer=rw)

    page.load_single("b1")
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.Yes)
    page.apply_single_btn.click()

    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    rows = _result_rows(page)
    assert rows and rows[0]["ok"] is False
    assert _tag_recovery_record_count(db) == 0
    db.close()


# ---- 15. 清空 / 切换资料 / 刷新隐私后不残留旧资料内容 ----

def test_r4_clear_and_switch_leave_no_residue(writer_env, qapp, monkeypatch):
    db, _e, _r, _rw, _w, page = writer_env
    page.load_single("b1")
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.Yes)
    page.apply_single_btn.click()

    # 切换到批次列表，再清空。
    page.load_batch()
    page.clear_btn.click()

    _assert_cleared(page)
    assert page.records_table.rowCount() == 0
    assert page.result_table.rowCount() == 0
    assert page.batch_results() == []
    assert page.recovery_records() == []


# =====================================================================
# A26-R4-R1：受控回填 / 撤销准入不可用状态 fail-closed
# =====================================================================


def _page_with_gate(tmp_path: Path, gate, *, writer: bool = True):
    """装配真实 Service / Writer / Entry / Page；gate 可控准入结论。"""
    db = _make_db(tmp_path)
    _seed(db)
    entry = _make_entry(tmp_path, db)
    lib_writer = LibraryWriter(db, entry)
    recovery = TagRecoveryService(db)
    rw = TagRecoveryWriter(db, recovery, entry=entry, writer=lib_writer) if writer else None
    pres = PresentationController(gate=gate, privacy=False)
    page = TagRecoveryPage(recovery, presentation=pres, writer=rw)
    return db, page


def _action_buttons(page: TagRecoveryPage):
    return (page.apply_single_btn, page.apply_batch_btn, page.undo_btn)


# ---- R4-R1-1 Writer 未装配：三个按钮均禁用 ----

def test_r4r1_writer_not_assembled_buttons_disabled(assembled, qapp):
    _db, _svc, page = assembled
    for btn in _action_buttons(page):
        assert not btn.isEnabled()
        assert not btn.isHidden()


# ---- R4-R1-2 Writer 已装配但闸门未装配（unavailable）：三个按钮均禁用 ----

def test_r4r1_gate_not_assembled_buttons_disabled(tmp_path: Path, qapp):
    db, page = _page_with_gate(tmp_path, None)  # pres 无 gate → unavailable
    page.load_single("b1")
    for btn in _action_buttons(page):
        assert not btn.isEnabled()
    db.close()


# ---- R4-R1-3 准入决策不可取得（gate 返回 None）：三个按钮均禁用 ----

def test_r4r1_decision_unavailable_buttons_disabled(tmp_path: Path, qapp):
    db, page = _page_with_gate(tmp_path, _StubGate.unavailable())
    page.load_single("b1")
    for btn in _action_buttons(page):
        assert not btn.isEnabled()
    db.close()


# ---- R4-R1-4 准入明确拒绝（DENIED → hidden）：入口隐藏且禁用 ----

def test_r4r1_denied_entry_hidden_and_disabled(tmp_path: Path, qapp):
    db, page = _page_with_gate(tmp_path, _StubGate.denied())
    page.load_single("b1")
    for btn in _action_buttons(page):
        assert not btn.isEnabled()
        assert btn.isHidden()
    db.close()


# ---- R4-R1-4b 受控不放行（RESTRICTED）：可见但禁用 ----

def test_r4r1_restricted_visible_but_disabled(tmp_path: Path, qapp):
    db, page = _page_with_gate(tmp_path, _StubGate.restricted())
    page.load_single("b1")
    for btn in _action_buttons(page):
        assert not btn.isEnabled()
        assert not btn.isHidden()
    db.close()


# ---- R4-R1-5 准入明确允许且 Writer 已装配：按钮才启用 ----

def test_r4r1_allowed_with_writer_buttons_enabled(tmp_path: Path, qapp):
    db, page = _page_with_gate(tmp_path, _StubGate.allowed())
    page.load_single("b1")
    for btn in _action_buttons(page):
        assert btn.isEnabled()
        assert not btn.isHidden()
    db.close()


# ---- R4-R1-6 直接调用处理函数也不能绕过不可用准入 ----

def test_r4r1_direct_call_does_not_bypass_unavailable(tmp_path: Path, qapp, monkeypatch):
    db, page = _page_with_gate(tmp_path, None)  # unavailable 态
    page.load_single("b1")
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.Yes)

    page._on_apply_single()  # noqa: SLF001
    page._on_apply_batch()  # noqa: SLF001
    page._on_undo_record()  # noqa: SLF001

    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    assert page.batch_results() == []
    assert _tag_recovery_record_count(db) == 0
    db.close()


def test_r4r1_direct_call_does_not_bypass_denied(tmp_path: Path, qapp, monkeypatch):
    db, page = _page_with_gate(tmp_path, _StubGate.denied())
    page.load_single("b1")
    _stub_confirm(monkeypatch, QMessageBox.StandardButton.Yes)

    page._on_apply_single()  # noqa: SLF001
    page._on_apply_batch()  # noqa: SLF001

    assert _summary(db, "b1") == "一段围绕快递展开的故事。"
    assert page.batch_results() == []
    assert _tag_recovery_record_count(db) == 0
    db.close()


# ---- R4-R1-7 隐私切换与页面刷新后按钮态仍然正确 ----

def test_r4r1_privacy_toggle_keeps_button_state(tmp_path: Path, qapp):
    db, page = _page_with_gate(tmp_path, _StubGate.allowed())
    page.load_single("b1")

    page._pres.set_privacy_mode(True)  # noqa: SLF001
    page.refresh_presentation()
    for btn in _action_buttons(page):
        assert btn.isEnabled()

    page._pres.set_privacy_mode(False)  # noqa: SLF001
    page.refresh_presentation()
    for btn in _action_buttons(page):
        assert btn.isEnabled()
    db.close()


def test_r4r1_privacy_toggle_keeps_disabled_when_gate_missing(tmp_path: Path, qapp):
    db, page = _page_with_gate(tmp_path, None)
    page.load_single("b1")

    page._pres.set_privacy_mode(True)  # noqa: SLF001
    page.refresh_presentation()
    for btn in _action_buttons(page):
        assert not btn.isEnabled()

    page._pres.set_privacy_mode(False)  # noqa: SLF001
    page.refresh_presentation()
    for btn in _action_buttons(page):
        assert not btn.isEnabled()
    db.close()


# =====================================================================
# A26-R8-R1：外部历史来源分组展示 / 未关联独立分组 / 来源定位与脱敏
# =====================================================================


def _legacy_records(zip_path: Path, body_sha: str) -> list[LegacySourceRecord]:
    """构造覆盖 L5 当前版 / L4 待核实 / 指纹冲突 / 台账历史 / 未关联 的隔离记录。

    唯一可信 L5 记录由受控核验器从真实隔离 ZIP 流读正文生成密封凭据；其余记录
    不带核验凭据。
    """
    seed_sha = "a" * 64
    l5_name = "〈L5甲〉核验归档.txt"
    verifier = ArchiveL5Verifier(zip_path)
    l5 = LegacySourceRecord(
        source_type=models.SRC_ARCHIVE_ENTRY, record_id="l5-1",
        raw_name=l5_name, sha256=body_sha, level=models.LEVEL_L5,
        is_current=True, title="当前版书名", author="文九", locator="l5.zip:f1",
        book_ref="b1", path=str(zip_path), archive_id="",
    )
    proof = verifier.verify(l5)
    assert proof is not None, "核验器应从真实隔离 ZIP 流读生成可信凭据"
    l5 = replace(l5, archive_id=proof.archive_id, l5_proof=proof)
    return [
        l5,
        # L4 仅索引条目存在，未达 L5 正文核验 → 待核实，不进预览。
        LegacySourceRecord(
            source_type=models.SRC_ARCHIVE_ENTRY, record_id="l4-1",
            raw_name="〈L4乙〉待核实归档.txt", sha256=seed_sha, level=models.LEVEL_L4,
            is_current=True, title="当前版书名", author="文九", locator="l4.zip:f1",
        ),
        # 双方 SHA 非空但不一致 → 指纹冲突，分别留证，不自动合并。
        LegacySourceRecord(
            source_type=models.SRC_ARCHIVE_ENTRY, record_id="cf-1",
            raw_name="〈冲突丙〉指纹冲突.txt", sha256="z" * 64, level=models.LEVEL_L4,
            is_current=True, title="当前版书名", author="文九", locator="cf.zip:f1",
        ),
        # 历史台账记录：强制历史来源，同 SHA 也不挂当前版。
        LegacySourceRecord(
            source_type=models.SRC_ARCHIVE_LEDGER, record_id="led-1",
            raw_name="〈台账丁〉历史台账.txt", sha256=seed_sha, is_current=False,
            title="当前版书名", author="文九", locator="ledger.csv:行2",
        ),
        # 对全部书都未可靠关联 → 独立未关联证据分组，不归属任何单本。
        LegacySourceRecord(
            source_type=models.SRC_ARCHIVE_ENTRY, record_id="un-1",
            raw_name="〈未关联戊〉孤立记录.txt", sha256="", path="/lib/nope.txt",
            level=models.LEVEL_L4, title="另一本书", author="佚名", locator="un.zip:f9",
        ),
    ]


@pytest.fixture()
def legacy_env(tmp_path: Path):
    db = _make_db(tmp_path)
    _seed(db)
    # 真实隔离 ZIP：l5-1 条目正文流读 SHA 由核验器实时回算，库内对齐同指纹文件。
    l5_name = "〈L5甲〉核验归档.txt"
    l5_body = "L5甲隔离核验正文".encode("utf-8")
    l5_zip = tmp_path / "l5.zip"
    with zipfile.ZipFile(l5_zip, "w") as zf:
        zf.writestr(l5_name, l5_body)
    l5_sha = hashlib.sha256(l5_body).hexdigest()
    with db.session() as s:
        s.add(BookFileRow(
            file_id="f-l5", book_id="b1", source_path="/lib/f-l5.txt",
            sha256=l5_sha, size=2048, original_name="l5-对齐文件.txt", chars=1200,
            chapter_count=5, last_chapter="第五章",
            created_at=datetime.now(), updated_at=datetime.now(),
        ))
    svc = TagRecoveryService(db, legacy_records=_legacy_records(l5_zip, l5_sha))
    pres = PresentationController(privacy=False)
    page = TagRecoveryPage(svc, presentation=pres)
    yield db, svc, page
    db.close()


def _table_texts(table: QTableWidget) -> list[str]:
    texts: list[str] = []
    for r in range(table.rowCount()):
        for c in range(table.columnCount()):
            it = table.item(r, c)
            if it and it.text():
                texts.append(it.text())
    return texts


def test_r8r1_groups_separately_and_unmatched_has_own_group(legacy_env, qapp):
    db, svc, page = legacy_env
    page.load_single("b1")

    texts = _table_texts(page.candidates_table)
    # 四类候选分别分组展示。
    for head in ("当前版可预览", "历史版本", "指纹冲突", "证据不足 / 待核实"):
        assert head in texts

    # 仅可信 L5 进当前预览；L4 / 冲突 / 台账历史均不进拟恢复简介。
    active = page.active_tags_for("b1")
    assert "L5甲" in active
    for banned in ("L4乙", "冲突丙", "台账丁"):
        assert banned not in active

    # 未关联记录不进本书候选明细。
    assert "未关联戊" not in texts

    # 未关联记录进入独立未关联证据分组。
    unmatched_texts = _table_texts(page.unmatched_table)
    assert "未关联戊" in unmatched_texts
    # 定位列保留来源定位（包名 + 条目）。
    assert "un.zip:f9" in unmatched_texts

    # 独立分组候选不归属任何单本。
    unmatched = svc.legacy_unmatched()
    u = next(c for c in unmatched if c.tag == "未关联戊")
    assert u.book_id == ""
    assert u.match_basis == models.MATCH_UNMATCHED
    assert u.version == models.TAG_VERSION_UNVERIFIED
    entry = page.current_entry()
    assert all(c.match_basis != models.MATCH_UNMATCHED for c in entry.candidates)


def test_r8r1_candidate_rows_keep_locator_evidence(legacy_env, qapp):
    db, svc, page = legacy_env
    page.load_single("b1")

    rows = _rows_by_tag(page)
    # L5 归档行：记录 ID / 依据 / 层级 / 指纹 / 定位留证。
    l5 = rows["L5甲"]
    assert page.candidates_table.item(l5, 7).text() == "l5-1"
    assert page.candidates_table.item(l5, 8).text() == "指纹一致"
    assert page.candidates_table.item(l5, 9).text() == "L5"
    fp_text = page.candidates_table.item(l5, 10).text()
    assert fp_text.endswith("…") and len(fp_text) == 9
    assert page.candidates_table.item(l5, 11).text() == "l5.zip:f1"

    # 台账历史行版本归属为历史版。
    led = rows["台账丁"]
    assert page.candidates_table.item(led, 2).text() == "历史版"
    assert page.candidates_table.item(led, 6).text() == "历史台账"
    assert page.candidates_table.item(led, 11).text() == "ledger.csv:行2"


def test_r8r1_privacy_redacts_legacy_evidence(legacy_env, qapp):
    db, svc, page = legacy_env
    # 打开隐私脱敏：候选 / 未关联展示层不含明文标签、指纹与定位。
    page._pres.set_privacy_mode(True)  # noqa: SLF001
    page.load_single("b1")

    cand_texts = " ".join(_table_texts(page.candidates_table))
    un_texts = " ".join(_table_texts(page.unmatched_table))
    for plain in ("L5甲", "L4乙", "冲突丙", "台账丁", "未关联戊", "un.zip:f9", "l5.zip:f1", "ledger.csv:行2"):
        assert plain not in cand_texts
        assert plain not in un_texts
    # 内存业务对象仍保留原始内容，脱敏不反写。
    entry = page.current_entry()
    assert any(c.tag == "L5甲" for c in entry.candidates)
    assert any(c.tag == "未关联戊" for c in svc.legacy_unmatched())


def test_r8r1_legacy_view_read_only_no_writeback(legacy_env, qapp):
    db, svc, page = legacy_env
    before = _book_records(db)
    before_ops = _op_record_count(db)

    page.load_batch()
    page.load_single("b1")
    # 勾选 / 切书只在内存形成预览选择，不触发写回。
    rows = _rows_by_tag(page)
    box = _row_checkbox(page, rows["L5甲"])
    if box.isEnabled():
        box.setChecked(False)
        box.setChecked(True)

    after = _book_records(db)
    after_ops = _op_record_count(db)
    assert before == after
    assert before_ops == after_ops
    # Writer 未装配：回填 / 撤销入口保持禁用。
    assert page.has_writer() is False
    assert not page.apply_single_btn.isEnabled()
    assert not page.apply_batch_btn.isEnabled()


