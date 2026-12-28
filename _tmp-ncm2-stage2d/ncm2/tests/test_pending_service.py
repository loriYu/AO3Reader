"""第一批：待整理（Pending）服务隔离验收测试。

覆盖：待确认列表 / 原因推导 / 原因与完结状态筛选 / 版本对比字段 / 单条与批量确认 /
候选人工决议 / 用户决策保留 / 审计前置阻断（服务缺失、意图未持久化、STARTED 未持久化）。

全程 ``tmp_path`` 隔离 SQLite + 虚构数据；不连接真实云盘、不操作正式库 / 正式资料目录，
不执行真实上传 / 下载 / 删除 / 覆盖 / 迁移。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.db.database import Database
from ncm2.library import models, orm
from ncm2.library.orm import (
    BookFileRow,
    BookRow,
    BookVersionRow,
    CandidateRow,
    AuditIntentRow,
    SecurityAuditEventRow,
)
from ncm2.library.pending_service import PendingDeniedError, PendingService
from ncm2.security.audit_service import (
    AuditService,
    EVENT_EXEC_SUCCESS,
    EVENT_EXEC_FAILURE,
    STATE_PENDING_REPAIR,
)
from ncm2.security.result import Outcome


def _make_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "pending.db")
    db.create_all()
    return db


def _add_book(s, *, book_id: str, title: str, author: str = "作者",
              completion: str = "未知", needs_confirm: bool = True,
              confirmed: bool = False, author_pending: bool = False,
              title_flagged: bool = False, source_platform: str = "测试") -> None:
    s.add(BookRow(
        book_id=book_id, title=title, author=author, sort_title=title,
        sort_author=author, summary="", tags="", series="", completion=completion,
        rating=0, confirmed=confirmed, needs_confirm=needs_confirm,
        source_platform=source_platform, body_cleaned=False,
        title_flagged=title_flagged, author_pending=author_pending,
        created_at=datetime.now(), updated_at=datetime.now(),
    ))


def _add_file(s, *, book_id: str, file_id: str, sha: str = "a" * 64,
              size: int = 2048, chars: int = 1200, chapter_count: int = 5,
              last_chapter: str = "第五章 末章") -> None:
    s.add(BookFileRow(
        file_id=file_id, book_id=book_id, source_path=f"/lib/{file_id}.txt",
        sha256=sha, size=size, original_name=f"{file_id}.txt",
        chars=chars, chapter_count=chapter_count, last_chapter=last_chapter,
        created_at=datetime.now(), updated_at=datetime.now(),
    ))


def _add_version(s, *, book_id: str, version_id: str, relation: str = "initial",
                 status: str = "current", sha: str = "a" * 64, size: int = 2048,
                 chars: int = 1200, chapter_count: int = 5,
                 last_chapter: str = "第五章 末章") -> None:
    s.add(BookVersionRow(
        version_id=version_id, book_id=book_id, source_path=f"/lib/{version_id}.txt",
        sha256=sha, size=size, status=status, relation=relation,
        basis="测试版本留痕", parent_version_id="", original_name=f"{version_id}.txt",
        task_id=None, chars=chars, chapter_count=chapter_count, last_chapter=last_chapter,
        created_at=datetime.now(),
    ))


def _add_candidate(s, *, candidate_id: str, new_id: str, existing_id: str,
                   basis: str = "title_author", status: str = "pending",
                   reason: str = "同名同作者不同内容") -> None:
    s.add(CandidateRow(
        candidate_id=candidate_id, new_book_id=new_id, existing_book_id=existing_id,
        title_norm="标题", author_norm="作者", match_basis=basis, status=status,
        reason=reason, sha256="b" * 64, task_id=None, created_at=datetime.now(),
    ))


def _seed(db: Database) -> dict[str, str]:
    """构造三类条目：元数据待定、纯完结状态待定、带 pending 候选的重复/版本候选。"""
    with db.session() as s:
        # 作者待补 + 书名待定
        _add_book(s, book_id="b-author", title="书名待定甲", author="",
                  completion="已完结", author_pending=True, title_flagged=True)
        # 完结状态待核
        _add_book(s, book_id="b-completion", title="完结待定乙", author="作者乙",
                  completion="未知")
        # 带 pending 候选（重复/版本候选）
        _add_book(s, book_id="b-cand", title="北岸来信", author="沈既明",
                  completion="已完结")
        _add_book(s, book_id="b-existing", title="北岸来信", author="沈既明",
                  completion="已完结", needs_confirm=False, confirmed=True)
        _add_candidate(s, candidate_id="cand-1", new_id="b-cand", existing_id="b-existing")
        # 文件 / 版本线索
        _add_file(s, book_id="b-cand", file_id="f-cand", chars=1500,
                  chapter_count=8, last_chapter="第八章 终章")
        _add_version(s, book_id="b-cand", version_id="v-cand", chars=1500,
                     chapter_count=8, last_chapter="第八章 终章")
        _add_file(s, book_id="b-completion", file_id="f-comp", chars=800,
                  chapter_count=3, last_chapter="第三章 收尾")
        # 已确认、不在待整理
        _add_book(s, book_id="b-done", title="已确认书", author="作者丁",
                  completion="已完结", needs_confirm=False, confirmed=True)
        # 无残留原因的待确认条目：用户核对后即可放行
        _add_book(s, book_id="b-clean", title="信息齐全戊", author="作者戊",
                  completion="已完结")
    return {"author": "b-author", "completion": "b-completion",
            "cand": "b-cand", "existing": "b-existing", "done": "b-done",
            "clean": "b-clean"}


# =====================================================================
# 只读列表 / 原因推导 / 筛选
# =====================================================================

def test_list_pending_excludes_confirmed(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))
    items = svc.list_pending()
    listed = {i.book_id for i in items}
    assert ids["done"] not in listed
    assert ids["author"] in listed and ids["completion"] in listed and ids["cand"] in listed
    db.close()


def test_reason_derivation(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))
    by_id = {i.book_id: i for i in svc.list_pending()}

    assert set(by_id[ids["author"]].reasons) == {
        models.PENDING_REASON_AUTHOR, models.PENDING_REASON_TITLE,
    }
    assert by_id[ids["completion"]].reasons == (models.PENDING_REASON_COMPLETION,)
    assert by_id[ids["cand"]].reasons == (models.PENDING_REASON_CANDIDATE,)


def test_filter_by_reason_and_completion(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))

    author_only = {i.book_id for i in svc.list_pending(reason=models.PENDING_REASON_AUTHOR)}
    assert author_only == {ids["author"]}

    completion_unknown = {i.book_id for i in svc.list_pending(completion="未知")}
    assert completion_unknown == {ids["completion"]}

    cand_only = {i.book_id for i in svc.list_pending(reason=models.PENDING_REASON_CANDIDATE)}
    assert cand_only == {ids["cand"]}


def test_version_compare_fields_present(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))
    item = next(i for i in svc.list_pending() if i.book_id == ids["cand"])

    assert item.files and item.versions
    f = item.files[0]
    assert f.size == 2048 and f.chars == 1500 and f.chapter_count == 8
    assert f.last_chapter == "第八章 终章"
    v = item.versions[0]
    assert v.chars == 1500 and v.chapter_count == 8 and v.last_chapter == "第八章 终章"
    assert v.status == "current" and v.relation == "initial"
    db.close()


def test_list_pending_refreshes_from_real_db(tmp_path: Path):
    """刷新：删除 / 变更隔离库记录后重读，列表反映真实库状态（不使用静态演示数据）。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))
    assert any(i.book_id == ids["completion"] for i in svc.list_pending())

    with db.session() as s:
        row = s.get(BookRow, ids["completion"])
        row.needs_confirm = False
        row.confirmed = True
    assert not any(i.book_id == ids["completion"] for i in svc.list_pending())
    db.close()


