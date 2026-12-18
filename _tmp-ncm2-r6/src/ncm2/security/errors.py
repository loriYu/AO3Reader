"""许可拒绝错误类型（契约层，M5a）。

M5a 只固定要素与拒绝规则；许可签发、持久化表结构归 04 专题。
适配器侧无许可或许可要素不符时，抛对应拒绝错误，不产生副作用。
"""

from __future__ import annotations


class PermitError(RuntimeError):
    """许可校验失败基类。"""


class NoPermitError(PermitError):
    """未持有许可即调用受保护操作。"""


class PermitExpiredError(PermitError):
    """许可已过有效期。"""


class RevokedError(PermitError):
    """许可被撤销。"""


class ObjectMismatchError(PermitError):
    """被操作对象与许可绑定对象身份不符。"""


class OperationMismatchError(PermitError):
    """操作类型与许可绑定操作不符。"""


class TargetMismatchError(PermitError):
    """目标位置与许可绑定目标不符。"""


class ModeMismatchError(PermitError):
    """运行模式与许可绑定模式不符。"""


class AuthorizationMismatchError(PermitError):
    """授权范围不足或与许可绑定授权不符。"""


class ObjectHashMismatchError(PermitError):
    """对象身份 / 版本哈希与许可绑定哈希不符。"""


class PermitConsumedError(PermitError):
    """许可已被单次消费，不可再次使用。"""


class ConcurrentReuseError(PermitError):
    """并发或重复使用同一许可第二次，拒绝。"""


class UsesExhaustedError(PermitError):
    """许可使用次数已用尽。"""


class AdapterNotAssembledError(PermitError):
    """受保护适配器未经执行入口合法装配，拒绝执行受保护操作。"""
