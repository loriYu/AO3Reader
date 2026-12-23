"""本地清单与远端对象的只读对账引擎（E1）。

职责边界：

- 只**读取**本地隔离库清单与远端对象描述，生成对账结果与报告；
  不修改本地正式数据库、不写远端对象、不产生上传 / 下载 / 删除 / 覆盖 / 迁移副作用；
- 对账结论必须带**判定依据**：不只输出"匹配 / 不匹配"，逐项记录本地身份、远端身份
  与字段比对明细；
- 远端读取失败单独归类为 :class:`MatchStatus.REMOTE_READ_FAILED`，对账结果标记
  不完整；**不得**把"本次读不到"记成"远端缺失"。

权限口径（复用 D5/D6 已验收机制，不重写）：
- 发起远端只读前先经既有闸门核验 ``CLOUD_READ``；可信模式上下文取自注册表快照，
  调用方无法经参数伪造模式；OFFICE / 上下文不可用 / 生产形态缺可信来源一律 fail-closed。
- 本引擎不装配云端写适配器，也不暴露云端写入口；审计 / 确认机制面向受保护副作用，
  本轮只读对账不触发其写路径。
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional, Sequence

from sqlalchemy import select

from ..library.orm import BookFileRow, BookRow
from ..security.context_provider import normalize_mode
from ..security.policy import Action, Category, Scope
from . import base, errors


class MatchStatus(str, enum.Enum):
    """对账结论档位（本地 ↔ 远端）。"""

    MATCHED = "matched"                              # 两边存在且身份一致
    REMOTE_MISSING = "remote_missing"                # 本地存在，远端缺失
    LOCAL_MISSING = "local_missing"                 # 远端存在，本地缺失
    IDENTITY_MISMATCH = "identity_mismatch"          # 路径相同但身份 / 哈希不一致
    INCOMPLETE_METADATA = "incomplete_metadata"      # 元数据不全，无法判定
    IDENTITY_CONFLICT = "identity_conflict"          # 同名多对象 / 身份冲突
    REMOTE_READ_FAILED = "remote_read_failed"        # 远端读取失败，结果不完整


@dataclass(frozen=True)
class LocalItem:
    """本地清单条目（取自隔离库只读快照）。"""

    book_id: str
    file_id: str
    normalized_path: str
    title: str
    author: str
    sha256: Optional[str]
    size: Optional[int]
    source_path: str


@dataclass(frozen=True)
class ReconcileItem:
    """单条对账明细：本地项、远端对象、结论档位与判定依据。"""

    status: MatchStatus
    basis: str
    local: Optional[LocalItem] = None
    remote: Optional[base.RemoteObject] = None
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ReconcileReport:
    """对账报告：明细、各档计数、完整性标记与来源规模。"""

    items: Sequence[ReconcileItem]
    summary: dict[str, int]
    incomplete: bool
    backend: str
    generated_at: datetime
    local_count: int
    remote_count: int

    def count(self, status: MatchStatus) -> int:
        return self.summary.get(status.value, 0)


def collect_local_inventory(db: Any) -> list[LocalItem]:
    """只读采集本地清单（``book_files`` 关联 ``books``），不写库。

    路径按远端对象键同口径规范化；本地哈希 / 大小取自 ``book_files`` 指纹记录，
    不在此回扫文件系统重算。
    """
    items: list[LocalItem] = []
    with db.session() as s:
        stmt = (
            select(BookFileRow, BookRow)
            .join(BookRow, BookFileRow.book_id == BookRow.book_id)
        )
        rows = s.execute(stmt).all()
    for file_row, book_row in rows:
        items.append(LocalItem(
            book_id=file_row.book_id,
            file_id=file_row.file_id,
            normalized_path=base.normalize_object_key(file_row.source_path),
            title=book_row.title,
            author=book_row.author,
            sha256=(file_row.sha256 or None) or None,
            size=file_row.size or None,
            source_path=file_row.source_path,
        ))
    return items


class ReconcileEngine:
    """本地 ↔ 远端只读对账编排器。

    Parameters
    ----------
    adapter:
        只读远端适配器（Cloudreve / S3 兼容）。
    gate:
        既有策略闸门（可选）；注入后发起远端读取前核验 ``CLOUD_READ``。
    registry:
        可信模式注册表（可选）；注入后从其快照取可信模式上下文。
    isolated_test:
        隔离测试显式豁免标记；生产形态未注入闸门 / 注册表时 fail-closed。
    """

    def __init__(
        self,
        adapter: Any,
        *,
        gate: Any = None,
        registry: Any = None,
        isolated_test: bool = False,
    ) -> None:
        self._adapter = adapter
        self._gate = gate
        self._registry = registry
        self._isolated_test = isolated_test

    # ---- 权限核验（复用既有闸门 / 注册表）----

    def _authorize(self, object_count: int) -> None:
        if self._registry is not None:
            snap = self._registry.snapshot()
            if not snap.is_available or normalize_mode(snap.mode) is None:
                raise errors.CloudAccessDeniedError(
                    "缺少可信模式上下文，拒绝发起云端只读对账"
                )
        if self._gate is not None:
            decision = self._gate.decide(
                action=Action.CLOUD_READ,
                category=Category.CLOUD,
                scope=Scope.ALL,
                object_count=object_count,
            )
            if not decision.allowed:
                raise errors.CloudAccessDeniedError(
                    f"云端只读未被准入: {decision.reason}",
                    status=None,
                )
        if self._gate is None and self._registry is None and not self._isolated_test:
            raise errors.CloudAccessDeniedError(
                "生产形态缺少可信模式来源，拒绝发起云端只读对账"
            )

    # ---- 远端清单拉取（分页全量）----

    def _fetch_remote(self, prefix: str) -> list[base.RemoteObject]:
        items: list[base.RemoteObject] = []
        cursor: Optional[str] = None
        while True:
            page = self._adapter.list_dir(prefix, cursor)
            items.extend(page.items)
            if not page.truncated or page.next_cursor is None:
                break
            cursor = page.next_cursor
        return items

    # ---- 对账主流程 ----

    def reconcile(
        self,
        local_items: Sequence[LocalItem],
        *,
        remote_prefix: str = "",
    ) -> ReconcileReport:
        """生成只读对账报告；不写本地库、不调远端写接口。"""
        local_list = list(local_items)
        self._authorize(len(local_list))

        try:
            remote_items = self._fetch_remote(remote_prefix)
        except errors.CloudError as exc:
            # 远端读取失败：整批标记结果不完整，不把失败记成远端缺失。
            failed_items = [
                ReconcileItem(
                    status=MatchStatus.REMOTE_READ_FAILED,
                    basis=f"远端读取失败，对账结果不完整: [{exc.kind}] {exc.message}",
                    local=loc,
                    detail={"error_kind": exc.kind, "error": exc.message},
                )
                for loc in local_list
            ]
            return self._report(failed_items, backend=self._backend_name(),
                                local_count=len(local_list), remote_count=0)

        items = self._compare(local_list, remote_items)
        return self._report(
            items, backend=self._backend_name(),
            local_count=len(local_list), remote_count=len(remote_items),
        )

    # ---- 逐项比对 ----

    def _compare(
        self,
        local_items: Sequence[LocalItem],
        remote_items: Sequence[base.RemoteObject],
    ) -> list[ReconcileItem]:
        remote_index: dict[str, list[base.RemoteObject]] = {}
        for rem in remote_items:
            remote_index.setdefault(rem.normalized_path, []).append(rem)

        items: list[ReconcileItem] = []
        matched_paths: set[str] = set()

        for loc in local_items:
            hits = remote_index.get(loc.normalized_path, [])
            if len(hits) > 1:
                status = MatchStatus.IDENTITY_CONFLICT
                basis = "同名多对象，远端身份无法唯一对齐到本地条目"
                remote = hits[0]
            elif len(hits) == 1:
                remote = hits[0]
                matched_paths.add(remote.normalized_path)
                status, basis = self._match_one(loc, remote)
            else:
                status = MatchStatus.REMOTE_MISSING
                basis = "本地存在，远端清单未命中同路径对象"
                remote = None
            items.append(ReconcileItem(
                status=status, basis=basis, local=loc, remote=remote,
                detail=self._detail(loc, remote),
            ))

        # 远端有、本地无：远端键未被任一本地条目命中。
        local_paths = {loc.normalized_path for loc in local_items}
        for rem in remote_items:
            if rem.normalized_path in local_paths:
                continue
            items.append(ReconcileItem(
                status=MatchStatus.LOCAL_MISSING,
                basis="远端存在，本地清单未命中同路径对象",
                local=None, remote=rem, detail=self._detail(None, rem),
            ))
        return items

    @staticmethod
    def _match_one(
        loc: LocalItem, rem: base.RemoteObject,
    ) -> tuple[MatchStatus, str]:
        local_sha = loc.sha256
        remote_has_sha = rem.has_sha256()
        if not local_sha or not remote_has_sha:
            missing: list[str] = []
            if not local_sha:
                missing.append("本地哈希")
            if not remote_has_sha:
                missing.append("远端可用哈希（ETag 非 SHA-256 或未提供）")
            return (
                MatchStatus.INCOMPLETE_METADATA,
                f"元数据不全无法判定身份: 缺 {', '.join(missing)}",
            )
        if local_sha.lower() != (rem.fingerprint or "").lower():
            return (
                MatchStatus.IDENTITY_MISMATCH,
                "路径相同但远端指纹与本地 SHA-256 不一致",
            )
        if loc.size is not None and rem.size is not None and loc.size != rem.size:
            return (
                MatchStatus.IDENTITY_MISMATCH,
                "指纹一致但大小不一致，身份存疑",
            )
        return MatchStatus.MATCHED, "路径、指纹与大小一致，身份匹配"

    @staticmethod
    def _detail(loc: Optional[LocalItem], rem: Optional[base.RemoteObject]) -> dict[str, Any]:
        detail: dict[str, Any] = {}
        if loc is not None:
            detail["local_sha256"] = loc.sha256
            detail["local_size"] = loc.size
            detail["local_path"] = loc.normalized_path
        if rem is not None:
            detail["remote_sha256"] = rem.fingerprint if rem.has_sha256() else None
            detail["remote_etag"] = rem.etag
            detail["remote_size"] = rem.size
            detail["remote_modified"] = (
                rem.last_modified.isoformat() if rem.last_modified else None
            )
            detail["remote_confidence"] = rem.identity_confidence
        return detail

    # ---- 报告装配 ----

    def _report(
        self,
        items: Sequence[ReconcileItem],
        *,
        backend: str,
        local_count: int,
        remote_count: int,
    ) -> ReconcileReport:
        summary: dict[str, int] = {status.value: 0 for status in MatchStatus}
        for item in items:
            summary[item.status.value] += 1
        incomplete = summary[MatchStatus.REMOTE_READ_FAILED.value] > 0
        return ReconcileReport(
            items=list(items),
            summary=summary,
            incomplete=incomplete,
            backend=backend,
            generated_at=datetime.now(timezone.utc),
            local_count=local_count,
            remote_count=remote_count,
        )

    def _backend_name(self) -> str:
        return getattr(self._adapter, "backend", "unknown")
