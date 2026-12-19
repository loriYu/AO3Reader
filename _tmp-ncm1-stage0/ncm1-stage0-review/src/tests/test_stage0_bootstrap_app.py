"""阶段 0 启动引导顺序 + 跨进程单实例应用级验证（隔离，不连真实云盘、不写正式库）。

本文件对应独立复核意见 #1（守卫处于开库之前）与 #2（Mutex 应用级验证，
不以同进程直接 acquire() 替代）：

- 引导顺序复刻 ``AppContext.__init__`` 真实前几步：Config → ensure_dirs →
  前置校验（Mutex 先、守卫后）→ ``Database(...)``；本文件只到前置校验，
  不构造数据库、不加载账户、不触发上传。
- Mutex 以真实子进程作为第一实例，测试进程作为第二实例，跨进程验证拒绝；
  覆盖正常退出可重获、异常退出由 OS 回收可重获、abandoned 不授权恢复。
"""
from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.core.bootstrap import run_startup_preflight  # noqa: E402
from novelcloud.core.guards import ProdDatabaseGuardError  # noqa: E402
from novelcloud.core.single_instance import (  # noqa: E402
    SingleInstance,
    SingleInstanceError,
)
from novelcloud.config import Config  # noqa: E402

HOLDER = Path(__file__).resolve().parent / "_stage0_mutex_holder.py"


def _unique_mutex_name() -> str:
    return f"Local\\NCM_STAGE0_TEST_{uuid.uuid4().hex[:10]}"


# ---------- 引导顺序（守卫处于开库之前） ----------

def test_preflight_passes_on_isolation_config(tmp_path):
    data = tmp_path / "iso"
    cfg = Config({"data_root": str(data)}, path=tmp_path / "config.json")
    cfg.ensure_dirs()
    handle = run_startup_preflight(cfg.db_path)
    try:
        assert handle.db_path.is_absolute()
        assert handle.db_path == cfg.db_path.resolve()
    finally:
        handle.release()


def test_preflight_rejects_prod_db_before_database_opened(tmp_path):
    # 伪正式库清单（落在 tmp 下，不触碰真实 <prod_data_root>）。
    prod_db = tmp_path / "prod" / "Database" / "library.db"
    prod_db.parent.mkdir(parents=True, exist_ok=True)
    with pytest.raises(ProdDatabaseGuardError):
        run_startup_preflight(prod_db, prod_paths=[str(prod_db)])
    # 守卫在 Database(...) 构造之前：前置校验不应创建/打开该库文件。
    assert not prod_db.exists()


def test_mutex_check_precedes_guard():
    # 顺序不可调换：第二实例场景下第一道 Mutex 就拒绝，不会走到守卫。
    name = _unique_mutex_name()
    first = SingleInstance(name)
    assert first.acquire() is True
    second = SingleInstance(name)
    assert second.acquire() is False
    try:
        with pytest.raises(SingleInstanceError):
            run_startup_preflight(Path("whatever.db"), instance=second)
    finally:
        first.release()


# ---------- 跨进程单实例应用级验证 ----------

def _spawn_holder(name: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, str(HOLDER), name],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )


def test_cross_process_second_instance_rejected_before_business():
    name = _unique_mutex_name()
    holder = _spawn_holder(name)
    try:
        line = holder.stdout.readline().strip()
        assert line == "ACQUIRED", f"第一实例未获取锁：{holder.stderr.read()}"
        # 第二实例（本进程）在加载账户/开库/业务之前被拒绝。
        second = SingleInstance(name)
        assert second.acquire() is False
        assert second.is_second_instance is True
        # 第二实例路径不构造 AppContext、不调用 router/account；此处仅断言
        # 锁被拒后句柄不留存（第二实例不持有 Mutex 句柄）。
        assert second._handle is None
    finally:
        holder.stdin.write("release\n")
        holder.stdin.flush()
        holder.wait(timeout=10)


def test_mutex_reusable_after_clean_child_exit():
    name = _unique_mutex_name()
    holder = _spawn_holder(name)
    line = holder.stdout.readline().strip()
    assert line == "ACQUIRED"
    holder.stdin.write("release\n")
    holder.stdin.flush()
    holder.wait(timeout=10)

    again = SingleInstance(name)
    assert again.acquire() is True
    again.release()


def test_mutex_released_by_os_after_abnormal_child_exit():
    import time

    name = _unique_mutex_name()
    holder = _spawn_holder(name)
    line = holder.stdout.readline().strip()
    assert line == "ACQUIRED"
    # 异常退出：直接 terminate，不走正常 release；由操作系统回收句柄。
    holder.terminate()
    holder.wait(timeout=10)
    assert holder.returncode is not None

    # OS 回收句柄可能有极短延迟；轮询确认最终无需人工清理即可重获。
    acquired = False
    survivor = None
    for _ in range(25):
        survivor = SingleInstance(name)
        if survivor.acquire():
            acquired = True
            break
        survivor.release()
        time.sleep(0.2)
    assert acquired, "异常退出后 OS 未在轮询窗口内释放 Mutex"
    survivor.release()


def test_abandoned_flag_does_not_authorize_resume():
    # 取得 abandoned 锁只是状态标记：骨架不提供任何"直接恢复旧任务"接口，
    # 旧任务能否恢复必须先核查旧任务与远端状态（阶段 1 补偿扫描职责）。
    inst = SingleInstance(_unique_mutex_name())
    inst.abandoned = True
    assert inst.abandoned is True
    assert not hasattr(inst, "resume_old_task")
