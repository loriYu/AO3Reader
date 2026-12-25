"""监控目录扫描：立即扫描不再等稳定期、已导入过的会说明原因、强制重导能绕过指纹。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402


@pytest.fixture()
def ctx(tmp_path):
    watch = tmp_path / "监控目录"
    watch.mkdir()
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.2,
         "watch_dirs": [str(watch)], "watch_enabled": True, "size_stable_seconds": 30},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    # 真的往任务表里写一行（不启动 worker），只记录提交次数；
    # 指纹校验要靠「任务记录还在不在」，所以不能用纯假的 id。
    submitted: list[str] = []
    real_submit = context.importer.tasks.submit

    def fake_submit(*args, **kwargs):
        task_id = real_submit(*args, **kwargs)
        submitted.append(task_id)
        return task_id

    context.importer.tasks.submit = fake_submit
    context.submitted = submitted
    yield context
    context.shutdown()


def make_archive(watch: Path, name: str = "一本书.rar") -> Path:
    path = watch / name
    path.write_bytes(b"0" * 1024)
    return path


def test_scan_force_enqueues_first_time(ctx, tmp_path):
    """老版本第一次点「立即扫描」必然 0 个（只登记候选），现在应直接入队。"""
    watch = tmp_path / "监控目录"
    make_archive(watch)
    ids = ctx.importer.scan_once(force=True)
    assert ids, "force 扫描应该立刻入队"
    assert len(ctx.submitted) == 1


def test_normal_scan_waits_for_stable_size(ctx, tmp_path):
    watch = tmp_path / "监控目录"
    make_archive(watch)
    assert ctx.importer.scan_once() == []          # 第一次只登记
    assert ctx.importer.last_skipped[0]["kind"] == "stabilizing"


def test_already_imported_is_reported(ctx, tmp_path):
    watch = tmp_path / "监控目录"
    path = make_archive(watch)
    ctx.importer.enqueue(path)                          # 记下指纹（模拟“之前处理过”）
    # 模拟“文件放好很久、大小早就稳定”的状态
    ctx.importer._candidates[str(path.resolve())] = (path.stat().st_size, time.time() - 120)
    ctx.importer.last_skipped = []
    assert ctx.importer.scan_once() == []
    kinds = [item["kind"] for item in ctx.importer.last_skipped]
    assert "already" in kinds, ctx.importer.last_skipped


def test_force_reimport_bypasses_fingerprint(ctx, tmp_path):
    watch = tmp_path / "监控目录"
    path = make_archive(watch)
    ctx.importer.enqueue(path)                     # 记下指纹
    assert ctx.importer.is_imported(path) is True
    assert ctx.importer.enqueue(path) is None      # 普通路径被拦
    assert ctx.importer.enqueue(path, force=True)  # 强制能过
    assert len(ctx.submitted) == 2


def test_scan_ignore_history_requeues(ctx, tmp_path):
    """「强制重新导入」用的是 ignore_history，能把这个已经处理过的包再来一遍。"""
    watch = tmp_path / "监控目录"
    path = make_archive(watch)
    ctx.importer.enqueue(path)
    assert ctx.importer.scan_once(force=True) == []        # 立即扫描仍尊重历史
    ids = ctx.importer.scan_once(force=True, ignore_history=True)
    assert ids, "ignore_history 应该重新入队"


def test_purged_task_does_not_block_rescan(ctx, tmp_path):
    """任务中心「清理已结束」删掉任务行以后，文件不能被指纹永久卡住。"""
    from novelcloud.db.models import TaskRecord

    watch = tmp_path / "监控目录"
    path = make_archive(watch)
    task_id = ctx.importer.enqueue(path)
    assert ctx.importer.is_imported(path)
    with ctx.db.session() as s:
        row = s.get(TaskRecord, task_id)
        s.delete(row)
    ctx.importer._task_ids_at = 0                         # 清掉 15 秒缓存
    assert ctx.importer.is_imported(path) is False, "任务没了，指纹应作废"
    ctx.importer._candidates[str(path.resolve())] = (path.stat().st_size, time.time() - 120)
    ctx.importer.last_skipped = []
    assert ctx.importer.scan_once(), "指纹作废后应重新入队"


def test_done_fingerprint_survives_task_purge(ctx, tmp_path):
    """正常导完的包，就算任务记录被清掉也不该再导一遍。"""
    from novelcloud.db.models import TaskRecord

    watch = tmp_path / "监控目录"
    path = make_archive(watch)
    task_id = ctx.importer.enqueue(path)
    ctx.importer.mark_done(task_id)
    with ctx.db.session() as s:
        s.delete(s.get(TaskRecord, task_id))
    ctx.importer._task_ids_at = 0
    assert ctx.importer.is_imported(path) is True
