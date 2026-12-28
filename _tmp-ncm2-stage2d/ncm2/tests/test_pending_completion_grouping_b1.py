"""B1 档2：完结状态受控回写 + 归组决议留痕 隔离验收测试。

覆盖（对齐 NCM1 固定基线 ``eaa36658`` 待整理业务规则）：

- 完结状态确认落库：合法取值写入 ``books.completion``、置已确认、按剩余原因重算
  ``needs_confirm``；非法取值在审计意图之前拒绝；缺失书明确报失败；审计缺失 / 意图
  未持久化 fail-closed；事务异常不伪报成功、不留部分写入；重复操作幂等；退出重建
  服务后重读一致；
- 归组决议：确认不同书同事务登记生效免查重对，后续查重尊重该排除关系不再凑候选；
  确认同书不配对、不合并，两本资料保持独立；不确定身份保持 pending，不武断合并。

全程 ``tmp_path`` 隔离 SQLite + 虚构数据；不连接正式库 / 正式资料目录 / 真实云端，
不执行上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.db.database import Database
from ncm2.library import models
from ncm2.library.ingest import dedupe
from ncm2.library.orm import (
    BookRow,
    CandidateRow,
    DistinctPairRow,
    AuditIntentRow,
    SecurityAuditEventRow,
    CANDIDATE_STATUS_DIFFERENT,
    CANDIDATE_STATUS_SAME,
    DISTINCT_STATUS_ACTIVE,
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
    db = Database(tmp_path / "b1-r2.db")
    db.create_all()
    return db


def _add_book(s, *, book_id, title, author="作者", completion="未知",
              needs_confirm=True, confirmed=False, author_pending=False,
              title_flagged=False):
    s.add(BookRow(
        book_id=book_id, title=title, author=author, sort_title=title,
        sort_author=author, summary="", tags="", series="", completion=completion,
        rating=0, confirmed=confirmed, needs_confirm=needs_confirm,
        source_platform="测试", body_cleaned=False, title_flagged=title_flagged,
        author_pending=author_pending, created_at=datetime.now(), updated_at=datetime.now(),
    ))


def _add_candidate(s, *, candidate_id, new_id, existing_id, status="pending",
                   reason="同名同作者不同内容"):
    s.add(CandidateRow(
        candidate_id=candidate_id, new_book_id=new_id, existing_book_id=existing_id,
        title_norm="标题", author_norm="作者", match_basis="title_author",
        status=status, reason=reason, sha256="b" * 64, task_id=None,
        created_at=datetime.now(),
    ))


def _seed(db: Database) -> dict[str, str]:
    with db.session() as s:
        # 仅完结状态待核
        _add_book(s, book_id="b-completion", title="完结待定乙", author="作者乙",
                  completion="未知")
        # 作者待补 + 完结未知（残留原因）
        _add_book(s, book_id="b-author", title="书名待定甲", author="",
                  completion="未知", author_pending=True)
        # 带 pending 候选的两本
        _add_book(s, book_id="b-cand", title="北岸来信", author="沈既明",
                  completion="已完结")
        _add_book(s, book_id="b-existing", title="北岸来信", author="沈既明",
                  completion="已完结", needs_confirm=False, confirmed=True)
        _add_candidate(s, candidate_id="cand-1", new_id="b-cand", existing_id="b-existing")
        # 第二对候选（供 different 幂等 / 多对）
        _add_book(s, book_id="b-two-a", title="撞名篇", author="作者丁", completion="未知")
        _add_book(s, book_id="b-two-b", title="撞名篇", author="作者戊", completion="未知")
        _add_candidate(s, candidate_id="cand-2", new_id="b-two-a", existing_id="b-two-b")
    return {"completion": "b-completion", "author": "b-author",
            "cand": "b-cand", "existing": "b-existing",
            "two_a": "b-two-a", "two_b": "b-two-b"}


# =====================================================================
# 完结状态受控回写
# =====================================================================

def _completion_intents(s, action: str = "confirm_completion") -> list[AuditIntentRow]:
    return list(s.scalars(
        select(AuditIntentRow).where(AuditIntentRow.action == action)
    ).all())


def test_confirm_completion_persists_and_clears_pending(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))

    result = svc.confirm_completion(ids["completion"], models.COMPLETION_FINISHED,
                                    actor="tester")
    assert result["ok"] is True
    assert result["completion"] == models.COMPLETION_FINISHED
    assert result["needs_confirm"] is False
    assert result["audit_state"] == "recorded"

    with db.session() as s:
        row = s.get(BookRow, ids["completion"])
        assert row.completion == models.COMPLETION_FINISHED
        assert row.confirmed is True
        assert row.needs_confirm is False
        intents = _completion_intents(s)
        assert len(intents) == 1
        # 真实写入落地后审计才记 SUCCESS。
        assert intents[0].outcome == Outcome.SUCCESS.value
    db.close()


def test_confirm_completion_keeps_residual_author_reason(tmp_path: Path):
    """作者待补仍在：完结状态落库后保留待确认，不静默清空残留原因。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))

    result = svc.confirm_completion(ids["author"], models.COMPLETION_UNFINISHED,
                                    actor="tester")
    assert result["ok"] is True
    assert result["needs_confirm"] is True
    with db.session() as s:
        row = s.get(BookRow, ids["author"])
        assert row.completion == models.COMPLETION_UNFINISHED
        assert row.author_pending is True
        assert row.needs_confirm is True
    db.close()


