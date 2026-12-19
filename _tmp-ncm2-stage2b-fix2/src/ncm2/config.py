"""隔离环境配置。

2.0 骨架只使用独立隔离数据目录，不读取、不写入旧版正式配置与正式数据。
隔离根目录可由环境变量 ``NCM2_DATA_DIR`` 覆盖；默认落在 ``F:\\NCM\\data_ncm2``。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# 旧版正式数据根目录（只读常量，2.0 骨架不得作为读写目标）。
LEGACY_DATA_ROOT = Path(r"F:\NCM\data")
_DEFAULT_DATA_ROOT = Path(r"F:\NCM\data_ncm2")


@dataclass(frozen=True)
class Ncm2Paths:
    """2.0 隔离工程使用的目录与文件路径。"""

    root: Path
    library: Path          # 隔离资料目录（测试资料，非正式 Library）
    archive: Path          # 隔离归档暂存目录
    temp: Path             # 隔离临时目录
    db_dir: Path           # 隔离库目录
    db_path: Path          # 隔离 SQLite 库文件（M1 落地）
    logs: Path             # 隔离日志目录

    def ensure_dirs(self) -> None:
        """创建缺失的隔离目录；不触碰旧版正式目录。"""
        for p in (self.root, self.library, self.archive, self.temp,
                  self.db_dir, self.logs):
            p.mkdir(parents=True, exist_ok=True)


def _resolve_root() -> Path:
    raw = os.environ.get("NCM2_DATA_DIR")
    return Path(raw).resolve() if raw else _DEFAULT_DATA_ROOT.resolve()


def load_paths() -> Ncm2Paths:
    """构造隔离路径对象；默认与旧版正式数据根隔离。"""
    root = _resolve_root()
    paths = Ncm2Paths(
        root=root,
        library=root / "Library",
        archive=root / "Archive",
        temp=root / "Temp",
        db_dir=root / "Database",
        db_path=root / "Database" / "ncm2.db",
        logs=root / "logs",
    )
    return paths
