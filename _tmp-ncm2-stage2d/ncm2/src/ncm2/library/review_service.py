"""E4 · A07 ``body_review`` 人工复核服务层（隔离库；不接 UI）。

契约（映射表 A07）：人工对照勾选后写回正本；备份盘写入；旧本记清单；人工复核链路
不变；旧本默认不自动删。

本轮边界（裁决 4）：

- 完整服务层持久化流程：候选 → 待复核 → 人工逐项勾选 → 复核结论 → 隔离写回 → 旧本
  清单；结论落库，记录操作者、时间、对象身份与前后快照；每个对象勾选结果单独追溯。
- 服务层不自动替用户作出人工复核结论；不默认自动删除旧本；写回只通过隔离 Mock
  Adapter；不接正式资料，不开放真实写回入口。
- 写回正本 / 备份盘写入属于远端 / 不可逆动作时，仍须单独经 CLOUD_* 授权、确认与
  审计；本轮 Adapter 为隔离 Mock，不连真实云盘。
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select

from ..library.orm import (
    ITEM_APPROVED,
    ITEM_CHANGED,
    ITEM_PENDING,
    ITEM_REJECTED,
    REVIEW_ARCHIVED,
    REVIEW_CHECKED,
    REVIEW_CONFIRMED,
    REVIEW_PENDING,
    REVIEW_REJECTED,
    REVIEW_WRITTEN,
    ReviewItemRow,
    ReviewTaskRow,
)
from ..security.redact_ext import redact_extended, redact_structure

_VALID_DECISIONS = frozenset({ITEM_APPROVED, ITEM_CHANGED, ITEM_REJECTED})
_VALID_CONCLUSIONS = frozenset({REVIEW_CONFIRMED, REVIEW_REJECTED})


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class ReviewItemView:
    item_id: str
    review_id: str
    target_ref: str
    decision: str
    note: str
    actor: str
    decided_at: str


@dataclass(frozen=True)
class ReviewView:
    review_id: str
    book_id: str
    file_id: str
    source_sha256: str
    source_size: Optional[int]
    status: str
    conclusion: str
    actor: str
    old_copy_list: tuple[str, ...] = field(default_factory=tuple)
    note: str = ""
    decided_at: str = ""
    written_at: str = ""


class ReviewAdapter:
    """隔离写回 Adapter 协议（测试注入内存 Mock；不接真实云端 / 正式资料）。

    只提供写回正本与旧本留档记录；不提供旧本删除方法——旧本默认不自动删。
    """

    def write_back(self, *, review_id: str, book_id: str, file_id: str,
                   cleaned_text: str, sha256: str, size: int) -> str: ...

    def record_old_copy(self, *, review_id: str, book_id: str, file_id: str,
                        ref: str) -> str: ...


class ReviewService:
    """人工复核服务层持久化编排（不向 UI 暴露真实写回入口）。"""

    def __init__(self, db: Any, *, audit: Any = None) -> None:
        self._db = db
        self._audit = audit

    # ------------------------------------------------------------ 候选登记

    def create_review(
        self,
        *,
        book_id: str,
        file_id: str,
        source_sha256: str,
        source_size: Optional[int],
        before_snapshot: Optional[dict[str, Any]] = None,
        after_snapshot: Optional[dict[str, Any]] = None,
        note: str = "",
    ) -> ReviewView:
        """登记待复核候选；状态 ``pending``，等待人工逐项勾选。

        前后快照在持久化前经 ``redact_structure`` 递归脱敏，不只在视图返回时处理。
        """
        review_id = uuid.uuid4().hex
        before_clean = redact_structure(before_snapshot or {})
        after_clean = redact_structure(after_snapshot or {})
        row = ReviewTaskRow(
            review_id=review_id, book_id=book_id, file_id=file_id,
            source_sha256=source_sha256, source_size=source_size,
            before_snapshot_json=json.dumps(before_clean, ensure_ascii=False),
            after_snapshot_json=json.dumps(after_clean, ensure_ascii=False),
            status=REVIEW_PENDING, conclusion="", actor="", note=redact_extended(note),
        )
        with self._db.session() as s:
            s.add(row)
            s.flush()
            return _view(row)

    def add_item(self, review_id: str, target_ref: str, *, note: str = "") -> ReviewItemView:
        """登记一个待勾选项（片段 / 对象标识）；初始决策 ``pending``。

        ``target_ref`` / ``note`` 在写库前经扩展层脱敏；视图返回时继续保留脱敏处理。
        """
        self._require(review_id)
        item = ReviewItemRow(
            item_id=uuid.uuid4().hex, review_id=review_id,
            target_ref=redact_extended(target_ref),
            decision=ITEM_PENDING, note=redact_extended(note),
        )
        with self._db.session() as s:
            s.add(item)
            s.flush()
            return _item_view(item)

    # ------------------------------------------------------------ 逐项勾选

    def check_item(
        self,
        review_id: str,
        item_id: str,
        *,
        decision: str,
        actor: str,
        note: str = "",
    ) -> ReviewItemView:
        """人工逐项勾选：approved / changed / rejected；逐项记录操作者与时间。

        服务不根据勾选结果自动推断整体结论；整体结论只能由 ``submit_conclusion``
        经人工显式提交。
        """
        if decision not in _VALID_DECISIONS:
            raise ValueError(f"无效复核决策: {decision!r}")
        if not actor:
            raise ValueError("复核操作者不得为空")
        with self._db.session() as s:
            row = s.get(ReviewItemRow, item_id)
            if row is None or row.review_id != review_id:
                raise KeyError(f="复核明细不存在: {item_id}")
            row.decision = decision
            row.note = redact_extended(note)
            row.actor = actor
            row.decided_at = _now()
            self._mark_checked(s, review_id)
            return _item_view(row)

    # ------------------------------------------------------------ 结论

    def submit_conclusion(
        self,
        review_id: str,
        *,
        conclusion: str,
        actor: str,
        note: str = "",
    ) -> ReviewView:
        """人工提交整体结论（confirmed / rejected）；结论落库并记录操作者 / 时间。

        前置：该复核任务的**全部明细**均已被人工逐项明确处理——零明细任务拒绝
        提交；只要仍存在 ``ITEM_PENDING`` 明细即拒绝提交。服务不自动替用户下结论，
        整体结论只能由人工显式提交。
        """
        if conclusion not in _VALID_CONCLUSIONS:
            raise ValueError(f"无效复核结论: {conclusion!r}")
        if not actor:
            raise ValueError("复核操作者不得为空")
        with self._db.session() as s:
            row = s.get(ReviewTaskRow, review_id)
            if row is None:
                raise KeyError(f"复核任务不存在: {review_id}")
            items = list(s.scalars(
                select(ReviewItemRow).where(ReviewItemRow.review_id == review_id)
            ).all())
            if not items:
                raise ValueError("复核任务无任何逐项明细，不得提交复核结论")
            pending = [it for it in items if it.decision == ITEM_PENDING]
            if pending:
                raise ValueError(
                    f"仍有 {len(pending)} 项明细未处理，须全部逐项勾选后才可提交复核结论"
                )
            row.conclusion = conclusion
            row.status = REVIEW_CONFIRMED if conclusion == REVIEW_CONFIRMED else REVIEW_REJECTED
            row.actor = actor
            row.note = redact_extended(note) or row.note
            row.decided_at = _now()
            return _view(row)

    # ------------------------------------------------------------ 隔离写回

    def write_back(
        self,
        review_id: str,
        *,
        adapter: Optional[ReviewAdapter],
        actor: str,
        cleaned_text: str = "",
        old_copy_refs: Optional[list[str]] = None,
    ) -> ReviewView:
        """经隔离 Adapter 写回正本并登记旧本清单；仅 ``confirmed`` 可写回。

        - 未装配 Adapter → fail-closed，不伪造已写回；
        - 非 confirmed 结论拒绝写回；
        - 旧本只记入清单，Adapter 不提供删除方法，默认不自动删旧本；
        - 写回记录操作者与时间；前后快照在创建 / 勾选阶段已留痕。
        """
        if adapter is None:
            raise ValueError("隔离写回 Adapter 未装配，fail-closed")
        if not actor:
            raise ValueError("写回操作者不得为空")
        with self._db.session() as s:
            row = s.get(ReviewTaskRow, review_id)
            if row is None:
                raise KeyError(f"复核任务不存在: {review_id}")
            if row.status != REVIEW_CONFIRMED:
                raise ValueError(f"复核结论非 confirmed（当前 {row.status}），拒绝写回")

            sha256 = ""
            size = 0
            if cleaned_text:
                from ..core.hash_service import HashService
                payload = cleaned_text.encode("utf-8")
                sha256 = HashService.hash_bytes(payload)
                size = len(payload)

            written_ref = adapter.write_back(
                review_id=review_id, book_id=row.book_id, file_id=row.file_id,
                cleaned_text=cleaned_text, sha256=sha256, size=size,
            )
            # 旧本清单与写回引用在持久化前逐条脱敏；非敏感对象标识 / 正常引用保留。
            old_refs_clean = [redact_extended(ref) for ref in (old_copy_refs or [])]
            written_ref_clean = redact_extended(written_ref)
            for ref in old_refs_clean:
                adapter.record_old_copy(
                    review_id=review_id, book_id=row.book_id, file_id=row.file_id, ref=ref,
                )
            row.old_copy_list_json = json.dumps(old_refs_clean, ensure_ascii=False)
            row.status = REVIEW_WRITTEN
            row.actor = actor
            row.written_at = _now()
            row.note = (row.note + f"; 写回引用 {written_ref_clean}").strip("; ")
            return _view(row)

    # ------------------------------------------------------------ 只读查询

    def get_review(self, review_id: str) -> ReviewView:
        return _view(self._require(review_id))

    def list_items(self, review_id: str) -> list[ReviewItemView]:
        with self._db.session() as s:
            rows = list(s.scalars(
                select(ReviewItemRow).where(ReviewItemRow.review_id == review_id)
                .order_by(ReviewItemRow.item_id)
            ).all())
        return [_item_view(r) for r in rows]

    # ------------------------------------------------------------ 内部

    def _require(self, review_id: str) -> ReviewTaskRow:
        with self._db.session() as s:
            row = s.get(ReviewTaskRow, review_id)
        if row is None:
            raise KeyError(f"复核任务不存在: {review_id}")
        return row

    @staticmethod
    def _mark_checked(s: Any, review_id: str) -> None:
        row = s.get(ReviewTaskRow, review_id)
        if row is not None and row.status == REVIEW_PENDING:
            row.status = REVIEW_CHECKED


def _view(row: ReviewTaskRow) -> ReviewView:
    old_list: list[str] = []
    try:
        old_list = list(json.loads(row.old_copy_list_json or "[]"))
    except json.JSONDecodeError:
        old_list = []
    return ReviewView(
        review_id=row.review_id,
        book_id=row.book_id,
        file_id=row.file_id,
        source_sha256=row.source_sha256,
        source_size=row.source_size,
        status=row.status,
        conclusion=row.conclusion,
        actor=row.actor,
        old_copy_list=tuple(old_list),
        note=redact_extended(row.note),
        decided_at=row.decided_at.isoformat() if row.decided_at else "",
        written_at=row.written_at.isoformat() if row.written_at else "",
    )


def _item_view(row: ReviewItemRow) -> ReviewItemView:
    return ReviewItemView(
        item_id=row.item_id,
        review_id=row.review_id,
        target_ref=redact_extended(row.target_ref),
        decision=row.decision,
        note=redact_extended(row.note),
        actor=row.actor,
        decided_at=row.decided_at.isoformat() if row.decided_at else "",
    )
