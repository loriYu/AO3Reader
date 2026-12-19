"""M5a 入口契约测试：Protocol 满足性与依赖边界占位。"""

from __future__ import annotations

from typing import Any

from ncm2.security import (
    ProtectedAdapter,
    ProtectedEntry,
    OperationKind,
    Permit,
)
from ncm2.security.entry import (
    ALLOWED_BUSINESS_DEPENDS_ON,
    FORBIDDEN_BUSINESS_DIRECT_DEPENDS_ON,
)


class FakeAdapter:
    def execute_protected(
        self, permit: Permit, operation: OperationKind, target: str, payload: dict[str, Any]
    ) -> Any:
        return ("ok", target)


class FakeEntry:
    def execute(
        self, permit: Permit, operation: OperationKind, target: str,
        handler: ProtectedAdapter, *, context: dict[str, Any] | None = None,
    ) -> Any:
        return handler.execute_protected(permit, operation, target, {})


def test_adapter_protocol_satisfied():
    assert isinstance(FakeAdapter(), ProtectedAdapter)


def test_entry_protocol_satisfied():
    assert isinstance(FakeEntry(), ProtectedEntry)


def test_dependency_boundary_constants_present():
    assert "ProtectedEntry" in ALLOWED_BUSINESS_DEPENDS_ON
    assert "ProtectedAdapter" in FORBIDDEN_BUSINESS_DIRECT_DEPENDS_ON
