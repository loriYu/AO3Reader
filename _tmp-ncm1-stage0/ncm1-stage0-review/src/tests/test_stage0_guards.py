"""阶段 0 隔离骨架自动化测试（不起 HTTP、不连真实云盘、不写正式库）。

覆盖：
- 正式库路径守卫：隔离路径通过，命中正式清单拒绝；
- 单实例 Mutex：第一实例获取成功，第二实例拒绝，释放后可再获取；
- 上传前审计：JSONL 字段齐全且脱敏；
- 隔离脚手架：临时 data_root/config/db 不命中正式清单。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.core.guards import (  # noqa: E402
    ProdDatabaseGuardError,
    assert_not_prod_db,
    default_prod_paths,
    is_prod_db,
)
from novelcloud.core.single_instance import SingleInstance  # noqa: E402
from novelcloud.core.audit import UploadAudit  # noqa: E402
from novelcloud.config import Config  # noqa: E402


# ---------- 正式库路径守卫 ----------

def test_isolation_db_path_passes_guard(tmp_path):
    iso_db = tmp_path / "data" / "Database" / "library.db"
    iso_db.parent.mkdir(parents=True, exist_ok=True)
    resolved = assert_not_prod_db(iso_db)
    assert resolved == iso_db.resolve()
    assert not is_prod_db(iso_db)


def test_prod_db_path_rejected(tmp_path):
    prod = tmp_path / "prod" / "Database" / "library.db"
    prod.parent.mkdir(parents=True, exist_ok=True)
    with pytest.raises(ProdDatabaseGuardError, match="正式生产库"):
        assert_not_prod_db(prod, prod_paths=[str(prod)])


def test_prod_db_parent_dir_rejected(tmp_path):
    prod_dir = tmp_path / "prod" / "Database"
    prod_dir.mkdir(parents=True, exist_ok=True)
    other = prod_dir / "other.db"
    assert is_prod_db(other, prod_paths=[str(prod_dir / "library.db")])
    with pytest.raises(ProdDatabaseGuardError):
        assert_not_prod_db(other, prod_paths=[str(prod_dir / "library.db")])


def test_default_prod_paths_nonempty():
    # 默认清单至少含已知正式库位置；不依赖环境变量才能识别。
    assert default_prod_paths()


def test_relative_isolation_path_passes_guard(tmp_path, monkeypatch):
    # 相对路径经规范化后比对；隔离目录下的相对库路径不应命中清单。
    monkeypatch.chdir(tmp_path)
    rel_db = Path("data/Database/library.db")
    (tmp_path / "data" / "Database").mkdir(parents=True, exist_ok=True)
    resolved = assert_not_prod_db(rel_db)
    assert resolved.is_absolute()
    assert not is_prod_db(rel_db)


def test_parent_traversal_normalized_before_match(tmp_path):
    # 含 ``..`` 的路径规范化折叠后仍指向正式库目录，必须命中。
    prod_dir = tmp_path / "prod" / "Database"
    prod_dir.mkdir(parents=True, exist_ok=True)
    prod_db = prod_dir / "library.db"
    traversal = prod_dir / ".." / "Database" / "library.db"
    assert is_prod_db(traversal, prod_paths=[str(prod_db)])


def test_env_prod_paths_appended(monkeypatch, tmp_path):
    # 环境变量追加的正式库路径清单同样生效。
    extra = tmp_path / "env_prod" / "Database" / "library.db"
    extra.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("NCM_PROD_DB_PATHS", str(extra))
    assert is_prod_db(extra)
    with pytest.raises(ProdDatabaseGuardError):
        assert_not_prod_db(extra)


def test_symlink_target_resolves(tmp_path):
    # 符号链接指向正式库时，resolve() 解析到真实目标后必须命中。
    prod_db = tmp_path / "real" / "Database" / "library.db"
    prod_db.parent.mkdir(parents=True, exist_ok=True)
    link = tmp_path / "link" / "library.db"
    try:
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(prod_db)
    except OSError as exc:
        # 当前 Windows 环境未开启符号链接权限：记录限制，跳过真实建链。
        pytest.skip(f"symlink 未获权限，跳过真实链接创建：{exc}")
    assert is_prod_db(link, prod_paths=[str(prod_db)])


# ---------- 单实例 Mutex ----------

def test_single_instance_second_instance_rejected():
    import uuid
    name = f"Local\\NCM_STAGE0_UNIT_{uuid.uuid4().hex[:10]}"
    inst1 = SingleInstance(name)
    assert inst1.acquire() is True
    assert inst1.is_second_instance is False
    try:
        inst2 = SingleInstance(name)
        assert inst2.acquire() is False
        assert inst2.is_second_instance is True
    finally:
        inst1.release()


def test_mutex_reusable_after_release():
    import uuid
    name = f"Local\\NCM_STAGE0_UNIT_{uuid.uuid4().hex[:10]}"
    inst1 = SingleInstance(name)
    assert inst1.acquire() is True
    inst1.release()
    inst2 = SingleInstance(name)
    assert inst2.acquire() is True
    inst2.release()


def test_abandoned_flag_does_not_authorize_resume():
    # abandoned 仅为状态标记；取得锁/遗留 abandoned 不代表旧任务可安全恢复，
    # 恢复前必须核查远端状态（方案 §7.2.1、T-INT-19）。
    inst = SingleInstance()
    inst.abandoned = True
    assert inst.abandoned is True
    # 旧任务能否恢复不由本 Mutex 骨架判定；此处不提供任何"直接恢复"接口。
    assert not hasattr(inst, "resume_old_task")


# ---------- 上传前审计 ----------

def test_upload_audit_records_fields_and_masks_secret(tmp_path):
    audit = UploadAudit(tmp_path / "audit")
    audit.record(
        account_id=1,
        target_dir="_ncm_test/小说书库",
        task_id="task-123",
        action="before_upload",
        result="queued",
        extra={"refresh_token": "secret-token-abc"},
    )
    rows = audit.read_all()
    assert len(rows) == 1
    row = rows[0]
    assert row["account_id"] == "1"
    assert row["task_id"] == "task-123"
    assert row["action"] == "before_upload"
    assert row["result"] == "queued"
    # 明文凭据不得落审计文件
    raw = audit.path.read_text(encoding="utf-8")
    assert "secret-token-abc" not in raw


def test_isolation_config_and_db_outside_prod_list(tmp_path):
    data = tmp_path / "ncm_stage0"
    cfg = Config({"data_root": str(data)}, path=tmp_path / "config.json")
    cfg.ensure_dirs()
    assert not is_prod_db(cfg.db_path)
    assert_not_prod_db(cfg.db_path)
