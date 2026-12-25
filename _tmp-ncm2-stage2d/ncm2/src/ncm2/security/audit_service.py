"""安全审计服务（D6 · P0-1）：事件落库、脱敏、执行意图 / outbox 持久化与补写恢复。

承接 R4 方案 §3 / §6 / §7：

- **执行前审计三档可靠来源（R4-1）**：审计库可用 → 执行意图在数据库成功持久化后
  视为完成；库不可用 → 可靠持久化 journal / outbox 落盘并取得提交确认（flush +
  fsync）后视为等效完成；库与 journal 均不可用 → 阻断副作用，零写入，不伪造
  已持久化记录。内存标记、异步未确认写入、普通日志不得冒充可靠持久化提交。
- **业务结果 × 审计状态两维分离（R4 §3.3）**：``outcome``（业务四级）与
  ``audit_state``（RECORDED / MISSING / PENDING_REPAIR）独立记账；审计写入失败
  不把已确认的业务成功降为 UNCERTAIN，业务失败 / 不确定同样分别留痕。
- **补写持久化恢复（R3-1）**：执行意图先持久化；回写失败保留持久层未完成记录；
  重启扫描按任务 / 对象 / 实际痕迹受控核对；补写幂等去重、不重执行业务副作用；
  UNCERTAIN 不自动重试。
- **脱敏（R4 §9.2 保守口径）**：敏感凭据 / 令牌原文不进入审计记录，命中项以
  ``<redacted>`` 占位；本批不自行扩大 RESTRICTED 动作范围，留存 / 导出 / 多端
  同步仍按原范围排除。

本模块不连接真实云盘、不写正式库；journal / outbox 为隔离目录下的本地持久化载体。
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .result import Outcome

# ---- 审计事件类型（原设计 §9.1 11 种，不新增必需事件类型）----

EVENT_DEFAULT_ALLOW = "DEFAULT_ALLOW"
EVENT_DEFAULT_DENY = "DEFAULT_DENY"
EVENT_EXCEPTION_REQUEST = "EXCEPTION_REQUEST"
EVENT_EXCEPTION_CONFIRM = "EXCEPTION_CONFIRM"
EVENT_GRANT_INVALIDATED = "GRANT_INVALIDATED"
EVENT_GRANT_REVOKED = "GRANT_REVOKED"
EVENT_PERMISSION_DENIED = "PERMISSION_DENIED"
EVENT_EXEC_SUCCESS = "EXEC_SUCCESS"
EVENT_EXEC_FAILURE = "EXEC_FAILURE"
EVENT_MODE_SWITCH = "MODE_SWITCH"
EVENT_RECHECK_ON_RECOVERY = "RECHECK_ON_RECOVERY"

#: 原设计 §9.1 完整事件集合（测试逐行覆盖依据）。
AUDIT_EVENT_TYPES: frozenset[str] = frozenset({
    EVENT_DEFAULT_ALLOW,
    EVENT_DEFAULT_DENY,
    EVENT_EXCEPTION_REQUEST,
    EVENT_EXCEPTION_CONFIRM,
    EVENT_GRANT_INVALIDATED,
    EVENT_GRANT_REVOKED,
    EVENT_PERMISSION_DENIED,
    EVENT_EXEC_SUCCESS,
    EVENT_EXEC_FAILURE,
    EVENT_MODE_SWITCH,
    EVENT_RECHECK_ON_RECOVERY,
})

# 业务结果四态 → 结果类事件默认映射（§6.2：UNCERTAIN 归不确定分支，不另立事件）。
_EVENT_BY_OUTCOME: dict[Outcome, str] = {
    Outcome.SUCCESS: EVENT_EXEC_SUCCESS,
    Outcome.FAILED: EVENT_EXEC_FAILURE,
    Outcome.UNCERTAIN: EVENT_EXEC_FAILURE,
    Outcome.DENIED: EVENT_PERMISSION_DENIED,
}

# 意图状态 / 审计维度 / 持久化来源（取值与 ``library.orm`` 常量一致；本地定义以
# 解除 security → library 的包级导入环，沿用 grant_service 延迟导入同一原则）。
INTENT_STATED = "stated"
INTENT_STARTED = "started"
INTENT_RECORDED = "recorded"
INTENT_REPAIR_PENDING = "repair_pending"
INTENT_UNCERTAIN = "uncertain"

MEDIUM_DB = "db"
MEDIUM_JOURNAL = "journal"
MEDIUM_UNAVAILABLE = "unavailable"

STATE_RECORDED = "recorded"
STATE_MISSING = "missing"
STATE_PENDING_REPAIR = "pending_repair"

# 待补写 / 待核查意图状态集合。
_PENDING_STATUSES = (INTENT_REPAIR_PENDING, INTENT_UNCERTAIN)

# ---- 脱敏口径（保守；未拍板字段清单前按下列命中项替换）----

_REDACT = "<redacted>"

# 凭据 / 令牌键值对：access_key=xxx / secret_key: xxx / password xxx / token xxx 等；
# 兼容 JSON 带引号键（"token": "xxx"）与等号 / 冒号分隔。
_CREDENTIAL_PAIR = re.compile(
    r"[\"']?(access_key|secret_key|password|passwd|token|credential|authorization)[\"']?"
    r"\s*[=:]\s*[\"']?\S+",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
# 站点 / 服务标识清单未拍板（R4 §9.2 保守限定）：本轮不硬编码自有站点 / 用户名；
# 凭据键值对与邮箱由上方正则覆盖。站点标识清单待方案收口后补充。
_SENSITIVE_TOKENS: tuple[str, ...] = ()
# 装饰器占位保护：避免 `@staticmethod` 等被邮箱 / 凭据规则误判。
_DECORATORS = ("@staticmethod", "@pytest.fixture", "@pytest.mark.parametrize")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def redact(value: Any) -> str:
    """把字符串中的敏感凭据 / 令牌 / 邮箱 / 站点标识替换为 ``<redacted>``。

    非字符串原样转为字符串；空值返回空串。装饰器与既有源码路径沿用保留口径，
    不在本方法内脱敏。
    """
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""

    # 先保护装饰器片段。
    protected: list[str] = []
    for decorator in _DECORATORS:
        if decorator in text:
            token = f"\x00{len(protected)}\x00"
            protected.append(decorator)
            text = text.replace(decorator, token)

    text = _CREDENTIAL_PAIR.sub(lambda m: f"{m.group(1)}={_REDACT}", text)
    text = _EMAIL.sub(_REDACT, text)
    for token in _SENSITIVE_TOKENS:
        if token in text:
            text = text.replace(token, _REDACT)

    for idx, decorator in enumerate(protected):
        text = text.replace(f"\x00{idx}\x00", decorator)
    return text


@dataclass(frozen=True)
class IntentHandle:
    """执行意图持久化结果（三档判定输出）。

    ``persisted`` 为 False 表示执行前审计不可用（库与 journal 均不可靠），调用方
    必须阻断副作用；此时 ``intent_id`` 为空、``medium`` 为 ``unavailable``，
    不存在一条伪造的已持久化意图记录。
    """

    persisted: bool
    intent_id: str
    medium: str
    audit_state: str


class AuditService:
    """受控审计落库与补写恢复服务（隔离环境，线程内进程内串行化）。"""

    def __init__(
        self,
        database: Any = None,
        *,
        journal_dir: str | os.PathLike | None = None,
        isolated_test: bool = False,
    ) -> None:
        self._db = database
        self._journal_dir = Path(journal_dir) if journal_dir else None
        self._isolated_test = isolated_test
        self._lock = threading.RLock()

    # ==================================================================
    # 执行前审计：意图持久化（三档可靠来源）
    # ==================================================================

    def begin_intent(
        self,
        *,
        task_id: str | None = None,
        grant_id: str | None = None,
        source: str = "",
        action: str = "",
        category: str = "",
        mode_snapshot: str = "",
        mode_version: str = "",
        object_summary: Any = None,
        preview_digest: str = "",
        detail: dict[str, Any] | None = None,
    ) -> IntentHandle:
        """登记执行意图，按三档可靠来源判定是否视为执行前审计完成。

        优先写隔离库；库写入失败降级本地 journal / outbox（flush + fsync 提交
        确认）；两者均不可用时返回 ``persisted=False``，不伪造持久化记录。
        """
        intent_id = uuid.uuid4().hex
        from .redact_ext import redact_extended, redact_structure  # 延迟导入，避免模块循环
        summary_redacted = redact_structure(object_summary)
        object_summary_text = (
            json.dumps(summary_redacted, ensure_ascii=False)
            if not isinstance(summary_redacted, str)
            else summary_redacted
        )
        detail_redacted = redact_structure(detail or {})
        detail_text = (
            json.dumps(detail_redacted, ensure_ascii=False)
            if not isinstance(detail_redacted, str) else detail_redacted
        )
        source = redact_extended(source)
        mode_snapshot = redact_extended(mode_snapshot)

        with self._lock:
            if self._db is not None:
                try:
                    self._persist_intent_db(
                        intent_id, task_id, grant_id, source, action, category,
                        mode_snapshot, mode_version, object_summary_text,
                        preview_digest, detail_text, MEDIUM_DB,
                    )
                    return IntentHandle(True, intent_id, MEDIUM_DB, STATE_MISSING)
                except Exception:  # noqa: BLE001 - 库不可用降级 journal，不向上抛放行
                    pass

            if self._journal_dir is not None:
                try:
                    self._persist_intent_journal(
                        intent_id, task_id, grant_id, source, action, category,
                        mode_snapshot, mode_version, object_summary_text,
                        preview_digest, detail_text, MEDIUM_JOURNAL,
                    )
                    return IntentHandle(True, intent_id, MEDIUM_JOURNAL, STATE_MISSING)
                except OSError:
                    return IntentHandle(False, "", MEDIUM_UNAVAILABLE, STATE_MISSING)

            return IntentHandle(False, "", MEDIUM_UNAVAILABLE, STATE_MISSING)

    def _persist_intent_db(
        self, intent_id: str, task_id: str | None, grant_id: str | None,
        source: str, action: str, category: str, mode_snapshot: str,
        mode_version: str, object_summary: str, preview_digest: str,
        detail_text: str, medium: str,
    ) -> None:
        from ..library import orm as _orm

        now = _utcnow()
        with self._db.session() as s:
            s.add(_orm.AuditIntentRow(
                intent_id=intent_id,
                task_id=task_id,
                grant_id=grant_id,
                source=source,
                action=action,
                category=category,
                mode_snapshot=mode_snapshot,
                mode_version=mode_version,
                object_summary=object_summary,
                preview_digest=preview_digest,
                status=INTENT_STATED,
                outcome="",
                audit_state=STATE_MISSING,
                event_id="",
                medium=medium,
                detail_json=detail_text,
                created_at=now,
                updated_at=now,
            ))

    def _persist_intent_journal(
        self, intent_id: str, task_id: str | None, grant_id: str | None,
        source: str, action: str, category: str, mode_snapshot: str,
        mode_version: str, object_summary: str, preview_digest: str,
        detail_text: str, medium: str,
    ) -> None:
        assert self._journal_dir is not None
        dir_chain = self._ensure_journal_dir()
        payload = {
            "rec": "snapshot",
            "intent_id": intent_id,
            "task_id": task_id,
            "grant_id": grant_id,
            "source": source,
            "action": action,
            "category": category,
            "mode_snapshot": mode_snapshot,
            "mode_version": mode_version,
            "object_summary": object_summary,
            "preview_digest": preview_digest,
            "status": INTENT_STATED,
            "outcome": "",
            "audit_state": STATE_MISSING,
            "event_id": "",
            "medium": medium,
            "detail_json": detail_text,
            "recovery_note": "",
            "created_at": _utcnow().isoformat(),
            "updated_at": _utcnow().isoformat(),
        }
        path = self._journal_dir / "audit_intents.jsonl"
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        # A-1：文件内容 fsync 后，从文件父目录向上逐级同步目录项；新建目录链
        # 上每一级目录项都要落名，任一目录同步失败抛 OSError，不得报告成功。
        self._fsync_dir_chain(dir_chain)

    # ==================================================================
    # 启动资格登记（STARTED ≠ 副作用落地；R4-3）
    # ==================================================================

    def mark_started(self, intent_id: str, *, mode_version: str = "") -> bool:
        """登记动作已取得启动资格；返回 STARTED 是否可靠持久化。

        返回 ``False`` 表示启动资格未在库 / journal 任一可靠载体登记成功，调用方
        必须阻断副作用分发；不得把函数调用返回、内存状态或普通日志视为已可靠
        登记。STARTED 仅表示资格，不等于物理副作用已落地（R4-3）。
        """
        if not intent_id:
            return False
        with self._lock:
            return self._update_intent(
                intent_id, status=INTENT_STARTED, mode_version=mode_version,
            )

    # ==================================================================
    # 执行后审计：结果事件落库 + 两维回写
    # ==================================================================

    def record_event(
        self,
        event_type: str,
        *,
        mode: str = "",
        actor: str = "",
        grant_id: str | None = None,
        task_id: str | None = None,
        subject: str = "",
        category: str = "",
        action: str = "",
        target: str = "",
        scope_ref: str = "",
        snapshot_digest: str = "",
        result: str = "",
        reason: str = "",
        detail: Any = None,
        intent_id: str = "",
    ) -> tuple[str, bool]:
        """写一条审计事件；返回 ``(event_id, persisted)``。

        敏感字段先经脱敏；审计库不可用时返回 ``("", False)``，调用方按两维分离
        标记审计状态，业务结果不被改写。

        脱敏出口（E4-R1 接线）：标量字段走独立扩展层 ``redact_extended``（内部
        先复用 D6 既有 ``redact``，再补 Authorization 头 / URL query / 补充字段）；
        ``detail`` 结构化内容走 ``redact_structure`` 递归脱敏。D6 ``redact`` 既有
        实现、事件结构、授权判断与审计机制均不改动。
        """
        if self._db is None:
            return "", False
        from ..library import orm as _orm
        from .redact_ext import redact_extended, redact_structure  # 延迟导入，避免模块循环

        event_id = uuid.uuid4().hex
        detail_redacted = redact_structure(detail)
        detail_text = (
            json.dumps(detail_redacted, ensure_ascii=False)
            if not isinstance(detail_redacted, str) else (detail_redacted or "")
        )
        try:
            with self._db.session() as s:
                s.add(_orm.SecurityAuditEventRow(
                    event_id=event_id,
                    event_type=event_type,
                    mode=redact_extended(mode),
                    actor=redact_extended(actor),
                    grant_id=grant_id,
                    task_id=task_id,
                    subject=redact_extended(subject),
                    category=category,
                    action=action,
                    target=redact_extended(target),
                    scope_ref=redact_extended(scope_ref),
                    snapshot_digest=snapshot_digest,
                    result=result,
                    reason=redact_extended(reason),
                    detail_json=detail_text,
                    created_at=_utcnow(),
                ))
            if intent_id:
                self._link_event(intent_id, event_id)
            return event_id, True
        except Exception:  # noqa: BLE001 - 审计写入失败按 MISSING/PENDING_REPAIR 留痕
            return "", False

    def complete_intent(
        self,
        intent_id: str,
        outcome: Outcome,
        *,
        event_type: str = "",
        detail: Any = None,
        reason: str = "",
    ) -> str:
        """业务结果回写：落结果事件并把意图闭环；返回审计落库维度。

        - 事件落库成功：意图 ``RECORDED``、``audit_state=RECORDED``；
        - 事件落库失败：意图 ``REPAIR_PENDING``、``audit_state=PENDING_REPAIR``，
          持久层保留未完成记录；``outcome`` 独立记录，不因审计失败被改写。
        """
        if not intent_id:
            return STATE_MISSING
        event_type = event_type or _EVENT_BY_OUTCOME.get(outcome, EVENT_EXEC_FAILURE)
        intent = self._get_intent(intent_id) or {}
        event_id, persisted = self.record_event(
            event_type,
            task_id=intent.get("task_id"),
            grant_id=intent.get("grant_id"),
            action=intent.get("action"),
            category=intent.get("category"),
            mode=intent.get("mode_snapshot"),
            subject=intent.get("task_id") or "",
            target=self._intent_target(intent),
            snapshot_digest=intent.get("preview_digest"),
            result=outcome.value, reason=reason, detail=detail,
            intent_id=intent_id,
        )
        with self._lock:
            if persisted:
                self._update_intent(
                    intent_id, status=INTENT_RECORDED, outcome=outcome.value,
                    audit_state=STATE_RECORDED, event_id=event_id,
                )
                return STATE_RECORDED
            self._update_intent(
                intent_id, status=INTENT_REPAIR_PENDING, outcome=outcome.value,
                audit_state=STATE_PENDING_REPAIR, event_id="",
                recovery_note="结果审计回写失败，待重启受控核对后幂等补写",
            )
            return STATE_PENDING_REPAIR

    # ==================================================================
    # 重启恢复与幂等补写
    # ==================================================================

    def list_pending_repair(self) -> list[dict[str, Any]]:
        """扫描待补写 / 待核查意图（库表 + journal 未闭环条目）。"""
        pending: list[dict[str, Any]] = []
        seen: set[str] = set()
        if self._db is not None:
            from ..library import orm as _orm
            from sqlalchemy import select

            try:
                with self._db.session() as s:
                    rows = list(s.scalars(
                        select(_orm.AuditIntentRow).where(
                            _orm.AuditIntentRow.status.in_(
                                (INTENT_REPAIR_PENDING, INTENT_UNCERTAIN)
                            )
                        )
                    ).all())
                for row in rows:
                    seen.add(row.intent_id)
                    pending.append(self._intent_to_dict(row))
            except Exception:  # noqa: BLE001 - 库不可用时回落 journal 扫描
                pass
        for entry in self._load_journal():
            if entry.get("intent_id") not in seen and entry.get("status") in (
                INTENT_REPAIR_PENDING, INTENT_UNCERTAIN,
                INTENT_STATED, INTENT_STARTED,
            ):
                pending.append(entry)
        return pending

    # D6-B（B-3）：崩溃恢复三档扫描范围 —— 未闭环意图含 stated / started /
    # repair_pending / uncertain；已闭环 recorded 不纳入。本方法为恢复核对只读入口，
    # 不改变既有 list_pending_repair 的补写口径。
    _UNFINISHED = (INTENT_STATED, INTENT_STARTED, INTENT_REPAIR_PENDING, INTENT_UNCERTAIN)

    def list_unfinished_intents(self) -> list[dict[str, Any]]:
        """扫描所有未闭环执行意图（库表 + journal），供崩溃恢复三档受控核对。"""
        unfinished: list[dict[str, Any]] = []
        seen: set[str] = set()
        if self._db is not None:
            from ..library import orm as _orm
            from sqlalchemy import select

            try:
                with self._db.session() as s:
                    rows = list(s.scalars(
                        select(_orm.AuditIntentRow).where(
                            _orm.AuditIntentRow.status.in_(self._UNFINISHED)
                        )
                    ).all())
                for row in rows:
                    seen.add(row.intent_id)
                    unfinished.append(self._intent_to_dict(row))
            except Exception:  # noqa: BLE001 - 库不可用回落 journal 扫描
                pass
        for entry in self._load_journal():
            if entry.get("intent_id") not in seen and entry.get("status") in self._UNFINISHED:
                unfinished.append(entry)
        return unfinished

    def replay_repair(
        self,
        intent_id: str,
        *,
        verified_outcome: Outcome,
        event_type: str = "",
        detail: Any = None,
    ) -> bool:
        """幂等补写审计；不重执行业务副作用。

        若该意图已有落库事件且已闭环（RECORDED），直接返回 True，不重复落事件；
        否则按受控核对后的 ``verified_outcome`` 补写一条结果事件。UNCERTAIN 由
        调用方保持不确定状态，不自动重跑业务动作。
        """
        if not intent_id:
            return False
        existing = self._get_intent(intent_id)
        if existing is not None and existing.get("status") == INTENT_RECORDED \
                and existing.get("event_id"):
            return True  # 已闭环，幂等去重
        if verified_outcome is Outcome.UNCERTAIN:
            self._update_intent(
                intent_id, status=INTENT_UNCERTAIN, outcome=Outcome.UNCERTAIN.value,
                audit_state=STATE_PENDING_REPAIR,
                recovery_note="无法确认副作用是否落地，转安全核查，不自动重跑",
            )
            return False
        event_type = event_type or _EVENT_BY_OUTCOME.get(verified_outcome, EVENT_EXEC_FAILURE)
        event_id, persisted = self.record_event(
            event_type,
            task_id=existing.get("task_id") if existing else None,
            grant_id=existing.get("grant_id") if existing else None,
            action=existing.get("action") if existing else "",
            category=existing.get("category") if existing else "",
            mode=existing.get("mode_snapshot") if existing else "",
            subject=(existing.get("task_id") or "") if existing else "",
            target=self._intent_target(existing) if existing else "",
            snapshot_digest=existing.get("preview_digest") if existing else "",
            result=verified_outcome.value, detail=detail, intent_id=intent_id,
        )
        if persisted:
            self._update_intent(
                intent_id, status=INTENT_RECORDED, outcome=verified_outcome.value,
                audit_state=STATE_RECORDED, event_id=event_id,
            )
            return True
        return False

    # ==================================================================
    # 受控只读查询（不暴露凭据字段）
    # ==================================================================

    def list_events(
        self,
        *,
        task_id: str | None = None,
        grant_id: str | None = None,
        event_type: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """受控审计查询：按任务 / 授权 / 事件类型过滤；返回脱敏后的视图字典。"""
        if self._db is None:
            return []
        from ..library import orm as _orm
        from sqlalchemy import select

        stmt = select(_orm.SecurityAuditEventRow)
        if task_id:
            stmt = stmt.where(_orm.SecurityAuditEventRow.task_id == task_id)
        if grant_id:
            stmt = stmt.where(_orm.SecurityAuditEventRow.grant_id == grant_id)
        if event_type:
            stmt = stmt.where(_orm.SecurityAuditEventRow.event_type == event_type)
        stmt = stmt.order_by(_orm.SecurityAuditEventRow.created_at).limit(limit)
        with self._db.session() as s:
            rows = list(s.scalars(stmt).all())
        return [self._event_to_dict(row) for row in rows]

    # ==================================================================
    # 内部：意图读写（库优先，journal 兜底）
    # ==================================================================

    def _get_intent(self, intent_id: str) -> Optional[dict[str, Any]]:
        if self._db is not None:
            from ..library import orm as _orm
            try:
                with self._db.session() as s:
                    row = s.get(_orm.AuditIntentRow, intent_id)
                if row is not None:
                    return self._intent_to_dict(row)
            except Exception:  # noqa: BLE001
                pass
        for entry in self._load_journal():
            if entry.get("intent_id") == intent_id:
                return entry
        return None

    def _update_intent(self, intent_id: str, **fields: Any) -> bool:
        """回写意图状态；返回是否在可靠载体持久化成功。

        优先库；库不可用 / 找不到行降级 journal；两者均失败返回 ``False``，调用方
        据此阻断或留待受控核查，不把内存状态当作持久化结果。
        """
        now = _utcnow()
        updated = {**fields, "updated_at": now.isoformat()}
        if self._db is not None:
            from ..library import orm as _orm
            try:
                with self._db.session() as s:
                    row = s.get(_orm.AuditIntentRow, intent_id)
                    if row is not None:
                        for key, value in fields.items():
                            setattr(row, key, value)
                        row.updated_at = now
                        return True
            except Exception:  # noqa: BLE001 - 库不可用回写 journal
                pass
        return self._update_journal(intent_id, updated)

    def _link_event(self, intent_id: str, event_id: str) -> None:
        self._update_intent(intent_id, event_id=event_id)

    def _update_journal(self, intent_id: str, fields: dict[str, Any]) -> bool:
        """追加一条增量状态事件（append-only），不截断重写既有 journal。

        崩溃安全（A-1）：既已 fsync 落盘的历史 snapshot / 事件行保持完整；本次
        更新以追加行记录增量，崩溃最多丢失最后一条未确认尾行，不会破坏此前已
        提交的意图记录。返回 ``False`` 表示意图不存在或 journal 不可写。
        """
        if self._journal_dir is None:
            return False
        entries = self._load_journal()
        if not any(e.get("intent_id") == intent_id for e in entries):
            return False
        dir_chain = self._ensure_journal_dir()
        path = self._journal_dir / "audit_intents.jsonl"
        record: dict[str, Any] = {"rec": "update", "intent_id": intent_id, **fields}
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            self._fsync_dir_chain(dir_chain)
            return True
        except OSError:
            return False

    def _ensure_journal_dir(self) -> list[Path]:
        """确保 journal 目录存在，返回需逐级 fsync 的目录链（深 → 浅）。

        链从 journal 目录本身一直到首个已存在祖先（含祖先本身）：新建目录链上
        每一级的目录项（新目录落名进父目录）都要同步，不能只同步最末级目录而
        忽略新建目录在其上级目录中的目录项。
        """
        target = self._journal_dir
        anchor = target
        while anchor != anchor.parent and not anchor.exists():
            anchor = anchor.parent
        target.mkdir(parents=True, exist_ok=True)
        chain: list[Path] = []
        cur = target
        while True:
            chain.append(cur)
            if cur == anchor:
                break
            cur = cur.parent
        return chain

    @staticmethod
    def _fsync_dir_chain(chain: list[Path]) -> None:
        """逐级 fsync 目录链（深 → 浅）；任一目录同步失败抛 OSError。

        不允许在目录同步失败后仍报告可靠持久化成功；同步失败的载体由调用方判为
        不可用，不得据此放行后续业务副作用。
        """
        for directory in chain:
            AuditService._fsync_dir(directory)

    @staticmethod
    def _fsync_dir(path: Path) -> None:
        """对单目录做目录项同步；目录打开或同步失败抛 OSError，不静默吞掉。

        目录同步持久化该目录内的目录项；不支持目录同步的平台按失败处理，
        调用方据此判持久化不可用，不得伪装成可靠持久化成功。本实现不宣称任意
        硬件 / 文件系统 / 掉电工况下的绝对不丢失保证。
        """
        if sys.platform == "win32":
            AuditService._fsync_dir_windows(path)
            return
        try:
            fd = os.open(str(path), os.O_RDONLY)
        except OSError as exc:
            raise OSError(f"journal 目录打开失败，无法同步目录项: {path}: {exc}")
        try:
            os.fsync(fd)
        except OSError as exc:
            os.close(fd)
            raise OSError(f"journal 目录同步失败: {path}: {exc}")
        else:
            os.close(fd)

    @staticmethod
    def _fsync_dir_windows(path: Path) -> None:
        """Windows 专用目录项持久化：读写目录句柄 + ``FlushFileBuffers``。

        依据：

        - MS-FSA §2.1.5.7：DirectoryStream flush 把目录关联的文件系统元数据
          持久化到稳定存储；
        - ``FlushFileBuffers`` 句柄必须具备 ``GENERIC_WRITE`` 访问权（MSDN
          fileapi/FlushFileBuffers），只读句柄返回 ``ERROR_ACCESS_DENIED``(5)；
        - 目录必须以 ``CreateFileW`` + ``FILE_FLAG_BACKUP_SEMANTICS`` 打开，
          普通文件句柄路径无法获得目录句柄。

        打开句柄失败或 flush 失败一律抛 ``OSError``（带 Win32 错误码），由
        调用方判 journal 不可用；不静默吞掉、不降级为空操作，不伪装可靠持久化。
        """
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_file = kernel32.CreateFileW
        create_file.restype = wintypes.HANDLE
        create_file.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
            wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        ]
        flush = kernel32.FlushFileBuffers
        flush.restype = wintypes.BOOL
        flush.argtypes = [wintypes.HANDLE]
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [wintypes.HANDLE]

        GENERIC_READ = 0x80000000
        GENERIC_WRITE = 0x40000000
        FILE_SHARE_ALL = 0x1 | 0x2 | 0x4
        OPEN_EXISTING = 3
        FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
        invalid_handle = wintypes.HANDLE(-1).value

        handle = create_file(
            str(path),
            GENERIC_READ | GENERIC_WRITE,
            FILE_SHARE_ALL,
            None,
            OPEN_EXISTING,
            FILE_FLAG_BACKUP_SEMANTICS,
            None,
        )
        if handle is None or handle == invalid_handle:
            err = ctypes.get_last_error()
            raise OSError(
                f"journal 目录句柄打开失败，无法同步目录项: {path} (WinError {err})"
            )
        try:
            if not flush(handle):
                err = ctypes.get_last_error()
                raise OSError(
                    f"journal 目录同步失败: {path} (WinError {err})"
                )
        finally:
            close_handle(handle)

    def _load_journal(self) -> list[dict[str, Any]]:
        """归并追加式 journal：按意图取最后一次状态，逐行容错跳过坏行。

        单行 JSON 损坏不再报废整份 journal；snapshot 行为完整基线，后续 update
        行为增量覆盖，重启后可重建每条意图的最新状态。
        """
        if self._journal_dir is None:
            return []
        path = self._journal_dir / "audit_intents.jsonl"
        if not path.exists():
            return []
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        by_id: dict[str, dict[str, Any]] = {}
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            intent_id = entry.get("intent_id")
            if not intent_id:
                continue
            merged = dict(by_id.get(intent_id, {}))
            for key, value in entry.items():
                if key == "rec":
                    continue
                merged[key] = value
            by_id[intent_id] = merged
        return list(by_id.values())

    @staticmethod
    def _intent_target(intent: dict[str, Any]) -> str:
        """从意图详情 JSON 回解析目标对象标识；缺失返回空串。"""
        detail_text = intent.get("detail_json") or ""
        if not detail_text:
            return ""
        try:
            return str(json.loads(detail_text).get("target", "") or "")
        except (json.JSONDecodeError, TypeError, AttributeError):
            return ""

    @staticmethod
    def _intent_to_dict(row: Any) -> dict[str, Any]:
        return {
            "intent_id": row.intent_id,
            "task_id": row.task_id,
            "grant_id": row.grant_id,
            "source": row.source,
            "action": row.action,
            "category": row.category,
            "mode_snapshot": row.mode_snapshot,
            "mode_version": row.mode_version,
            "object_summary": row.object_summary,
            "preview_digest": row.preview_digest,
            "status": row.status,
            "outcome": row.outcome,
            "audit_state": row.audit_state,
            "event_id": row.event_id,
            "medium": row.medium,
            "detail_json": row.detail_json,
            "recovery_note": row.recovery_note,
        }

    @staticmethod
    def _event_to_dict(row: Any) -> dict[str, Any]:
        return {
            "event_id": row.event_id,
            "event_type": row.event_type,
            "mode": row.mode,
            "actor": row.actor,
            "grant_id": row.grant_id,
            "task_id": row.task_id,
            "subject": row.subject,
            "category": row.category,
            "action": row.action,
            "target": row.target,
            "scope_ref": row.scope_ref,
            "snapshot_digest": row.snapshot_digest,
            "result": row.result,
            "reason": row.reason,
            "detail_json": row.detail_json,
            "created_at": row.created_at,
        }
