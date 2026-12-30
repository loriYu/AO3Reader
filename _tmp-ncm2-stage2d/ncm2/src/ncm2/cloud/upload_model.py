"""E2 云端上传任务模型、状态机与补缺候选分类。

职责边界：
- 定义上传任务阶段 / 核验结论枚举、本地身份快照、候选与排除依据；
- 基于 E1 只读对账结果生成**待上传候选**：仅证据充分、身份明确、无冲突的对象
  进入队列；读取失败、权限拒绝、元数据不足、同名冲突一律排除并记录依据；
- 身份不由路径单独判定：幂等键含后端、规范化目标路径、本地 SHA-256 与大小。

本轮不发起任何真实远端请求；所有远端交互经注入的隔离 mock 传输。
"""

from __future__ import annotations

import enum
import hashlib
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

from ..library.orm import (
    UPLOAD_TASK_ABORTED,
    UPLOAD_TASK_AUTHORIZED,
    UPLOAD_TASK_COMPLETED,
    UPLOAD_TASK_FAILED,
    UPLOAD_TASK_PREVIEWED,
    UPLOAD_TASK_QUEUED,
    UPLOAD_TASK_UNKNOWN,
    UPLOAD_TASK_UPLOADING,
    UPLOAD_TASK_VERIFYING,
    UPLOAD_VERIFY_HASH_UNAVAILABLE,
    UPLOAD_VERIFY_MATCHED,
    UPLOAD_VERIFY_MISMATCH,
    UPLOAD_VERIFY_UNVERIFIED,
)
from . import base, reconcile


class UploadStage(str, enum.Enum):
    """上传任务阶段（与 ``upload_tasks.status`` 留痕口径一致）。"""

    QUEUED = UPLOAD_TASK_QUEUED
    PREVIEWED = UPLOAD_TASK_PREVIEWED
    AUTHORIZED = UPLOAD_TASK_AUTHORIZED
    UPLOADING = UPLOAD_TASK_UPLOADING
    VERIFYING = UPLOAD_TASK_VERIFYING
    COMPLETED = UPLOAD_TASK_COMPLETED
    FAILED = UPLOAD_TASK_FAILED
    ABORTED = UPLOAD_TASK_ABORTED
    UNKNOWN = UPLOAD_TASK_UNKNOWN


class VerifyState(str, enum.Enum):
    """远端完整性核验结论。"""

    UNVERIFIED = UPLOAD_VERIFY_UNVERIFIED
    MATCHED = UPLOAD_VERIFY_MATCHED
    HASH_UNAVAILABLE = UPLOAD_VERIFY_HASH_UNAVAILABLE
    MISMATCH = UPLOAD_VERIFY_MISMATCH


# 终态 / 停止态：不得被静默改写。
TERMINAL_STAGES: frozenset[str] = frozenset({
    UPLOAD_TASK_COMPLETED,
    UPLOAD_TASK_ABORTED,
})
# 可恢复失败：允许在重新核验 / 授权后受控重试。
RECOVERABLE_STAGES: frozenset[str] = frozenset({
    UPLOAD_TASK_FAILED,
    UPLOAD_TASK_UNKNOWN,
})


@dataclass(frozen=True)
class LocalSnapshot:
    """上传前本地对象身份快照（取自隔离库只读记录 + 源文件只读核验）。

    ``sha256`` 为空串表示本地哈希不可用；``size`` 为 ``None`` 表示大小未知
    （合法零字节文件大小 ``0`` 是有效值，不得判为未知）。
    """

    book_id: str
    file_id: str
    source_path: str
    normalized_path: str
    sha256: str = ""
    size: Optional[int] = None
    title: str = ""
    author: str = ""
    version_snapshot: str = ""

    def identity_fingerprint(self) -> str:
        """本地身份指纹：哈希 + 大小；二者任一缺失则身份不可唯一对齐。"""
        return f"{self.sha256}|{self.size if self.size is not None else 'NA'}"

    def identity_complete(self) -> bool:
        """身份证据是否充分：有可用 SHA-256 且大小非未知。"""
        return bool(self.sha256) and self.size is not None


@dataclass(frozen=True)
class UploadCandidate:
    """一个待上传候选（已通过证据充分性 / 无冲突筛选）。"""

    snapshot: LocalSnapshot
    backend: base.CloudBackend
    target_path: str
    # 来源对账结论：remote_missing / identity_mismatch。
    source_status: str
    basis: str
    # 是否为覆盖式补传（远端已存在但身份不一致）；需授权 + 二次确认，不得自动覆盖。
    needs_overwrite: bool = False

    def idempotency_key(self) -> str:
        """幂等键：后端 + 规范化目标路径 + 本地身份指纹；路径相同身份不同不算同一任务。"""
        raw = "\n".join((
            self.backend.value,
            self.target_path,
            self.snapshot.identity_fingerprint(),
        ))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ExcludedCandidate:
    """未进入上传队列的对象及排除依据（不臆测、不静默丢弃）。"""

    normalized_path: str
    source_status: str
    basis: str
    book_id: str = ""
    remote_key: str = ""


