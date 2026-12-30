"""D7 批次 E4-R1：VaultMigrationService 装配接缝隔离测试。

复核收口项：迁移服务经 context 预留槽位装配，复用既有 Vault 与隔离数据库，
不另造平行执行通道。覆盖：

- 未装配时槽位为 None（状态明确，不擅自构造服务）；
- 正确装配后可取得迁移服务，且复用同一 Vault 实例 / 隔离库 / 隔离备份目录；
- 重复装配行为明确（覆盖旧实例，槽位指向最新实例）；
- 备份目录隔离边界：temp 内子目录放行；temp 外部 / temp 本身 / 父目录穿越 /
  符号链接逃逸拒绝；不合规不建目录、不写文件、不挂载；
- 数据库实例一致性：与既有 Vault 库、context db_session 必须同一实例，否则 fail-closed；
- 缺数据库 / 缺 Vault fail-closed；不影响既有 Vault 与 E1/E2/E3 服务装配。

全部为隔离库 / 临时目录假凭据；不连真实云盘。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.context import AppContext  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.security.vault import VaultService  # noqa: E402
from ncm2.security.vault_migration import VaultMigrationService  # noqa: E402


def _boot_context(tmp_path: Path) -> AppContext:
    os.environ["NCM2_DATA_DIR"] = str(tmp_path)
    return AppContext(isolated_test=True)


def _assembled(tmp_path: Path) -> tuple[AppContext, Database, VaultService]:
    ctx = _boot_context(tmp_path)
    db = ctx.attach_database()
    vault = ctx.attach_vault_service(db)
    return ctx, db, vault


# ------------------------------------------------------------- 基础装配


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
    ctx, db, vault = _assembled(tmp_path)
    try:
        mig = ctx.attach_vault_migration_service(db)

        assert isinstance(mig, VaultMigrationService)
        assert ctx.get("vault_migration_service") is mig
        # 复用既有 Vault，不另造 Vault / 绕开既有加解密。
        assert mig._vault is vault  # noqa: SLF001
        assert mig._db is db  # noqa: SLF001
        # 备份目录默认落在隔离临时目录内部，未指向正式库 / 正式资料目录。
        assert Path(mig._backup_dir).parent == ctx.paths.temp  # noqa: SLF001
        assert Path(mig._backup_dir).name == "vault-migration-backup"  # noqa: SLF001
        assert vault.unlocked is False  # 装配不解锁 Vault。
    finally:
        ctx.close()


def test_assembly_accepts_backup_dir_inside_temp(tmp_path: Path) -> None:
    """显式备份目录位于隔离临时目录内部：放行并透传解析后的路径。"""
    ctx, _, _ = _assembled(tmp_path)
    backup = ctx.paths.temp / "mig-backup"
    try:
        mig = ctx.attach_vault_migration_service(backup_dir=backup)
        assert Path(mig._backup_dir) == backup.resolve(strict=False)  # noqa: SLF001
    finally:
        ctx.close()


# ------------------------------------------------------------- 备份目录边界


def test_backup_dir_outside_temp_rejected(tmp_path: Path) -> None:
    """临时目录外部目录：装配期 fail-closed，槽位保持 None。"""
    ctx, _, _ = _assembled(tmp_path)
    outside = tmp_path / "outside-backup"
    try:
        with pytest.raises(RuntimeError, match="隔离临时目录"):
            ctx.attach_vault_migration_service(backup_dir=outside)
        assert ctx.get("vault_migration_service") is None
        assert not outside.exists()  # 不合规不创建目录、不写文件。
    finally:
        ctx.close()


def test_backup_dir_is_temp_root_rejected(tmp_path: Path) -> None:
    """临时目录本身：拒绝（备份目录必须是 temp 内部子目录）。"""
    ctx, _, _ = _assembled(tmp_path)
    try:
        with pytest.raises(RuntimeError, match="隔离临时目录"):
            ctx.attach_vault_migration_service(backup_dir=ctx.paths.temp)
        assert ctx.get("vault_migration_service") is None
    finally:
        ctx.close()


def test_backup_dir_traversal_rejected(tmp_path: Path) -> None:
    """父目录穿越：解析后越出 temp，装配期 fail-closed。"""
    ctx, _, _ = _assembled(tmp_path)
    traversal = ctx.paths.temp / ".." / "escape-backup"
    try:
        with pytest.raises(RuntimeError, match="隔离临时目录"):
            ctx.attach_vault_migration_service(backup_dir=traversal)
        assert ctx.get("vault_migration_service") is None
        assert not (tmp_path / "escape-backup").exists()
    finally:
        ctx.close()


def test_backup_dir_symlink_escape_rejected(tmp_path: Path) -> None:
    """符号链接指向 temp 外：跟随解析后越界，装配期 fail-closed。"""
    ctx, _, _ = _assembled(tmp_path)
    link = ctx.paths.temp / "escape-link"
    target = tmp_path / "symlink-outside"
    target.mkdir()
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"当前环境不支持创建符号链接: {exc}")
    try:
        with pytest.raises(RuntimeError, match="隔离临时目录"):
            ctx.attach_vault_migration_service(backup_dir=link)
        assert ctx.get("vault_migration_service") is None
    finally:
        ctx.close()


def test_default_backup_dir_symlink_escape_rejected(tmp_path: Path) -> None:
    """默认备份目录已是指向 temp 外的符号链接：跟随解析后越界，装配期 fail-closed。"""
    ctx, _, _ = _assembled(tmp_path)
    target = tmp_path / "default-link-outside"
    target.mkdir()
    default_link = ctx.paths.temp / "vault-migration-backup"
    try:
        os.symlink(target, default_link)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"当前环境不支持创建符号链接: {exc}")
    try:
        with pytest.raises(RuntimeError, match="隔离临时目录"):
            ctx.attach_vault_migration_service()  # 不传 backup_dir，走默认路径
        assert ctx.get("vault_migration_service") is None
        # 外部目标未被装配创建 / 写入任何文件。
        assert list(target.iterdir()) == []
    finally:
        ctx.close()


# ------------------------------------------------------------- 数据库一致性


def test_db_mismatch_with_vault_rejected(tmp_path: Path) -> None:
    """传入另一数据库实例：与既有 Vault 所用库不一致，装配期 fail-closed。"""
    ctx, _, _ = _assembled(tmp_path)
    other = Database(tmp_path / "other.db")
    other.create_all()
    try:
        with pytest.raises(RuntimeError, match="数据库"):
            ctx.attach_vault_migration_service(database=other)
        assert ctx.get("vault_migration_service") is None
    finally:
        other.close()
        ctx.close()


def test_db_mismatch_with_session_rejected(tmp_path: Path) -> None:
    """传入与 context 已挂载 db_session 不一致的库：装配期 fail-closed。"""
    ctx, _, _ = _assembled(tmp_path)
    other = Database(tmp_path / "other2.db")
    other.create_all()
    try:
        with pytest.raises(RuntimeError, match="数据库"):
            ctx.attach_vault_migration_service(database=other)
        assert ctx.get("vault_migration_service") is None
    finally:
        other.close()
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


# ------------------------------------------------------------- 重复装配 / 既有槽位


def test_reassembly_replaces_instance_safely(tmp_path: Path) -> None:
    """重复装配覆盖旧实例，槽位指向最新实例；旧实例不被槽位保留。"""
    ctx, db, _ = _assembled(tmp_path)
    try:
        first = ctx.attach_vault_migration_service(db)
        second = ctx.attach_vault_migration_service(db)
        assert second is not first
        assert ctx.get("vault_migration_service") is second
    finally:
        ctx.close()


def test_assembly_does_not_disturb_existing_slots(tmp_path: Path) -> None:
    """迁移接缝装配不影响既有服务槽位与既有装配方式。"""
    ctx, db, _ = _assembled(tmp_path)
    try:
        mig = ctx.attach_vault_migration_service(db)
        assert ctx.get("vault_service") is not None
        assert ctx.get("vault_migration_service") is mig
        for slot in ("cloud_read_service", "cloud_upload_service", "cloud_delete_service",
                     "clean_service", "review_service"):
            assert slot in ctx.slots()
    finally:
        ctx.close()
