"""E4 · A06 ``clean_sync`` 本地清洗闭环编排（隔离库；默认本地事务）。

契约（映射表 A06 / 矩阵 07）：取回 → 清洗 →（重传 / 替换归档 / 旧版处置闭环）→
身份校验 → 冲突停止 → 失败留场 → 回读哈希 → 幂等 → 旧副本前置齐备 → 不静默丢旧版。

本轮边界：

- 本地清洗默认属于本地事务，**不自动触发**云端上传 / 删除 / 覆盖；云端重传 / 备份盘
  写入须单独经 CLOUD_* 授权、对象范围授权、确认与审计。本轮写回只走注入的隔离
  Mock Adapter，不接真实云盘、不触碰正式资料。
- 不覆盖唯一原始对象；不因清洗失败删除原始对象；清洗后大小 / SHA-256 / 必要身份
  字段不一致即停止；规则版本变化不得沿用旧预览；多候选冲突不自动选择。
- 身份快照五级贯通（``library.identity``）；清洗前后留存原始 / 清洗后指纹、大小、
  路径、时间与处置结果；身份变更生成新版本或冲突态，不覆盖历史身份记录。
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import select

from ..core.hash_service import HashService
from ..library.identity import IdentitySnapshot, verify_consistency
from ..library.ingest.clean import clean_body, clean_summary
from ..library.ingest.encoding import EncodingError, decode_bytes
from ..security.redact_ext import redact_extended
from ..library.orm import (
    CLEAN_REL_CLEANED,
    CLEAN_REL_CONFLICT,
    CLEAN_TASK_ABORTED,
    CLEAN_TASK_COMPLETED,
    CLEAN_TASK_FAILED,
    CLEAN_TASK_CLEANING,
    CLEAN_TASK_PREVIEWED,
    CLEAN_TASK_QUEUED,
    CLEAN_TASK_UNKNOWN,
    CLEAN_VERIFY_MATCHED,
    CLEAN_VERIFY_MISMATCH,
    CLEAN_VERIFY_UNVERIFIED,
    CleanTaskRow,
)

#: 清洗规则集版本（规则清单变化必须递增，不得沿用旧预览直接执行）。
RULE_SET_VERSION = "clean-v1"

#: 本版规则清单（规则名称，用于规则摘要留痕；不记录被清洗内容本身）。
RULE_SET_RULES = (
    "body_line_normalize",
    "trailing_whitespace",
    "blank_line_compress",
    "summary_collapse",
)

#: 可恢复阶段（崩溃 / 中断后重启先重新核验身份再定，不盲目重放）。
RECOVERABLE_STAGES = (
    CLEAN_TASK_QUEUED,
    CLEAN_TASK_PREVIEWED,
    CLEAN_TASK_FAILED,
    CLEAN_TASK_UNKNOWN,
)


def rule_digest() -> str:
    """规则清单摘要（规则名清单的 SHA-256，与被清洗内容无关）。"""
    return HashService.hash_bytes(
        json.dumps(list(RULE_SET_RULES), sort_keys=True).encode("utf-8")
    )


@dataclass(frozen=True)
class CleanTaskView:
    task_id: str
    idempotency_key: str
    book_id: str
    file_id: str
    source_path: str
    source_sha256: str
    source_size: Optional[int]
    rule_version: str
    rule_digest: str
    cleaned_sha256: str
    cleaned_size: Optional[int]
    relation: str
    stage: str
    phase: str
    verify_state: str
    fail_reason: str
    error_kind: str
    attempts: int


class CleanAdapter:
    """隔离写回 Adapter 协议（测试注入内存 Mock；不接真实云端 / 正式资料）。"""

    def write_cleaned(self, *, source_path: str, cleaned_text: str,
                       sha256: str, size: int) -> str: ...

    def read_back(self, source_path: str) -> Optional[bytes]:
        """回读隔离 Adapter 实际写入结果；不可读返回 ``None``。

        写回后必须以实际写入结果回读核对 SHA-256 / 大小，不得以内存中的
        ``cleaned_text`` 与预览一致替代实际写入核验。
        """
        ...


class CleanService:
    """本地清洗闭环编排（装配到应用上下文；不向 UI / 任务中心暴露真实写入口）。"""

    def __init__(
        self,
        db: Any,
        *,
        hash_service: Optional[HashService] = None,
        reader: Any = None,
        audit: Any = None,
    ) -> None:
        self._db = db
        self._hash = hash_service or HashService()
        self._reader = reader
        self._audit = audit

    # ------------------------------------------------------------ 入队

    def enqueue(
        self,
        *,
        book_id: str,
        file_id: str,
        source_path: str,
        source_sha256: str,
        source_size: Optional[int],
        snapshot: IdentitySnapshot,
    ) -> CleanTaskView:
        """登记清洗候选；身份不完整 / 多候选冲突即中止留痕，不进入预览。

        幂等键 = 来源路径 + 原始 SHA-256 + 原始大小 + 规则版本；同身份同规则重复
        入队返回既有任务，不新建、不重复清洗。
        """
        digest = rule_digest()
        key = f"{source_path}|{source_sha256}|{source_size}|{RULE_SET_VERSION}"
        existing = self._find_by_key(key)
        if existing is not None:
            return _view(existing)

        ok, reasons = verify_consistency(snapshot)
        row = CleanTaskRow(
            task_id=uuid.uuid4().hex,
            idempotency_key=key,
            book_id=book_id, file_id=file_id, source_path=source_path,
            source_sha256=source_sha256, source_size=source_size,
            rule_version=RULE_SET_VERSION, rule_digest=digest,
            before_snapshot_json=json.dumps(snapshot.to_dict(), ensure_ascii=False),
            status=CLEAN_TASK_QUEUED, phase="enqueued",
            verify_state=CLEAN_VERIFY_UNVERIFIED, attempts=0,
        )
        if not ok:
            row.status = CLEAN_TASK_ABORTED
            row.phase = "aborted"
            row.error_kind = "identity_incomplete"
            row.fail_reason = "清洗对象身份不完整 / 冲突: " + "; ".join(reasons)
        with self._db.session() as s:
            s.add(row)
            s.flush()
            return _view(row)

    # ------------------------------------------------------------ 预览

    def preview(self, task_id: str) -> CleanTaskView:
        """读取原始对象，固化清洗前快照与清洗后指纹 / 大小；不写产物、不覆盖原始。"""
        row = self._require(task_id)
        if row.status == CLEAN_TASK_ABORTED:
            return _view(row)

        raw = self._read_source(row.source_path)
        if raw is None:
            return self._abort(row, "原始对象读取失败，结果不完整，停止待核验", "source_read_failed")

        source_sha = self._hash.hash_bytes(raw)
        source_size = len(raw)
        # 回读原始身份与入队快照比对；矛盾即中止，不用过期快照进入清洗。
        if row.source_sha256 and source_sha != row.source_sha256:
            return self._abort(row, "原始对象指纹与入队快照不一致", "identity_changed")
        if row.source_size is not None and source_size != row.source_size:
            return self._abort(row, "原始对象大小与入队快照不一致", "size_changed")

        try:
            decoded = decode_bytes(raw)
        except EncodingError as exc:
            return self._abort(row, f"正文解码失败: {exc}", "decode_failed")
        if not decoded.reliable:
            return self._abort(row, "正文编码可信度不足（疑似乱码），停止待人工复核", "encoding_unreliable")

        cleaned_body = clean_body(decoded.text)
        cleaned_bytes = cleaned_body.encode("utf-8")
        cleaned_sha = self._hash.hash_bytes(cleaned_bytes)
        cleaned_size = len(cleaned_bytes)

        if not cleaned_sha or (cleaned_size == 0 and not cleaned_body):
            # 清洗后为空须留痕待人工，不静默清空原始对象。
            return self._abort(row, "清洗后正文为空，停止待人工复核", "cleaned_empty")

        row.source_sha256 = source_sha
        row.source_size = source_size
        row.cleaned_sha256 = cleaned_sha
        row.cleaned_size = cleaned_size
        row.status = CLEAN_TASK_PREVIEWED
        row.phase = "previewed"
        row.verify_state = CLEAN_VERIFY_UNVERIFIED
        self._save(row)
        return _view(row)

    # ------------------------------------------------------------ 写回（隔离 Adapter）

    def apply(self, task_id: str, *, adapter: Optional[CleanAdapter] = None) -> CleanTaskView:
        """经隔离 Adapter 写回清洗后产物；本地事务，不覆盖原始对象。

        - 规则版本 / 摘要与预览不一致即中止，不沿用旧预览；
        - 清洗后指纹 / 大小 / 身份字段不一致即中止；
        - 同身份同规则已完成则幂等返回，不重复写入；
        - 无 Adapter（隔离形态未装配）阻断写回，不伪造已写回。
        """
        row = self._require(task_id)
        if row.status == CLEAN_TASK_COMPLETED:
            return _view(row)
        if row.status == CLEAN_TASK_ABORTED:
            return _view(row)

        # 规则版本变化：不得沿用旧预览直接执行。
        if row.rule_version != RULE_SET_VERSION or row.rule_digest != rule_digest():
            return self._abort(row, "清洗规则版本 / 摘要已变化，须重新预览", "rule_version_changed")

        if not row.cleaned_sha256 or row.cleaned_size is None:
            return self._abort(row, "缺少清洗后指纹 / 大小，身份证据不足", "identity_incomplete")
        if adapter is None:
            return self._abort(row, "隔离写回 Adapter 未装配，fail-closed", "adapter_unavailable")

        # 审计门禁：装配了审计服务时，写回事件必须可靠持久化；未持久化则阻断写回，
        # 不跳过审计继续执行。审计服务未装配视为本地事务形态（不自动触发云端写）。
        if self._audit is not None:
            try:
                _, persisted = self._audit.record_event(
                    "clean_write", task_id=row.task_id, subject=row.source_path,
                    category="LOCAL", action="LOCAL_WRITE", target=row.source_path,
                    snapshot_digest=row.source_sha256, reason="本地清洗隔离写回",
                )
            except Exception as exc:  # noqa: BLE001 - 审计异常按 fail-closed 阻断
                return self._abort(row, f"审计事件登记异常: {exc}", "audit_unavailable")
            if not persisted:
                return self._abort(row, "审计事件未可靠持久化，阻断写回", "audit_unavailable")

        raw = self._read_source(row.source_path)
        if raw is None:
            return self._abort(row, "写回前原始对象读取失败，停止", "source_read_failed")

        # 写回前重新核验**原始对象**身份：重算原始 SHA-256 / 大小，必须与入队 / 预览
        # 保存的原始身份一致；仅清洗后指纹一致不足以放行（空白 / 换行被规则归一化的
        # 改动会让清洗结果相同，但原始字节已变，必须拒绝）。
        source_sha = self._hash.hash_bytes(raw)
        source_size = len(raw)
        if row.source_sha256 and source_sha != row.source_sha256:
            row.verify_state = CLEAN_VERIFY_MISMATCH
            return self._abort(row, "原始对象指纹与预览快照不一致，停止写回", "identity_changed")
        if row.source_size is not None and source_size != row.source_size:
            row.verify_state = CLEAN_VERIFY_MISMATCH
            return self._abort(row, "原始对象大小与预览快照不一致，停止写回", "size_changed")

        decoded = decode_bytes(raw)
        cleaned_text = clean_body(decoded.text)
        cleaned_bytes = cleaned_text.encode("utf-8")
        cleaned_sha = self._hash.hash_bytes(cleaned_bytes)
        cleaned_size = len(cleaned_bytes)

        # 同时核验清洗后指纹 / 大小与预览一致。
        if cleaned_sha != row.cleaned_sha256 or cleaned_size != row.cleaned_size:
            row.verify_state = CLEAN_VERIFY_MISMATCH
            return self._abort(row, "清洗后指纹 / 大小与预览不一致，停止", "cleaned_mismatch")

        row.status = CLEAN_TASK_CLEANING
        row.phase = "writing"
        row.attempts += 1
        self._save(row)

        written_ref = adapter.write_cleaned(
            source_path=row.source_path, cleaned_text=cleaned_text,
            sha256=cleaned_sha, size=cleaned_size,
        )

        # 写回后回读实际写入结果核对 SHA-256 / 大小；不以内存 cleaned_text 替代。
        written_bytes = adapter.read_back(row.source_path)
        if written_bytes is None:
            row.verify_state = CLEAN_VERIFY_MISMATCH
            return self._abort(row, "写回结果回读失败，停止待核验", "writeback_readback_failed")
        written_sha = self._hash.hash_bytes(written_bytes)
        written_size = len(written_bytes)
        if written_sha != cleaned_sha or written_size != cleaned_size:
            row.verify_state = CLEAN_VERIFY_MISMATCH
            return self._abort(row, "写回结果指纹 / 大小与写入值不一致，停止", "writeback_mismatch")

        row.cleaned_sha256 = cleaned_sha
        row.cleaned_size = cleaned_size
        row.relation = CLEAN_REL_CLEANED
        row.verify_state = CLEAN_VERIFY_MATCHED
        row.status = CLEAN_TASK_COMPLETED
        row.phase = "completed"
        row.conflict_detail = written_ref
        self._save(row)
        return _view(row)

    # ------------------------------------------------------------ 恢复

    def recover_pending(self) -> list[CleanTaskView]:
        """扫描中断 / 不确定任务：重新读取原始身份核验后再定，不盲目重放。"""
        views: list[CleanTaskView] = []
        with self._db.session() as s:
            rows = list(s.scalars(
                select(CleanTaskRow).where(CleanTaskRow.status.in_(list(RECOVERABLE_STAGES)))
            ).all())
        for row in rows:
            raw = self._read_source(row.source_path)
            if raw is None:
                row.status = CLEAN_TASK_UNKNOWN
                row.phase = "recover_read_failed"
                row.error_kind = "source_read_failed"
            else:
                current_sha = self._hash.hash_bytes(raw)
                if current_sha != row.source_sha256:
                    row.status = CLEAN_TASK_ABORTED
                    row.phase = "recover_conflict"
                    row.error_kind = "identity_changed"
                else:
                    row.status = CLEAN_TASK_PREVIEWED
                    row.phase = "recover_reverified"
            self._save(row)
            views.append(_view(row))
        return views

    # ------------------------------------------------------------ 内部

    def _read_source(self, source_path: str) -> Optional[bytes]:
        if self._reader is None:
            return None
        try:
            return self._reader.read_bytes(source_path)
        except OSError:
            return None

    def _find_by_key(self, key: str) -> Optional[CleanTaskRow]:
        with self._db.session() as s:
            return s.scalars(
                select(CleanTaskRow).where(CleanTaskRow.idempotency_key == key)
            ).first()

    def _require(self, task_id: str) -> CleanTaskRow:
        with self._db.session() as s:
            row = s.get(CleanTaskRow, task_id)
        if row is None:
            raise KeyError(f"清洗任务不存在: {task_id}")
        return row

    def _abort(self, row: CleanTaskRow, reason: str, kind: str) -> CleanTaskView:
        row.status = CLEAN_TASK_ABORTED
        row.phase = "aborted"
        # 中止原因 / 异常消息经脱敏出口，避免凭据随错误文本进入任务详情或审计。
        row.fail_reason = redact_extended(reason)
        row.error_kind = kind
        self._save(row)
        return _view(row)

    def _save(self, row: CleanTaskRow) -> None:
        with self._db.session() as s:
            s.merge(row)


def _view(row: CleanTaskRow) -> CleanTaskView:
    return CleanTaskView(
        task_id=row.task_id,
        idempotency_key=row.idempotency_key,
        book_id=row.book_id,
        file_id=row.file_id,
        source_path=row.source_path,
        source_sha256=row.source_sha256,
        source_size=row.source_size,
        rule_version=row.rule_version,
        rule_digest=row.rule_digest,
        cleaned_sha256=row.cleaned_sha256,
        cleaned_size=row.cleaned_size,
        relation=row.relation,
        stage=row.status,
        phase=row.phase,
        verify_state=row.verify_state,
        fail_reason=redact_extended(row.fail_reason),
        error_kind=row.error_kind,
        attempts=row.attempts,
    )