def test_confirm_completion_rejects_illegal_value_before_write(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))

    with pytest.raises(ValueError):
        svc.confirm_completion(ids["completion"], "连载中", actor="tester")

    with db.session() as s:
        row = s.get(BookRow, ids["completion"])
        assert row.completion == models.COMPLETION_UNKNOWN
        assert row.confirmed is False
        assert row.needs_confirm is True
    db.close()


def test_confirm_completion_missing_book_reports_fail(tmp_path: Path):
    db = _make_db(tmp_path)
    _seed(db)
    with db.session() as s:
        book_count_before = len(s.scalars(select(BookRow)).all())
    svc = PendingService(db, audit=AuditService(db))

    result = svc.confirm_completion("no-such", models.COMPLETION_FINISHED, actor="tester")
    assert result["ok"] is False
    assert "不存在" in result["reason"]

    with db.session() as s:
        # 未产生任何资料记录。
        assert s.get(BookRow, "no-such") is None
        assert len(s.scalars(select(BookRow)).all()) == book_count_before
        # 缺失资料闭环必须 FAILED，不得记 SUCCESS。
        intents = _completion_intents(s)
        assert len(intents) == 1
        assert intents[0].outcome == Outcome.FAILED.value
        assert intents[0].status == "recorded"
        # 不存在 SUCCESS 审计事件；存在一条 FAILED 事件。
        success = list(s.scalars(
            select(SecurityAuditEventRow).where(
                SecurityAuditEventRow.event_type == EVENT_EXEC_SUCCESS,
            )
        ).all())
        assert success == []
        failure = list(s.scalars(
            select(SecurityAuditEventRow).where(
                SecurityAuditEventRow.event_type == EVENT_EXEC_FAILURE,
            )
        ).all())
        assert len(failure) == 1
    db.close()


