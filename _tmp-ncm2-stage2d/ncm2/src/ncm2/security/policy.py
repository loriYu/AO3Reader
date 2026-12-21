"""模式权限策略枚举与默认策略矩阵（批次 D · D2 准入闸门骨架）。

本模块只承载**准入层（策略闸门）**的枚举、类别归属与默认策略矩阵，回答
"当前模式下某类别 / 动作 / 范围是否可申请"。准入结论不替代 M5b 执行层当场
核验（设计稿 §6.1 两层闸门：准入层 + 副作用执行层）。

口径承接 D5 设计稿：
- §2.2 操作类别（LOCAL / CLOUD）与动作细分（11 类）；
- §2.3 模式 × 动作默认矩阵（OFFICE / HOME，允许 / 受控 / 禁止）；
- §4.1 OFFICE + EXCEPTION 例外通道硬约束（仅 SINGLE / SELECTED、对象明细非空、
  对象数量上限、例外动作白名单仅 CLOUD_UPLOAD）。

诚实边界：
- 矩阵中的 ``RESTRICTED`` 表示"受控、需额外确认 / 分类处理"，准入层不把它当作
  无条件允许；额外确认流程在后续阶段接入。
- 动作与既有 5 类 ``OperationKind``（read_only_query / write / ...）的映射在 D4
  入口要素扩展阶段接入；本模块不反向依赖许可契约层，避免层间耦合。
- 下列取值为【设计建议】默认值，最终例外对象上限、脱敏清单等待项目负责人拍板；
  未拍板前按保守口径（默认拒绝）处理。
"""

from __future__ import annotations

import enum
from typing import Optional


class Mode(str, enum.Enum):
    """运行模式（设计稿 §2.1）。"""

    OFFICE = "office"  # 办公模式：本地事务工作区，云端写 / 下载 / 同步 / 删除默认禁止
    HOME = "home"      # 居家模式：云端工作区，常规云端能力仍经闸门核验


class Category(str, enum.Enum):
    """操作类别（设计稿 §2.2）。"""

    LOCAL = "local"    # 本地事务：浏览 / 元数据写 / 本地产物 / 本地不可逆副作用
    CLOUD = "cloud"    # 远端动作：云端只读 / 上传 / 下载 / 同步 / 移动 / 删除


class Action(str, enum.Enum):
    """操作类型细分（设计稿 §2.2，11 类）。"""

    # ---- LOCAL 类别 ----
    READ_LOCAL = "read_local"                # 本地浏览 / 搜索 / 筛选 / 详情 / 校验查看
    METADATA_WRITE = "metadata_write"        # 本地元数据编辑 / 保存（隔离库 books 行）
    LOCAL_WRITE = "local_write"               # 本地归档压包 / 本地产物生成 / 暂存写入
    LOCAL_DESTRUCTIVE = "local_destructive"  # 本地不可逆删除 / 覆盖替换 / 归档安全替换

    # ---- CLOUD 类别 ----
    CLOUD_READ = "cloud_read"                # 云端信息只读查询（状态 / 计数 / 摘要，不落地）
    CLOUD_UPLOAD = "cloud_upload"            # 上传 / 补传（远端写）
    CLOUD_DOWNLOAD = "cloud_download"        # 普通云端下载：从已对接云盘拉取并落地本地
    DOWNLOAD_BAIDU = "download_baidu"        # 百度分享下载：独立历史分享链接，独立通道
    CLOUD_SYNC = "cloud_sync"                 # 同步 / 备份盘补缺（远端写）
    CLOUD_MOVE = "cloud_move"                 # 服务端归类 / 旧名留档（只留档不删）
    CLOUD_DELETE = "cloud_delete"              # 云端删除 / 清空 / 待删批量清除（远端不可逆）


class Scope(str, enum.Enum):
    """操作范围（设计稿 §三、维度 5）。"""

    SINGLE = "single"          # 单条对象
    SELECTED = "selected"      # 明确选定集合（明细必须非空）
    ALL = "all"                # 全库 / 全量（仅允许 HOME 常规批量；OFFICE 例外禁止）


class Source(str, enum.Enum):
    """授权来源（设计稿 §三、维度 6）。"""

    DEFAULT = "default"      # 默认策略权限
    EXCEPTION = "exception"  # 受控临时例外授权（仅 OFFICE 零星选定云端动作）
    CONFIRMED = "confirmed"  # 明确确认后的权限（高风险动作二次确认）


