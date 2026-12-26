"""A26-R3：历史标题标签受控回填 / 撤销编排服务。

本层在既有生产只读候选服务（:class:`TagRecoveryService`）与统一安全骨架之上，
把“人工选择的标签”受控写入**简介首行**，原简介正文逐字节保留；只改 ``summary``
一个字段，不触碰 ``title / author / tags / original_name`` 及其他无关字段。

复用既有安全骨架（不另造平行写回体系）：

- :class:`ProtectedOperationEntry`：授权核验、审计意图持久化、模式 / 版本栅栏、
  批次上下文与许可分发；
- :class:`MetadataGateway`：隔离库事务内写入、乐观并发快照核验、字段白名单兜底、
  before / after 快照留痕与撤销冲突检测；
- :class:`MetadataOpRecord`：前后快照、可撤销标记、撤销动作本身留痕；
- :class:`LibraryWriter`：通用撤销、记录查询与兼容许可签发；
- :func:`build_preview_summary`：标签置首行、原简介逐字节保留（不 ``strip``）。

本层**刻意不走** :meth:`LibraryWriter._normalize_draft` 的通用简介校验路径——
该路径会对简介做 ``strip``，会剥掉原简介首尾空白、破坏“逐字节保留”要求；因此
回填变更只由本层用纯函数拼装后，以 ``changes={"summary": ...}`` 交入口分发，
编排层不持有数据库会话做写操作。

R3-R1 快照强制绑定：单本回填必须携带用户实际确认过的那次预览快照
（:class:`RecoverySnapshot`，含预览时原简介、更新时间与当时允许候选集合）。
缺任一快照、快照为空或格式无效即 fail-closed 拒绝；编排层不得用当前库内容反推
冒充预览快照，也不得重新预览后把新的当前状态当作此前确认过的预览。

安全边界：本服务仅在隔离 SQLite / 虚构资料上验证完整回填、冲突拒绝、失败隔离与
撤销流程；生产环境是否开放写入须另行授权。本模块不连接正式库 / 正式资料目录 /
云端，不执行真实资料回填或真实撤销。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Sequence

from ..db.database import Database
from ..security.entry_point import ProtectedOperationEntry
from ..security.grant_binding import AuthorizationBinding
from ..security.permit import OperationKind
from ..security.result import ExecutionResult
from .models import (
    OP_TAG_RECOVERY,
    TAG_PREVIEW_ERROR,
    TAG_PREVIEW_NOT_FOUND,
    TAG_PREVIEW_OK,
    RecoverySnapshot,
)
from .orm import BookRow
from .tag_recovery_service import TagRecoveryService, build_preview_summary
from .writer import LibraryWriter


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _head_tags(summary: str) -> list[str]:
    """解析简介首行已有的顿号分隔标签（只读，用于重复执行去重判定）。"""
    if not summary:
        return []
    head = summary.split("\n", 1)[0]
    return [t.strip() for t in head.split("、") if t and t.strip()]


class TagRecoveryWriter:
    """标签恢复受控回填 / 撤销编排服务。

    参数:
        db: 隔离数据库实例。
        recovery: 只读候选 / 版本归属预览服务（写入前二次核对的只读来源）。
        entry: 统一受保护操作入口；缺省时底层 writer 尝试自装配。
        writer: 可复用的通用编排服务（撤销 / 记录查询 / 兼容许可签发）；
            缺省时按同一 ``db / entry`` 构造。
        grant_service: 持久化授权服务槽位，透传给底层 writer。
    """

    def __init__(
        self,
        db: Database,
        recovery: TagRecoveryService,
        entry: ProtectedOperationEntry | None = None,
        writer: LibraryWriter | None = None,
        grant_service: Any = None,
    ) -> None:
        self._db = db
        self._recovery = recovery
        self._entry = entry
        self._writer = writer or LibraryWriter(db, entry, grant_service)
        if entry is None:
            self._entry = self._writer._entry

    # ---- 只读准备（供调用方取得预览与并发快照）----

    def prepare(self, book_id: str) -> Any:
        """返回当前只读预览（原简介、允许候选、版本归属），不做任何写入。"""
        return self._recovery.preview_for_book(book_id)

    def capture(self, preview: Any) -> RecoverySnapshot | None:
        """从只读预览构造稳定快照：原简介、更新时间、当时允许候选集合。

        快照的全部字段（``book_id`` / ``original_summary`` / ``updated_at`` /
        ``allowed_tags``）都来自**同一份**预览对象，本方法不再查询数据库补填
        更新时间，也不用当前时间或调用时的库时间冒充预览时间。预览状态非成功、
        资料 ID 无效或预览缺少更新时间时，返回 ``None``，不生成可用于回填的有效快照。

        回填前调用方应先 :meth:`prepare` 取得预览，再用本方法生成快照，随
        :meth:`apply_recovery` 一并传入；快照内容来自本次确认时的只读结果，
        回填比对不以重读后的当前库内容覆盖。
        """
        if preview is None or preview.status != TAG_PREVIEW_OK:
            return None
        if not preview.book_id:
            return None
        if not preview.updated_at:
            return None
        return RecoverySnapshot(
            book_id=preview.book_id,
            original_summary=preview.original_summary,
            updated_at=preview.updated_at,
            allowed_tags=tuple(preview.preview_tags),
        )

    # ---- 单本受控回填 ----

    def apply_recovery(
        self,
        book_id: str,
        selected_tags: Sequence[str],
        *,
        snapshot: RecoverySnapshot | None = None,
        task_id: str | None = None,
        binding: AuthorizationBinding | None = None,
        batch_ctx: Any = None,
    ) -> ExecutionResult:
        """把人工确认的标签受控写入简介首行。

        回填必须携带已确认预览快照 ``snapshot``（R3-R1 fail-closed）：
        缺快照、快照缺原简介 / 更新时间、快照为空或格式无效，一律拒绝回填，
        不得回退用当前数据库内容作为预览快照。

        写入前二次核对（任一不满足即拒绝该本，不自动覆盖）：

        - ``book_id`` 关联仍有效、可重新生成只读预览；
        - 当前简介与快照记录的预览时原简介完全一致；
        - 当前 ``updated_at`` 与快照记录的预览时更新时间一致；
        - 当前文件版本归属仍符合预览结果（允许标签来自 ``preview_tags``，即
          ``current`` 且非歧义）；
        - 确认标签仍属允许回填候选，历史版 / 待核实 / 歧义候选一律拒绝；
        - 事务内乐观并发快照核验保留（网关层，``snapshot.updated_at`` 透传）。

        空变更（无允许标签 / 标签已存在 / 与现状一致）不写库、不留操作记录。
        """
        operation = OperationKind.METADATA_WRITE.value
        entry = self._entry
        if entry is None:
            return ExecutionResult.denied(operation, book_id, "安全执行入口未装配")

        # 0. 快照强制绑定：缺快照 / 快照要素不全或无效，fail-closed 拒绝。
        snap_check = self._check_snapshot(snapshot, book_id)
        if snap_check is not None:
            return snap_check

        # 1. 重新只读核对：版本归属、允许候选、原简介来源。
        preview = self._recovery.preview_for_book(book_id)
        if preview.status == TAG_PREVIEW_NOT_FOUND:
            return ExecutionResult.denied(operation, book_id, "资料不存在")
        if preview.status == TAG_PREVIEW_ERROR:
            return ExecutionResult.denied(operation, book_id, f"预览异常：{preview.error}")

        with self._db.session() as s:
            row = s.get(BookRow, book_id)
            if row is None:
                return ExecutionResult.denied(operation, book_id, "资料不存在")
            current_summary = row.summary or ""
            current_snapshot = _iso(row.updated_at)

        # 4. 允许标签：实时重读集合（current 且非歧义）与用户确认快照集合交叉。
        allowed = list(preview.preview_tags)
        allowed_set = set(allowed)
        snapshot_allowed = set(snapshot.allowed_tags)

        selected = [t.strip() for t in (selected_tags or []) if t and t.strip()]
        rejected = [t for t in selected if t not in allowed_set or t not in snapshot_allowed]
        if rejected:
            return ExecutionResult.denied(
                operation, book_id,
                "候选不允许回填（历史版 / 待核实 / 歧义或非当前版，或不在已确认预览集合内）："
                + "、".join(rejected),
            )

        chosen = [t for t in allowed if t in set(selected)]

        # 5. 空变更：无有效标签，不写库、不留痕。
        if not chosen:
            return self._denied_or_empty_success(
                operation, book_id, binding,
                "没有可回填的允许标签",
            )

        # 6. 重复执行去重：所选标签已在简介首行，不重复堆叠标签行。
        #    该短路不产生任何变更，先于快照冲突比对，避免幂等重提被误判为冲突；
        #    非法标签已在上一步被拒，不会借此放行。
        if set(chosen) <= set(_head_tags(current_summary)):
            return ExecutionResult.success(
                operation, book_id,
                payload={"book_id": book_id, "changed": False, "fields": ["summary"],
                          "reason": "标签已存在，无需重复添加", "tags": chosen},
            )

        # 7. 原简介快照冲突：当前简介与预览时原简介不一致（预览后被改动）。
        if current_summary != snapshot.original_summary:
            return ExecutionResult.denied(
                operation, book_id,
                "原简介与预览时不一致，拒绝覆盖；请重新预览后再确认",
            )

        # 8. 更新时间快照冲突：当前 updated_at 与预览时快照不一致。
        if current_snapshot != snapshot.updated_at:
            return ExecutionResult.denied(
                operation, book_id,
                "记录已被其他操作修改，乐观并发核验未通过，请重新预览",
            )

        # 7. 拼装新简介：标签置首行，原简介逐字节保留（不 strip）。
        new_summary = build_preview_summary(current_summary, chosen)
        if new_summary == current_summary:
            return ExecutionResult.success(
                operation, book_id,
                payload={"book_id": book_id, "changed": False, "fields": ["summary"],
                          "reason": "与当前内容一致", "tags": chosen},
            )

        # 8. 经统一入口分发；changes 仅含 summary，身份 / 其他字段不进入变更。
        permit = self._writer._compatible_permit(
            binding, OperationKind.METADATA_WRITE, book_id, book_id, "metadata",
            task_id=task_id,
        )
        payload: dict[str, Any] = {
            "action": "update",
            "book_id": book_id,
            "changes": {"summary": new_summary},
            "expected_updated_at": snapshot.updated_at,
            "op_id": uuid.uuid4().hex,
            "op_type": OP_TAG_RECOVERY,
            "task_id": task_id,
        }
        if batch_ctx is not None:
            result = entry.execute_in_batch(
                batch_ctx, OperationKind.METADATA_WRITE, book_id, payload,
                subject=book_id,
            )
        else:
            result = entry.execute(
                permit, OperationKind.METADATA_WRITE, book_id, payload,
                subject=book_id, binding=binding,
            )
        return result

    # ---- 批量受控回填（逐本独立结果，不自动重试）----

    def apply_batch(
        self,
        choices: dict[str, Sequence[str]],
        *,
        scope: dict[str, RecoverySnapshot] | None = None,
        task_id: str | None = None,
        binding: AuthorizationBinding | None = None,
    ) -> list[dict[str, Any]]:
        """逐本回填；每本独立记录成功 / 跳过 / 冲突 / 拒绝 / 失败，单本失败不伪装整批成功。

        ``scope`` 为已确认预览的条目白名单，键为 book_id、值为该本的
        :class:`RecoverySnapshot`（绑定预览时原简介、更新时间与当时允许候选集合）；
        缺失或为空时整批拒绝（与通用批次闸门口径一致）。批量失败不自动重试，
        避免重复写入。不能只验证 book_id 在 scope 中：实际写入内容须与用户确认的
        预览快照一致，要素不全的条目在单本核对环节被拒绝。
        """
        results: list[dict[str, Any]] = []
        book_ids = list(choices.keys())
        scope_missing = scope is None or not scope
        binding_missing = binding is None and not self._legacy_allowed()

        batch_ctx: Any = None
        batch_denied: ExecutionResult | None = None
        if binding is not None and not scope_missing and self._entry is not None:
            batch_ctx, batch_denied = self._entry.begin_batch(
                OperationKind.METADATA_WRITE, binding,
            )

        for book_id in book_ids:
            if scope_missing:
                results.append(self._batch_result(
                    book_id, False, "denied",
                    "批量写回缺少已确认预览范围白名单，拒绝写入",
                ))
                continue
            if binding_missing:
                reason = "生产形态缺少持久化授权绑定：批量回填须经持久化授权核验"
                self._entry._record_permission_denied(
                    OperationKind.METADATA_WRITE, book_id, None, None, reason,
                )
                results.append(self._batch_result(book_id, False, "denied", reason))
                continue
            if batch_denied is not None:
                results.append(self._batch_result(
                    book_id, False, "denied", f"整批授权拒绝: {batch_denied.reason}",
                ))
                continue

            snapshot = scope.get(book_id)
            if snapshot is None:
                results.append(self._batch_result(
                    book_id, False, "denied",
                    "对象不在已确认预览的有效范围内，拒绝写入",
                ))
                continue

            res = self.apply_recovery(
                book_id, choices[book_id],
                snapshot=snapshot, task_id=task_id,
                binding=binding, batch_ctx=batch_ctx,
            )
            results.append({
                "book_id": book_id,
                "ok": res.ok,
                "outcome": res.outcome.value,
                "reason": res.reason,
                "changed": bool(res.payload and res.payload.get("changed")),
            })
        return results

    # ---- 撤销（复用通用受控撤销；冲突检测在网关）----

    def undo(
        self, op_id: str, *,
        task_id: str | None = None,
        binding: AuthorizationBinding | None = None,
    ) -> ExecutionResult:
        """撤销本次标签回填：仅恢复本次操作修改的简介；写入后又被改则拒绝覆盖。"""
        return self._writer.undo(op_id, task_id=task_id, binding=binding)

    def get_record(self, op_id: str) -> Any:
        return self._writer.get_record(op_id)

    def list_records(self, book_id: str | None = None) -> list[Any]:
        return self._writer.list_records(book_id)

    # ---- 内部辅助 ----

    @staticmethod
    def _check_snapshot(
        snapshot: RecoverySnapshot | None, book_id: str,
    ) -> ExecutionResult | None:
        """校验快照要素齐全且格式有效；通过返回 ``None``，否则返回拒绝结果。"""
        operation = OperationKind.METADATA_WRITE.value
        if snapshot is None:
            return ExecutionResult.denied(
                operation, book_id,
                "缺少已确认预览快照：回填必须绑定用户实际确认过的那次预览",
            )
        if snapshot.book_id != book_id:
            return ExecutionResult.denied(
                operation, book_id, "快照所属资料与目标 book_id 不一致",
            )
        if snapshot.original_summary is None:
            return ExecutionResult.denied(
                operation, book_id,
                "快照缺少预览时原简介；请重新预览后再确认",
            )
        if not snapshot.updated_at:
            return ExecutionResult.denied(
                operation, book_id,
                "快照缺少预览时更新时间；请重新预览后再确认",
            )
        try:
            datetime.fromisoformat(snapshot.updated_at)
        except (TypeError, ValueError):
            return ExecutionResult.denied(
                operation, book_id, "快照更新时间格式无效；请重新预览后再确认",
            )
        return None

    def _legacy_allowed(self) -> bool:
        return bool(getattr(self._entry, "legacy_chain_allowed", False))

    def _denied_or_empty_success(
        self, operation: str, book_id: str,
        binding: AuthorizationBinding | None, reason: str,
    ) -> ExecutionResult:
        """空变更的生产形态授权闸门：缺持久化绑定先核验，未过则拒绝。"""
        if not self._legacy_allowed():
            if binding is None:
                denied_reason = "生产形态缺少持久化授权绑定：空变更须先完成授权只读核验"
                self._entry._record_permission_denied(
                    OperationKind.METADATA_WRITE, book_id, None, None, denied_reason,
                )
                return ExecutionResult.denied(operation, book_id, denied_reason)
            denied = self._entry.verify_grant_only(OperationKind.METADATA_WRITE, binding)
            if denied is not None:
                return denied
        return ExecutionResult.success(
            operation, book_id,
            payload={"book_id": book_id, "changed": False, "fields": [], "reason": reason},
        )

    @staticmethod
    def _batch_result(
        book_id: str, ok: bool, outcome: str, reason: str,
    ) -> dict[str, Any]:
        return {"book_id": book_id, "ok": ok, "outcome": outcome,
                "reason": reason, "changed": False}
