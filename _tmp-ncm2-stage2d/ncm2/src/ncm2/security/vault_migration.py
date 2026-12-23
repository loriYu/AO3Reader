"""E4 凭据 Vault：plain→encrypted 隔离迁移演练（真实隔离库 + 临时文件操作）。

裁决 5 口径：本演练不使用 mock 返回值替代真实操作——

- 迁移前把全部待迁移条目快照导出到隔离临时目录的备份 JSON 文件；
- 逐条把旧版 ``plain_payload`` 加密为 ``encrypted_payload``，并**回读解密校验**与
  原明文一致后才清空明文；
- 检查点记录已迁移条目清单，支持模拟中断后从检查点恢复；
- 模拟失败可执行回滚，从备份文件恢复条目并逐字段核对备份与当前一致；
- 成功 / 失败 / 中断 / 恢复 / 回滚都在 ``credential_migration_runs`` 留痕，可追溯。

边界：备份文件位于隔离临时目录，仅用于本次迁移演练与回滚；不连接真实云盘、
不使用真实凭据。迁移完成后备份文件可由调用方在隔离目录内删除。
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import select

from ..core import crypto
from ..library.orm import (
    CRED_STATUS_ACTIVE,
    CredentialEntryRow,
    CredentialMigrationRunRow,
    MIGRATION_STATUS_BACKUP,
    MIGRATION_STATUS_COMPLETED,
    MIGRATION_STATUS_FAILED,
    MIGRATION_STATUS_INTERRUPTED,
    MIGRATION_STATUS_MIGRATING,
    MIGRATION_STATUS_ROLLED_BACK,
)
from .vault import VaultService


class MigrationError(RuntimeError):
    """迁移演练基类错误。"""

    kind = "migration_error"


class MigrationRunNotFoundError(MigrationError):
    kind = "run_not_found"


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class MigrationRunView:
    run_id: str
    status: str
    total: int
    processed: int
    encrypted_count: int
    backup_path: str
    migrated_ids: tuple[str, ...] = field(default_factory=tuple)
    note: str = ""


class VaultMigrationService:
    """plain→encrypted 迁移演练编排（解锁会话内执行）。"""

    def __init__(self, db: Any, vault: VaultService, backup_dir: str | Path) -> None:
        self._db = db
        self._vault = vault
        self._backup_dir = Path(backup_dir)

    # ------------------------------------------------------------ 启动 / 备份

    def start_run(self, *, source_kind: str = "plain") -> MigrationRunView:
        """扫描旧版明文条目，建迁移运行记录并导出备份 JSON。"""
        self._backup_dir.mkdir(parents=True, exist_ok=True)
        entries = self._list_plain_entries()
        run_id = uuid.uuid4().hex
        backup_path = self._backup_dir / f"vault-migration-{run_id}.json"
        backup = {
            "run_id": run_id,
            "source_kind": source_kind,
            "created_at": _now().isoformat(),
            "entries": [_entry_snapshot(e) for e in entries],
        }
        backup_path.write_text(
            json.dumps(backup, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        row = CredentialMigrationRunRow(
            run_id=run_id, source_kind=source_kind,
            status=MIGRATION_STATUS_BACKUP, total=len(entries), processed=0,
            encrypted_count=0, backup_path=str(backup_path),
            checkpoint_json=json.dumps({"migrated": []}, ensure_ascii=False),
            note="迁移前备份已落盘，待逐条加密迁移", started_at=_now(),
        )
        with self._db.session() as s:
            s.add(row)
            s.flush()
            view = _run_view(row)
        return view

    # ------------------------------------------------------------ 迁移 / 恢复

    def migrate(self, run_id: str, *, stop_after: Optional[int] = None) -> MigrationRunView:
        """逐条迁移并回读校验；``stop_after`` 达到后中断，保留检查点待恢复。"""
        run = self._require_run(run_id)
        if run.status in (MIGRATION_STATUS_COMPLETED, MIGRATION_STATUS_ROLLED_BACK):
            return _run_view(run)
        if not self._vault.unlocked:
            raise MigrationError("Vault 未解锁，拒绝迁移")

        migrated = _load_checkpoint(run.checkpoint_json)
        pending = self._list_plain_entries()
        pending = [e for e in pending if e.credential_id not in migrated]

        processed = 0
        encrypted = run.encrypted_count
        for entry in pending:
            self._migrate_one(entry)
            migrated.append(entry.credential_id)
            processed += 1
            encrypted += 1
            self._save_checkpoint(run_id, migrated, processed=run.processed + processed,
                                  encrypted=encrypted, status=MIGRATION_STATUS_MIGRATING)
            if stop_after is not None and processed >= stop_after:
                self._save_checkpoint(run_id, migrated, processed=run.processed + processed,
                                      encrypted=encrypted, status=MIGRATION_STATUS_INTERRUPTED,
                                      note="达到中断阈值，保留检查点待恢复")
                return self._view(run_id)

        self._save_checkpoint(run_id, migrated, processed=run.processed + processed,
                              encrypted=encrypted, status=MIGRATION_STATUS_COMPLETED,
                              note="全部条目加密迁移并回读校验通过")
        return self._view(run_id)

    def recover(self, run_id: str) -> MigrationRunView:
        """从检查点恢复：先核验已迁移条目可解密回读，再续跑未迁移条目。"""
        run = self._require_run(run_id)
        if run.status not in (MIGRATION_STATUS_INTERRUPTED, MIGRATION_STATUS_MIGRATING,
                              MIGRATION_STATUS_FAILED):
            return _run_view(run)
        if not self._vault.unlocked:
            raise MigrationError("Vault 未解锁，拒绝恢复迁移")
        migrated = _load_checkpoint(run.checkpoint_json)
        # 已迁移条目逐条回读解密核验，确认检查点状态真实有效。
        for cid in migrated:
            self._verify_decryptable(cid)
        return self.migrate(run_id)

    # ------------------------------------------------------------ 失败 / 回滚

    def rollback(self, run_id: str) -> MigrationRunView:
        """从备份文件恢复条目；清空加密载荷、还原明文；核对备份与当前一致。"""
        run = self._require_run(run_id)
        backup = self._load_backup(run.backup_path)
        backup_by_id = {e["credential_id"]: e for e in backup["entries"]}
        with self._db.session() as s:
            for entry in s.scalars(select(CredentialEntryRow)).all():
                snap = backup_by_id.get(entry.credential_id)
                if snap is None:
                    continue  # 备份之后新增的条目不在本运行回滚范围
                entry.plain_payload = snap["plain_payload"]
                entry.encrypted_payload = ""
                entry.iterations = 0
                entry.status = snap["status"]
                entry.version_no = snap["version_no"]
                entry.prev_credential_id = snap["prev_credential_id"]
                entry.updated_at = _now()
        self._finish_run(run_id, MIGRATION_STATUS_ROLLED_BACK,
                         note="已从备份文件回滚，条目字段与备份一致")
        return self._view(run_id)

    def verify_consistency(self, run_id: str) -> dict[str, Any]:
        """核对备份与当前库：待迁移条目明文 / 状态一致性统计。"""
        run = self._require_run(run_id)
        backup = self._load_backup(run.backup_path)
        backup_by_id = {e["credential_id"]: e for e in backup["entries"]}
        consistent = 0
        diverged: list[str] = []
        with self._db.session() as s:
            for cid, snap in backup_by_id.items():
                row = s.get(CredentialEntryRow, cid)
                if row is None:
                    diverged.append(cid)
                    continue
                if row.plain_payload != snap["plain_payload"] or row.status != snap["status"]:
                    diverged.append(cid)
                    continue
                consistent += 1
        return {
            "run_id": run_id,
            "total": len(backup_by_id),
            "consistent": consistent,
            "diverged": diverged,
            "backup_path": run.backup_path,
        }

    # ------------------------------------------------------------ 内部

    def _migrate_one(self, entry: CredentialEntryRow) -> None:
        plain = entry.plain_payload
        if not plain:
            return
        pw = self._vault._password  # noqa: SLF001 - 复用解锁会话口令
        encrypted = crypto.encrypt(plain, pw, iterations=self._vault._iterations)  # noqa: SLF001
        # 回读解密校验：密文必须能解出与原明文一致的值，否则不迁移、记失败。
        try:
            roundtrip = crypto.decrypt(encrypted, pw)
        except crypto.CryptoError as exc:
            self._fail_run(entry.credential_id, f"迁移回读校验失败: {exc.kind}")
            raise MigrationError(f"条目 {entry.credential_id} 加密回读校验失败") from exc
        if roundtrip != plain:
            self._fail_run(entry.credential_id, "迁移回读明文不一致")
            raise MigrationError(f"条目 {entry.credential_id} 回读明文不一致")
        with self._db.session() as s:
            row = s.merge(entry)
            row.encrypted_payload = encrypted
            row.plain_payload = ""
            row.iterations = self._vault._iterations  # noqa: SLF001
            row.updated_at = _now()

    def _verify_decryptable(self, credential_id: str) -> None:
        row = self._require_entry(credential_id)
        if not row.encrypted_payload:
            raise MigrationError(f"检查点条目缺少加密载荷: {credential_id}")
        pw = self._vault._password  # noqa: SLF001
        try:
            crypto.decrypt(row.encrypted_payload, pw)
        except crypto.CryptoError as exc:
            raise MigrationError(f"已迁移条目回读失败: {exc.kind}") from exc

    def _list_plain_entries(self) -> list[CredentialEntryRow]:
        with self._db.session() as s:
            return list(s.scalars(
                select(CredentialEntryRow).where(
                    CredentialEntryRow.plain_payload != "",
                ).order_by(CredentialEntryRow.credential_id)
            ).all())

    def _require_entry(self, credential_id: str) -> CredentialEntryRow:
        with self._db.session() as s:
            row = s.get(CredentialEntryRow, credential_id)
        if row is None:
            raise MigrationRunNotFoundError(f"条目不存在: {credential_id}")
        return row

    def _require_run(self, run_id: str) -> CredentialMigrationRunRow:
        with self._db.session() as s:
            row = s.get(CredentialMigrationRunRow, run_id)
        if row is None:
            raise MigrationRunNotFoundError(f"迁移运行不存在: {run_id}")
        return row

    def _save_checkpoint(self, run_id: str, migrated: list[str], *, processed: int,
                         encrypted: int, status: str, note: str = "") -> None:
        with self._db.session() as s:
            row = s.get(CredentialMigrationRunRow, run_id)
            row.checkpoint_json = json.dumps({"migrated": migrated}, ensure_ascii=False)
            row.processed = processed
            row.encrypted_count = encrypted
            row.status = status
            row.note = note or row.note
            if status in (MIGRATION_STATUS_COMPLETED, MIGRATION_STATUS_FAILED,
                          MIGRATION_STATUS_ROLLED_BACK):
                row.finished_at = _now()

    def _fail_run(self, credential_id: str, note: str) -> None:
        # 校验失败把当前最近运行标记失败；不删除已迁移条目，留待人工 / 回滚。
        with self._db.session() as s:
            rows = list(s.scalars(select(CredentialMigrationRunRow).order_by(
                CredentialMigrationRunRow.started_at.desc()
            )).limit(1).all())
            if rows:
                rows[0].status = MIGRATION_STATUS_FAILED
                rows[0].note = f"{note}; 失败条目 {credential_id}"
                rows[0].finished_at = _now()

    def _finish_run(self, run_id: str, status: str, note: str) -> None:
        with self._db.session() as s:
            row = s.get(CredentialMigrationRunRow, run_id)
            row.status = status
            row.note = note
            row.finished_at = _now()

    def _load_backup(self, backup_path: str) -> dict[str, Any]:
        path = Path(backup_path)
        if not path.exists():
            raise MigrationError(f"备份文件不存在: {backup_path}")
        return json.loads(path.read_text(encoding="utf-8"))

    def _view(self, run_id: str) -> MigrationRunView:
        return _run_view(self._require_run(run_id))


def _entry_snapshot(entry: CredentialEntryRow) -> dict[str, Any]:
    return {
        "credential_id": entry.credential_id,
        "backend": entry.backend,
        "account": entry.account,
        "purpose": entry.purpose,
        "scheme": entry.scheme,
        "username_hint": entry.username_hint,
        "plain_payload": entry.plain_payload,
        "status": entry.status,
        "version_no": entry.version_no,
        "prev_credential_id": entry.prev_credential_id,
    }


def _load_checkpoint(checkpoint_json: str) -> list[str]:
    if not checkpoint_json:
        return []
    try:
        data = json.loads(checkpoint_json)
        return list(data.get("migrated", []))
    except json.JSONDecodeError:
        return []


def _run_view(row: CredentialMigrationRunRow) -> MigrationRunView:
    return MigrationRunView(
        run_id=row.run_id,
        status=row.status,
        total=row.total,
        processed=row.processed,
        encrypted_count=row.encrypted_count,
        backup_path=row.backup_path,
        migrated_ids=tuple(_load_checkpoint(row.checkpoint_json)),
        note=row.note,
    )
