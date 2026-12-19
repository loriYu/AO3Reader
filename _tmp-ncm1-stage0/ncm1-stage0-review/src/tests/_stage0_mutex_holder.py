"""阶段 0 跨进程 Mutex 持有端子进程（隔离验证专用，不进生产链路）。

被 ``test_stage0_guards.py`` 以子进程方式启动：
- acquire 成功后向 stdout 写一行 ``ACQUIRED`` 并 flush；
- 阻塞等待 stdin 一行：收到 ``release`` 正常释放退出；stdin 被关闭或进程被
   terminate 即异常退出路径，由操作系统回收 Mutex 句柄。

用法（测试通过 subprocess 调用，不手工运行）::

    python _stage0_mutex_holder.py [mutex_name]
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.core.single_instance import SingleInstance  # noqa: E402


def main() -> int:
    name = sys.argv[1] if len(sys.argv) > 1 else os.environ.get(
        "NCM_STAGE0_MUTEX_NAME", SingleInstance().name
    )
    inst = SingleInstance(name)
    if not inst.acquire():
        print("SECOND", flush=True)
        return 2

    print("ACQUIRED", flush=True)
    try:
        # 阻塞等待 stdin 指令；读到 EOF（父进程关闭管道）也正常退出。
        line = sys.stdin.readline()
        if line.strip() == "release":
            return 0
        return 0
    finally:
        inst.release()


if __name__ == "__main__":
    raise SystemExit(main())
