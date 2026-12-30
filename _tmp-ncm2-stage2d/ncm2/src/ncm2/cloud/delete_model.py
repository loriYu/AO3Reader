"""E3 云端删除任务模型、状态机与候选身份快照。

职责边界：
- 定义删除任务阶段 / 复核结论枚举、远端对象删除身份快照、删除候选与选定依据；
- 身份由远端键 + 远端指纹 / 大小 / 版本快照共同判定，路径 / 文件名 / ETag 单独
  不构成可比对身份；ETag 不得冒充 SHA-256；
- 候选必须来自调用方**明确、可追溯**的对象选择（``basis`` 记录选择依据）；本层不做
  "远端多余 / 名称重复 / 本地不存在"等单一推断式自动删除。

本轮不发起任何真实远端请求；所有远端交互经注入的隔离 mock 传输。
"""

from __future__ import annotations

import enum
import hashlib
from dataclasses import dataclass
from typing import Any, Optional

from ..library.orm import (
    DELETE_TASK_ABORTED,
    DELETE_TASK_AUTHORIZED,
    DELETE_TASK_COMPLETED,
    DELETE_TASK_DELETING,
    DELETE_TASK_FAILED,
    DELETE_TASK_PREVIEWED,
    DELETE_TASK_QUEUED,
    DELETE_TASK_UNKNOWN,
    DELETE_TASK_VERIFYING,
    DELETE_VERIFY_GONE,
    DELETE_VERIFY_PRESENT,
    DELETE_VERIFY_UNCERTAIN,
    DELETE_VERIFY_UNVERIFIED,
)
from ..security import policy
from . import base, reconcile


class DeleteStage(str, enum.Enum):
    """删除任务阶段（与 ``delete_tasks.status`` 留痕口径一致）。"""

    QUEUED = DELETE_TASK_QUEUED
    PREVIEWED = DELETE_TASK_PREVIEWED
    AUTHORIZED = DELETE_TASK_AUTHORIZED
    DELETING = DELETE_TASK_DELETING
    VERIFYING = DELETE_TASK_VERIFYING
    COMPLETED = DELETE_TASK_COMPLETED
    FAILED = DELETE_TASK_FAILED
    ABORTED = DELETE_TASK_ABORTED
    UNKNOWN = DELETE_TASK_UNKNOWN


class DeleteVerifyState(str, enum.Enum):
    """删除后远端复核结论。"""

    UNVERIFIED = DELETE_VERIFY_UNVERIFIED
    GONE = DELETE_VERIFY_GONE
    PRESENT = DELETE_VERIFY_PRESENT
    UNCERTAIN = DELETE_VERIFY_UNCERTAIN


# 终态 / 停止态：不得被静默改写。
TERMINAL_STAGES: frozenset[str] = frozenset({
    DELETE_TASK_COMPLETED,
    DELETE_TASK_ABORTED,
})
# 可恢复 / 待核验态：允许在重新核验 / 授权后受控重试，不自动重复删除。
RECOVERABLE_STAGES: frozenset[str] = frozenset({
    DELETE_TASK_FAILED,
    DELETE_TASK_UNKNOWN,
    DELETE_TASK_DELETING,
    DELETE_TASK_VERIFYING,
})


