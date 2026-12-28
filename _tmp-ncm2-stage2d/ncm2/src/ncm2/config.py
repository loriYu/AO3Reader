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
#: 生产正式数据根目录（只读常量；来源读取放宽时作为排除根，不得读写）。
PROD_DATA_ROOT = Path(r"F:\NCM\data_ncm2")
_DEFAULT_DATA_ROOT = PROD_DATA_ROOT

#: 运行形态：生产（默认，既有 fail-closed 闸门链）/ 隔离试用（独立库与独立根目录，
#: 仅用于导入用户自己的测试资料做隔离试用，不是生产形态，不解除任何生产闸门）。
RUNTIME_PRODUCTION = "production"
RUNTIME_TRIAL = "trial"
_RUNTIME_MODES = frozenset({RUNTIME_PRODUCTION, RUNTIME_TRIAL})
#: 隔离试用独立根目录默认名（与生产默认根分开；由 NCM2_TRIAL_DATA_DIR 覆盖，不读 NCM2_DATA_DIR）。
_TRIAL_ROOT_NAME = "data_ncm2_trial"
#: 试用数据库文件名（不得与生产库名相同）。
_TRIAL_DB_NAME = "ncm2_trial.db"
_PROD_DB_NAME = "ncm2.db"


class TrialPathConflictError(RuntimeError):
    """试用根目录与生产根目录重叠 / 越界：fail-closed，不回退生产目录。"""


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
    """生产根目录：沿用既有 ``NCM2_DATA_DIR`` 覆盖，缺省默认根；行为不变。"""
    raw = os.environ.get("NCM2_DATA_DIR")
    return Path(raw).resolve() if raw else _DEFAULT_DATA_ROOT.resolve()


def resolve_runtime_mode() -> str:
    """读取运行形态；未设置或非法一律回退生产，不默认进入隔离试用。"""
    raw = os.environ.get("NCM2_RUNTIME_MODE", "").strip().lower()
    return raw if raw in _RUNTIME_MODES else RUNTIME_PRODUCTION


def _trial_root() -> Path:
    """试用根目录：只读 ``NCM2_TRIAL_DATA_DIR``，**不读 ``NCM2_DATA_DIR``**；缺省独立默认目录。"""
    raw = os.environ.get("NCM2_TRIAL_DATA_DIR")
    return Path(raw).resolve() if raw else (Path.home() / _TRIAL_ROOT_NAME).resolve()


def _norm(p: Path) -> Path:
    try:
        return Path(p).resolve(strict=False)
    except Exception as exc:  # noqa: BLE001 - 解析失败 fail-closed，不放行 / 不回退
        raise TrialPathConflictError(f"路径解析失败: {p}") from exc


def _within(child: Path, root: Path) -> bool:
    child_n, root_n = _norm(child), _norm(root)
    return child_n == root_n or root_n in child_n.parents


def _overlap(a: Path, b: Path) -> bool:
    a_n, b_n = _norm(a), _norm(b)
    return a_n == b_n or a_n in b_n.parents or b_n in a_n.parents


def _check_trial_disjoint(trial_root: Path, prod_root: Path) -> None:
    """试用根与生产根规范化后必须不相交；相同 / 互为父子 / 软链解析后重叠一律拒绝。"""
    if _overlap(trial_root, prod_root):
        raise TrialPathConflictError(
            "试用根目录与生产根目录重叠（相同、互为父子或软链解析后相交），"
            "拒绝以试用形态启动；不得回退生产目录。"
        )


def _build_paths(root: Path, db_name: str) -> Ncm2Paths:
    return Ncm2Paths(
        root=root,
        library=root / "Library",
        archive=root / "Archive",
        temp=root / "Temp",
        db_dir=root / "Database",
        db_path=root / "Database" / db_name,
        logs=root / "logs",
    )


def validate_trial_paths(
    paths: Ncm2Paths, *, prod_root: Path | None = None,
    expected_root: Path | None = None,
) -> None:
    """校验外部注入的试用路径绑定到配置试用根目录，全部落在其内，且不与生产根重叠。

    - root 必须与配置解析出的试用根 ``_trial_root()`` 规范化后一致（软链解析后指向同一
      实际目录可通过；指向其他目录拒绝）；不得允许一个与生产根不重叠、但不属于配置试用根
      的独立目录绕过试用边界；
    - 数据库必须是试用库名（不得指向生产库）；
    - root / Library / Archive / Temp / Database / logs / db_path 均须在试用根内；
    - 与生产根规范化后不相交；任一越界 / 重叠 / 解析失败抛 :class:`TrialPathConflictError`。
    不信任调用方对 context 隔离性的承诺。
    """
    expected_root = _norm(expected_root) if expected_root is not None else _trial_root()
    trial_root = _norm(paths.root)
    if trial_root != expected_root:
        raise TrialPathConflictError(
            f"注入 Context 根目录 {paths.root} 与配置试用根目录 {expected_root} 不一致，拒绝装配。"
        )
    if paths.db_path.name != _TRIAL_DB_NAME:
        raise TrialPathConflictError(
            f"试用数据库必须为 {_TRIAL_DB_NAME}，实际为 {paths.db_path.name!r}（不得指向生产数据库）。"
        )
    for label, child in (
        ("library", paths.library), ("archive", paths.archive),
        ("temp", paths.temp), ("db_dir", paths.db_dir), ("logs", paths.logs),
        ("db_path", paths.db_path),
    ):
        if not _within(child, trial_root):
            raise TrialPathConflictError(f"试用路径 {label} 越出试用根目录: {child}")
    prod = _norm(prod_root) if prod_root is not None else _resolve_root()
    _check_trial_disjoint(trial_root, prod)


def load_paths(mode: str = RUNTIME_PRODUCTION) -> Ncm2Paths:
    """构造隔离路径对象；默认与旧版正式数据根隔离。

    隔离试用（``mode=``RUNTIME_TRIAL``）使用独立环境变量根目录与独立库文件名，
    与生产形态目录不相交；路径仍只落在该根内。生产形态解析行为保持不变。
    """
    if mode == RUNTIME_TRIAL:
        trial_root = _trial_root()
        prod_root = _resolve_root()
        _check_trial_disjoint(trial_root, prod_root)
        return _build_paths(trial_root, _TRIAL_DB_NAME)
    return _build_paths(_resolve_root(), _PROD_DB_NAME)
