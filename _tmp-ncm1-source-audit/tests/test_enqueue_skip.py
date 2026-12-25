"""导入没反应的时候得说明原因：文件不存在 / 不支持 / 已导入过 / 被占用。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402

NOVEL = """第一章 夜航
风从舷边掠过。

第二章 渡口
江面上没有一盏灯。
"""


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config({"data_root": str(tmp_path / "data"), "min_free_gb": 0.2,
                  "size_stable_seconds": 1, "confirm_before_library": False},
                 path=tmp_path / "config.json")
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    yield context
    context.shutdown()


def kinds(ctx):
    return [item["kind"] for item in ctx.importer.last_skipped]


def test_missing_file_explains(ctx):
    assert ctx.importer.enqueue(ctx.config.data_root / "不存在.zip", force=True) is None
    assert "missing" in kinds(ctx)
    assert "不存在" in ctx.importer.last_skipped[0]["reason"]


def test_unsupported_file_explains(ctx, tmp_path):
    weird = tmp_path / "封面.jpg"
    weird.write_text("x", encoding="utf-8")
    assert ctx.importer.enqueue(weird) is None
    assert "unsupported" in kinds(ctx)


def test_batch_resets_skip_reasons(ctx, tmp_path):
    ctx.importer.enqueue(tmp_path / "没有.txt", force=True)
    assert ctx.importer.last_skipped
    good = tmp_path / "好书.txt"
    good.write_text(NOVEL, encoding="utf-8")
    ids = ctx.importer.enqueue_many([good])
    assert len(ids) == 1
    assert ctx.importer.last_skipped == []


def test_second_time_says_already_imported(ctx, tmp_path):
    good = tmp_path / "重复书.txt"
    good.write_text(NOVEL, encoding="utf-8")
    first = ctx.importer.enqueue_many([good])
    assert len(first) == 1
    again = ctx.importer.enqueue_many([good])
    assert again == []
    assert "already" in kinds(ctx)