@dataclass(frozen=True)
class RemoteTargetSnapshot:
    """待删除远端对象身份快照（取自明确选定的远端对象只读描述）。

    ``fingerprint`` 仅当 ``fingerprint_algorithm == "sha256"`` 且为 64 位十六进制时
    才算可比对哈希；``etag`` 不计为 SHA-256。``size`` 为 ``None`` 表示大小未知
    （合法零字节大小 ``0`` 是有效值，不得判为未知）。
    """

    backend: base.CloudBackend
    key: str
    book_id: str = ""
    file_id: str = ""
    fingerprint: str = ""
    fingerprint_algorithm: str = ""
    size: Optional[int] = None
    etag: str = ""
    identity_confidence: str = "partial"
    version_snapshot: str = ""

    @classmethod
    def from_remote(
        cls,
        backend: base.CloudBackend,
        remote: base.RemoteObject,
        *,
        book_id: str = "",
        file_id: str = "",
        version_snapshot: str = "",
    ) -> "RemoteTargetSnapshot":
        return cls(
            backend=backend,
            key=remote.key,
            book_id=book_id or "",
            file_id=file_id or "",
            fingerprint=remote.fingerprint or "",
            fingerprint_algorithm=remote.fingerprint_algorithm or "",
            size=remote.size,
            etag=remote.etag or "",
            identity_confidence=remote.identity_confidence or "partial",
            version_snapshot=version_snapshot or getattr(remote, "version_snapshot", "") or "",
        )

    def has_sha256(self) -> bool:
        """指纹是否为可比对的 SHA-256（ETag 不计）。"""
        return base.is_sha256_hex(self.fingerprint) and self.fingerprint_algorithm == "sha256"

    def identity_fingerprint(self) -> str:
        """身份指纹：哈希 | 大小 | 版本快照；二者任一缺失则身份不可唯一对齐。"""
        fp = self.fingerprint.lower() if self.has_sha256() else ""
        return f"{fp}|{self.size if self.size is not None else 'NA'}|{self.version_snapshot}"

    def identity_complete(self) -> bool:
        """身份证据是否充分、可唯一对齐：

        - 远端键非空；
        - 置信度不是 ``uncertain``（同名多对象 / 路径冲突不自动删除）；
        - 至少具备可比对大小或可用 SHA-256 之一；
        - 存在指纹时必须是可用 SHA-256，不得以 ETag 充当哈希身份；
        - 必须具备权威版本快照（三元组：SHA-256 | size | version_snapshot）。
          空版本快照不得当作合法空身份；版本身份缺失时预览不进入可执行状态。
        """
        if not self.key or self.identity_confidence == "uncertain":
            return False
        if self.fingerprint and not self.has_sha256():
            return False
        if not self.version_snapshot:
            return False
        return self.size is not None or self.has_sha256()


@dataclass(frozen=True)
class DeleteCandidate:
    """一个待删除候选（已通过身份充分性 / 明确选定依据校验）。

    ``basis`` 记录本次选定对象的可追溯依据；为空表示来源不明，不进入删除队列。
    """

    snapshot: RemoteTargetSnapshot
    scope: Any
    object_count: int
    basis: str

    def idempotency_key(self) -> str:
        """幂等键：后端 + 规范化远端键 + 远端身份指纹；键同身份不同不算同一任务。"""
        snap = self.snapshot
        raw = "\n".join((
            snap.backend.value,
            snap.key,
            snap.identity_fingerprint(),
        ))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def identity_complete(self) -> bool:
        return self.snapshot.identity_complete() and bool(self.basis.strip())


def compute_preview_digest(
    backend: base.CloudBackend,
    key: str,
    snapshot: RemoteTargetSnapshot,
) -> str:
    """固化本次预览影响范围摘要（授权对象 / 确认凭证绑定同一摘要，预览漂移即失效）。

    摘要只绑定安全身份三元组（SHA-256 指纹 | 大小 | 版本快照）与后端 / 键；
    ETag 仅作辅助描述，不进身份指纹、不进摘要：不得因 ETag 单独刷新而判定对象
    身份变化，也不得用 ETag 冒充 SHA-256。
    """
    raw = "\u001f".join((
        backend.value,
        key,
        snapshot.identity_fingerprint(),
    ))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ExcludedDeleteCandidate:
    """未进入删除队列的远端对象及排除依据（不臆测、不静默丢弃）。

    云端删除候选只做只读分流：被排除对象保留远端现状，记录排除原因与来源对账
    结论，供后续复核；不在此发起任何远端读取或删除。
    """

    remote_key: str
    source_status: str
    basis: str
    book_id: str = ""
    file_id: str = ""


@dataclass(frozen=True)
class DeletePlan:
    """删除候选分流结果：合格预览候选 + 排除清单（各带判定依据）。

    ``eligible`` 仅表示"进入预览候选"，不代表已授权、已确认或可删除；每个候选
    仍须经服务层预览 head 复核、独立高风险授权与一次性二次确认，执行前再重核
    远端身份。仅凭本地无记录不构成删除依据。
    """

    eligible: tuple[DeleteCandidate, ...]
    excluded: tuple[ExcludedDeleteCandidate, ...]
    backend: str


def _reconcile_status(item: Any) -> str:
    return getattr(item.status, "value", getattr(item.status, "value", str(item.status)))


