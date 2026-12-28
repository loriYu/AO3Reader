"""待整理（Pending）业务编排服务（第一批，隔离库）。

职责边界（对齐 NCM 1.0 ``ConfirmPage`` / ``modules/library.py`` 成熟流程）：

- 读取隔离库中 ``needs_confirm`` 的资料，按既有标记 / 候选记录推导待确认原因；
- 区分「重复文件 / 版本更新」候选与元数据待定（作者 / 书名 / 完结状态）条目；
- 提供单条 / 批量确认与候选人工决议；确认与决议均为本地元数据写，**必须经现有
  授权 / 审计门禁**：审计服务缺失、意图未持久化、STARTED 未持久化时，在任何写库
  副作用之前阻断，不伪造持久化审计；
- 保留用户对重复项 / 版本选择 / 冲突处理的决定：候选未人工决议前保持 pending，
  服务不自动合并、不自动覆盖、不自动选定版本。

不做（本批边界，列入功能映射表「待后续整合」）：字数 / 章节 / 序列一键定版、
整组拆成独立书、同名跨书分组对照、本地优先记忆；本模块不连接真实云盘、不触碰
正式库 / 正式资料目录，只使用传入的隔离数据库与临时目录。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select

from ..security.result import Outcome
from . import models, reasons
from .validation import validate_field
from .orm import (
    BookFileRow,
    BookRow,
    BookVersionRow,
    CandidateRow,
    DistinctPairRow,
    CANDIDATE_STATUS_PENDING,
    CANDIDATE_STATUS_SAME,
    CANDIDATE_STATUS_DIFFERENT,
    DISTINCT_STATUS_ACTIVE,
)

# 候选决议取值与 orm 常量对齐，避免在服务层另造一套状态。
_VALID_DECISIONS = {
    models.CANDIDATE_DECISION_SAME: CANDIDATE_STATUS_SAME,
    models.CANDIDATE_DECISION_DIFFERENT: CANDIDATE_STATUS_DIFFERENT,
}


class PendingDeniedError(RuntimeError):
    """待整理操作被安全门禁阻断（审计不可用 / 要素不符 / 状态不允许）。"""


def _now() -> datetime:
    return datetime.now()


class PendingService:
    """待整理只读查询 + 受控确认 / 决议编排。

    参数:
        db: 隔离数据库实例（``ncm2.db.database.Database``）。
        audit: 可靠审计服务（``AuditService``）；未装配时副作用动作 fail-closed。
    """

    def __init__(self, db: Any, *, audit: Any = None) -> None:
        self._db = db
        self._audit = audit

    # ==================================================================
    # 只读查询（不经执行意图，浏览 / 筛选 / 对比均为本地只读）
    # ==================================================================

    def list_pending(
        self,
        reason: Optional[str] = None,
        completion: Optional[str] = None,
    ) -> list[models.PendingItem]:
        """列出待确认资料；可按原因类别 / 完结状态筛选。

        ``reason`` 命中条目至少含该原因类别之一；``completion`` 精确匹配完结状态。
        不返回 ``needs_confirm=False`` 的已确认资料。
        """
        with self._db.session() as s:
            stmt = select(BookRow).where(BookRow.needs_confirm.is_(True))
            if completion:
                stmt = stmt.where(BookRow.completion == completion)
            rows = list(s.scalars(stmt.order_by(BookRow.updated_at.desc())).all())
            items: list[models.PendingItem] = []
            for row in rows:
                item = self._build_item(s, row)
                if reason is not None and reason not in item.reasons:
                    continue
                items.append(item)
        return items

    def list_versions_for(self, book_id: str) -> list[models.PendingVersionEntry]:
        """列出指定书的全部版本留痕（含历史）；只读，不提供恢复 / 替换入口。"""
        with self._db.session() as s:
            row = s.get(BookRow, book_id)
            if row is None:
                raise KeyError(f"资料不存在: {book_id}")
            versions = list(s.scalars(
                select(BookVersionRow)
                .where(BookVersionRow.book_id == book_id)
                .order_by(BookVersionRow.created_at, BookVersionRow.version_id)
            ).all())
            return [self._version_entry(v) for v in versions]

    def list_candidates(self, status: str = CANDIDATE_STATUS_PENDING) -> list[models.CandidateSummary]:
        """列出候选记录（默认仅 pending）；只读，供待整理页对照重复 / 版本候选。"""
        with self._db.session() as s:
            stmt = select(CandidateRow)
            if status:
                stmt = stmt.where(CandidateRow.status == status)
            rows = list(s.scalars(stmt.order_by(CandidateRow.created_at)).all())
            return [self._candidate_summary(c) for c in rows]

    # ==================================================================
    # 受控动作：确认（单条 / 批量）
    # ==================================================================

    def confirm_books(
        self,
        book_ids: list[str],
        *,
        actor: str,
        task_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """人工确认一组资料入库。

        - 仅置 ``confirmed=True``；是否解除 ``needs_confirm`` 由剩余未处理原因判定：
          仍有 pending 候选、作者待补、完结状态未知或书名待定的，保留待确认，不静默
          清空用户尚未处理的原因；
        - 不删除 / 不覆盖任何正文文件，不改动候选指纹与版本留痕；
        - 审计前置：服务缺失 / 意图未持久化 / STARTED 未持久化时，写库前阻断。
        """
        if not book_ids:
            raise ValueError("待确认条目为空")
        if not actor:
            raise ValueError("确认操作者不得为空")
        deduped: list[str] = []
        seen: set[str] = set()
        for bid in book_ids:
            if bid not in seen:
                seen.add(bid)
                deduped.append(bid)

        intent_id = self._open_intent(
            action="confirm_books",
            category="LOCAL",
            subject=",".join(deduped),
            detail={"count": len(deduped), "op": "confirm"},
            task_id=task_id,
        )
        results: list[dict[str, Any]] = []
        try:
            with self._db.session() as s:
                for bid in deduped:
                    row = s.get(BookRow, bid)
                    if row is None:
                        results.append({
                            "book_id": bid, "ok": False, "reason": "资料不存在",
                            "reasons_after": [], "audit_state": "",
                        })
                        continue
                    row.confirmed = True
                    pending_candidate = self._has_pending_candidate(s, bid)
                    row.needs_confirm = bool(
                        pending_candidate
                        or row.author_pending
                        or row.completion == models.COMPLETION_UNKNOWN
                        or row.title_flagged
                    )
                    reasons = self._reasons(row, pending_candidate)
                    results.append({
                        "book_id": bid, "ok": True, "reason": "",
                        "reasons_after": reasons,
                        "needs_confirm": row.needs_confirm,
                    })
        except Exception:
            self._close_intent(intent_id, Outcome.FAILED, reason="确认事务失败")
            raise

        # 整体审计 outcome 按逐本真实结果分流：全部成功才记 SUCCESS；
        # 全部缺失 / 部分失败记 FAILED，不得把部分失败伪装成全部成功。
        failed = [r["book_id"] for r in results if not r["ok"]]
        if failed:
            outcome = Outcome.FAILED
            reason = "部分资料确认失败" if len(failed) < len(results) else "全部资料不存在，未写入"
        else:
            outcome = Outcome.SUCCESS
            reason = "批量确认完成"
        audit_state = self._close_intent(intent_id, outcome, reason=reason)
        for result in results:
            result["audit_state"] = audit_state
        return results

    # ==================================================================
    # 受控动作：送入待整理（B2-b/2 UI 闭环）
    # ==================================================================

    def mark_pending(
        self,
        book_ids: list[str],
        *,
        actor: str,
        task_id: Optional[str] = None,
        note: str = "",
    ) -> list[dict[str, Any]]:
        """把选中资料重新置为待整理（``needs_confirm=True``），经受控审计链路。

        - 仅翻转待整理标记；不改书名 / 作者 / 简介 / 完结状态，不删除正文或候选留痕；
        - 审计前置与逐本兜底口径与 :meth:`confirm_books` 一致；单本失败不伪装整批成功；
        - 不新造自由文本原因写回：归类仍由既有结构化标记经 ``reasons`` 派生。
        """
        if not book_ids:
            raise ValueError("待整理条目为空")
        if not actor:
            raise ValueError("操作者不得为空")
        deduped: list[str] = []
        seen: set[str] = set()
        for bid in book_ids:
            if bid not in seen:
                seen.add(bid)
                deduped.append(bid)

        intent_id = self._open_intent(
            action="mark_pending",
            category="LOCAL",
            subject=",".join(deduped),
            detail={"count": len(deduped), "op": "mark_pending", "note": note},
            task_id=task_id,
        )
        results: list[dict[str, Any]] = []
        try:
            with self._db.session() as s:
                for bid in deduped:
                    row = s.get(BookRow, bid)
                    if row is None:
                        results.append({
                            "book_id": bid, "ok": False, "reason": "资料不存在",
                            "needs_confirm": False, "audit_state": "",
                        })
                        continue
                    row.needs_confirm = True
                    reasons = self._reasons(row, self._has_pending_candidate(s, bid))
                    results.append({
                        "book_id": bid, "ok": True, "reason": "",
                        "needs_confirm": True, "reasons_after": reasons,
                    })
        except Exception:
            self._close_intent(intent_id, Outcome.FAILED, reason="送入待整理事务失败")
            raise

        failed = [r["book_id"] for r in results if not r["ok"]]
        if failed:
            outcome = Outcome.FAILED
            reason = "部分资料未送入待整理" if len(failed) < len(results) else "全部资料不存在，未写入"
        else:
            outcome = Outcome.SUCCESS
            reason = "已送入待整理"
        audit_state = self._close_intent(intent_id, outcome, reason=reason)
        for result in results:
            result["audit_state"] = audit_state
        return results

    # ==================================================================
    # 受控动作：完结状态确认回写
    # ==================================================================

    def confirm_completion(
        self,
        book_id: str,
        completion: str,
        *,
        actor: str,
        task_id: Optional[str] = None,
        note: str = "",
    ) -> dict[str, Any]:
        """人工确认一本资料的完结状态并落库（对齐 NCM1 ``confirm_book`` 完结回写）。

        - 先经既有字段校验（取值固定为 已完结 / 未完结 / 未知）；非法取值在打开
          审计意图之前拒绝，不产生写库副作用；
        - 写入 ``completion`` 并置 ``confirmed=True``；是否解除 ``needs_confirm`` 由
          剩余未处理原因判定（pending 候选 / 作者待补 / 完结仍未知 / 书名待定），
          不静默清空用户尚未处理的原因；
        - 不删除 / 不覆盖正文文件，不改候选指纹与版本留痕；
        - 审计前置：服务缺失 / 意图未持久化 / STARTED 未持久化时，写库前阻断；
          事务异常时闭环记 FAILED 并上抛，不产生部分写入、不伪报成功。
        """
        if not actor:
            raise ValueError("确认操作者不得为空")
        if not book_id:
            raise ValueError("资料标识不得为空")
        value, errs = validate_field("completion", completion)
        if errs:
            raise ValueError("；".join(errs))

        intent_id = self._open_intent(
            action="confirm_completion",
            category="LOCAL",
            subject=book_id,
            detail={"completion": value, "op": "confirm_completion"},
            task_id=task_id,
        )
        result: dict[str, Any]
        wrote = False
        try:
            with self._db.session() as s:
                row = s.get(BookRow, book_id)
                if row is None:
                    result = {
                        "book_id": book_id, "ok": False, "reason": "资料不存在",
                        "reasons_after": [], "needs_confirm": False,
                        "audit_state": "", "completion": "",
                    }
                else:
                    row.completion = value
                    row.confirmed = True
                    pending_candidate = self._has_pending_candidate(s, book_id)
                    row.needs_confirm = bool(
                        pending_candidate
                        or row.author_pending
                        or row.completion == models.COMPLETION_UNKNOWN
                        or row.title_flagged
                    )
                    reasons_after = self._reasons(row, pending_candidate)
                    wrote = True
                    result = {
                        "book_id": book_id, "ok": True, "reason": "",
                        "reasons_after": reasons_after,
                        "needs_confirm": row.needs_confirm,
                        "completion": row.completion,
                    }
        except Exception:
            self._close_intent(intent_id, Outcome.FAILED, reason="完结状态回写事务失败")
            raise

        # 只有事务内确实完成写入才记 SUCCESS；资料不存在（未产生任何写入）闭环为
        # FAILED，不得伪报成功。闭环本身失败时 _close_intent 返回 pending_repair，
        # 不谎报闭环成功。
        if wrote:
            audit_state = self._close_intent(
                intent_id, Outcome.SUCCESS, reason="完结状态确认完成",
            )
        else:
            audit_state = self._close_intent(
                intent_id, Outcome.FAILED, reason="资料不存在，未写入",
            )
        result["audit_state"] = audit_state
        return result

    # ==================================================================
    # 受控动作：候选人工决议
    # ==================================================================

    def resolve_candidate(
        self,
        candidate_id: str,
        decision: str,
        *,
        actor: str,
        task_id: Optional[str] = None,
        note: str = "",
    ) -> models.CandidateSummary:
        """人工对一条候选作出决议：确认为同一资料（same）或不同资料（different）。

        - 仅 pending 候选可决议；已决议记录不覆盖，保留用户既有决定；
        - 确认不同书时，同事务登记生效免查重对（``book_distinct_pairs``），后续查重
          尊重该人工判定、不再把这两本互相列为候选；确认同书不配对、不合并；
        - 不自动合并两本资料、不切换版本、不删除正文；决议落状态 / 操作者 / 时间；
        - 审计前置：同 :meth:`confirm_books`。
        """
        if decision not in _VALID_DECISIONS:
            raise ValueError(f"无效候选决议: {decision!r}")
        if not actor:
            raise ValueError("决议操作者不得为空")

        intent_id = self._open_intent(
            action="resolve_candidate",
            category="LOCAL",
            subject=candidate_id,
            detail={"decision": decision, "op": "resolve_candidate"},
            task_id=task_id,
        )
        try:
            with self._db.session() as s:
                cand = s.get(CandidateRow, candidate_id)
                if cand is None:
                    raise KeyError(f"候选记录不存在: {candidate_id}")
                if cand.status != CANDIDATE_STATUS_PENDING:
                    raise PendingDeniedError(
                        f"候选已决议（当前 {cand.status}），不得覆盖既有决定"
                    )
                cand.status = _VALID_DECISIONS[decision]
                cand.resolved_by = actor
                cand.resolved_at = _now()
                if note:
                    cand.note = note
                if decision == models.CANDIDATE_DECISION_DIFFERENT:
                    self._activate_distinct_pair(
                        s, cand.new_book_id, cand.existing_book_id,
                        reason=note, task_id=task_id,
                    )
                summary = self._candidate_summary(cand)
        except Exception:
            self._close_intent(intent_id, Outcome.FAILED, reason="候选决议事务失败")
            raise

        self._close_intent(
            intent_id, Outcome.SUCCESS, reason="候选决议完成",
        )
        return summary

    # ==================================================================
    # 审计门禁
    # ==================================================================

    def _open_intent(
        self,
        *,
        action: str,
        category: str,
        subject: str,
        detail: dict[str, Any],
        task_id: Optional[str],
    ) -> str:
        """执行前登记审计意图；不可用即阻断，不产生任何写库副作用。"""
        if self._audit is None:
            raise PendingDeniedError("审计服务未装配，fail-closed，阻断待整理写操作")
        handle = self._audit.begin_intent(
            task_id=task_id,
            source="local",
            action=action,
            category=category,
            object_summary=subject,
            detail=detail,
        )
        if not getattr(handle, "persisted", False):
            raise PendingDeniedError("执行前审计意图未可靠持久化，阻断副作用")
        if not self._audit.mark_started(handle.intent_id):
            raise PendingDeniedError("动作启动资格未可靠持久化（STARTED），阻断副作用")
        return handle.intent_id

    def _close_intent(
        self,
        intent_id: str,
        outcome: Outcome,
        *,
        reason: str,
    ) -> str:
        """闭环审计意图；返回审计落库维度。

        闭环返回 ``pending_repair`` 时业务结果不改写，继续留待受控核对与幂等补写；
        本方法不谎报闭环成功。任务 / 授权关联由意图记录自带，闭环时从 intent 读取。
        """
        if self._audit is None or not intent_id:
            return "missing"
        try:
            return self._audit.complete_intent(intent_id, outcome, reason=reason)
        except Exception:  # noqa: BLE001 - 闭环异常不掩盖业务结果，留待补写
            return "pending_repair"

    # ==================================================================
    # 内部组装
    # ==================================================================

    @staticmethod
    def _reasons(row: BookRow, pending_candidate: bool) -> tuple[str, ...]:
        reasons: list[str] = []
        if pending_candidate:
            reasons.append(models.PENDING_REASON_CANDIDATE)
        if row.author_pending:
            reasons.append(models.PENDING_REASON_AUTHOR)
        if row.completion == models.COMPLETION_UNKNOWN:
            reasons.append(models.PENDING_REASON_COMPLETION)
        if row.title_flagged:
            reasons.append(models.PENDING_REASON_TITLE)
        if not reasons:
            reasons.append(models.PENDING_REASON_OTHER)
        return tuple(reasons)

    @staticmethod
    def _has_pending_candidate(s: Any, book_id: str) -> bool:
        existing = s.scalars(
            select(CandidateRow).where(
                CandidateRow.new_book_id == book_id,
                CandidateRow.status == CANDIDATE_STATUS_PENDING,
            )
        ).first()
        return existing is not None

    @staticmethod
    def _activate_distinct_pair(
        s: Any, book_a: str, book_b: str, *, reason: str = "",
        task_id: Optional[str] = None,
    ) -> None:
        """在既有会话内激活一条「不同书」免查重对（无序、对称、幂等）。

        已存在的记录恢复为 active 并更新原因；撤销留痕不物理删除。两本任一缺失时
        不造悬空外键记录。与入库侧 ``IngestService._activate_distinct_in_session``
        口径一致，不在服务层另造一套排除关系。
        """
        if not book_a or not book_b or book_a == book_b:
            return
        low, high = sorted((book_a, book_b))
        # 两本任一缺失时不造悬空外键记录（对齐入库侧 ``register_distinct`` 口径）。
        if s.get(BookRow, low) is None or s.get(BookRow, high) is None:
            return
        existing = s.scalars(
            select(DistinctPairRow).where(
                DistinctPairRow.book_a == low,
                DistinctPairRow.book_b == high,
            )
        ).first()
        if existing is not None:
            existing.status = DISTINCT_STATUS_ACTIVE
            existing.revoked_at = None
            if reason:
                existing.reason = reason
            if task_id is not None:
                existing.task_id = task_id
            return
        s.add(DistinctPairRow(
            pair_id=uuid.uuid4().hex, book_a=low, book_b=high,
            status=DISTINCT_STATUS_ACTIVE, reason=reason,
            task_id=task_id, created_at=_now(),
        ))

    def _build_item(self, s: Any, row: BookRow) -> models.PendingItem:
        pending_candidate = self._has_pending_candidate(s, row.book_id)
        candidate_row = s.scalars(
            select(CandidateRow).where(
                CandidateRow.new_book_id == row.book_id,
                CandidateRow.status == CANDIDATE_STATUS_PENDING,
            )
        ).first()
        files = list(s.scalars(
            select(BookFileRow).where(BookFileRow.book_id == row.book_id)
        ).all())
        versions = list(s.scalars(
            select(BookVersionRow).where(BookVersionRow.book_id == row.book_id)
            .order_by(BookVersionRow.created_at, BookVersionRow.version_id)
        ).all())
        return models.PendingItem(
            book_id=row.book_id,
            title=row.title or "",
            author=row.author or "",
            completion=row.completion or "",
            source_platform=row.source_platform or "",
            needs_confirm=bool(row.needs_confirm),
            confirmed=bool(row.confirmed),
            title_flagged=bool(row.title_flagged),
            author_pending=bool(row.author_pending),
            reasons=self._reasons(row, pending_candidate),
            reason_categories=reasons.categories_for_markers(
                self._reasons(row, pending_candidate)),
            candidate=self._candidate_summary(candidate_row) if candidate_row is not None else None,
            files=tuple(self._file_entry(f) for f in files),
            versions=tuple(self._version_entry(v) for v in versions),
            updated_at=row.updated_at,
        )

    @staticmethod
    def _file_entry(f: BookFileRow) -> models.PendingFileEntry:
        return models.PendingFileEntry(
            file_id=f.file_id,
            source_path=f.source_path or "",
            sha256=f.sha256 or "",
            size=f.size or 0,
            chars=f.chars or 0,
            chapter_count=f.chapter_count or 0,
            last_chapter=f.last_chapter or "",
            original_name=f.original_name or "",
        )

    @staticmethod
    def _version_entry(v: BookVersionRow) -> models.PendingVersionEntry:
        return models.PendingVersionEntry(
            version_id=v.version_id,
            book_id=v.book_id,
            source_path=v.source_path or "",
            sha256=v.sha256 or "",
            size=v.size or 0,
            chars=v.chars or 0,
            chapter_count=v.chapter_count or 0,
            last_chapter=v.last_chapter or "",
            status=v.status or "",
            relation=v.relation or "",
            basis=v.basis or "",
            original_name=v.original_name or "",
            created_at=v.created_at,
        )

    @staticmethod
    def _candidate_summary(c: CandidateRow) -> models.CandidateSummary:
        return models.CandidateSummary(
            candidate_id=c.candidate_id,
            new_book_id=c.new_book_id,
            existing_book_id=c.existing_book_id,
            match_basis=c.match_basis or "",
            status=c.status or "",
            reason=c.reason or "",
            sha256=c.sha256 or "",
            title_norm=c.title_norm or "",
            author_norm=c.author_norm or "",
        )
