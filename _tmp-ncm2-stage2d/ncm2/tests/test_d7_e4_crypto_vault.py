"""D7 批次 E4：凭据 Vault 与加密核心隔离测试（隔离库 + 假凭据）。

不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不使用真实凭据；所有 secret 均为专门生成的
假凭据。覆盖任务书二 / 裁决 1：

- crypto 往返、错口令 fail-closed、损坏 fail-closed、空口令拒绝、版本化格式；
- Vault 未解锁 fail-closed；创建 / 读取 / 更新 / 吊销 / 过期 / 轮换 / 状态查询；
- 后端 + 账户 + 用途隔离，同范围不覆盖；
- 落库不含明文；解密失败 / 载荷损坏拒绝；终态不可复活；
- 异常 / 视图不回显完整密钥。
"""

from __future__ import annotations

import json
import secrets
from pathlib import Path
from typing import Any

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.core import crypto  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library.orm import (  # noqa: E402
    CRED_STATUS_ACTIVE,
    CRED_STATUS_EXPIRED,
    CRED_STATUS_REVOKED,
    CRED_STATUS_ROTATED,
    CredentialEntryRow,
)
from ncm2.security.vault import (  # noqa: E402
    VaultConflictError,
    VaultDecryptError,
    VaultLockedError,
    VaultNotFoundError,
    VaultService,
    VaultTerminalError,
)

#: 测试注入低 PBKDF2 轮次提速；产品默认基线仍是 600,000。
_TEST_ITERATIONS = 1_000


def _fake_secret(label: str) -> str:
    return f"fake-{label}-{secrets.token_urlsafe(16)}"


def _make_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    return db


# ============================================================ crypto 核心


def test_crypto_roundtrip() -> None:
    plain = _fake_secret("roundtrip")
    packed = crypto.encrypt(plain, "pw", iterations=_TEST_ITERATIONS)
    assert crypto.decrypt(packed, "pw") == plain


def test_crypto_wrong_password_fail_closed() -> None:
    packed = crypto.encrypt(_fake_secret("a"), "correct", iterations=_TEST_ITERATIONS)
    with pytest.raises(crypto.CryptoInvalidKeyError):
        crypto.decrypt(packed, "wrong")


def test_crypto_corrupt_pack_fail_closed() -> None:
    packed = crypto.encrypt(_fake_secret("c"), "pw", iterations=_TEST_ITERATIONS)
    with pytest.raises(crypto.CryptoCorruptError):
        crypto.decrypt(packed + "XX", "pw")


def test_crypto_empty_password_rejected() -> None:
    with pytest.raises(crypto.CryptoInvalidKeyError):
        crypto.encrypt("x", "")


def test_crypto_versioned_pack_contains_algorithm_fields() -> None:
    packed = crypto.encrypt(_fake_secret("v"), "pw", iterations=_TEST_ITERATIONS)
    import base64
    raw = json.loads(base64.urlsafe_b64decode(packed + "=" * (-len(packed) % 4)))
    assert raw["v"] == crypto.CRYPTO_VERSION
    assert raw["alg"] == crypto.ALGORITHM
    assert raw["it"] == _TEST_ITERATIONS
    assert raw["salt"] and raw["ct"]


def test_crypto_pack_does_not_leak_plaintext() -> None:
    plain = _fake_secret("leak")
    packed = crypto.encrypt(plain, "pw", iterations=_TEST_ITERATIONS)
    assert plain not in packed


def test_crypto_empty_string_plaintext_roundtrip() -> None:
    packed = crypto.encrypt("", "pw", iterations=_TEST_ITERATIONS)
    assert crypto.decrypt(packed, "pw") == ""


# ============================================================ Vault 会话


