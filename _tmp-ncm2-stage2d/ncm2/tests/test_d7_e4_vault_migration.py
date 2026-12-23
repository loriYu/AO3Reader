"""D7 批次 E4：plain→encrypted 迁移演练隔离测试（真实隔离库 + 临时备份文件）。

裁决 5 口径：不使用 mock 返回值替代实际隔离数据库与临时文件操作。覆盖：

- 迁移前备份落盘；逐条加密并回读校验；检查点；
- 模拟中断后从检查点恢复；已迁移 / 未迁移条目状态正确；
- 失败回滚：从备份恢复，原始备份与恢复结果逐字段一致；
- 未解锁 fail-closed；成功 / 中断 / 恢复 / 回滚均可追溯。

全部为假凭据；备份文件位于隔离临时目录。
"""

from __future__ import annotations

import json
import secrets
from pathlib import Path

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.db.database import Database  # noqa: E402
from ncm2.library.orm import (  # noqa: E402
    CRED_STATUS_ACTIVE,
    CredentialEntryRow,
    MIGRATION_STATUS_COMPLETED,
    MIGRATION_STATUS_INTERRUPTED,
    MIGRATION_STATUS_ROLLED_BACK,
)
from ncm2.security.vault import VaultService  # noqa: E402
from ncm2.security.vault_migration import (  # noqa: E402
    MigrationError,
    VaultMigrationService,
)

_TEST_ITERATIONS = 1_000


def _plain(label: str) -> str:
    return f"plain-fake-{label}-{secrets.token_urlsafe(12)}"


def _seed_plain(db: Database, entries: list[dict[str, str]]) -> None:
    with db.session() as s:
        for e in entries:
            s.add(CredentialEntryRow(
                credential_id=e["credential_id"], backend=e["backend"],
                account=e["account"], purpose=e["purpose"],
                scheme="token", username_hint="", encrypted_payload="",
                plain_payload=e["plain_payload"], iterations=0,
                status=CRED_STATUS_ACTIVE, version_no=1, prev_credential_id="",
            ))


def _load(db: Database, cid: str) -> CredentialEntryRow:
    with db.session() as s:
        return s.get(CredentialEntryRow, cid)


def test_migration_success_encrypts_and_roundtrip_verifies(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    secrets_map = {"c1": _plain("1"), "c2": _plain("2"), "c3": _plain("3")}
    _seed_plain(db, [
        {"credential_id": cid, "backend": "cloudreve", "account": f"u{cid}",
         "purpose": "read", "plain_payload": secret}
        for cid, secret in secrets_map.items()
    ])
    mig = VaultMigrationService(db, vault, tmp_path / "vault-backup")
    run = mig.start_run()
    assert Path(run.backup_path).exists()  # 备份真实落盘，不是 mock 返回值
    backup = json.loads(Path(run.backup_path).read_text(encoding="utf-8"))
    assert len(backup["entries"]) == 3

    view = mig.migrate(run.run_id)
    assert view.status == MIGRATION_STATUS_COMPLETED
    assert view.encrypted_count == 3

    for cid, secret in secrets_map.items():
        row = _load(db, cid)
        assert row.plain_payload == ""  # 明文已清空
        assert row.encrypted_payload  # 有加密载荷
        assert vault.read_secret(cid) == secret  # 回读解密与原明文一致
    db.close()


def test_migration_interrupted_then_recovered_from_checkpoint(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    secrets_map = {"c1": _plain("1"), "c2": _plain("2"), "c3": _plain("3")}
    _seed_plain(db, [
        {"credential_id": cid, "backend": "cloudreve", "account": f"u{cid}",
         "purpose": "read", "plain_payload": secret}
        for cid, secret in secrets_map.items()
    ])
    mig = VaultMigrationService(db, vault, tmp_path / "backup")
    run = mig.start_run()

    view = mig.migrate(run.run_id, stop_after=1)
    assert view.status == MIGRATION_STATUS_INTERRUPTED
    assert len(view.migrated_ids) == 1
    # 中断后：已迁移那条明文清空，其余两条仍是 plain。
    done = view.migrated_ids[0]
    assert _load(db, done).plain_payload == ""
    pending = [c for c in secrets_map if c != done]
    assert all(_load(db, c).plain_payload for c in pending)

    view = mig.recover(run.run_id)
    assert view.status == MIGRATION_STATUS_COMPLETED
    assert view.encrypted_count == 3
    for cid, secret in secrets_map.items():
        assert vault.read_secret(cid) == secret
    db.close()


def test_migration_rollback_restores_backup_and_consistent(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    secrets_map = {"c1": _plain("1"), "c2": _plain("2")}
    _seed_plain(db, [
        {"credential_id": cid, "backend": "cloudreve", "account": f"u{cid}",
         "purpose": "read", "plain_payload": secret}
        for cid, secret in secrets_map.items()
    ])
    mig = VaultMigrationService(db, vault, tmp_path / "backup")
    run = mig.start_run()
    view = mig.migrate(run.run_id)
    assert view.status == MIGRATION_STATUS_COMPLETED

    # 回滚：从备份文件恢复条目。
    view = mig.rollback(run.run_id)
    assert view.status == MIGRATION_STATUS_ROLLED_BACK
    for cid, secret in secrets_map.items():
        row = _load(db, cid)
        assert row.plain_payload == secret  # 明文还原
        assert row.encrypted_payload == ""  # 加密载荷清空
        assert row.iterations == 0

    consistency = mig.verify_consistency(run.run_id)
    assert consistency["consistent"] == 2
    assert consistency["diverged"] == []
    db.close()


def test_migration_locked_vault_fail_closed(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    # 故意不解锁
    _seed_plain(db, [{"credential_id": "c1", "backend": "cloudreve", "account": "u1",
                      "purpose": "read", "plain_payload": _plain("x")}])
    mig = VaultMigrationService(db, vault, tmp_path / "backup")
    run = mig.start_run()
    with pytest.raises(MigrationError):
        mig.migrate(run.run_id)
    db.close()


def test_migration_run_is_traceable(tmp_path: Path) -> None:
    from ncm2.library.orm import CredentialMigrationRunRow
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    _seed_plain(db, [{"credential_id": "c1", "backend": "cloudreve", "account": "u1",
                      "purpose": "read", "plain_payload": _plain("t")}])
    mig = VaultMigrationService(db, vault, tmp_path / "backup")
    run = mig.start_run()
    mig.migrate(run.run_id)
    with db.session() as s:
        row = s.get(CredentialMigrationRunRow, run.run_id)
        assert row.backup_path and row.checkpoint_json
        assert row.encrypted_count == 1
        assert row.finished_at is not None
    db.close()
