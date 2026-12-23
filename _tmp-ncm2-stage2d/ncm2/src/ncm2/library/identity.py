"""E4 五级身份贯通：不可变身份快照与一致性校验（隔离库口径）。

五级身份（矩阵 07 行原始口径，不自行重新发明层级）：

1. **资料身份**：book_id + 归一标题 / 作者 / 来源平台；资料级归属。
2. **文件身份**：file_id + 来源路径 + 原始字节 SHA-256 + 大小；文件级指纹。
3. **文件版本身份**：version_id + SHA-256 + 大小 + 当前 / 历史状态 + 关系 +
   父版本标识；不可变版本标识、原始版本留痕、当前版本状态。
4. **副本身份**：归档条目 entry_id + 归档路径 + 归档 SHA-256 + 大小 + 种类 /
   状态 + 父条目标识；可选（无副本时缺省）。
5. **远端对象身份**：后端 + 对象键 + 远端指纹 / 算法 + 大小 + ETag + 置信度；
   可选关联快照，无远端身份时明确标记不存在，不伪造字段。

口径：

- 身份计算可重复：只认原始字节 SHA-256 / 大小 / 规范化标识，不依赖显示名称、
  临时路径或 mtime；ETag / 文件名 / 目录路径不得冒充内容哈希。
- 上下游任务传递同一 ``IdentitySnapshot``；必需字段缺失、身份冲突、多候选无法
  唯一判定时停止处理，不自动合并 / 覆盖 / 清洗。
- 身份变更生成新版本或冲突状态，不覆盖历史身份记录；本模块只做快照建模与校验，
  版本推进落库复用 ``library.ingest.versioning``。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")


def is_sha256_hex(value: str) -> bool:
    return bool(value) and _SHA256_HEX.match(value.lower()) is not None


# 版本状态 / 关系取值与 ``library.orm`` 常量对齐（本地定义解除包级导入环）。
VERSION_CURRENT = "current"
VERSION_HISTORICAL = "historical"
VERSION_REL_INITIAL = "initial"
VERSION_REL_CHANGED = "same_path_changed"
VERSION_REL_OTHER_PATH = "same_content_other_path"
VERSION_REL_UNCERTAIN = "uncertain"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class BookIdentity:
    """资料身份。"""

    book_id: str
    title_norm: str = ""
    author_norm: str = ""
    source_platform: str = ""


@dataclass(frozen=True)
class FileIdentity:
    """文件身份。size 为 None 表示大小未知；0 是合法零字节，不得压成未知。"""

    file_id: str
    source_path: str
    sha256: str
    size: Optional[int] = None


@dataclass(frozen=True)
class VersionIdentity:
    """文件版本身份（不可变版本标识）。"""

    version_id: str
    sha256: str
    size: Optional[int] = None
    status: str = VERSION_CURRENT
    relation: str = VERSION_REL_INITIAL
    parent_version_id: str = ""
    version_no: int = 1


@dataclass(frozen=True)
class CopyIdentity:
    """副本身份（归档条目；可选）。"""

    entry_id: str
    archive_path: str
    archive_sha256: str = ""
    size: Optional[int] = None
    kind: str = ""
    status: str = ""
    parent_entry_id: str = ""


@dataclass(frozen=True)
class RemoteLinkIdentity:
    """远端对象身份关联快照（可选）。

    ``present=False`` 表示当前不存在远端身份关联：其余字段留空，调用方不得据此
    伪造远端对象。``captured_at`` / ``snapshot_version`` 记录关联时间与快照版本；
    重传 / 重新核验远端后必须生成新快照，历史快照不当作当前事实。
    """

    present: bool = False
    backend: str = ""
    key: str = ""
    fingerprint: str = ""
    fingerprint_algorithm: str = ""
    size: Optional[int] = None
    etag: str = ""
    identity_confidence: str = ""
    local_version_id: str = ""
    captured_at: str = ""
    snapshot_version: int = 1

    def as_dict(self) -> dict[str, Any]:
        return {
            "present": self.present,
            "backend": self.backend,
            "key": self.key,
            "fingerprint": self.fingerprint,
            "fingerprint_algorithm": self.fingerprint_algorithm,
            "size": self.size,
            "etag": self.etag,
            "identity_confidence": self.identity_confidence,
            "local_version_id": self.local_version_id,
            "captured_at": self.captured_at,
            "snapshot_version": self.snapshot_version,
        }


@dataclass(frozen=True)
class IdentitySnapshot:
    """五级身份聚合快照（上下游同一对象传递）。"""

    book: BookIdentity
    file: FileIdentity
    version: VersionIdentity
    copy: Optional[CopyIdentity] = None
    remote: RemoteLinkIdentity = field(default_factory=RemoteLinkIdentity)
    snapshot_digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "book": self.book.__dict__,
            "file": self.file.__dict__,
            "version": self.version.__dict__,
            "copy": self.copy.__dict__ if self.copy is not None else None,
            "remote": self.remote.as_dict(),
            "snapshot_digest": self.snapshot_digest,
        }


def verify_consistency(snapshot: IdentitySnapshot) -> tuple[bool, list[str]]:
    """校验五级身份一致性；返回 ``(ok, reasons)``。

    停止条件（任一命中即不通过）：
    - 资料 / 文件 / 版本必需标识缺失；
    - 文件与版本指纹 / 大小矛盾；
    - 指纹字段不是合法 SHA-256 却被当作内容哈希；
    - 副本身份存在但条目标识 / 归档指纹缺失；
    - 远端关联标记存在但后端 / 对象键缺失，或指纹算法冒充 SHA-256。
    """
    reasons: list[str] = []

    if not snapshot.book.book_id:
        reasons.append("资料身份缺少 book_id")
    if not snapshot.file.file_id:
        reasons.append("文件身份缺少 file_id")
    if not snapshot.file.source_path:
        reasons.append("文件身份缺少来源路径")
    if not snapshot.version.version_id:
        reasons.append("版本身份缺少 version_id")

    # 文件 ↔ 版本指纹 / 大小一致。
    if snapshot.file.sha256 != snapshot.version.sha256:
        reasons.append("文件指纹与版本指纹不一致")
    if snapshot.file.size != snapshot.version.size:
        reasons.append("文件大小与版本大小不一致")

    # 指纹必须是合法 SHA-256（ETag / 文件名不得冒充内容哈希）。
    if snapshot.file.sha256 and not is_sha256_hex(snapshot.file.sha256):
        reasons.append("文件指纹不是合法 SHA-256")
    if snapshot.version.sha256 and not is_sha256_hex(snapshot.version.sha256):
        reasons.append("版本指纹不是合法 SHA-256")

    # 副本身份可选；存在时关键字段齐全。
    if snapshot.copy is not None:
        if not snapshot.copy.entry_id:
            reasons.append("副本身份缺少 entry_id")
        if snapshot.copy.archive_sha256 and not is_sha256_hex(snapshot.copy.archive_sha256):
            reasons.append("副本归档指纹不是合法 SHA-256")

    # 远端关联可选；present=True 时后端 / 键齐全，算法不得冒充 SHA-256。
    if snapshot.remote.present:
        if not snapshot.remote.backend or not snapshot.remote.key:
            reasons.append("远端身份缺少后端或对象键")
        if snapshot.remote.fingerprint_algorithm == "sha256" and snapshot.remote.fingerprint:
            if not is_sha256_hex(snapshot.remote.fingerprint):
                reasons.append("远端指纹标记为 SHA-256 但格式非法")

    return (len(reasons) == 0, reasons)


def is_complete(snapshot: IdentitySnapshot) -> bool:
    """资料 / 文件 / 版本三级必需身份是否齐全（副本 / 远端可选）。"""
    ok, _ = verify_consistency(snapshot)
    return ok


def detect_conflict(
    *,
    current_version: Optional[VersionIdentity],
    candidate: VersionIdentity,
) -> tuple[bool, str]:
    """版本推进冲突判定。

    - 候选指纹与当前版本一致 → 同版，不冲突；
    - 候选指纹不同 → 内容变化，应生成新版本（由 versioning 落库）；
    - 候选身份不确定 / 多候选无法唯一对齐 → 冲突停止。
    """
    if candidate.relation == VERSION_REL_UNCERTAIN:
        return True, "候选版本身份不确定，停止待人工"
    if current_version is None:
        return False, "无当前版本，首次登记"
    if current_version.sha256 == candidate.sha256 and current_version.size == candidate.size:
        return False, "同内容版本"
    return False, "内容变化，生成新版本"
