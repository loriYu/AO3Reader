"""D7 批次 E4-R1：Vault 口令验证与初始化流程定向测试（隔离库 + 假凭据）。

覆盖任务书二：
- 首次初始化、初始化后正确口令解锁、错误口令拒绝；
- 已有凭据情况下错误口令拒绝；错误口令后 ``unlocked=False`` 且不能新增凭据；
- lock 后再次读取拒绝；重新正确口令可解锁；
- 验证材料缺失 / 损坏 fail-closed；重复初始化拒绝；空口令拒绝；
- 落库验证材料不含口令明文；不承诺内存物理清零；不声称兼容仓外旧版 crypto.py。

不连真实云盘、不使用真实凭据。
"""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.core import crypto  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library.orm import CredentialEntryRow, VaultMetaRow  # noqa: E402
from ncm2.security.vault import (  # noqa: E402
    VaultConflictError,
    VaultLockedError,
    VaultNotInitializedError,
    VaultService,
)

_TEST_ITERATIONS = 1_000


def _fake_secret(label: str) -> str:
    return f"fake-{label}-{secrets.token_urlsafe(16)}"


def _make_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    return db


# ------------------------------------------------------------ crypto 验证材料纯函数


def test_verifier_roundtrip_and_wrong_password_rejected() -> None:
    verifier = crypto.make_password_verifier("correct-pw", iterations=_TEST_ITERATIONS)
    assert crypto.verify_password("correct-pw", verifier) is True
    assert crypto.verify_password("wrong-pw", verifier) is False


def test_verifier_corrupt_material_returns_false() -> None:
    verifier = crypto.make_password_verifier("pw", iterations=_TEST_ITERATIONS)
    bad = dict(verifier, verifier="not-base64!!")
    assert crypto.verify_password("pw", bad) is False
    assert crypto.verify_password("pw", {}) is False
    assert crypto.verify_password("pw", None) is False


# ------------------------------------------------------------ 初始化 / 解锁流程


def test_initialize_marks_initialized_and_unlocked(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    assert vault.is_initialized is False
    assert vault.unlocked is False
    vault.initialize("pw")
    assert vault.is_initialized is True
    assert vault.unlocked is True
    db.close()


def test_unlock_before_initialize_rejected(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    with pytest.raises(VaultNotInitializedError):
        vault.unlock("pw")
    assert vault.unlocked is False
    db.close()


def test_duplicate_initialize_rejected(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    with pytest.raises(VaultConflictError):
        vault.initialize("another-pw")
    db.close()


def test_reopen_unlock_correct_password(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    first = VaultService(db, iterations=_TEST_ITERATIONS)
    first.initialize("pw")
    secret = _fake_secret("reopen")
    view = first.add_credential(backend="cloudreve", account="u1", purpose="read", secret=secret)
    # 模拟重开：同库新建服务实例，凭正确口令解锁。
    reopened = VaultService(db, iterations=_TEST_ITERATIONS)
    assert reopened.is_initialized is True
    reopened.unlock("pw")
    assert reopened.unlocked is True
    assert reopened.read_secret(view.credential_id) == secret
    db.close()


def test_reopen_wrong_password_rejected_and_not_unlocked(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    first = VaultService(db, iterations=_TEST_ITERATIONS)
    first.initialize("pw")
    first.add_credential(backend="cloudreve", account="u1", purpose="read", secret=_fake_secret("x"))

    reopened = VaultService(db, iterations=_TEST_ITERATIONS)
    with pytest.raises(VaultLockedError):
        reopened.unlock("wrong-password")
    assert reopened.unlocked is False
    assert reopened._password is None  # noqa: SLF001
    db.close()


def test_wrong_password_cannot_add_credential(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    first = VaultService(db, iterations=_TEST_ITERATIONS)
    first.initialize("pw")
    first.add_credential(backend="cloudreve", account="u1", purpose="read", secret=_fake_secret("seed"))

    reopened = VaultService(db, iterations=_TEST_ITERATIONS)
    with pytest.raises(VaultLockedError):
        reopened.unlock("wrong")
    # 错误口令不得导致新增凭据使用错误口令加密。
    with pytest.raises(VaultLockedError):
        reopened.add_credential(backend="cloudreve", account="u2", purpose="read",
                                 secret=_fake_secret("should-not-store"))
    with db.session() as s:
        entries = list(s.query(CredentialEntryRow).all())
    assert len(entries) == 1
    db.close()


def test_corrupt_verifier_material_fail_closed(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    # 破坏落库验证材料。
    with db.session() as s:
        meta = s.get(VaultMetaRow, "default")
        meta.verifier_b64 = "corrupted-value"
    reopened = VaultService(db, iterations=_TEST_ITERATIONS)
    with pytest.raises(VaultLockedError):
        reopened.unlock("pw")
    assert reopened.unlocked is False
    db.close()


def test_missing_verifier_material_fail_closed(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    with db.session() as s:
        meta = s.get(VaultMetaRow, "default")
        meta.verifier_b64 = ""
        meta.salt_b64 = ""
    reopened = VaultService(db, iterations=_TEST_ITERATIONS)
    with pytest.raises(VaultNotInitializedError):
        reopened.unlock("pw")
    db.close()


def test_lock_read_rejected_then_reopen(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    secret = _fake_secret("lock")
    view = vault.add_credential(backend="cloudreve", account="u1", purpose="read", secret=secret)
    vault.lock()
    assert vault.unlocked is False
    with pytest.raises(VaultLockedError):
        vault.read_secret(view.credential_id)
    # 重新正确口令解锁后可再读。
    vault.unlock("pw")
    assert vault.read_secret(view.credential_id) == secret
    db.close()


def test_empty_password_rejected(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    with pytest.raises(crypto.CryptoInvalidKeyError):
        vault.initialize("")
    vault.initialize("pw")
    with pytest.raises(crypto.CryptoInvalidKeyError):
        vault.unlock("")
    db.close()


def test_stored_verifier_does_not_leak_password(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    password = "superseeded-master-password-9f3"
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize(password)
    with db.session() as s:
        meta = s.get(VaultMetaRow, "default")
        blob = f"{meta.salt_b64}|{meta.verifier_b64}|{meta.iterations}"
    assert password not in blob
    db.close()