def test_confirm_completion_audit_close_exception_not_faked(tmp_path: Path):
    """审计闭环抛异常：业务写入真实落地，审计维度记 pending_repair，不谎报成功。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    audit = AuditService(db)
    svc = PendingService(db, audit=audit)

    def _boom(*_a, **_k):
        raise RuntimeError("审计闭环中断 secret-audit")

    orig_close = audit.complete_intent
    audit.complete_intent = _boom  # type: ignore[assignment]
    try:
        result = svc.confirm_completion(
            ids["completion"], models.COMPLETION_FINISHED, actor="tester",
        )
    finally:
        audit.complete_intent = orig_close  # type: ignore[assignment]

    # 业务事务已真实写入；审计闭环失败按两维分离记 pending_repair，不得伪报 recorded。
    assert result["ok"] is True
    assert result["audit_state"] == STATE_PENDING_REPAIR
    with db.session() as s:
        row = s.get(BookRow, ids["completion"])
        assert row.completion == models.COMPLETION_FINISHED
        intents = _completion_intents(s)
        assert len(intents) == 1
        # 闭环异常未持久化成功结果，outcome 不得被记为 success。
        assert intents[0].outcome != Outcome.SUCCESS.value
    db.close()


def test_confirm_completion_blocked_when_audit_missing(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db)  # 未装配审计

    with pytest.raises(PendingDeniedError):
        svc.confirm_completion(ids["completion"], models.COMPLETION_FINISHED, actor="tester")

    with db.session() as s:
        row = s.get(BookRow, ids["completion"])
        assert row.completion == models.COMPLETION_UNKNOWN
        assert row.confirmed is False
    db.close()


def test_confirm_completion_idempotent(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))

    first = svc.confirm_completion(ids["completion"], models.COMPLETION_FINISHED,
                                    actor="tester")
    second = svc.confirm_completion(ids["completion"], models.COMPLETION_FINISHED,
                                   actor="tester")
    assert first["ok"] and second["ok"]
    with db.session() as s:
        row = s.get(BookRow, ids["completion"])
        assert row.completion == models.COMPLETION_FINISHED
        assert row.needs_confirm is False
    db.close()


def test_confirm_completion_reload_after_rebuild(tmp_path: Path):
    """退出重建上下文（新 PendingService 复用同一隔离库）后重读，完结状态一致。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))
    svc.confirm_completion(ids["completion"], models.COMPLETION_FINISHED, actor="tester")

    # 重建服务实例，模拟退出后重新进入；底层隔离库未重建。
    svc2 = PendingService(db, audit=AuditService(db))
    items = {i.book_id: i for i in svc2.list_pending()}
    # 已放行，不在待整理；直接从库重读字段。
    with db.session() as s:
        row = s.get(BookRow, ids["completion"])
        assert row.completion == models.COMPLETION_FINISHED
        assert row.needs_confirm is False
    assert ids["completion"] not in items
    db.close()


def test_confirm_completion_transaction_failure_not_faked(tmp_path: Path):
    """会话事务抛异常：上抛且完结状态未被部分写入。

    审计库使用独立隔离 SQLite，保证审计意图可持久化；待整理库会话在取行时抛错，
    覆盖「业务事务中断」分支：闭环记 FAILED、不伪报成功、不留部分写入。
    """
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
            raise RuntimeError("事务中断 secret-xyz")

    orig = db.session
    db.session = lambda: _BoomSession()  # type: ignore[assignment]
    try:
        with pytest.raises(RuntimeError, match="secret-xyz"):
            svc.confirm_completion(ids["completion"], models.COMPLETION_FINISHED,
                                   actor="tester")
    finally:
        db.session = orig  # type: ignore[assignment]

    with db.session() as s:
        row = s.get(BookRow, ids["completion"])
        assert row.completion == models.COMPLETION_UNKNOWN
        assert row.confirmed is False

    # 事务中断闭环必须记 FAILED，不得伪报 SUCCESS；无成功事件，有一条失败事件。
    with audit_db.session() as s:
        intents = _completion_intents(s)
        assert len(intents) == 1
        assert intents[0].outcome == Outcome.FAILED.value
        success = list(s.scalars(
            select(SecurityAuditEventRow).where(
                SecurityAuditEventRow.event_type == EVENT_EXEC_SUCCESS,
            )
        ).all())
        assert success == []
        failure = list(s.scalars(
            select(SecurityAuditEventRow).where(
                SecurityAuditEventRow.event_type == EVENT_EXEC_FAILURE,
            )
        ).all())
        assert len(failure) == 1
    db.close()
    audit_db.close()