def classify_for_delete(
    report: Any,
    backend: base.CloudBackend,
) -> DeletePlan:
    """把 E1 只读对账报告分流为云端删除预览候选与排除清单（纯只读，不触达传输）。

    合格（``eligible``）：
    - ``LOCAL_MISSING``：远端存在、本地无记录（远端孤立对象）。仅在远端身份三元组
      充分（版本快照 / 大小或 SHA-256 齐备、置信度非 uncertain）时进入预览候选；
      它仍不是可删除对象，删除前须 head 复核、授权与二次确认。

    排除（``excluded``，各记依据）：
    - ``MATCHED``：两边身份已一致；
    - ``REMOTE_MISSING``：本地存在、远端缺失，属上传补缺，不属云端删除；
    - ``IDENTITY_MISMATCH``：路径相同但身份 / 内容不一致，归属不明，不自动删除；
    - ``INCOMPLETE_METADATA``：元数据不足，无法判定身份；
    - ``IDENTITY_CONFLICT``：同名多对象 / 身份冲突，身份不确定；
    - ``REMOTE_READ_FAILED``：远端读取失败，结果不完整，不得误判为缺失或可删；
    - ``LOCAL_MISSING`` 但远端描述为空 / 身份证据不足：身份不可对齐，暂不入队。

    本函数不做远端内部重复去重、不判定远端对象损坏；这两类识别归后续批次，不在
    本轮隔离范围内。
    """
    eligible: list[DeleteCandidate] = []
    excluded: list[ExcludedDeleteCandidate] = []
    target = backend

    for item in getattr(report, "items", []):
        status = _reconcile_status(item)
        local = getattr(item, "local", None)
        remote = getattr(item, "remote", None)
        remote_key = getattr(remote, "key", "") if remote is not None else ""
        book_id = getattr(local, "book_id", "") or ""
        file_id = getattr(local, "file_id", "") or ""

        if status == reconcile.MatchStatus.LOCAL_MISSING.value:
            if remote is None:
                excluded.append(ExcludedDeleteCandidate(
                    remote_key=remote_key, source_status=status,
                    basis="对账标记本地缺失但远端描述为空，身份不可对齐，暂不入队",
                    book_id=book_id, file_id=file_id,
                ))
                continue
            snap = RemoteTargetSnapshot.from_remote(
                target, remote, book_id=book_id, file_id=file_id,
            )
            if not snap.identity_complete():
                excluded.append(ExcludedDeleteCandidate(
                    remote_key=remote_key, source_status=status,
                    basis="远端对象身份证据不足（版本身份 / 大小 / 哈希不全或置信度不确定），暂不入队",
                    book_id=book_id, file_id=file_id,
                ))
                continue
            eligible.append(DeleteCandidate(
                snapshot=snap,
                scope=policy.Scope.SINGLE,
                object_count=1,
                basis="远端存在、本地无记录（对账 LOCAL_MISSING）；仅入预览候选，删除前仍须 head 复核、独立授权与二次确认，不凭本地无记录自动删除",
            ))
            continue

        reason = {
            reconcile.MatchStatus.MATCHED.value: "两边身份已一致，无需删除",
            reconcile.MatchStatus.REMOTE_MISSING.value: "本地存在、远端缺失，属上传补缺，不属云端删除",
            reconcile.MatchStatus.IDENTITY_MISMATCH.value: "路径相同但身份 / 内容不一致，归属不明，不自动删除",
            reconcile.MatchStatus.INCOMPLETE_METADATA.value: "元数据不足，无法判定身份，暂不入队",
            reconcile.MatchStatus.IDENTITY_CONFLICT.value: "同名多对象 / 身份冲突，身份不确定，不自动删除",
            reconcile.MatchStatus.REMOTE_READ_FAILED.value: "远端读取失败，结果不完整，不得误判为缺失或可删",
        }.get(status, f"对账状态 {status} 不在本轮云端删除范围")
        excluded.append(ExcludedDeleteCandidate(
            remote_key=remote_key, source_status=status, basis=reason,
            book_id=book_id, file_id=file_id,
        ))

    return DeletePlan(
        eligible=tuple(eligible),
        excluded=tuple(excluded),
        backend=target.value,
    )
