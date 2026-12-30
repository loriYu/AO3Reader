"""S-2-R1 隔离边界回归：生产 / 试用根目录分离、不相交检查、试用 context 路径校验、导入分流。

隔离 SQLite + 临时目录；不连正式库、正式资料目录或真实云端。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ncm2.config import (  # noqa: E402
    Ncm2Paths,
    RUNTIME_PRODUCTION,
    RUNTIME_TRIAL,
    TrialPathConflictError,
    load_paths,
    validate_trial_paths,
)
from symlink_seam import create_symlink_or_skip  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    yield QApplication.instance() or QApplication([])


def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NCM2_DATA_DIR", raising=False)
    monkeypatch.delenv("NCM2_TRIAL_DATA_DIR", raising=False)


# --------------------------------------------------------------------------- #
# 二、生产 / 试用根目录分离与不相交检查
# --------------------------------------------------------------------------- #

def test_same_path_trial_rejected(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "root"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "root"))
    with pytest.raises(TrialPathConflictError):
        load_paths(RUNTIME_TRIAL)


def test_trial_inside_production_rejected(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "prod" / "trial"))
    with pytest.raises(TrialPathConflictError):
        load_paths(RUNTIME_TRIAL)


def test_production_inside_trial_rejected(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "trial" / "prod"))
    with pytest.raises(TrialPathConflictError):
        load_paths(RUNTIME_TRIAL)


def test_symlink_overlap_rejected(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    prod = tmp_path / "prod"
    prod.mkdir()
    link = tmp_path / "trial_link"
    create_symlink_or_skip(link, prod, target_is_directory=True)
    monkeypatch.setenv("NCM2_DATA_DIR", str(prod))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(link))
    with pytest.raises(TrialPathConflictError):
        load_paths(RUNTIME_TRIAL)


def test_only_data_dir_set_trial_uses_independent_default(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    # 未设 NCM2_TRIAL_DATA_DIR：试用不得读 NCM2_DATA_DIR，回落独立默认目录。
    trial = load_paths(RUNTIME_TRIAL)
    prod = load_paths(RUNTIME_PRODUCTION)
    assert trial.root != prod.root
    assert trial.root.name == "data_ncm2_trial"
    assert trial.db_path.name == "ncm2_trial.db"
    assert prod.db_path.name == "ncm2.db"


def test_only_trial_dir_set_production_unaffected(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))
    prod = load_paths(RUNTIME_PRODUCTION)
    trial = load_paths(RUNTIME_TRIAL)
    assert trial.root == Path(tmp_path / "trial").resolve()
    # 生产不读试用变量，根仍为默认解析根，不指向试用目录。
    assert prod.root != trial.root


def test_disjoint_trial_load_ok(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))
    trial = load_paths(RUNTIME_TRIAL)
    assert trial.db_path.name == "ncm2_trial.db"


# --------------------------------------------------------------------------- #
# 三、外部注入 context 路径校验
# --------------------------------------------------------------------------- #

def _paths(root: Path, db_name: str) -> Ncm2Paths:
    return Ncm2Paths(
        root=root, library=root / "Library", archive=root / "Archive",
        temp=root / "Temp", db_dir=root / "Database",
        db_path=root / "Database" / db_name, logs=root / "logs",
    )


def test_validate_production_db_rejected(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod2"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "prod"))
    paths = _paths(tmp_path / "prod", "ncm2.db")
    with pytest.raises(TrialPathConflictError):
        validate_trial_paths(paths)


def test_validate_db_outside_root_rejected(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))
    paths = _paths(tmp_path / "trial", "ncm2_trial.db")
    # 手工把库路径挪到根外。
    object.__setattr__(paths, "db_path", tmp_path / "outside" / "ncm2_trial.db")
    with pytest.raises(TrialPathConflictError):
        validate_trial_paths(paths)


def test_validate_symlink_escape_rejected(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    outside = tmp_path / "outside"
    outside.mkdir()
    trial_root = tmp_path / "trial"
    trial_root.mkdir()
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(trial_root))
    lib_link = trial_root / "Library"
    create_symlink_or_skip(lib_link, outside, target_is_directory=True)
    paths = Ncm2Paths(
        root=trial_root, library=lib_link, archive=trial_root / "Archive",
        temp=trial_root / "Temp", db_dir=trial_root / "Database",
        db_path=trial_root / "Database" / "ncm2_trial.db", logs=trial_root / "logs",
    )
    with pytest.raises(TrialPathConflictError):
        validate_trial_paths(paths)


# --------------------------------------------------------------------------- #
# S-2-R2：注入 Context 根目录必须绑定到配置试用根目录
# --------------------------------------------------------------------------- #

def test_injected_independent_root_rejected(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))
    # 独立目录 B：不与生产根重叠，但不属于配置试用根 A，必须拒绝。
    paths = _paths(tmp_path / "other", "ncm2_trial.db")
    with pytest.raises(TrialPathConflictError):
        validate_trial_paths(paths)


def test_injected_matching_root_allowed(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))
    paths = _paths(tmp_path / "trial", "ncm2_trial.db")
    validate_trial_paths(paths)  # 不抛异常即通过


def test_injected_symlink_to_config_root_allowed(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    trial_root = tmp_path / "trial"
    trial_root.mkdir()
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(trial_root))
    link = tmp_path / "trial_link"
    create_symlink_or_skip(link, trial_root, target_is_directory=True)
    paths = _paths(link, "ncm2_trial.db")
    validate_trial_paths(paths)  # 软链解析后指向同一实际目录，允许通过


def test_injected_symlink_to_other_root_rejected(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    trial_root = tmp_path / "trial"
    other = tmp_path / "other"
    trial_root.mkdir()
    other.mkdir()
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(trial_root))
    link = tmp_path / "other_link"
    create_symlink_or_skip(link, other, target_is_directory=True)
    paths = _paths(link, "ncm2_trial.db")
    with pytest.raises(TrialPathConflictError):
        validate_trial_paths(paths)


def test_build_rejects_before_attaching_database(tmp_path, monkeypatch, qapp):
    from ncm2.context import AppContext
    from ncm2.ui.trial_app import build_trial_application

    _clean_env(monkeypatch)
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))
    other = tmp_path / "other"
    other.mkdir()
    paths = _paths(other, "ncm2_trial.db")
    ctx = AppContext(paths=paths)
    with pytest.raises(TrialPathConflictError):
        build_trial_application([], context=ctx)
    # 拒绝发生在 attach_database() 之前：不得先连接 / 创建外部数据库。
    assert not paths.db_path.exists()


def test_build_trial_rejects_external_production_context(tmp_path, monkeypatch, qapp):
    from ncm2.context import AppContext
    from ncm2.ui.trial_app import build_trial_application

    _clean_env(monkeypatch)
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    prod_paths = load_paths(RUNTIME_PRODUCTION)
    ctx = AppContext(paths=prod_paths)
    with pytest.raises(TrialPathConflictError):
        build_trial_application([], context=ctx)


# --------------------------------------------------------------------------- #
# 一、导入分流：只有 trial 提交；production / 非法一律拒绝
# --------------------------------------------------------------------------- #

class _FakeReader:
    def list_tasks(self, **kwargs):
        return []

    def get_result(self, task_id):
        return None


class _FakeScheduler:
    def __init__(self):
        self.calls: list[dict] = []

    def submit(self, **params):
        self.calls.append(params)


def _make_page(monkeypatch, runtime_mode, grant_tasks=None):
    from ncm2.ui.pages.import_page import ImportPage

    monkeypatch.setattr(
        "ncm2.ui.pages.import_page.QMessageBox.warning", lambda *a, **k: None,
    )
    monkeypatch.setattr(
        "ncm2.ui.pages.import_page.QMessageBox.information", lambda *a, **k: None,
    )
    return ImportPage(_FakeReader(), scheduler=_FakeScheduler(), grant_tasks=grant_tasks,
                      runtime_mode=runtime_mode)


def test_production_grant_none_refused(monkeypatch, qapp):
    page = _make_page(monkeypatch, RUNTIME_PRODUCTION, grant_tasks=None)
    page._submit_import(["/x/生产路径.txt"])
    assert page._scheduler.calls == []


def test_production_grant_object_refused(monkeypatch, qapp):
    page = _make_page(monkeypatch, RUNTIME_PRODUCTION, grant_tasks=object())
    page._submit_import(["/x/生产路径.txt"])
    assert page._scheduler.calls == []


def test_trial_grant_none_submits(monkeypatch, qapp):
    page = _make_page(monkeypatch, RUNTIME_TRIAL, grant_tasks=None)
    page._submit_import(["/x/试用路径.txt"])
    assert len(page._scheduler.calls) == 1


def test_illegal_runtime_mode_refused(monkeypatch, qapp):
    page = _make_page(monkeypatch, "production-trial", grant_tasks=None)
    page._submit_import(["/x/非法路径.txt"])
    assert page._scheduler.calls == []