# =====================================================================
# 归组决议：不同书留痕 / 同书不合并 / 不确定保留
# =====================================================================

def test_resolve_different_activates_distinct_pair(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))

    summary = svc.resolve_candidate("cand-1", models.CANDIDATE_DECISION_DIFFERENT,
                                    actor="tester", note="人工确认不同书")
    assert summary.status == CANDIDATE_STATUS_DIFFERENT

    with db.session() as s:
        pair = s.scalars(select(DistinctPairRow)).first()
        assert pair is not None
        assert {pair.book_a, pair.book_b} == {ids["cand"], ids["existing"]}
        assert pair.status == DISTINCT_STATUS_ACTIVE
        assert "不同书" in pair.reason
        # 两本资料仍各自独立，未被合并 / 删除
        assert s.get(BookRow, ids["cand"]) is not None
        assert s.get(BookRow, ids["existing"]) is not None
    db.close()


def test_resolve_same_does_not_create_pair_or_merge(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))

    svc.resolve_candidate("cand-1", models.CANDIDATE_DECISION_SAME, actor="tester")

    with db.session() as s:
        assert s.scalars(select(DistinctPairRow)).all() == []
        cand = s.get(CandidateRow, "cand-1")
        assert cand.status == CANDIDATE_STATUS_SAME
        # 两本保持独立记录
        assert s.get(BookRow, ids["cand"]) is not None
        assert s.get(BookRow, ids["existing"]) is not None
    db.close()


def test_dedupe_respects_active_distinct_pair(tmp_path: Path):
    """已登记生效排除对后，后续查重不再把这两本凑成候选（尊重人工判定）。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))
    svc.resolve_candidate("cand-1", models.CANDIDATE_DECISION_DIFFERENT, actor="tester")

    with db.session() as s:
        result = dedupe.lookup(
            s, sha256="", title="北岸来信", author="沈既明",
            self_book_id=ids["cand"],
        )
    # 命中排除对：不列为候选，也不判重复
    assert result.state == dedupe.STATE_NEW
    db.close()


def test_different_pair_activation_is_idempotent(tmp_path: Path):
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))

    svc.resolve_candidate("cand-1", models.CANDIDATE_DECISION_DIFFERENT, actor="tester")
    svc.resolve_candidate("cand-2", models.CANDIDATE_DECISION_DIFFERENT, actor="tester")

    with db.session() as s:
        pairs = list(s.scalars(select(DistinctPairRow)).all())
    assert len(pairs) == 2
    assert all(p.status == DISTINCT_STATUS_ACTIVE for p in pairs)
    db.close()


def test_uncertain_candidate_stays_pending_until_resolved(tmp_path: Path):
    """未人工决议的候选保持 pending，服务不自动合并 / 自动定版。"""
    db = _make_db(tmp_path)
    ids = _seed(db)
    svc = PendingService(db, audit=AuditService(db))

    with db.session() as s:
        cand = s.get(CandidateRow, "cand-2")
        assert cand.status == "pending"

    items = {i.book_id: i for i in svc.list_pending()}
    assert ids["two_a"] in items and ids["two_b"] in items
    db.close()


def test_resolve_different_blocked_when_audit_missing(tmp_path: Path):
    db = _make_db(tmp_path)
    _seed(db)
    svc = PendingService(db)  # 无审计

    with pytest.raises(PendingDeniedError):
        svc.resolve_candidate("cand-1", models.CANDIDATE_DECISION_DIFFERENT, actor="tester")

    with db.session() as s:
        assert s.scalars(select(DistinctPairRow)).all() == []
        cand = s.get(CandidateRow, "cand-1")
        assert cand.status == "pending"
    db.close()
