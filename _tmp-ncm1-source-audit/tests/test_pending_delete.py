"""待删除区：登记 → 确认才真删、哈希被改就拒绝、文件被外部删掉后能清掉脏记录。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.core.safety import SafetyError  # noqa: E402


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config({"data_root": str(tmp_path / "data"), "min_free_gb": 0.2}, path=tmp_path / "config.json")
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    yield context
    context.shutdown()


def test_archive_waits_for_confirmation(ctx, tmp_path):
    """导入跑完的压缩包只是被挪进待删除区，必须人工确认才真删。"""
    src = tmp_path / "一批完结文.rar"
    src.write_bytes(b"x" * 2048)
    moved = ctx.safety.to_pending_delete(src, reason="解压完成且已入库，等待手动确认删除", task_id="t1")

    assert moved.exists()
    assert not src.exists()                      # 离开原位
    items = ctx.safety.pending_delete_items()
    assert len(items) == 1
    assert items[0]["exists"] is True
    assert items[0]["size"] == 2048
    assert items[0]["task_id"] == "t1"

    # 只有显式确认才真删，且删完清单不留残渣
    assert ctx.safety.delete_pending(moved, reason="用户确认") is True
    assert not moved.exists()
    assert ctx.safety.pending_delete_items() == []


def test_refuses_to_delete_tampered_file(ctx, tmp_path):
    src = tmp_path / "被改过的.rar"
    src.write_bytes(b"original")
    moved = ctx.safety.to_pending_delete(src, reason="测试")
    moved.write_bytes(b"changed-content")        # 模拟外部改动

    with pytest.raises(SafetyError):
        ctx.safety.delete_pending(moved, reason="用户确认")
    assert moved.exists()                        # 拒删，文件还在
    assert ctx.safety.pending_delete_items()[0]["exists"] is True


def test_stale_entry_can_be_cleaned(ctx, tmp_path):
    """用户在资源管理器里手动删掉文件后，清单里的记录不会永远挂着。"""
    src = tmp_path / "手动删掉.rar"
    src.write_bytes(b"zzz")
    moved = ctx.safety.to_pending_delete(src, reason="测试")
    moved.unlink()                               # 绕过软件直接删

    items = ctx.safety.pending_delete_items()
    assert items[0]["exists"] is False
    # 返回 False 表示“本来就没文件可删”，同时把脏记录清掉
    assert ctx.safety.delete_pending(moved, reason="清理失效登记") is False
    assert ctx.safety.pending_delete_items() == []


def test_delete_outside_pending_dir_is_refused(ctx, tmp_path):
    """待删除区之外的路径，哪怕登记过也不许删。"""
    src = tmp_path / "普通文件.rar"
    src.write_bytes(b"keep")
    with pytest.raises(SafetyError):
        ctx.safety.delete_pending(src, reason="越界")
    assert src.exists()
