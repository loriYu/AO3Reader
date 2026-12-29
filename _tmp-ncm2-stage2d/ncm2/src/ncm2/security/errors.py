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


class TamperedPermitError(PermitError):
    """许可完整性校验失败：权限字段被篡改、复制后重构造或签发身份不符。"""


class FrozenPermitError(PermitError):
    """试图修改已签发许可的不可变权限字段。"""


class SecurityContextUnavailableError(PermitError):
    """当前运行安全上下文不可获取或校验异常；按保守策略默认拒绝受保护操作。"""


class TicketInvalidError(PermitError):
    """执行凭证非法：入口不符、完整性不符、已被单次使用或操作类型不一致。"""


class TargetExistsError(PermitError):
    """创建式写入目标已存在：拒绝覆盖，不修改原文件。"""


# ---- 批次 D · D3：受控例外授权服务错误 ----


class GrantError(PermitError):
    """授权记录校验 / 状态转换失败基类。"""


class GrantNotFoundError(GrantError):
    """授权记录不存在。"""


class GrantInvalidStateError(GrantError):
    """授权状态非法：当前状态不允许该转换，或对终态授权做改写。"""


class GrantConsumedError(GrantError):
    """授权已被单次消费，不可再次使用。"""


class GrantRevokedError(GrantError):
    """授权已被撤销。"""


class GrantExpiredError(GrantError):
    """授权已超过有效期 / 预览过期 / 重启失效。"""


class GrantMismatchError(GrantError):
    """对象 / 哈希 / 参数 / 版本快照漂移，授权失效。"""


class GrantModeMismatchError(GrantError):
    """授权签发模式快照与当前上下文模式不符：模式切换后不得沿用旧例外授权。"""


class GrantScopeForbiddenError(GrantError):
    """例外范围越权：OFFICE 例外禁止 ALL，或范围与动作 / 对象数不符。"""


class GrantObjectLimitError(GrantError):
    """例外对象数量超出上限。"""


class GrantObjectsEmptyError(GrantError):
    """SINGLE / SELECTED 范围对象明细为空。"""


class GrantActionNotAllowedError(GrantError):
    """动作不在例外通道白名单内。"""


class GrantIntegrityError(GrantError):
    """授权记录完整性校验失败：字段被篡改、重构造或签发身份不符。"""


class GrantLifecycleNotSupportedError(GrantError):
    """授权生命周期类型非法，或当前版本不支持该生命周期（本批仅 ONCE）。"""


class GrantUsesInvalidError(GrantError):
    """允许次数非法：0 / 负数 / 非整数 / 超出本批支持的次数（本批仅 1 次）。"""

class GrantPersistenceUnavailableError(GrantError):
    """授权占用 / 核验的持久化层不可用或事务失败：数据库锁超时、连接异常、
    磁盘 I/O、事务中断或库内状态不一致。

    fail-closed：一律拒绝放行，不留半完成消费状态、不伪造消费成功；与"已消费 /
    已撤销 / 已过期"等业务终态拒绝区分——后者是库内已有明确状态，本类是持久化
    层面未能可靠完成本次状态转换。
    """


# ---- 批次 D · D6-C：高风险动作一次性确认凭证错误 ----

class ConfirmError(PermitError):
    """高风险动作二次确认凭证核验 / 消费失败基类（fail-closed，不产生副作用）。"""

class ConfirmMissingError(ConfirmError):
    """高风险不可逆动作未携带有效确认凭证（Source.CONFIRMED）。"""

class ConfirmMismatchError(ConfirmError):
    """确认凭证与操作类型 / 对象集合 / 授权范围 / 目标 / 预览摘要不符，不得跨操作跨对象复用。"""

class ConfirmConsumedError(ConfirmError):
    """确认凭证已被一次性消费，重复使用 / 并发重放拒绝。"""

class ConfirmExpiredError(ConfirmError):
    """确认凭证已超过有效期。"""

class ConfirmTamperedError(ConfirmError):
    """确认凭证完整性校验失败：字段被篡改、重构造或签发身份不符。"""
