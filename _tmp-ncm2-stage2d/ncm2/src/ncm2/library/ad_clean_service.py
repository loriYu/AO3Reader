"""C2-C5 广告扫描诊断 → 差异预览 → 人工确认清洗 → 保护恢复 受控编排服务。

本层在既有只读诊断层（:class:`rules.service.RuleDiagnosisService`）、受控写回骨架
（:class:`library.writer.LibraryWriter` / 统一执行入口 / 元数据网关 / 审计）之上，
贯通 NCM1 ``modules/body_clean.py`` 的真实业务闭环：

- **C2 扫描 / 诊断**：对已入库资料逐本跑当前有效规则的只读诊断，记录命中规则、位置、
  片段与简介诊断；扫描阶段**只读**，不修改原文与数据库正文；新规则立即参与后续扫描，
  但规则变更本身不自动改写任何历史资料。
- **C3 差异预览**：留痕的原始摘要、清洗候选、命中片段与规则供预览对照；诊断命中不等于
  已经清洗。
- **C4 人工确认清洗**：用户明确确认后才受控写回；未确认 / 取消 / 授权或审计不可用时
  不写入；简介经元数据受控网关写回，正文经统一执行入口原子替换；写回逐本独立结果，
  单本失败不伪装整批成功。
- **C5 保护恢复**：写回前先把原件复制到隔离备份目录并核验大小 / SHA-256 与正本一致；
  写回 / 留痕失败按备份还原并复核；备份引用、原件 / 清洗后指纹、裁决与操作者留痕可追溯。

安全边界：本服务只在隔离 SQLite / 虚构资料上验证完整闭环；生产环境是否开放写入须另行
授权。本模块不连接正式库、正式资料目录或真实云端，不上传 / 下载 / 删除 / 对账既有对象。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from sqlalchemy import select

from ..core.hash_service import HashService
from ..db.database import Database
from ..rules import ad_diagnosis
from ..rules.service import RuleDiagnosisService
from ..security.entry_point import ProtectedOperationEntry
from ..security.grant_binding import AuthorizationBinding
from ..security.permit import OperationKind
from ..security.result import ExecutionResult
from . import orm
from .models import OP_AD_CLEAN
from .orm import AdScanRow, BookFileRow, BookRow, BookVersionRow
from .writer import LibraryWriter

#: 清洗后残留比例护栏（对齐 NCM1 ``body_clean.MIN_REMAIN_RATIO``）：长文本清洗后不足
#: 原文 60% 视为疑似误杀，拒绝写回。
MIN_REMAIN_RATIO = 0.6
#: 短文本豁免护栏阈值（对齐 NCM1 ``body_clean.SHORT_TEXT_LIMIT``）。
SHORT_TEXT_LIMIT = 2000

_OP = OperationKind.METADATA_WRITE.value


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _json_load(value: str, default: Any) -> Any:
    try:
        return json.loads(value) if value else default
    except (TypeError, ValueError):
        return default


class AdCleanService:
    """广告清洗闭环编排服务。

    参数:
        db: 隔离数据库实例。
        diagnosis_service: 只读规则诊断编排（注入持久化规则词库）。
        writer: 通用元数据受控写回编排（复用撤销 / 记录 / 许可签发）。
        entry: 统一受保护操作入口；缺省时复用 writer 内装配。
        paths: 隔离路径集合（备份目录落在 archive 隔离目录下）。
        hash_service: 指纹计算服务；缺省内建实例。
        grant_service: 持久化授权服务槽位（透传 writer）。
    """

    def __init__(
        self,
        db: Database,
        *,
        diagnosis_service: RuleDiagnosisService,
        writer: LibraryWriter,
        entry: ProtectedOperationEntry | None = None,
        paths: Any = None,
        hash_service: HashService | None = None,
        grant_service: Any = None,
    ) -> None:
        self._db = db
        self._diagnosis = diagnosis_service
        self._writer = writer
        self._entry = entry if entry is not None else getattr(writer, "_entry", None)
        self._paths = paths
        self._hash = hash_service or HashService()
        self._grant = grant_service

    # ------------------------------------------------------------------ 只读查询

    def _latest_file(self, s: Any, book_id: str) -> BookFileRow | None:
        return s.scalars(
            select(BookFileRow)
            .where(BookFileRow.book_id == book_id)
            .order_by(BookFileRow.created_at.desc(), BookFileRow.file_id.desc())
        ).first()

    def _latest_version(self, s: Any, book_id: str) -> BookVersionRow | None:
        return s.scalars(
            select(BookVersionRow)
            .where(BookVersionRow.book_id == book_id)
            .order_by(BookVersionRow.created_at.desc(), BookVersionRow.version_id.desc())
        ).first()

    @staticmethod
    def _row_to_view(row: AdScanRow) -> dict[str, Any]:
        return {
            "scan_id": row.scan_id,
            "book_id": row.book_id,
            "file_id": row.file_id,
            "source_path": row.source_path,
            "rule_set_version": row.rule_set_version,
            "rule_digest": row.rule_digest,
            "status": row.status,
            "body_issues": _json_load(row.body_issues_json, []),
            "summary_diagnosis": _json_load(row.summary_diagnosis_json, {}),
            "original_summary": row.original_summary,
            "cleaned_summary": row.cleaned_summary,
            "summary_changed": bool(row.summary_changed),
            "original_sha256": row.original_sha256,
            "original_size": row.original_size,
            "cleaned_sha256": row.cleaned_sha256,
            "cleaned_size": row.cleaned_size,
            "removed_lines": row.removed_lines,
            "spans": row.spans,
            "dropped": _json_load(row.dropped_json, []),
            "decisions": _json_load(row.decision_json, {}),
            "backup_path": row.backup_path,
            "note": row.note,
            "actor": row.actor,
            "scanned_at": row.scanned_at.isoformat() if row.scanned_at else "",
            "written_at": row.written_at.isoformat() if row.written_at else "",
        }

    def list_scans(self, status: str | None = None) -> list[dict[str, Any]]:
        stmt = select(AdScanRow).order_by(
            AdScanRow.scanned_at.desc(), AdScanRow.scan_id.desc(),
        )
        if status:
            stmt = stmt.where(AdScanRow.status == status)
        with self._db.session() as s:
            rows = list(s.scalars(stmt).all())
        return [self._row_to_view(r) for r in rows]

    def get_scan(self, scan_id: str) -> dict[str, Any] | None:
        with self._db.session() as s:
            row = s.get(AdScanRow, scan_id)
            return self._row_to_view(row) if row is not None else None

    # ------------------------------------------------------------------ C2 扫描

    def scan_books(self, book_ids: Sequence[str] | None = None) -> list[dict[str, Any]]:
        """对指定（或全部）已入库资料跑只读诊断并落留痕。

        不传 ``book_ids`` 时扫描库内全部资料；扫描只读，不写正文 / 简介 / 文件。
        返回每本的扫描结果视图；资料缺失 / 读取解码失败同样留痕为失败诊断，不抛给 UI。
        """
        with self._db.session() as s:
            if book_ids:
                rows = list(s.scalars(
                    select(BookRow)
                    .where(BookRow.book_id.in_(list(book_ids)))
                ).all())
            else:
                rows = list(s.scalars(select(BookRow)).all())
            book_map = {r.book_id: r for r in rows}
            file_map: dict[str, BookFileRow] = {}
            for book_id in book_map:
                f = self._latest_file(s, book_id)
                if f is not None:
                    file_map[book_id] = f

        results: list[dict[str, Any]] = []
        for book_id, book_row in book_map.items():
            file_row = file_map.get(book_id)
            results.append(self._scan_one(book_row, file_row))
        return results

    def _read_current_bytes(self, source_path: str) -> tuple[bytes, str]:
        """经统一入口只读读取源字节；入口未装配时退回隔离夹具只读打开。"""
        if self._entry is not None:
            permit = self._entry.issue_permit(
                operation=OperationKind.READ_ONLY_QUERY, subject=source_path,
                target=source_path, scope="library",
            ) if getattr(self._entry, "legacy_chain_allowed", False) else None
            result = self._entry.execute(
                permit, OperationKind.READ_ONLY_QUERY, source_path, subject=source_path,
            )
            if not result.ok:
                raise DiagnosisScanError(f"读取失败: {result.reason}")
            data = result.payload
            if not isinstance(data, bytes):
                raise DiagnosisScanError("读取结果类型异常")
            return data, source_path
        path = Path(source_path)
        try:
            return path.read_bytes(), str(path)
        except OSError as exc:
            raise DiagnosisScanError(f"读取失败: {exc}") from exc

    def _scan_one(self, book_row: BookRow, file_row: BookFileRow | None) -> dict[str, Any]:
        book_id = book_row.book_id
        if file_row is None or not file_row.source_path:
            return self._record_failed(book_id, "", "资料无来源文件记录")

        source_path = file_row.source_path
        try:
            data, resolved = self._read_current_bytes(source_path)
        except DiagnosisScanError as exc:
            return self._record_failed(book_id, source_path, str(exc))

        sha = self._hash.hash_bytes(data)
        size = len(data)
        try:
            from .ingest.encoding import decode_bytes, EncodingError
            decoded = decode_bytes(data)
            body = decoded.text
        except (EncodingError, UnicodeDecodeError) as exc:
            return self._record_failed(book_id, source_path, f"解码失败: {exc}")

        diagnosis = self._diagnosis.diagnose_text(
            body, source_name=Path(resolved).name,
            existing_summary=book_row.summary or "",
            existing_tags=book_row.tags or "",
            existing_platform=book_row.source_platform or "",
        )
        summary_diag = diagnosis.get("summary_diagnosis", {}) or {}
        body_issues = diagnosis.get("body_issues", []) or []
        cleaned_summary = str(summary_diag.get("cleaned_suggestion", "") or "")
        summary_changed = bool(summary_diag.get("changed", False)) and bool(cleaned_summary)

        # 正文清洗候选只在预览时按当前字节计算；扫描留痕只记录命中与统计，不落候选正文。
        cleaned_body, removed, spans, dropped = ad_diagnosis.clean_body_by_diagnosis(
            body,
            extra_ad_keywords=self._extra_keywords(),
            extra_ad_patterns=self._extra_patterns(),
        )

        scan_id = uuid.uuid4().hex
        with self._db.session() as s:
            # 同一本资料用新扫描替换旧的可待确认 / 已拒绝留痕；已写回 / 失败记录保留追溯。
            for old in s.scalars(
                select(AdScanRow)
                .where(AdScanRow.book_id == book_id)
            ).all():
                if old.status in (orm.AD_SCAN_PREVIEWED, orm.AD_SCAN_REJECTED):
                    s.delete(old)
            row = AdScanRow(
                scan_id=scan_id, book_id=book_id, file_id=file_row.file_id,
                source_path=source_path,
                rule_set_version=diagnosis.get("rule_set_version", ""),
                rule_digest=diagnosis.get("rule_digest", ""),
                status=orm.AD_SCAN_PREVIEWED,
                body_issues_json=_json_dump(body_issues),
                summary_diagnosis_json=_json_dump(summary_diag),
                original_summary=book_row.summary or "",
                cleaned_summary=cleaned_summary,
                summary_changed=summary_changed,
                original_sha256=sha, original_size=size,
                removed_lines=removed, spans=spans,
                dropped_json=_json_dump(dropped),
                decision_json="{}",
            )
            s.add(row)
        return self.get_scan(scan_id) or {}

    def _record_failed(self, book_id: str, source_path: str, reason: str) -> dict[str, Any]:
        scan_id = uuid.uuid4().hex
        with self._db.session() as s:
            row = AdScanRow(
                scan_id=scan_id, book_id=book_id, file_id="", source_path=source_path,
                status=orm.AD_SCAN_FAILED, note=reason,
            )
            s.add(row)
        return self.get_scan(scan_id) or {}

    # ------------------------------------------------------------------ C3 预览

    def preview(self, scan_id: str) -> dict[str, Any] | None:
        """只读返回预览对照：当前正文按当前规则重算清洗候选，附留痕命中与简介建议。"""
        scan = self.get_scan(scan_id)
        if scan is None:
            return None
        try:
            data, _ = self._read_current_bytes(scan["source_path"])
            from .ingest.encoding import decode_bytes
            decoded = decode_bytes(data)
            cleaned_body, removed, spans, dropped = ad_diagnosis.clean_body_by_diagnosis(
                decoded.text,
                extra_ad_keywords=self._extra_keywords(),
                extra_ad_patterns=self._extra_patterns(),
            )
            scan["preview_body_original"] = decoded.text
            scan["preview_body_cleaned"] = cleaned_body
            scan["preview_changed"] = bool(removed or spans) or scan["summary_changed"]
        except DiagnosisScanError as exc:
            scan["preview_error"] = str(exc)
            scan["preview_changed"] = False
        return scan

    # ------------------------------------------------------------------ 取消

    def cancel(self, scan_id: str, actor: str = "") -> ExecutionResult:
        """取消 / 拒绝本次清洗：不写入任何清洗结果，留痕转 rejected。"""
        with self._db.session() as s:
            row = s.get(AdScanRow, scan_id)
            if row is None:
                return ExecutionResult.denied(_OP, scan_id, "扫描记录不存在")
            if row.status == orm.AD_SCAN_WRITTEN:
                return ExecutionResult.denied(_OP, scan_id, "已写回的记录不可取消；如需还原请走恢复")
            if row.status in (orm.AD_SCAN_REJECTED,):
                return ExecutionResult.success(_OP, scan_id, payload={"changed": False, "reason": "已拒绝"})
            row.status = orm.AD_SCAN_REJECTED
            row.note = "用户取消 / 拒绝清洗"
            row.actor = actor or row.actor
            row.confirmed_at = _now()
        return ExecutionResult.success(_OP, scan_id, payload={"changed": True, "status": orm.AD_SCAN_REJECTED})

    # ------------------------------------------------------------------ C4 确认写回

    def confirm(
        self,
        scan_id: str,
        *,
        decisions: dict[int, str] | None = None,
        actor: str = "",
        binding: AuthorizationBinding | None = None,
        task_id: str | None = None,
        batch_ctx: Any = None,
    ) -> ExecutionResult:
        """人工确认后受控清洗单本；未确认 / 身份冲突 / 护栏拒绝 / 失败均不伪报成功。"""
        operation = OperationKind.WRITE.value
        with self._db.session() as s:
            row = s.get(AdScanRow, scan_id)
            if row is None:
                return ExecutionResult.denied(operation, scan_id, "扫描记录不存在")
            if row.status == orm.AD_SCAN_WRITTEN:
                return ExecutionResult.success(
                    operation, scan_id, payload={"changed": False, "reason": "已清洗，幂等跳过"},
                )
            if row.status not in (orm.AD_SCAN_PREVIEWED, orm.AD_SCAN_REJECTED):
                return ExecutionResult.denied(operation, scan_id, f"当前状态不可确认: {row.status}")
            book_id = row.book_id
            file_row = self._latest_file(s, book_id)
            book_row = s.get(BookRow, book_id)
            if book_row is None:
                return ExecutionResult.denied(operation, book_id, "资料不存在")
            if file_row is None or not file_row.source_path:
                return ExecutionResult.denied(operation, book_id, "资料无来源文件记录")
            # 身份并发核验：当前文件指纹必须与扫描时一致，避免覆盖预览后被替换的文件。
            if row.original_sha256 and file_row.sha256 != row.original_sha256:
                return ExecutionResult.denied(
                    operation, book_id, "文件自扫描后已变更，请重新扫描后再确认",
                )

        decisions = dict(decisions or {})
        # 读取当前字节并解码（二次复核路径与身份）。
        try:
            data, resolved = self._read_current_bytes(file_row.source_path)
        except DiagnosisScanError as exc:
            return ExecutionResult.failed(operation, book_id, str(exc))
        # 盘上字节指纹二次核对：与扫描时原件不一致即拒绝（库内指纹可能滞后于盘上变更）。
        current_sha = self._hash.hash_bytes(data)
        if row.original_sha256 and current_sha != row.original_sha256:
            return ExecutionResult.denied(
                operation, book_id, "文件自扫描后已变更，请重新扫描后再确认",
            )
        try:
            from .ingest.encoding import decode_bytes, EncodingError
            decoded = decode_bytes(data)
            body, encoding = decoded.text, decoded.encoding
        except (EncodingError, UnicodeDecodeError) as exc:
            return ExecutionResult.failed(operation, book_id, f"解码失败: {exc}")
        if encoding.lower().startswith("utf-16"):
            return ExecutionResult.denied(operation, book_id, "UTF-16 编码保守跳过，未写回")

        cleaned_body, removed, spans, dropped = ad_diagnosis.clean_body_by_diagnosis(
            body, decisions=decisions,
            extra_ad_keywords=self._extra_keywords(),
            extra_ad_patterns=self._extra_patterns(),
        )

        # 误杀护栏：长文本清洗后不足 60% 拒绝写回。
        if len(body) > SHORT_TEXT_LIMIT and len(cleaned_body) < len(body) * MIN_REMAIN_RATIO:
            return ExecutionResult.denied(
                operation, book_id,
                f"清洗后 {len(cleaned_body)} 字不足原文 {len(body)} 字的 {MIN_REMAIN_RATIO:.0%}，疑似误杀，已跳过",
            )

        summary_changed = self._summary_differs(book_row.summary or "", row.cleaned_summary, row.summary_changed)
        if not (removed or spans) and not summary_changed:
            return ExecutionResult.success(
                operation, book_id, payload={"changed": False, "reason": "无需要清洗的内容"},
            )

        # 1) 写回前原件备份 + 备份可靠性核验。
        try:
            backup_path = self._write_backup(book_id, resolved, data)
        except DiagnosisScanError as exc:
            return ExecutionResult.failed(operation, book_id, f"备份失败，未写回正本: {exc}")

        # 2) 简介受控写回（经元数据网关 / 审计 / 乐观并发）；简介失败不动正文。
        if summary_changed:
            summary_result = self._writer.apply_edit(
                book_id, {"summary": row.cleaned_summary},
                op_type=OP_AD_CLEAN, task_id=task_id,
                expected_updated_at=self._iso(book_row.updated_at),
                binding=binding,
            )
            if not summary_result.ok:
                self._mark_failed(scan_id, f"简介写回失败: {summary_result.reason}")
                return summary_result

        # 3) 正文原子替换；写回失败按备份还原正本。
        body_written = False
        if removed or spans:
            out_enc = "utf-8" if encoding == "utf-8-sig" else encoding
            try:
                cleaned_bytes = cleaned_body.encode(out_enc, errors="replace")
            except (UnicodeEncodeError, LookupError) as exc:
                self._restore_from_backup(resolved, backup_path, data)
                self._mark_failed(scan_id, f"编码失败: {exc}")
                return ExecutionResult.failed(operation, book_id, f"编码失败，已还原: {exc}")
            if len(cleaned_bytes) <= 0:
                self._restore_from_backup(resolved, backup_path, data)
                self._mark_failed(scan_id, "清洗后正文为空，拒绝替换")
                return ExecutionResult.failed(operation, book_id, "清洗后正文为空，已还原")

            write_result = self._write_body(resolved, cleaned_bytes, binding=binding, task_id=task_id)
            if not write_result.ok:
                self._restore_from_backup(resolved, backup_path, data)
                self._mark_failed(scan_id, f"正文写回失败: {write_result.reason}")
                return write_result
            body_written = True
            # 回读核验。
            try:
                new_data, _ = self._read_current_bytes(resolved)
                new_sha = self._hash.hash_bytes(new_data)
                if new_sha != self._hash.hash_bytes(cleaned_bytes):
                    self._restore_from_backup(resolved, backup_path, data)
                    self._mark_failed(scan_id, "回读哈希与清洗后内容不一致，已还原")
                    return ExecutionResult.failed(operation, book_id, "回读核验不一致，已还原")
            except DiagnosisScanError as exc:
                self._restore_from_backup(resolved, backup_path, data)
                self._mark_failed(scan_id, f"回读失败: {exc}")
                return ExecutionResult.failed(operation, book_id, f"回读失败，已还原: {exc}")

        # 4) 指纹 / 状态留痕落库（同一事务刷新文件与版本指纹、body_cleaned 标记）。
        try:
            self._refresh_fingerprints(
                book_id, file_row.file_id, cleaned_body,
                cleaned_bytes=(cleaned_bytes if body_written else data),
            )
            self._mark_written(
                scan_id, actor=actor, decisions=decisions,
                backup_path=str(backup_path), backup_data=data,
                removed=removed, spans=spans, dropped=dropped,
                cleaned_body=cleaned_body if body_written else None,
            )
        except Exception as exc:  # noqa: BLE001 - 留痕失败：若正文已写则按备份还原，不得报成功。
            if body_written:
                self._restore_from_backup(resolved, backup_path, data)
            self._mark_failed(scan_id, f"留痕失败: {exc}")
            return ExecutionResult.uncertain(operation, book_id, f"留痕失败: {exc}")

        return ExecutionResult.success(
            operation, book_id,
            payload={"book_id": book_id, "changed": True, "body_written": body_written,
                      "summary_changed": summary_changed, "removed": removed, "spans": spans,
                      "scan_id": scan_id},
        )

    def confirm_batch(
        self,
        choices: dict[str, dict[str, str] | None],
        *,
        scope: set[str] | None = None,
        binding: AuthorizationBinding | None = None,
        task_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """逐本确认清洗；每本独立结果，可剔除个别对象，单本失败不拖垮整批。

        ``choices`` 键为 scan_id，值为该本裁决（可空走默认规则）。``scope`` 为已确认
        预览的 scan_id 白名单；缺失 / 为空整批拒绝，不写入任何条目。
        """
        results: list[dict[str, Any]] = []
        scope_missing = scope is None or not scope
        if scope_missing:
            return [
                {"scan_id": sid, "ok": False, "outcome": "denied",
                 "reason": "批量清洗缺少已确认预览范围白名单，拒绝写入"}
                for sid in choices
            ]
        for scan_id, decisions in choices.items():
            if scan_id not in scope:
                results.append({"scan_id": scan_id, "ok": False, "outcome": "denied",
                                "reason": "对象不在已确认预览范围内"})
                continue
            res = self.confirm(
                scan_id, decisions=decisions, binding=binding, task_id=task_id,
            )
            results.append({
                "scan_id": scan_id, "ok": res.ok, "outcome": res.outcome.value,
                "reason": res.reason,
                "changed": bool(res.payload and res.payload.get("changed")),
            })
        return results

    # ------------------------------------------------------------------ C5 恢复

    def restore(self, scan_id: str, actor: str = "",
                binding: AuthorizationBinding | None = None,
                task_id: str | None = None) -> ExecutionResult:
        """按备份原件还原正本，并复核指纹；备份缺失 / 核验不符拒绝覆盖。"""
        operation = OperationKind.WRITE.value
        with self._db.session() as s:
            row = s.get(AdScanRow, scan_id)
            if row is None:
                return ExecutionResult.denied(operation, scan_id, "扫描记录不存在")
            if not row.backup_path:
                return ExecutionResult.denied(operation, scan_id, "无备份记录，不可还原")
            book_id = row.book_id
            backup_path = Path(row.backup_path)

        try:
            backup_bytes = self._read_backup(backup_path)
        except DiagnosisScanError as exc:
            return ExecutionResult.failed(operation, book_id, f"备份读取失败: {exc}")
        if self._hash.hash_bytes(backup_bytes) != row.backup_sha256 or len(backup_bytes) != row.backup_size:
            return ExecutionResult.denied(operation, book_id, "备份与留痕指纹不符，拒绝还原")

        with self._db.session() as s:
            file_row = self._latest_file(s, book_id)
            if file_row is None:
                return ExecutionResult.denied(operation, book_id, "资料无来源文件记录")
            target = file_row.source_path

        write_result = self._write_body(target, backup_bytes, binding=binding, task_id=task_id)
        if not write_result.ok:
            return write_result
        self._refresh_fingerprints(book_id, file_row.file_id, None, cleaned_bytes=backup_bytes)
        with self._db.session() as s:
            row = s.get(AdScanRow, scan_id)
            row.status = orm.AD_SCAN_RESTORED
            row.restored_at = _now()
            row.actor = actor or row.actor
        return ExecutionResult.success(operation, book_id, payload={"restored": True, "scan_id": scan_id})

    # ------------------------------------------------------------------ 内部

    @staticmethod
    def _summary_differs(current: str, cleaned: str, suggested: bool) -> bool:
        if not suggested or not cleaned:
            return False
        return cleaned.strip() != (current or "").strip()

    def _extra_keywords(self) -> tuple[str, ...]:
        store = getattr(self._diagnosis, "_rule_store", None)
        if store is None:
            return ()
        ctx = store.diagnosis_target_contexts().get("body")
        return tuple(ctx.keywords) if ctx else ()

    def _extra_patterns(self) -> tuple:
        store = getattr(self._diagnosis, "_rule_store", None)
        if store is None:
            return ()
        ctx = store.diagnosis_target_contexts().get("body")
        return tuple(ctx.patterns) if ctx else ()

    @staticmethod
    def _iso(value: datetime | None) -> str | None:
        return value.isoformat() if value is not None else None

    def _backup_dir(self) -> Path:
        root = getattr(self._paths, "archive", None)
        base = Path(root) if root else Path.cwd() / "archive"
        stamp = _now().strftime("%Y%m%d-%H%M%S")
        return base / "ad_clean-backup" / stamp

    def _write_backup(self, book_id: str, source_path: str, data: bytes) -> Path:
        backup_dir = self._backup_dir()
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_path = backup_dir / f"{book_id}_{Path(source_path).name}"
        backup_sha = self._hash.hash_bytes(data)
        try:
            permit = self._entry.issue_permit(
                operation=OperationKind.WRITE, subject=book_id,
                target=str(backup_path), scope="archive",
            ) if getattr(self._entry, "legacy_chain_allowed", False) else None
            result = self._entry.execute(
                permit, OperationKind.WRITE, str(backup_path),
                payload={"data": data, "create_only": True}, subject=book_id,
            )
            if not result.ok:
                raise DiagnosisScanError(result.reason)
        except DiagnosisScanError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise DiagnosisScanError(f"备份写入失败: {exc}") from exc
        # 备份可靠性回读核验：大小 + SHA 必须与正本一致。
        try:
            back, _ = self._read_current_bytes(str(backup_path))
            if len(back) != len(data) or self._hash.hash_bytes(back) != backup_sha:
                backup_path.unlink(missing_ok=True)
                raise DiagnosisScanError("备份与正本校验不一致，未写回正本")
        except OSError as exc:
            raise DiagnosisScanError(f"备份回读失败: {exc}") from exc
        return backup_path

    def _write_body(self, target: str, data: bytes, *,
                    binding: AuthorizationBinding | None, task_id: str | None) -> ExecutionResult:
        operation = OperationKind.WRITE
        if self._entry is None:
            return ExecutionResult.failed(operation.value, target, "安全执行入口未装配")
        permit = self._compatible_permit(binding, operation, target, "library", task_id=task_id)
        return self._entry.execute(
            permit, operation, target, payload={"data": data},
            subject=target, binding=binding,
        )

    def _compatible_permit(self, binding, operation, target, scope, *, task_id=None):
        if binding is not None:
            return None
        if getattr(self._entry, "legacy_chain_allowed", False):
            return self._entry.issue_permit(
                operation=operation, subject=target, target=target,
                scope=scope, task_id=task_id,
            )
        return None

    def _read_backup(self, backup_path: Path) -> bytes:
        try:
            return backup_path.read_bytes()
        except OSError as exc:
            raise DiagnosisScanError(f"备份读取失败: {exc}") from exc

    def _restore_from_backup(self, target: str, backup_path: Path, original: bytes) -> None:
        try:
            back, _ = self._read_current_bytes(str(backup_path))
        except DiagnosisScanError:
            return
        if self._hash.hash_bytes(back) != self._hash.hash_bytes(original):
            return
        try:
            self._write_body(target, back, binding=None, task_id=None)
        except Exception:  # noqa: BLE001
            pass

    def _refresh_fingerprints(self, book_id: str, file_id: str,
                              cleaned_body: str | None, *, cleaned_bytes: bytes) -> None:
        chars = len("".join((cleaned_body or "").split())) if cleaned_body is not None else None
        new_sha = self._hash.hash_bytes(cleaned_bytes)
        new_size = len(cleaned_bytes)
        with self._db.session() as s:
            row = s.get(BookRow, book_id)
            if row is not None:
                row.body_cleaned = True
            if file_id:
                f = s.get(BookFileRow, file_id)
                if f is not None:
                    f.sha256 = new_sha
                    f.size = new_size
                    if chars is not None:
                        f.chars = chars
            v = self._latest_version(s, book_id)
            if v is not None:
                v.sha256 = new_sha
                v.size = new_size
                if chars is not None:
                    v.chars = chars

    def _mark_written(self, scan_id: str, *, actor: str, decisions: dict[int, str],
                      backup_path: str, backup_data: bytes, removed: int, spans: int,
                      dropped: list[str], cleaned_body: str | None) -> None:
        with self._db.session() as s:
            row = s.get(AdScanRow, scan_id)
            if row is None:
                return
            row.status = orm.AD_SCAN_WRITTEN
            row.removed_lines = removed
            row.spans = spans
            row.dropped_json = _json_dump(dropped)
            row.decision_json = _json_dump({str(k): v for k, v in decisions.items()})
            row.backup_path = backup_path
            row.backup_sha256 = self._hash.hash_bytes(backup_data)
            row.backup_size = len(backup_data)
            row.actor = actor or row.actor
            row.confirmed_at = _now()
            row.written_at = _now()
            if cleaned_body is not None:
                row.cleaned_sha256 = self._hash.hash_bytes(cleaned_body.encode("utf-8", errors="replace"))
                row.cleaned_size = len(cleaned_body.encode("utf-8", errors="replace"))

    def _mark_failed(self, scan_id: str, note: str) -> None:
        with self._db.session() as s:
            row = s.get(AdScanRow, scan_id)
            if row is not None:
                row.status = orm.AD_SCAN_FAILED
                row.note = note


class DiagnosisScanError(RuntimeError):
    """扫描 / 读取 / 备份环节可恢复错误（不抛给 UI 崩溃）。"""
