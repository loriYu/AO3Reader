"""NCM 2.0 桌面入口（批次 A：本地只读浏览）。

启动隔离内测桌面版本：主窗口、资料列表、搜索筛选排序、只读详情、任务中心只读页。

口径：
- 只读写隔离库 ``F:\\NCM\\data_ncm2``，不连接正式库 / 云端；
- 不带写回、上传、删除、归档替换入口；
- ``--seed`` 仅向隔离库写入内置样例资料便于内测浏览，默认不播种。

装配（``create_application``）与事件循环（``main`` -> ``exec``）分离，便于
离线测试只构造控件、不进入 Qt 事件循环。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))


def create_application(argv: Sequence[str] | None = None, *, seed: bool = False):
    """构造应用装配对象（不进入事件循环）。"""
    from ncm2.ui.app import Ncm2Application

    return Ncm2Application(argv, seed=seed)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    seed = "--seed" in argv
    if seed:
        argv = [a for a in argv if a != "--seed"]

    app = create_application(argv, seed=seed)
    try:
        return app.exec()
    finally:
        app.close()


if __name__ == "__main__":
    raise SystemExit(main())
