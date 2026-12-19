"""阶段 0 跨进程 Mutex 持有端子进程（隔离验证专用，不进生产链路）。

被 ``test_stage0_bootstrap_app.py`` 以子进程方式启动，指令协议（stdin 一行）：

- acquire 成功后向 stdout 写一行 ``ACQUIRED``；若取得的是 abandoned 锁，
  写 ``ABANDONED_ACQUIRED`` 并同时置 ``abandoned`` 状态；
- ``release``：持有线程正常 ReleaseMutex 后保持进程存活，输出 ``RELEASED``，
  再等待 ``quit``；
- ``quit``：退出（finally 兜底 release，幂等）；
- stdin EOF 或被 terminate：异常退出路径，由操作系统回收 Mutex 句柄。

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
    wait_ms = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    inst = SingleInstance(name, wait_ms=wait_ms)
    if not inst.acquire():
        print("SECOND", flush=True)
        return 2

    print("ABANDONED_ACQUIRED" if inst.abandoned else "ACQUIRED", flush=True)
    try:
        while True:
            line = sys.stdin.readline()
            if line == "":
                # EOF：父进程关闭管道，按退出路径收尾。
                return 0
            cmd = line.strip()
            if cmd == "release":
                inst.release()
                print("RELEASED", flush=True)
            elif cmd == "quit":
                return 0
            else:
                print("UNKNOWN", flush=True)
    finally:
        inst.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