# =====================================================================
# 确认：单条 / 批量 / 决策保留
# =====================================================================

def test_confirm_single_clears_pending_when_no_residual_reason(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))

    results = svc.confirm_books([ids["clean"]], actor="tester")
    assert len(results) == 1 and results[0]["ok"]
    assert results[0]["audit_state"] == "recorded"

    with db.session() as s:
        row = s.get(BookRow, ids["clean"])
        assert row.confirmed is True
        assert row.needs_confirm is False
    db.close()


def test_confirm_keeps_residual_completion_unknown(tmp_path: Path):
    """完结状态仍未知：确认后保留待确认，不静默清空未消除的原因。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))
    svc.confirm_books([ids["completion"]], actor="tester")
    with db.session() as s:
        row = s.get(BookRow, ids["completion"])
        assert row.confirmed is True
        assert row.needs_confirm is True
    db.close()


def test_confirm_batch_keeps_residual_reason_and_keeps_candidate_pending(tmp_path: Path):
    """确认后仍有 pending 候选 → 保留 needs_confirm；候选不自动 resolved（决策保留）。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))

    results = svc.confirm_books([ids["author"], ids["cand"]], actor="tester")
    by_id = {r["book_id"]: r for r in results}
    assert by_id[ids["author"]]["ok"] and by_id[ids["cand"]]["ok"]

    with db.session() as s:
        author = s.get(BookRow, ids["author"])
        cand = s.get(BookRow, ids["cand"])
        # author 仍作者待补 / 书名待定 → 保留待确认
        assert author.needs_confirm is True
        # cand 仍有 pending 候选 → 保留待确认
        assert cand.needs_confirm is True
        pending = s.scalars(
            select(CandidateRow).where(CandidateRow.new_book_id == ids["cand"])
        ).first()
        # 候选未被自动决议，仍 pending，未自动合并 / 覆盖
        assert pending.status == "pending"
    db.close()