class DecisionStatus(str, enum.Enum):
    """准入判定结论档位。"""

    ALLOWED = "allowed"        # 矩阵明确允许，可进入后续预览 / 执行流程
    RESTRICTED = "restricted"  # 受控：需额外确认 / 分类处理，准入层不放行
    DENIED = "denied"          # 拒绝：默认禁止、越权、要素不符或上下文不可用


class Visibility(str, enum.Enum):
    """办公模式信息呈现态建议（设计稿 §2.4 四态；仅供 UX 层参考，执行层独立兜底）。"""

    VISIBLE = "visible"                  # 只读可见
    REDACTED = "redacted"                # 脱敏可见：仅暴露身份摘要
    HIDDEN = "hidden"                    # 不在 UI 呈现
    EXECUTION_FORBIDDEN = "execution_forbidden"  # 即便绕过 UI 直调，执行层也拒绝


# ---- 类别归属 ----

_ACTION_CATEGORY: dict[Action, Category] = {
    Action.READ_LOCAL: Category.LOCAL,
    Action.METADATA_WRITE: Category.LOCAL,
    Action.LOCAL_WRITE: Category.LOCAL,
    Action.LOCAL_DESTRUCTIVE: Category.LOCAL,
    Action.CLOUD_READ: Category.CLOUD,
    Action.CLOUD_UPLOAD: Category.CLOUD,
    Action.CLOUD_DOWNLOAD: Category.CLOUD,
    Action.DOWNLOAD_BAIDU: Category.CLOUD,
    Action.CLOUD_SYNC: Category.CLOUD,
    Action.CLOUD_MOVE: Category.CLOUD,
    Action.CLOUD_DELETE: Category.CLOUD,
}


def action_category(action: Action) -> Category:
    """返回动作所属类别；动作非法由调用方在闸门层拒绝。"""
    return _ACTION_CATEGORY[action]


# ---- 授权等级门槛（D2.1，P1-2；与既有 sec_context ro < rw 语义一致）----

AUTH_RO = "ro"  # 只读：仅可申请只读动作
AUTH_RW = "rw"  # 读写：可申请写动作（仍受模式矩阵 / 受控约束）

_AUTH_LEVEL_RANK: dict[str, int] = {AUTH_RO: 0, AUTH_RW: 1}
AUTH_RW_RANK: int = _AUTH_LEVEL_RANK[AUTH_RW]

# 只读动作：浏览 / 只读查询，不产生本地或远端写入副作用。
READONLY_ACTIONS: frozenset[Action] = frozenset(
    {Action.READ_LOCAL, Action.CLOUD_READ}
)


def authorization_rank(level: str | None) -> Optional[int]:
    """返回授权等级序号；空串 / 未知 / 非法等级返回 ``None``（保守拒绝）。

    与 ``sec_context.covers`` 不同：本函数不把非法等级静默降级为 ``ro``，
    非法等级在闸门层一律拒绝，避免"等级缺失被当成最低只读"放行写动作。
    """
    if level is None:
        return None
    normalized = level.strip().lower()
    if not normalized:
        return None
    return _AUTH_LEVEL_RANK.get(normalized)


def is_readonly_action(action: Action) -> bool:
    """该动作是否为只读动作（不产生写入副作用）。"""
    return action in READONLY_ACTIONS


# ---- D6-C：HOME 高风险不可逆动作集合（对齐 R4 §5.4 / T22 / §8.4）----

# R4 §5.4 / T22：二次确认（Source.CONFIRMED）通道仅作用于 **HOME** 模式下的
# 高风险不可逆动作；本集合只承载"动作"维度，模式维度由执行入口结合当前上下文
# 快照判定（非 HOME 不套用确认闸门，不自行扩大受控集合）。
# - ``CLOUD_DELETE``：云端删除 / 待删批量清除（远端不可逆；本批远端适配器未开放，
#   映射 ``None``，确认闸门作为未开放拒绝之外的第二道防线保留）；
# - ``LOCAL_DESTRUCTIVE``：本地不可逆删除 / 覆盖替换 / 归档安全替换（HOME 下的
#   本地批量清理 / 覆盖替换 / 归档替换；OFFICE 下该动作按 §2.3 矩阵 RESTRICTED 受控，
#   由准入闸门与既有核验兜底，不走 HOME 确认凭证通道）。
# 集合以默认矩阵与 R4 §5.4 为准，不自行扩大受控动作范围；``CLOUD_UPLOAD`` 等
# 远端写本批未开放，不纳入。批量清理由 ``Scope.SELECTED / ALL`` 与对象集合摘要
# 在凭证绑定层表达，不在此重复枚举范围。
HIGH_RISK_ACTIONS: frozenset[Action] = frozenset({
    Action.CLOUD_DELETE,
    Action.LOCAL_DESTRUCTIVE,
})


