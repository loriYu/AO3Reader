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

#: 运行形态：生产（默认，既有 fail-closed 闸门链）/ 隔离试用（独立库与独立根目录，
#: 仅用于导入用户自己的测试资料做隔离试用，不是生产形态，不解除任何生产闸门）。
RUNTIME_PRODUCTION = "production"
RUNTIME_TRIAL = "trial"
_RUNTIME_MODES = frozenset({RUNTIME_PRODUCTION, RUNTIME_TRIAL})
#: 隔离试用独立根目录默认名（与生产默认根分开；可由 NCM2_DATA_DIR 覆盖）。
_TRIAL_ROOT_NAME = "data_ncm2_trial"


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


def resolve_runtime_mode() -> str:
    """读取运行形态；未设置或非法一律回退生产，不默认进入隔离试用。"""
    raw = os.environ.get("NCM2_RUNTIME_MODE", "").strip().lower()
    return raw if raw in _RUNTIME_MODES else RUNTIME_PRODUCTION


def _trial_default_root() -> Path:
    raw = os.environ.get("NCM2_DATA_DIR")
    return Path(raw).resolve() if raw else (Path.home() / _TRIAL_ROOT_NAME).resolve()


def load_paths(mode: str = RUNTIME_PRODUCTION) -> Ncm2Paths:
    """构造隔离路径对象；默认与旧版正式数据根隔离。

    隔离试用（``mode=``RUNTIME_TRIAL``）使用独立根目录与独立库文件名，
    与生产形态目录分开；路径仍只落在该根内。
    """
    root = _trial_default_root() if mode == RUNTIME_TRIAL else _resolve_root()
    db_name = "ncm2_trial.db" if mode == RUNTIME_TRIAL else "ncm2.db"
    paths = Ncm2Paths(
        root=root,
        library=root / "Library",
        archive=root / "Archive",
        temp=root / "Temp",
        db_dir=root / "Database",
        db_path=root / "Database" / db_name,
        logs=root / "logs",
    )
    return paths