def test_confirm_does_not_touch_body_files(tmp_path: Path):
    """确认动作不删除 / 覆盖正文文件与版本留痕。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))
    svc.confirm_books([ids["cand"]], actor="tester")

    with db.session() as s:
        assert len(s.scalars(select(BookFileRow).where(BookFileRow.book_id == ids["cand"])).all()) == 1
        assert len(s.scalars(select(BookVersionRow).where(BookVersionRow.book_id == ids["cand"])).all()) == 1
    db.close()


def _confirm_intents(s) -> list[AuditIntentRow]:
    return list(s.scalars(
        select(AuditIntentRow).where(AuditIntentRow.action == "confirm_books")
    ).all())


def _events(s, event_type: str) -> list[SecurityAuditEventRow]:
    return list(s.scalars(
        select(SecurityAuditEventRow).where(
            SecurityAuditEventRow.event_type == event_type,
        )
    ).all())


def test_confirm_missing_book_reports_not_found(tmp_path: Path):
    db = _make_db(tmp_path)
    svc = PendingService(db, audit=AuditService(db))
    results = svc.confirm_books(["no-such"], actor="tester")
    assert results[0]["ok"] is False and "不存在" in results[0]["reason"]

    # 全部缺失、零写入：整体审计必须 FAILED，不得记 SUCCESS / 成功事件。
    with db.session() as s:
        intents = _confirm_intents(s)
        assert len(intents) == 1
        assert intents[0].outcome == Outcome.FAILED.value
        assert _events(s, EVENT_EXEC_SUCCESS) == []
        assert len(_events(s, EVENT_EXEC_FAILURE)) == 1
    db.close()


def test_confirm_batch_all_success_records_success(tmp_path: Path):
    """全部成功：整体审计记 SUCCESS。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))

    results = svc.confirm_books([ids["clean"], ids["completion"]], actor="tester")
    assert all(r["ok"] for r in results)

    with db.session() as s:
        intents = _confirm_intents(s)
        assert len(intents) == 1
        assert intents[0].outcome == Outcome.SUCCESS.value
        assert len(_events(s, EVENT_EXEC_SUCCESS)) == 1
        assert _events(s, EVENT_EXEC_FAILURE) == []
        clean = s.get(BookRow, ids["clean"])
        assert clean.confirmed is True
    db.close()