def is_high_risk_action(action: Action) -> bool:
    """该动作是否为高风险不可逆动作，须持有效一次性确认凭证方可执行。"""
    return action in HIGH_RISK_ACTIONS


# ---- 默认策略矩阵（设计稿 §2.3）----
# 取值 ALLOWED / RESTRICTED / DENIED。

_MATRIX: dict[tuple[Mode, Action], DecisionStatus] = {
    # OFFICE（办公模式）
    (Mode.OFFICE, Action.READ_LOCAL): DecisionStatus.ALLOWED,
    (Mode.OFFICE, Action.METADATA_WRITE): DecisionStatus.ALLOWED,
    (Mode.OFFICE, Action.LOCAL_WRITE): DecisionStatus.ALLOWED,
    (Mode.OFFICE, Action.LOCAL_DESTRUCTIVE): DecisionStatus.RESTRICTED,
    (Mode.OFFICE, Action.CLOUD_READ): DecisionStatus.RESTRICTED,
    (Mode.OFFICE, Action.CLOUD_UPLOAD): DecisionStatus.DENIED,
    (Mode.OFFICE, Action.CLOUD_DOWNLOAD): DecisionStatus.DENIED,
    (Mode.OFFICE, Action.DOWNLOAD_BAIDU): DecisionStatus.DENIED,
    (Mode.OFFICE, Action.CLOUD_SYNC): DecisionStatus.DENIED,
    (Mode.OFFICE, Action.CLOUD_MOVE): DecisionStatus.DENIED,
    (Mode.OFFICE, Action.CLOUD_DELETE): DecisionStatus.DENIED,
    # HOME（居家模式）
    (Mode.HOME, Action.READ_LOCAL): DecisionStatus.ALLOWED,
    (Mode.HOME, Action.METADATA_WRITE): DecisionStatus.ALLOWED,
    (Mode.HOME, Action.LOCAL_WRITE): DecisionStatus.ALLOWED,
    (Mode.HOME, Action.LOCAL_DESTRUCTIVE): DecisionStatus.ALLOWED,
    (Mode.HOME, Action.CLOUD_READ): DecisionStatus.ALLOWED,
    (Mode.HOME, Action.CLOUD_UPLOAD): DecisionStatus.ALLOWED,
    (Mode.HOME, Action.CLOUD_DOWNLOAD): DecisionStatus.ALLOWED,
    (Mode.HOME, Action.DOWNLOAD_BAIDU): DecisionStatus.ALLOWED,
    (Mode.HOME, Action.CLOUD_SYNC): DecisionStatus.ALLOWED,
    (Mode.HOME, Action.CLOUD_MOVE): DecisionStatus.ALLOWED,
    (Mode.HOME, Action.CLOUD_DELETE): DecisionStatus.RESTRICTED,
}


def matrix_status(mode: Mode, action: Action) -> DecisionStatus:
    """查默认矩阵；矩阵未覆盖的组合按保守口径拒绝。"""
    return _MATRIX.get((mode, action), DecisionStatus.DENIED)


# ---- OFFICE 例外通道硬约束（设计稿 §4.1，P1-3）----

# 第一版例外动作白名单：仅开放选定对象的上传 / 补传；归类 / 改名 / 删除 / 同步 /
# 下载类暂不进入例外通道。【设计建议】待拍板。
EXCEPTION_ALLOWED_ACTIONS: frozenset[Action] = frozenset({Action.CLOUD_UPLOAD})

# 例外通道允许的范围：禁止全库 / 目录 / 分类等隐式扩展。
EXCEPTION_ALLOWED_SCOPES: frozenset[Scope] = frozenset({Scope.SINGLE, Scope.SELECTED})

# 例外对象数量上限【设计建议】默认 20 条，供评审拍板；超出拒绝签发。
DEFAULT_MAX_EXCEPTION_OBJECTS: int = 20

# 例外通道不允许的范围（全库）。
EXCEPTION_FORBIDDEN_SCOPES: frozenset[Scope] = frozenset({Scope.ALL})
