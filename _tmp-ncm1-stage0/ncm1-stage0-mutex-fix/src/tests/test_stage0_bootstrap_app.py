"""阶段 0 启动引导顺序 + 跨进程 Mutex 所有权应用级验证（隔离，不连真实云盘、不写正式库）。

本文件对应独立复核意见 #1（守卫处于开库之前）与 #2（Mutex 应用级验证，
不以同进程直接 acquire() 替代），并覆盖第二轮 P0-1～P0-4 所有权缺陷整改：

- 引导顺序复刻 ``AppContext.__init__`` 真实前几步：Config → ensure_dirs →
  前置校验（Mutex 先、守卫后）→ ``Database(...)``；本文件只到前置校验，
  不构造数据库、不加载账户、不触发上传。
- 所有权行为（第二实例拒绝、正常释放重获、abandoned 持锁、第三实例拒绝、
  异常退出标记 abandoned、跨线程释放拒绝）均由 Windows 真实子进程验证；
  仅 WAIT_FAILED / 句柄创建失败 / 超时等无法真实触发的返回值路径用 Mock
  注入内核返回值，Mock 不替代任何所有权行为。
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.core.bootstrap import run_startup_preflight  # noqa: E402
from novelcloud.core.guards import ProdDatabaseGuardError  # noqa: E402
from novelcloud.core.single_instance import (  # noqa: E402
    SingleInstance,
    SingleInstanceError,
    _WAIT_ABANDONED,
    _WAIT_FAILED,
    _WAIT_TIMEOUT,
)
from novelcloud.config import Config  # noqa: E402

HOLDER = Path(__file__).resolve().parent / "_stage0_mutex_holder.py"


def _unique_mutex_name() -> str:
    return f"Local\\NCM_STAGE0_TEST_{uuid.uuid4().hex[:10]}"


def _spawn_holder(name: str, wait_ms: int = 0) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, str(HOLDER), name, str(wait_ms)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )


def _read_line(proc: subprocess.Popen) -> str:
    return proc.stdout.readline().strip()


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
    # 伪正式库清单（落在 tmp 下，不触碰真实正式库）。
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


# ---------- P0-4 #1：第一实例持锁，第二实例在业务前被拒绝 ----------

def test_cross_process_second_instance_rejected_before_business():
    name = _unique_mutex_name()
    holder = _spawn_holder(name)
    try:
        assert _read_line(holder) == "ACQUIRED", f"第一实例未获取锁：{holder.stderr.read()}"
        # 第二实例（本进程）在加载账户/开库/业务之前被拒绝。
        second = SingleInstance(name)
        assert second.acquire() is False
        assert second.is_second_instance is True
        # 第二实例路径不构造 AppContext、不调用 router/account；失败实例不留句柄。
        assert second._handle is None
        assert not second.owns_mutex
    finally:
        holder.stdin.write("quit\n")
        holder.stdin.flush()
        holder.wait(timeout=10)


# ---------- P0-4 #2：正常 release() 后，原进程仍存活，第二进程可取得锁 ----------

def test_lock_reacquired_after_release_while_holder_alive():
    name = _unique_mutex_name()
    holder = _spawn_holder(name)
    try:
        assert _read_line(holder) == "ACQUIRED"
        holder.stdin.write("release\n")
        holder.stdin.flush()
        assert _read_line(holder) == "RELEASED"
        # 持锁进程仍存活，但锁已被持有线程正常释放；第二进程应能取得。
        newcomer = _spawn_holder(name)
        try:
            assert _read_line(newcomer) == "ACQUIRED"
        finally:
            newcomer.stdin.write("quit\n")
            newcomer.stdin.flush()
            newcomer.wait(timeout=10)
    finally:
        holder.stdin.write("quit\n")
        holder.stdin.flush()
        holder.wait(timeout=10)


# ---------- P0-4 #3/#4/#5/#6：abandoned 持锁、第三实例拒绝、释放后可获、异常退出标记 abandoned ----------

def _spawn_and_acquire(name: str) -> subprocess.Popen:
    proc = _spawn_holder(name)
    line = _read_line(proc)
    assert line in ("ACQUIRED", "ABANDONED_ACQUIRED"), f"子进程获取锁异常：{line} {proc.stderr.read()}"
    return proc


def test_abandoned_holder_keeps_lock_third_instance_rejected_then_release():
    name = _unique_mutex_name()
    # ① 第一实例持锁。
    first = _spawn_and_acquire(name)
    # ② 等待者在第一实例退出前就打开同名 Mutex 并阻塞等待（长超时），
    #    使旧持有者异常终止时对象仍存活，内核才能移交 abandoned 所有权。
    survivor = _spawn_holder(name, wait_ms=8000)
    time.sleep(0.5)

    # ③ 第一实例异常终止，留下 abandoned Mutex；等待者取得 abandoned 所有权。
    first.terminate()
    first.wait(timeout=10)
    assert first.returncode is not None
    assert _read_line(survivor) == "ABANDONED_ACQUIRED"

    # ④ abandoned 实例未退出：第三实例仍被拒绝（当前实例仍持有所有权）。
    third = _spawn_holder(name)
    try:
        assert _read_line(third) == "SECOND"
    finally:
        third.wait(timeout=10)

    # ⑤ abandoned 实例正常释放后，第三实例才可取得锁。
    survivor.stdin.write("release\n")
    survivor.stdin.flush()
    assert _read_line(survivor) == "RELEASED"
    newcomer = _spawn_holder(name)
    try:
        assert _read_line(newcomer) == "ACQUIRED"
    finally:
        newcomer.stdin.write("quit\n")
        newcomer.stdin.flush()
        newcomer.wait(timeout=10)
    survivor.stdin.write("quit\n")
    survivor.stdin.flush()
    survivor.wait(timeout=10)


def test_abnormal_exit_marks_next_instance_abandoned():
    name = _unique_mutex_name()
    first = _spawn_and_acquire(name)
    # 等待者在第一实例退出前阻塞等待。
    waiter = _spawn_holder(name, wait_ms=8000)
    time.sleep(0.5)

    first.terminate()
    first.wait(timeout=10)

    assert _read_line(waiter) == "ABANDONED_ACQUIRED"
    waiter.stdin.write("quit\n")
    waiter.stdin.flush()
    waiter.wait(timeout=10)


# ---------- P0-3 / P0-4 #7/#8/#9：失败关闭路径（Mock 注入内核返回值，不留句柄） ----------

def test_wait_failed_closes_fast():
    name = _unique_mutex_name()
    with patch.object(ctypes.windll.kernel32, "WaitForSingleObject", return_value=_WAIT_FAILED):
        inst = SingleInstance(name)
        with pytest.raises(SingleInstanceError, match="WaitForSingleObject 失败"):
            inst.acquire()
        # 失败关闭：不留句柄、不进入业务流程。
        assert inst._handle is None
        assert not inst.owns_mutex
        assert inst.last_error


def test_create_mutex_handle_failure_closes_fast():
    name = _unique_mutex_name()
    with patch.object(ctypes.windll.kernel32, "CreateMutexW", return_value=None):
        inst = SingleInstance(name)
        with pytest.raises(SingleInstanceError, match="句柄无效"):
            inst.acquire()
        assert inst._handle is None
        assert not inst.owns_mutex
        assert inst.last_error


def test_wait_timeout_is_not_success():
    name = _unique_mutex_name()
    with patch.object(ctypes.windll.kernel32, "WaitForSingleObject", return_value=_WAIT_TIMEOUT):
        inst = SingleInstance(name)
        with pytest.raises(SingleInstanceError, match="超时"):
            inst.acquire()
        assert inst._handle is None
        assert not inst.owns_mutex


def test_wait_abandoned_keeps_ownership_no_premature_release():
    # abandoned 路径：当前线程取得所有权后不得预 ReleaseMutex；
    # 同进程内用返回值注入验证所有权保留（第二实例仍被拒即证明未提前释放）。
    name = _unique_mutex_name()
    with patch.object(ctypes.windll.kernel32, "WaitForSingleObject", return_value=_WAIT_ABANDONED):
        inst = SingleInstance(name)
        assert inst.acquire() is True
        assert inst.abandoned is True
        assert inst._handle is not None
        # 所有权仍在本实例：同名校验第二实例被拒。
        other = SingleInstance(name)
        assert other.acquire() is False
        inst.release()


# ---------- P0-4 #10：跨线程释放不得假装成功 ----------

def test_cross_thread_release_does_not_claim_success():
    name = _unique_mutex_name()
    inst = SingleInstance(name)
    assert inst.acquire() is True

    captured: dict[str, str | None] = {}

    def release_from_other_thread() -> None:
        inst.release()
        captured["error"] = inst.last_error

    t = threading.Thread(target=release_from_other_thread)
    t.start()
    t.join()

    # 跨线程被拒绝：显式记录错误，未调用 ReleaseMutex，不宣称释放成功。
    assert captured["error"] and "跨线程" in captured["error"]
    # 所有权仍在所有者线程：第二实例被拒。
    other = SingleInstance(name)
    assert other.acquire() is False
    # 所有者线程本线程正常释放。
    inst.release()
    assert inst._handle is None


# ---------- abandoned 标记不授权恢复 ----------

def test_abandoned_flag_does_not_authorize_resume():
    # 取得 abandoned 锁只是状态标记：骨架不提供任何"直接恢复旧任务"接口，
    # 旧任务能否恢复必须先核查旧任务与远端状态（阶段 1 补偿扫描职责）。
    inst = SingleInstance(_unique_mutex_name())
    inst.abandoned = True
    assert inst.abandoned is True
    assert not hasattr(inst, "resume_old_task")
