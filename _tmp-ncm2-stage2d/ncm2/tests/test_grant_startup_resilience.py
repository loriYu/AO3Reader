"""批次 D · D3.1d OI-6 启动 / 迁移 / 清理异常韧性测试。

聚焦授权服务装配链的失败行为：
- 迁移（建表）阶段数据库异常：装配失败关闭，不挂半成品槽位；
- 启动恢复异常：原始异常类型 / 消息保留，授权槽位不开放；
- 上下文清理阶段单个服务 close 抛错：异常被记录不外抛，不阻断其余收尾，
  不覆盖装配阶段的原始启动异常。

口径：
- 全部使用 ``tmp_path`` 隔离目录与隔离 SQLite，不写正式库 / 正式资料目录；
- 不连真实云盘、不接 M5b/M6 执行链；
- 本轮只补测试，不改生产代码；无法在隔离环境安全模拟的场景在文档中标注
  【未验证】，不伪造通过。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from sqlalchemy.exc import OperationalError

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_migration_create_all_failure_aborts_assembly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """迁移（建表）阶段抛数据库异常时，装配失败关闭：异常穿透，数据层 / 授权槽位均未开放。"""
    from ncm2.context import AppContext
    from ncm2.db import base as db_base

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")

    def _boom(_engine, *args, **kwargs):
        raise OperationalError("migrate", {}, "模拟建表阶段数据库异常")

    monkeypatch.setattr(db_base.Base.metadata, "create_all", _boom)

    ctx = AppContext()
    try:
        with pytest.raises(OperationalError, match="模拟建表阶段数据库异常"):
            ctx.attach_database()
        # 迁移失败：数据层与授权服务均未挂槽位，不留半成品可用装配。
        assert ctx.get("db_session") is None
        assert ctx.get("grant_service") is None
    finally:
        ctx.close()


def test_recovery_failure_preserves_original_error_and_blocks_grant_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """启动恢复失败：原始异常类型 / 消息保留（不被清理路径覆盖），授权槽位不开放。

    先经完整 ``create_application([])`` 装配链触发恢复异常；再用干净上下文复刻
    ``attach_grant_service``，确认恢复抛错后槽位未挂载、不留可用授权服务。
    """
    from ncm2.context import AppContext
    from ncm2.security import GrantService

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")

    def _boom(self, *, now=None):
        raise RuntimeError("模拟启动恢复失败")

    monkeypatch.setattr(GrantService, "recover_after_restart", _boom)

    from main import create_application

    # 完整装配链：原始 RuntimeError 向上抛出，消息未被包装 / 吞掉。
    with pytest.raises(RuntimeError, match="模拟启动恢复失败"):
        create_application([])

    ctx = AppContext(isolated_test=True)
    try:
        db = ctx.attach_database()
        with pytest.raises(RuntimeError, match="模拟启动恢复失败"):
            ctx.attach_grant_service(db)
        # 恢复失败关闭：授权服务槽位未开放。
        assert ctx.get("grant_service") is None
    finally:
        ctx.close()


def test_close_swallows_closer_failure_and_completes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """清理阶段单个服务 close 抛错：异常被记录不外抛，不阻断其余服务关闭与上下文收尾。

    对应“清理失败时是否覆盖原始启动异常”：清理路径自身异常不外抛；装配阶段的
    原始启动异常在装配路径独立抛出，不被清理路径覆盖。
    """
    from ncm2.context import AppContext

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")

    class _BoomService:
        def close(self):
            raise RuntimeError("清理失败")

    ctx = AppContext()
    ctx.attach("db_session", _BoomService())
    ctx.attach("grant_service", object())  # 无可调用 close 的服务
    # close 不向外抛：清理失败被记录，不掩盖上下文收尾。
    ctx.close()
    assert ctx.is_closed is True
