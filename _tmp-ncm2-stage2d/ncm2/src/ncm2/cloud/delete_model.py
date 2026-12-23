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
from . import base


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
