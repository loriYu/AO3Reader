"""NCM 2.0 桌面入口（批次 A 只读浏览 + 批次 B 本地整理写回）。

启动隔离内测桌面版本：主窗口、资料列表（搜索 / 筛选 / 排序 / 多选）、
资料详情（只读汇总 + 本地编辑入口）、任务中心只读页、操作记录页。

口径：
- 只读写隔离库 ``F:\\NCM\\data_ncm2``，不连接正式库 / 云端；
- 本批仅开放隔离库内本地元数据整理（标题 / 作者 / 完结 / 标签 / 简介 / 分级），
  所有写回经 M5b 统一执行入口，批量任务经 M6 任务中心；不含上传、删除、
  归档替换、正式数据迁移入口；
- ``--seed`` 仅向隔离库写入内置样例资料便于内测浏览，默认不播种。

装配（``create_application``）与事件循环（``main`` -> ``exec``）分离，便于
离线测试只构造控件、不进入 Qt 事件循环。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))


def create_application(argv: Sequence[str] | None = None, *, seed: bool = False, signing_store=None):
    """构造应用装配对象（不进入事件循环）。

    ``signing_store`` 为受控装配注入接缝（测试 / 受控装配）；生产形态由
    ``Ncm2Application`` 解析持久可信 Store，不默认使用进程内临时材料。
    """
    from ncm2.ui.app import Ncm2Application

    return Ncm2Application(argv, seed=seed, signing_store=signing_store)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    seed = "--seed" in argv
    trial = "--trial" in argv
    if seed:
        argv = [a for a in argv if a != "--seed"]
    if trial:
        argv = [a for a in argv if a != "--trial"]

    # 运行形态：显式 --trial 进入隔离试用；否则 app.run 读 NCM2_RUNTIME_MODE，
    # 非法 / 未设置回退生产形态。生产装配链保持既有 fail-closed，试用不绕过闸门。
    from ncm2.ui.app import run

    return run(argv, seed=seed, runtime_mode="trial" if trial else None)


if __name__ == "__main__":
    raise SystemExit(main())
