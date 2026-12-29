"""M0 骨架冒烟测试：装配容器、隔离路径、生命周期。"""

from __future__ import annotations

import os

import pytest

from ncm2.config import LEGACY_DATA_ROOT, load_paths
from ncm2.context import AppContext


def test_paths_are_isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    paths = load_paths()
    assert paths.root == tmp_path.resolve()
    assert paths.root != LEGACY_DATA_ROOT.resolve()
    assert paths.db_path.parent == paths.db_dir
    paths.ensure_dirs()
    assert paths.library.is_dir()
    assert paths.archive.is_dir()
    assert paths.temp.is_dir()
    assert paths.logs.is_dir()


def test_context_starts_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    for slot in ctx.slots():
        assert ctx.get(slot) is None
    assert not ctx.is_closed


def test_attach_and_unknown_slot(tmp_path, monkeypatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    marker = object()
    ctx.attach("entry", marker)
    assert ctx.get("entry") is marker
    with pytest.raises(KeyError):
        ctx.attach("not_a_slot", object())


def test_close_releases_services_and_blocks_reopen(tmp_path, monkeypatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    closed: list[str] = []

    class FakeService:
        def close(self):
            closed.append("fake")

    ctx.attach("entry", FakeService())
    ctx.close()
    assert ctx.is_closed
    assert closed == ["fake"]
    assert ctx.get("entry") is None
    with pytest.raises(RuntimeError):
        ctx.attach("entry", object())


def test_close_calls_stop_when_no_close(tmp_path, monkeypatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    stopped: list[str] = []

    class FakeStop:
        def stop(self):
            stopped.append("stop")

    ctx.attach("task_center", FakeStop())
    ctx.close()
    assert stopped == ["stop"]


def test_attach_database_isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    db = ctx.attach_database()
    assert ctx.get("db_session") is db
    assert db.db_path.parent == ctx.paths.db_dir
    from ncm2.db.base import SchemaMeta

    with db.session() as s:
        assert s.get(SchemaMeta, "schema_version") is not None
    ctx.close()
    assert ctx.get("db_session") is None


def test_attach_protected_entry_hides_adapters(tmp_path, monkeypatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext(isolated_test=True)
    entry = ctx.attach_protected_entry(isolated_test=True)
    assert ctx.get("entry") is entry
    # 适配器不作为对外槽位暴露：旧适配器槽位为未知槽位，取值即拒绝。
    for hidden in ("gateway", "archive", "guard", "hash_service", "backup_storage"):
        with pytest.raises(KeyError):
            ctx.get(hidden)
    ctx.close()
    assert ctx.get("entry") is None


def test_entrypoint_builds_isolated_app(tmp_path, monkeypatch):
    """批次 A：入口离线装配应用（不进 Qt 事件循环），路径隔离且读者就绪。"""
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    # 隔离集成测试：显式启用受限文件兜底作为持久签名材料来源（默认关闭，仅本测试 opt-in）。
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from main import create_application

    app = create_application([])
    try:
        assert app.context.paths.root == tmp_path.resolve()
        assert app.context.paths.root != LEGACY_DATA_ROOT.resolve()
        assert app.window is not None
        assert app.library_reader is not None
        assert app.task_reader is not None
    finally:
        app.close()
