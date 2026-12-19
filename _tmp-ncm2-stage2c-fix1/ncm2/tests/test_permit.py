"""M5a 许可契约测试：要素校验、失效拒绝、单次消费与并发重复拒绝。"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from ncm2.security import (
    AuthorizationMismatchError,
    ModeMismatchError,
    ObjectHashMismatchError,
    ObjectMismatchError,
    OperationMismatchError,
    Permit,
    PermitConsumedError,
    PermitExpiredError,
    PermitStatus,
    RevokedError,
    TargetMismatchError,
    UsesExhaustedError,
    OperationKind,
)

NOW = datetime(2026, 12, 18, 12, 0, 0)


def make_permit(**over) -> Permit:
    defaults = dict(
        permit_id="p1",
        subject="book-1",
        operation=OperationKind.DESTRUCTIVE,
        mode="local",
        authorization="rw",
        target="/tmp/x",
        scope="library",
        object_hash="h1",
        issued_at=NOW,
        expires_at=NOW + timedelta(minutes=10),
        max_uses=1,
    )
    defaults.update(over)
    return Permit._untrusted(**defaults)


def assert_ok(permit: Permit) -> None:
    permit.check(
        operation=OperationKind.DESTRUCTIVE,
        target="/tmp/x",
        subject="book-1",
        mode="local",
        authorization="rw",
        object_hash="h1",
        now=NOW,
    )


def test_check_matches_passes():
    assert_ok(make_permit())


def test_expired_rejected():
    p = make_permit(expires_at=NOW - timedelta(minutes=1))
    with pytest.raises(PermitExpiredError):
        assert_ok(p)


def test_object_mismatch_rejected():
    p = make_permit()
    with pytest.raises(ObjectMismatchError):
        p.check(OperationKind.DESTRUCTIVE, "/tmp/x", "book-2",
                mode="local", authorization="rw", object_hash="h1", now=NOW)


def test_operation_mismatch_rejected():
    p = make_permit()
    with pytest.raises(OperationMismatchError):
        p.check(OperationKind.WRITE, "/tmp/x", "book-1",
                mode="local", authorization="rw", object_hash="h1", now=NOW)


def test_target_mismatch_rejected():
    p = make_permit()
    with pytest.raises(TargetMismatchError):
        p.check(OperationKind.DESTRUCTIVE, "/tmp/y", "book-1",
                mode="local", authorization="rw", object_hash="h1", now=NOW)


def test_mode_mismatch_rejected():
    p = make_permit()
    with pytest.raises(ModeMismatchError):
        p.check(OperationKind.DESTRUCTIVE, "/tmp/x", "book-1",
                mode="cloud", authorization="rw", object_hash="h1", now=NOW)


def test_authorization_mismatch_rejected():
    p = make_permit()
    with pytest.raises(AuthorizationMismatchError):
        p.check(OperationKind.DESTRUCTIVE, "/tmp/x", "book-1",
                mode="local", authorization="ro", object_hash="h1", now=NOW)


def test_object_hash_mismatch_rejected():
    p = make_permit()
    with pytest.raises(ObjectHashMismatchError):
        p.check(OperationKind.DESTRUCTIVE, "/tmp/x", "book-1",
                mode="local", authorization="rw", object_hash="h2", now=NOW)


def test_revoked_rejected():
    p = make_permit()
    p.mark_revoked()
    with pytest.raises(RevokedError):
        assert_ok(p)


def test_single_consume_then_reuse_rejected():
    p = make_permit()
    p.consume(NOW)
    assert p.status is PermitStatus.CONSUMED
    assert p.uses_remaining == 0
    with pytest.raises(PermitConsumedError):
        p.consume(NOW)


def test_multi_use_exhausted_after_limit():
    p = make_permit(max_uses=2)
    p.consume(NOW)
    p.consume(NOW)
    assert p.status is PermitStatus.EXHAUSTED
    with pytest.raises(UsesExhaustedError):
        p.consume(NOW)


def test_unbound_hash_not_enforced():
    p = make_permit(object_hash=None)
    # 许可未绑定身份哈希时，契约层不伪造核验；任意哈希不拒绝。
    p.check(OperationKind.DESTRUCTIVE, "/tmp/x", "book-1",
            mode="local", authorization="rw", object_hash="other", now=NOW)


def test_no_expiry_when_not_set():
    p = make_permit(expires_at=None)
    assert_ok(p)
