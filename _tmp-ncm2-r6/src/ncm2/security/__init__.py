"""安全层：许可要素、状态机、受控签发、统一执行入口与适配器装配约束。

注意：执行入口 ``entry_point`` 依赖适配层适配器，为避免层间循环，不在此包
初始化期导入；使用方从 ``ncm2.security.entry_point`` 与 ``ncm2.security.issuer``
直接导入。
"""

from .errors import (
    AdapterNotAssembledError,
    AuthorizationMismatchError,
    ConcurrentReuseError,
    ModeMismatchError,
    NoPermitError,
    ObjectHashMismatchError,
    ObjectMismatchError,
    OperationMismatchError,
    PermitConsumedError,
    PermitError,
    PermitExpiredError,
    RevokedError,
    TargetMismatchError,
    UsesExhaustedError,
)
from .entry import ProtectedAdapter, ProtectedEntry
from .permit import TRUSTED_ISSUER, OperationKind, Permit, PermitStatus
from .result import ExecutionResult, Outcome

__all__ = [
    "AdapterNotAssembledError",
    "AuthorizationMismatchError",
    "ConcurrentReuseError",
    "ModeMismatchError",
    "NoPermitError",
    "ObjectHashMismatchError",
    "ObjectMismatchError",
    "OperationMismatchError",
    "PermitConsumedError",
    "PermitError",
    "PermitExpiredError",
    "RevokedError",
    "TargetMismatchError",
    "UsesExhaustedError",
    "ProtectedAdapter",
    "ProtectedEntry",
    "TRUSTED_ISSUER",
    "OperationKind",
    "Permit",
    "PermitStatus",
    "ExecutionResult",
    "Outcome",
]