def test_confirm_batch_partial_failure_records_failed(tmp_path: Path):
    """部分成功、部分缺失：整体审计记 FAILED，不伪装全部成功；已存在资料仍确认。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))

    results = svc.confirm_books([ids["clean"], "no-such"], actor="tester")
    by_id = {r["book_id"]: r for r in results}
    assert by_id[ids["clean"]]["ok"] is True
    assert by_id["no-such"]["ok"] is False

    with db.session() as s:
        intents = _confirm_intents(s)
        assert len(intents) == 1
        assert intents[0].outcome == Outcome.FAILED.value
        # 不得出现成功事件。
        assert _events(s, EVENT_EXEC_SUCCESS) == []
        assert len(_events(s, EVENT_EXEC_FAILURE)) == 1
        # 已存在资料的确认写入保留；缺失资料仍不存在。
        assert s.get(BookRow, ids["clean"]).confirmed is True
        assert s.get(BookRow, "no-such") is None
    db.close()


def test_confirm_batch_transaction_failure_not_faked(tmp_path: Path):
    """事务中断：闭环记 FAILED、上抛、正本无部分写入。"""
    db = _make_db(tmp_path)
    audit_db = Database(tmp_path / "audit-tx.db")
    audit_db.create_all()
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(audit_db))

    class _BoomSession:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def get(self, *a, **k):
            raise RuntimeError("事务中断 secret-batch")

    orig = db.session
    db.session = lambda: _BoomSession()  # type: ignore[assignment]
    try:
        with pytest.raises(RuntimeError, match="secret-batch"):
            svc.confirm_books([ids["clean"], ids["completion"]], actor="tester")
    finally:
        db.session = orig  # type: ignore[assignment]

    with db.session() as s:
        row = s.get(BookRow, ids["clean"])
        assert row.confirmed is False
        assert row.needs_confirm is True
    with audit_db.session() as s:
        intents = _confirm_intents(s)
        assert len(intents) == 1
        assert intents[0].outcome == Outcome.FAILED.value
        assert _events(s, EVENT_EXEC_SUCCESS) == []
        assert len(_events(s, EVENT_EXEC_FAILURE)) == 1
    db.close()
    audit_db.close()


def test_confirm_batch_audit_close_exception_not_faked(tmp_path: Path):
    """审计闭环抛异常：业务写入落地，审计维度 pending_repair，不伪报 SUCCESS。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    audit = AuditService(db)
    svc = PendingService(db, audit=audit)

    def _boom(*_a, **_k):
        raise RuntimeError("审计闭环中断 secret-close")

    orig_close = audit.complete_intent
    audit.complete_intent = _boom  # type: ignore[assignment]
    try:
        results = svc.confirm_books([ids["clean"]], actor="tester")
    finally:
        audit.complete_intent = orig_close  # type: ignore[assignment]

    assert results[0]["ok"] is True
    assert results[0]["audit_state"] == STATE_PENDING_REPAIR
    with db.session() as s:
        row = s.get(BookRow, ids["clean"])
        assert row.confirmed is True
        intents = _confirm_intents(s)
        assert len(intents) == 1
        assert intents[0].outcome != Outcome.SUCCESS.value
    db.close()


# =====================================================================
# 候选人工决议
# =====================================================================