@dataclass(frozen=True)
class UploadPlan:
    """补缺队列结果：合格候选 + 排除清单（各带判定依据）。"""

    eligible: tuple[UploadCandidate, ...]
    excluded: tuple[ExcludedCandidate, ...]
    backend: str

    @property
    def local_count(self) -> int:
        return len(self.eligible) + len(self.excluded)


def _match_status(item: Any) -> str:
    return getattr(item.status, "value", getattr(item.status, "value", str(item.status)))


def classify_for_upload(
    report: Any,
    backend: base.CloudBackend,
    *,
    target_prefix: str = "",
) -> UploadPlan:
    """把 E1 对账报告分流为可上传候选与排除清单。

    合格（``eligible``）：
    - ``REMOTE_MISSING``：远端确实缺失；
    - ``IDENTITY_MISMATCH``：远端存在但身份 / 内容不一致，标 ``needs_overwrite``，
      须经授权与二次确认后才可补传，不自动覆盖。

    排除（``excluded``，各记依据）：
    - ``MATCHED``：两边已一致；
    - ``LOCAL_MISSING``：远端有本地无，不属上传补缺；
    - ``INCOMPLETE_METADATA``：元数据不足，无法判定；
    - ``IDENTITY_CONFLICT``：同名多对象 / 路径冲突，不自动覆盖；
    - ``REMOTE_READ_FAILED``：远端读取失败，**不得**误判为远端缺失。
    """
    eligible: list[UploadCandidate] = []
    excluded: list[ExcludedCandidate] = []
    prefix = target_prefix or ""

    for item in getattr(report, "items", []):
        status = _match_status(item)
        local = getattr(item, "local", None)
        remote = getattr(item, "remote", None)
        local_path = getattr(local, "normalized_path", "") or ""
        book_id = getattr(local, "book_id", "") or ""
        remote_key = getattr(remote, "key", "") if remote is not None else ""

        if status == reconcile.MatchStatus.REMOTE_MISSING.value:
            snap = _snapshot_from_item(local)
            eligible.append(UploadCandidate(
                snapshot=snap,
                backend=backend,
                target_path=base.join_prefix(prefix, snap.normalized_path),
                source_status=status,
                basis="远端清单未命中同路径对象（对账 REMOTE_MISSING）",
                needs_overwrite=False,
            ))
        elif status == reconcile.MatchStatus.IDENTITY_MISMATCH.value:
            snap = _snapshot_from_item(local)
            eligible.append(UploadCandidate(
                snapshot=snap,
                backend=backend,
                target_path=base.join_prefix(prefix, snap.normalized_path),
                source_status=status,
                basis="远端对象存在但指纹 / 大小与本地不一致（对账 IDENTITY_MISMATCH）",
                needs_overwrite=True,
            ))
        else:
            reason = {
                reconcile.MatchStatus.MATCHED.value: "两边身份已一致，无需上传",
                reconcile.MatchStatus.LOCAL_MISSING.value: "远端存在、本地缺失，不属上传补缺",
                reconcile.MatchStatus.INCOMPLETE_METADATA.value: "元数据不足，无法判定身份，暂不入队",
                reconcile.MatchStatus.IDENTITY_CONFLICT.value: "同名多对象 / 身份冲突，不自动覆盖",
                reconcile.MatchStatus.REMOTE_READ_FAILED.value: "远端读取失败，结果不完整，不得误判为缺失",
            }.get(status, f"对账状态 {status} 不在本轮上传范围")
            excluded.append(ExcludedCandidate(
                normalized_path=local_path,
                source_status=status,
                basis=reason,
                book_id=book_id,
                remote_key=remote_key,
            ))

    return UploadPlan(
        eligible=tuple(eligible),
        excluded=tuple(excluded),
        backend=backend.value,
    )


def overwrite_preview_digest(
    *,
    backend: str,
    target_path: str,
    local_sha256: str,
    local_size: Optional[int],
    version_snapshot: str,
    remote_fingerprint: str,
    remote_size: Optional[int],
    etag: str,
) -> str:
    """覆盖式上传确认的预览摘要：绑定本地身份 + 远端预检身份 + 目标路径。

    任一绑定要素（本地哈希 / 大小 / 版本快照、远端指纹 / 大小 / ETag、目标路径）
    漂移，摘要即变化，既有覆盖确认凭证不得继续复用，须重新确认。
    """
    raw = "\n".join((
        backend,
        target_path,
        f"{local_sha256}|{local_size if local_size is not None else 'NA'}",
        version_snapshot or "",
        f"{remote_fingerprint}|{remote_size if remote_size is not None else 'NA'}",
        etag or "",
    ))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _snapshot_from_item(local: Any) -> LocalSnapshot:
    if local is None:
        return LocalSnapshot(book_id="", file_id="", source_path="", normalized_path="")
    return LocalSnapshot(
        book_id=getattr(local, "book_id", "") or "",
        file_id=getattr(local, "file_id", "") or "",
        source_path=getattr(local, "source_path", "") or "",
        normalized_path=getattr(local, "normalized_path", "") or "",
        sha256=getattr(local, "sha256", "") or "",
        size=getattr(local, "size", None),
        title=getattr(local, "title", "") or "",
        author=getattr(local, "author", "") or "",
    )
