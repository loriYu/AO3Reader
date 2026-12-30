"""批次 F · 隔离试用链 E4 服务装配验证（接线闭环，隔离 Mock）。

范围：E4 已验收服务（Vault / 迁移演练编排 / 本地清洗 / 人工复核）经既有 context
接缝接入 ``build_trial_application`` 隔离试用链。本文件只验证 trial 装配场景下的
实际装配、依赖关系与 fail-closed 边界，不重写 E4 业务逻辑。

口径：
- 复用既有 Vault / CleanService / ReviewService / VaultMigrationService 与既有授权、
  确认、审计、fail-closed 机制，不建平行执行通道；
- Vault 保持未解锁，不使用真实凭据，不连接真实云端；
- 生产装配链 ``ui/app.py`` 本轮未改动；生产可信链仍受挂账①阻断。

本文件为隔离试用形态演练，不代表真实云端链路或真实凭据已验收。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ncm2.security.vault import VaultLockedError, VaultService  # noqa: E402
from ncm2.security.vault_migration import VaultMigrationService  # noqa: E402
from ncm2.ui.trial_app import build_trial_application  # noqa: E402


@pytest.fixture(scope="session")
def qapp() -> Any:
    yield QApplication.instance() or QApplication([])


def _assemble_trial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))
    return build_trial_application([])


# ------------------------------------------------------------- 装配就位


def test_trial_assembles_e4_slots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """试用装配后 Vault / 迁移 / 清洗 / 复核四个 E4 槽位均已就位。"""
    app = _assemble_trial(tmp_path, monkeypatch)
    try:
        ctx = app.context
        assert ctx.get("vault_service") is not None
        assert ctx.get("vault_migration_service") is not None
        assert ctx.get("clean_service") is not None
        assert ctx.get("review_service") is not None
    finally:
        app.close()


def test_trial_migration_reuses_same_vault_and_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """迁移服务复用既有 Vault 实例与同一隔离数据库，不另造 Vault / 库。"""
    app = _assemble_trial(tmp_path, monkeypatch)
    try:
        ctx = app.context
        vault = ctx.get("vault_service")
        mig = ctx.get("vault_migration_service")
        assert isinstance(vault, VaultService)
        assert isinstance(mig, VaultMigrationService)
        assert mig._vault is vault  # noqa: SLF001
        assert mig._db is app.db  # noqa: SLF001
    finally:
        app.close()


def test_trial_clean_review_share_existing_audit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """清洗 / 复核服务复用既有审计服务，不另造审计旁路。"""
    app = _assemble_trial(tmp_path, monkeypatch)
    try:
        ctx = app.context
        audit = ctx.get("audit_service")
        assert ctx.get("clean_service")._audit is audit  # noqa: SLF001
        assert ctx.get("review_service")._audit is audit  # noqa: SLF001
    finally:
        app.close()


# ------------------------------------------------------------- 未解锁 fail-closed


def test_trial_vault_stays_locked_and_read_is_fail_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """装配不解锁 Vault；未解锁取用凭据 fail-closed，不落明文凭据。"""
    app = _assemble_trial(tmp_path, monkeypatch)
    try:
        vault = app.context.get("vault_service")
        assert vault.unlocked is False
        with pytest.raises(VaultLockedError):
            vault.read_secret("nonexistent-credential")
    finally:
        app.close()


def test_trial_assembly_writes_no_migration_backup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """装配阶段不触发迁移运行：Temp 下不留迁移备份 JSON / 目录内容。"""
    app = _assemble_trial(tmp_path, monkeypatch)
    try:
        mig = app.context.get("vault_migration_service")
        backup_dir = Path(mig._backup_dir)  # noqa: SLF001
        # 备份目录尚未创建（start_run 才 mkdir）；即使存在也不得含备份文件。
        if backup_dir.exists():
            assert list(backup_dir.iterdir()) == []
    finally:
        app.close()


def test_trial_keeps_no_cloud_writer_in_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """试用链未向 context 挂载云端上传 / 删除编排写入口。"""
    app = _assemble_trial(tmp_path, monkeypatch)
    try:
        ctx = app.context
        assert ctx.get("cloud_upload_service") is None
        assert ctx.get("cloud_delete_service") is None
        # 只读门面在试用链同样未接线。
        assert ctx.get("cloud_read_service") is None
    finally:
        app.close()
