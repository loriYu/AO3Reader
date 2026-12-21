"""安全层：许可要素、状态机、受控签发、统一执行入口与适配器装配约束。

注意：执行入口 ``entry_point`` 依赖适配层适配器，为避免层间循环，不在此包
初始化期导入；使用方从 ``ncm2.security.entry_point`` 与 ``ncm2.security.issuer``
直接导入。
"""

from .errors import (
    AdapterNotAssembledError,
    AuthorizationMismatchError,
    ConcurrentReuseError,
    FrozenPermitError,
    GrantActionNotAllowedError,
    GrantConsumedError,
    GrantError,
    GrantExpiredError,
    GrantIntegrityError,
    GrantInvalidStateError,
    GrantLifecycleNotSupportedError,
    GrantMismatchError,
    GrantNotFoundError,
    GrantObjectLimitError,
    GrantObjectsEmptyError,
    GrantRevokedError,
    GrantScopeForbiddenError,
    GrantUsesInvalidError,
    ModeMismatchError,
    NoPermitError,
    ObjectHashMismatchError,
    ObjectMismatchError,
    OperationMismatchError,
    PermitConsumedError,
    PermitError,
    PermitExpiredError,
    RevokedError,
    SecurityContextUnavailableError,
    TargetMismatchError,
    TamperedPermitError,
    TicketInvalidError,
    UsesExhaustedError,
)
from .entry import ProtectedAdapter, ProtectedEntry
from .grant_binding import AuthorizationBinding
from .grant_service import GrantObject, GrantRecord, GrantService
from .audit_service import (
    AUDIT_EVENT_TYPES,
    AuditService,
    IntentHandle,
    redact,
)
from .permit import OperationKind, Permit, PermitStatus
from .policy import (
    Action,
    Category,
    DecisionStatus,
    Mode,
    Scope,
    Source,
    Visibility,
)
from .context_provider import ContextProvider, ContextSnapshot, LocalModeProvider
from .policy_gate import PolicyDecision, PolicyGate
from .result import ExecutionResult, Outcome
from .sec_context import SecurityContext
from .ticket import ExecutionTicket

__all__ = [
    "AdapterNotAssembledError",
    "AuthorizationMismatchError",
    "ConcurrentReuseError",
    "FrozenPermitError",
    "GrantActionNotAllowedError",
    "GrantConsumedError",
    "GrantError",
    "GrantExpiredError",
    "GrantIntegrityError",
    "GrantInvalidStateError",
    "GrantLifecycleNotSupportedError",
    "GrantMismatchError",
    "GrantNotFoundError",
    "GrantObjectLimitError",
    "GrantObjectsEmptyError",
    "GrantRevokedError",
    "GrantScopeForbiddenError",
    "GrantUsesInvalidError",
    "ModeMismatchError",
    "NoPermitError",
    "ObjectHashMismatchError",
    "ObjectMismatchError",
    "OperationMismatchError",
    "PermitConsumedError",
    "PermitError",
    "PermitExpiredError",
    "RevokedError",
    "SecurityContextUnavailableError",
    "TargetMismatchError",
    "TamperedPermitError",
    "TicketInvalidError",
    "UsesExhaustedError",
    "ProtectedAdapter",
    "ProtectedEntry",
    "AuthorizationBinding",
    "GrantObject",
    "GrantRecord",
    "GrantService",
    "AuditService",
    "IntentHandle",
    "AUDIT_EVENT_TYPES",
    "redact",
    "OperationKind",
    "Permit",
    "PermitStatus",
    "ExecutionResult",
    "Outcome",
    "SecurityContext",
    "ExecutionTicket",
    "Action",
    "Category",
    "DecisionStatus",
    "Mode",
    "Scope",
    "Source",
    "Visibility",
    "ContextProvider",
    "ContextSnapshot",
    "LocalModeProvider",
    "PolicyDecision",
    "PolicyGate",
]