def test_vault_locked_read_and_write_fail_closed(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    assert vault.unlocked is False
    with pytest.raises(VaultLockedError):
        vault.add_credential(backend="cloudreve", account="u1", purpose="read", secret="x")
    with pytest.raises(VaultLockedError):
        vault.read_secret("none")
    db.close()


def test_vault_create_read_roundtrip(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    secret = _fake_secret("read")
    view = vault.add_credential(backend="cloudreve", account="u1", purpose="read",
                                secret=secret, username_hint="u1-hint")
    assert view.status == CRED_STATUS_ACTIVE
    assert vault.read_secret(view.credential_id) == secret
    db.close()


def test_vault_storage_has_no_plaintext(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    secret = _fake_secret("plain")
    view = vault.add_credential(backend="cloudreve", account="u1", purpose="read", secret=secret)
    with db.session() as s:
        row = s.get(CredentialEntryRow, view.credential_id)
        assert row.plain_payload == ""
        assert secret not in row.encrypted_payload
        assert row.encrypted_payload  # 有加密载荷
    db.close()


def test_vault_same_scope_conflict_no_overwrite(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    vault.add_credential(backend="cloudreve", account="u1", purpose="read", secret=_fake_secret("1"))
    with pytest.raises(VaultConflictError):
        vault.add_credential(backend="cloudreve", account="u1", purpose="read", secret=_fake_secret("2"))
    db.close()


def test_vault_scope_isolation_backend_account_purpose(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    s1 = _fake_secret("a")
    s2 = _fake_secret("b")
    s3 = _fake_secret("c")
    v1 = vault.add_credential(backend="cloudreve", account="u1", purpose="read", secret=s1)
    v2 = vault.add_credential(backend="cloudreve", account="u2", purpose="read", secret=s2)
    v3 = vault.add_credential(backend="s3", account="u1", purpose="read", secret=s3)
    v4 = vault.add_credential(backend="cloudreve", account="u1", purpose="upload", secret=_fake_secret("d"))
    assert vault.read_secret(v1.credential_id) == s1
    assert vault.read_secret(v2.credential_id) == s2
    assert vault.read_secret(v3.credential_id) == s3
    assert vault.read_secret(v4.credential_id) != s1
    # 按后端过滤
    assert {v.backend for v in vault.list_credentials(backend="s3")} == {"s3"}
    db.close()


def test_vault_revoked_secret_cannot_be_read(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    view = vault.add_credential(backend="cloudreve", account="u1", purpose="read", secret=_fake_secret("r"))
    vault.revoke(view.credential_id, reason="leak")
    with pytest.raises(VaultTerminalError):
        vault.read_secret(view.credential_id)
    status = vault.credential_status(view.credential_id)
    assert status["status"] == CRED_STATUS_REVOKED
    assert status["terminal"] is True
    db.close()


def test_vault_expired_secret_cannot_be_read(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    view = vault.add_credential(backend="cloudreve", account="u1", purpose="read", secret=_fake_secret("e"))
    vault.expire(view.credential_id)
    with pytest.raises(VaultTerminalError):
        vault.read_secret(view.credential_id)
    assert vault.credential_status(view.credential_id)["status"] == CRED_STATUS_EXPIRED
    db.close()


def test_vault_rotate_chain_and_old_secret_dead(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    old = _fake_secret("old")
    view = vault.add_credential(backend="cloudreve", account="u1", purpose="read", secret=old)
    new = _fake_secret("new")
    rotated = vault.rotate(view.credential_id, new)
    assert rotated.version_no == 2
    assert rotated.prev_credential_id == view.credential_id
    assert vault.read_secret(rotated.credential_id) == new
    # 旧条目终态不可取用，且不被自动复活。
    with pytest.raises(VaultTerminalError):
        vault.read_secret(view.credential_id)
    assert vault.credential_status(view.credential_id)["status"] == CRED_STATUS_ROTATED
    # 同范围仍只有一条活跃。
    active = vault.list_credentials(status=CRED_STATUS_ACTIVE)
    assert len(active) == 1 and active[0].credential_id == rotated.credential_id
    db.close()


def test_vault_update_secret_returns_new_value_old_dead(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    view = vault.add_credential(backend="cloudreve", account="u1", purpose="read", secret=_fake_secret("x"))
    new_secret = _fake_secret("y")
    vault.update_credential(view.credential_id, secret=new_secret, username_hint="renamed")
    assert vault.read_secret(view.credential_id) == new_secret
    db.close()


def test_vault_terminal_entry_cannot_be_revived_by_update(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    view = vault.add_credential(backend="cloudreve", account="u1", purpose="read", secret=_fake_secret("t"))
    vault.revoke(view.credential_id)
    with pytest.raises(VaultTerminalError):
        vault.update_credential(view.credential_id, secret=_fake_secret("revive"))
    db.close()


def test_vault_corrupt_payload_decrypt_fail_closed(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    view = vault.add_credential(backend="cloudreve", account="u1", purpose="read", secret=_fake_secret("z"))
    with db.session() as s:
        row = s.get(CredentialEntryRow, view.credential_id)
        row.encrypted_payload = "not-a-valid-packet"
    with pytest.raises(VaultDecryptError):
        vault.read_secret(view.credential_id)
    db.close()


def test_vault_missing_entry_not_found(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    with pytest.raises(VaultNotFoundError):
        vault.get_credential("does-not-exist")
    db.close()


def test_vault_view_and_errors_do_not_echo_secret(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    secret = _fake_secret("echo")
    view = vault.add_credential(backend="cloudreve", account="u1", purpose="read", secret=secret)
    dumped: Any = view.__dict__
    assert secret not in str(dumped)
    try:
        vault.revoke(view.credential_id)
        vault.read_secret(view.credential_id)
    except VaultTerminalError as exc:
        assert secret not in str(exc)
    db.close()


def test_vault_lock_releases_session(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("pw")
    assert vault.unlocked is True
    vault.lock()
    assert vault.unlocked is False
    with pytest.raises(VaultLockedError):
        vault.read_secret("x")
    db.close()