def test_resolve_candidate_same_and_different(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))

    same = svc.resolve_candidate("cand-1", models.CANDIDATE_DECISION_SAME, actor="tester")
    assert same.status == models.CANDIDATE_DECISION_SAME
    with db.session() as s:
        row = s.get(CandidateRow, "cand-1")
        assert row.resolved_by == "tester" and row.resolved_at is not None

    # 再加一条 different 候选并决议（不同书对，避开唯一约束）
    with db.session() as s:
        _add_candidate(s, candidate_id="cand-2", new_id="b-cand", existing_id="b-other")
    diff = svc.resolve_candidate("cand-2", models.CANDIDATE_DECISION_DIFFERENT, actor="tester")
    assert diff.status == models.CANDIDATE_DECISION_DIFFERENT
    db.close()


def test_resolve_candidate_refuses_to_override_existing_decision(tmp_path: Path):
    """已决议候选再决议被拒：保留用户既有决定，不覆盖。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))
    svc.resolve_candidate("cand-1", models.CANDIDATE_DECISION_SAME, actor="tester")

    with pytest.raises(PendingDeniedError):
        svc.resolve_candidate("cand-1", models.CANDIDATE_DECISION_DIFFERENT, actor="other")
    db.close()


def test_resolve_candidate_invalid_decision(tmp_path: Path):
    db = _make_db(tmp_path)
    svc = PendingService(db, audit=AuditService(db))
    with pytest.raises(ValueError):
        svc.resolve_candidate("cand-1", "merge_all", actor="tester")
    db.close()


# =====================================================================
# 审计前置阻断（fail-closed）
# =====================================================================

def test_confirm_blocked_when_audit_service_missing(tmp_path: Path):
    """audit=None：无审计服务即阻断，且不产生任何写库副作用。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db)  # 未装配审计

    with pytest.raises(PendingDeniedError):
        svc.confirm_books([ids["completion"]], actor="tester")

    with db.session() as s:
        row = s.get(BookRow, ids["completion"])
        assert row.confirmed is False and row.needs_confirm is True
    db.close()


def test_confirm_blocked_when_intent_not_persisted(tmp_path: Path):
    """审计库不可用、意图未持久化 → 阻断，不写库。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    audit = AuditService(None)  # 无库无 journal：begin_intent persisted=False
    svc = PendingService(db, audit=audit)

    with pytest.raises(PendingDeniedError):
        svc.confirm_books([ids["completion"]], actor="tester")

    with db.session() as s:
        row = s.get(BookRow, ids["completion"])
        assert row.confirmed is False
    db.close()


class _StartedFailsAudit:
    """begin 持久化成功，但 STARTED 登记返回 False，模拟启动资格未可靠落库。"""

    def __init__(self, inner: AuditService) -> None:
        self._inner = inner

    def begin_intent(self, **kwargs):
        return self._inner.begin_intent(**kwargs)

    def mark_started(self, intent_id: str, **kwargs) -> bool:
        return False

    def record_event(self, *args, **kwargs):
        return "", False

    def complete_intent(self, *args, **kwargs) -> str:
        return "pending_repair"


def test_confirm_blocked_when_started_not_persisted(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=_StartedFailsAudit(AuditService(db)))

    with pytest.raises(PendingDeniedError):
        svc.confirm_books([ids["completion"]], actor="tester")

    with db.session() as s:
        row = s.get(BookRow, ids["completion"])
        assert row.confirmed is False
    db.close()


def test_resolve_blocked_when_audit_missing(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db)  # 无审计
    with pytest.raises(PendingDeniedError):
        svc.resolve_candidate("cand-1", models.CANDIDATE_DECISION_SAME, actor="tester")
    with db.session() as s:
        row = s.get(CandidateRow, "cand-1")
        assert row.status == "pending"
    db.close()


def test_confirm_requires_actor(tmp_path: Path):
    db = _make_db(tmp_path)
    svc = PendingService(db, audit=AuditService(db))
    with pytest.raises(ValueError):
        svc.confirm_books(["b-completion"], actor="")
    db.close()


def test_confirm_empty_selection_rejected(tmp_path: Path):
    db = _make_db(tmp_path)
    svc = PendingService(db, audit=AuditService(db))
    with pytest.raises(ValueError):
        svc.confirm_books([], actor="tester")
    db.close()
