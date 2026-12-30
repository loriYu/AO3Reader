"""D7 批次 E4-R1：VaultMigrationService 装配接缝隔离测试。

复核收口项：迁移服务经 context 预留槽位装配，复用既有 Vault 与隔离数据库，
不另造平行执行通道。覆盖：

- 未装配时槽位为 None（状态明确，不擅自构造服务）；
- 正确装配后可取得迁移服务，且复用同一 Vault 实例 / 隔离库 / 隔离备份目录；
- 重复装配行为明确（覆盖旧实例，槽位指向最新实例）；
- 缺数据库 / 缺 Vault 即在装配期 fail-closed，不留可绕开 Vault 的迁移编排；
- 装配不解锁 Vault、不执行真实迁移、不接生产凭据库；
- 不影响既有 Vault 与 E1/E2/E3 服务装配。

全部为隔离库 / 临时目录假凭据；不连真实云盘。
"""

from __future__ import annotations

from pathlib import Path

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.context import AppContext  # noqa: E402
from ncm2.security.vault import VaultService  # noqa: E402
from ncm2.security.vault_migration import VaultMigrationService  # noqa: E402


def _boot_context(tmp_path: Path) -> AppContext:
    import os

    os.environ["NCM2_DATA_DIR"] = str(tmp_path)
    return AppContext(isolated_test=True)


def test_migration_slot_is_none_before_assembly(tmp_path: Path) -> None:
    """未装配时槽位为 None，容器不擅自构造迁移服务。"""
    ctx = _boot_context(tmp_path)
    try:
        assert ctx.get("vault_migration_service") is None
        assert ctx.get("vault_service") is None
    finally:
        ctx.close()


def test_assemble_migration_service_reuses_vault_and_db(tmp_path: Path) -> None:
    """先挂数据库与 Vault，再装配迁移服务：复用同一实例与隔离备份目录。"""
    ctx = _boot_context(tmp_path)
    try:
        db = ctx.attach_database()
        vault = ctx.attach_vault_service(db)
        mig = ctx.attach_vault_migration_service(db)

        assert isinstance(mig, VaultMigrationService)
        assert ctx.get("vault_migration_service") is mig
        # 复用既有 Vault，不另造 Vault / 绕开既有加解密。
        assert mig._vault is vault  # noqa: SLF001
        assert mig._db is db  # noqa: SLF001
        # 备份目录默认落在隔离临时目录下，未指向正式库 / 正式资料目录。
        assert Path(mig._backup_dir).parent == ctx.paths.temp  # noqa: SLF001
        # 装配不解锁 Vault：未解锁状态不被装配动作改变。
        assert vault.unlocked is False
    finally:
        ctx.close()


def test_assembly_accepts_explicit_backup_dir(tmp_path: Path) -> None:
    """显式备份目录透传到迁移服务（隔离临时子目录）。"""
    ctx = _boot_context(tmp_path)
    backup = tmp_path / "custom-migration-backup"
    try:
        ctx.attach_database()
        ctx.attach_vault_service()
        mig = ctx.attach_vault_migration_service(backup_dir=backup)
        assert Path(mig._backup_dir) == backup  # noqa: SLF001
    finally:
        ctx.close()


def test_missing_db_fails_closed(tmp_path: Path) -> None:
    """未装配数据库即装配迁移服务：装配期 fail-closed。"""
    ctx = _boot_context(tmp_path)
    try:
        ctx.attach_vault_service()
        with pytest.raises(RuntimeError, match="数据库"):
            ctx.attach_vault_migration_service()
        assert ctx.get("vault_migration_service") is None
    finally:
        ctx.close()


def test_missing_vault_fails_closed(tmp_path: Path) -> None:
    """已挂数据库但未挂 Vault：迁移不得绕开既有 Vault，装配期 fail-closed。"""
    ctx = _boot_context(tmp_path)
    try:
        ctx.attach_database()
        with pytest.raises(RuntimeError, match="Vault"):
            ctx.attach_vault_migration_service()
        assert ctx.get("vault_migration_service") is None
    finally:
        ctx.close()


def test_reassembly_replaces_instance_safely(tmp_path: Path) -> None:
    """重复装配覆盖旧实例，槽位指向最新实例；旧实例不被槽位保留。"""
    ctx = _boot_context(tmp_path)
    try:
        db = ctx.attach_database()
        ctx.attach_vault_service(db)
        first = ctx.attach_vault_migration_service(db)
        second = ctx.attach_vault_migration_service(db)
        assert second is not first
        assert ctx.get("vault_migration_service") is second
    finally:
        ctx.close()


def test_assembly_does_not_disturb_existing_slots(tmp_path: Path) -> None:
    """迁移接缝装配不影响既有服务槽位与既有装配方式。"""
    ctx = _boot_context(tmp_path)
    try:
        db = ctx.attach_database()
        ctx.attach_vault_service(db)
        mig = ctx.attach_vault_migration_service(db)
        # 既有 Vault 槽位仍在；迁移槽位独立存在，不占用既有槽位名。
        assert ctx.get("vault_service") is not None
        assert ctx.get("vault_migration_service") is mig
        # 既有服务槽位名仍被识别，未被本批改动破坏。
        for slot in ("cloud_read_service", "cloud_upload_service", "cloud_delete_service",
                     "clean_service", "review_service"):
            assert slot in ctx.slots()
    finally:
        ctx.close()
