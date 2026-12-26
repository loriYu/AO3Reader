"""UI 呈现层最小接线：准入三态入口决策 + 隐私显示脱敏（D6-D）。

职责边界（任务书 D-1 / D-2）：

- **准入三态**：UI 只消费安全层 ``PolicyGate.decide()`` 产出的 ``PolicyDecision``，
  不在 UI 层重新推导权限、不把 DENIED / RESTRICTED 转换成 ALLOWED。决策不可取得、
  解析失败或上下文不可用时按 fail-closed 保守禁用入口。
- **隐私显示**：只改变展示层文案，不改动底层真实资料、数据库内容、任务参数或授权
  对象；副标题 / tooltip / 预览列表 / 通知等旁路同一规则，不重新泄露已隐藏内容。
- 本模块不重做安全策略、授权模型或完整 UI 权限体系；准入结论最终仍以执行层
  D5 / D6-C 当场核验为准，本层只是展示与入口可用性的最小呈现接线。

生产模式来源边界（挂账①）：``PolicyGate`` 未装配（真实 HOME/OFFICE 统一上下文
提供者尚未开放）时，准入状态返回 ``unavailable``，UI 不据此额外禁用既有本地浏览 /
编辑入口，保留执行层兜底；不得把固定 ``local`` 当成已接通 HOME/OFFICE。
"""

from __future__ import annotations

from typing import Any, Optional

from ..security import Action, Category, Scope, Source
from ..security.policy import DecisionStatus
from ..security.policy_gate import PolicyDecision, PolicyGate

# ---- 入口呈现态（三态 + 闸门未装配）----
ENTRY_ENABLED = "enabled"      # 准入允许：入口可见、可操作
ENTRY_DISABLED = "disabled"    # 受控 / 决策不可用：入口可见但禁用，不可操作
ENTRY_HIDDEN = "hidden"        # 拒绝：入口隐藏（不可见且不可操作）
ENTRY_UNAVAILABLE = "unavailable"  # 闸门未装配（挂账①）：保持现状，UI 不额外禁用

# ---- 隐私模式通用占位表达（不暴露书名 / 作者 / 业务内容）----
PRIVACY_TITLE = "资料条目"
PRIVACY_AUTHOR = "作者隐藏"
PRIVACY_SERIES = "系列隐藏"
PRIVACY_TAGS = "标签隐藏"
PRIVACY_SUMMARY = "简介隐藏"
PRIVACY_PLATFORM = "来源隐藏"
PRIVACY_STAT_COUNT = "资料若干"
PRIVACY_TASK_NAME = "资料整理任务"
PRIVACY_CHANGE = "变更详情已隐藏"
PRIVACY_ERROR = "操作未能完成，请稍后重试"
PRIVACY_FILE_NAME = "文件名隐藏"
PRIVACY_PATH = "路径隐藏"
PRIVACY_FINGERPRINT = "指纹隐藏"
PRIVACY_PREVIEW = "正文内容已隐藏"

_GENERIC_EMPTY = "—"
_FALLBACK_REASON = "未知原因"


def evaluate_entry(decision: Optional[PolicyDecision]) -> str:
    """把安全层准入结论映射为入口呈现态。

    - ``None``（决策不可取得 / 上下文不可用 / 解析失败）→ fail-closed ``disabled``；
    - ``DENIED`` → ``hidden``；
    - ``RESTRICTED`` → ``disabled``（受控不放行，可见但禁用，不转允许）；
    - ``ALLOWED`` 且 ``allowed`` 为真 → ``enabled``；
    - 其余保守 ``disabled``。
    """
    if decision is None:
        return ENTRY_DISABLED
    if decision.is_denied or decision.status is DecisionStatus.DENIED:
        return ENTRY_HIDDEN
    if decision.status is DecisionStatus.RESTRICTED:
        return ENTRY_DISABLED
    if decision.allowed and decision.status is DecisionStatus.ALLOWED:
        return ENTRY_ENABLED
    return ENTRY_DISABLED


def is_entry_enabled(state: str) -> bool:
    """入口是否可操作（仅 enabled 为真；disabled / hidden / unavailable 均不可操作）。"""
    return state == ENTRY_ENABLED


def is_entry_visible(state: str) -> bool:
    """入口是否可见（hidden 不可见；其余可见）。"""
    return state != ENTRY_HIDDEN


class PresentationController:
    """UI 呈现控制器：持有可选准入闸门与隐私开关，向下游页面 / 对话框提供决策与脱敏。

    Parameters
    ----------
    gate:
        可选 ``PolicyGate``；未注入表示准入闸门未装配（挂账①），``entry_state`` 返回
        ``unavailable``，UI 保持现状。
    privacy:
        初始隐私显示模式；默认关闭（正常展示）。
    """

    def __init__(
        self,
        gate: Optional[PolicyGate] = None,
        *,
        privacy: bool = False,
    ) -> None:
        self._gate = gate
        self._privacy = bool(privacy)

    # ---- 准入三态 ----

    @property
    def gate_assembled(self) -> bool:
        return self._gate is not None

    def decide(
        self,
        *,
        action: Any,
        category: Any = None,
        scope: Any = Scope.SINGLE,
        source: Any = Source.DEFAULT,
        object_count: Optional[int] = None,
    ) -> Optional[PolicyDecision]:
        """取安全层准入结论；闸门未装配返回 ``None``。

        闸门已装配时不吞异常：提供者异常由闸门内部收敛为上下文不可用拒绝结论；
        本方法不接收调用方传入的模式 / 授权覆盖参数。
        """
        if self._gate is None:
            return None
        return self._gate.decide(
            action=action, category=category, scope=scope, source=source,
            object_count=object_count,
        )

    def entry_state(
        self,
        *,
        action: Any,
        category: Any = None,
        scope: Any = Scope.SINGLE,
        source: Any = Source.DEFAULT,
        object_count: Optional[int] = None,
    ) -> str:
        """返回入口呈现态；闸门未装配返回 ``unavailable``，已装配按结论 fail-closed 映射。"""
        if self._gate is None:
            return ENTRY_UNAVAILABLE
        decision = self.decide(
            action=action, category=category, scope=scope, source=source,
            object_count=object_count,
        )
        return evaluate_entry(decision)

    # ---- 隐私显示模式 ----

    @property
    def privacy_enabled(self) -> bool:
        return self._privacy

    def set_privacy_mode(self, enabled: bool) -> None:
        """切换隐私显示模式；切换后由外层触发页面 / 对话框刷新，同一规则覆盖后续内容。"""
        self._privacy = bool(enabled)

    # 脱敏纯转发：隐私关闭返回原值；开启返回通用占位。空值口径保持既有占位习惯。

    def title(self, text: Optional[str]) -> str:
        if not self._privacy:
            return _text(text)
        return PRIVACY_TITLE

    def author(self, text: Optional[str]) -> str:
        if not self._privacy:
            return _text(text)
        return PRIVACY_AUTHOR

    def series(self, text: Optional[str]) -> str:
        if not self._privacy:
            return _text(text)
        return PRIVACY_SERIES

    def tags(self, text: Optional[str]) -> str:
        if not self._privacy:
            return _text(text)
        return PRIVACY_TAGS

    def summary(self, text: Optional[str]) -> str:
        if not self._privacy:
            return _text(text)
        return PRIVACY_SUMMARY

    def platform(self, text: Optional[str]) -> str:
        if not self._privacy:
            return _text(text)
        return PRIVACY_PLATFORM

    def mask_label(self, text: Optional[str]) -> str:
        """任务名 / 记录名等含书名的通用标签；隐私模式下不暴露其中的资料标识。"""
        if not self._privacy:
            return _text(text)
        return PRIVACY_TASK_NAME

    def change_summary(self, text: Optional[str]) -> str:
        """变更前后值摘要；隐私模式下不暴露具体字段取值。"""
        if not self._privacy:
            return _text(text)
        return PRIVACY_CHANGE

    def file_name(self, text: Optional[str]) -> str:
        """原始文件名；隐私模式下不暴露文件名（C-2 版本历史 / 归档副本）。"""
        if not self._privacy:
            return _text(text)
        return PRIVACY_FILE_NAME

    def path(self, text: Optional[str]) -> str:
        """来源 / 归档路径；隐私模式下不暴露路径（C-2 版本历史 / 归档副本）。"""
        if not self._privacy:
            return _text(text)
        return PRIVACY_PATH

    def fingerprint(self, text: Optional[str]) -> str:
        """内容指纹 SHA256；隐私模式下不暴露指纹明文（C-2 版本历史 / 归档副本）。"""
        if not self._privacy:
            return _text(text)
        return PRIVACY_FINGERPRINT

    def preview_hidden(self) -> str:
        """正文样例隐藏提示；隐私模式下不展示开头 / 结尾 / 路径等任何正文相关内容。"""
        return PRIVACY_PREVIEW

    def error_text(self, detail: Optional[str]) -> str:
        """错误 / 校验原因 / 异常串的呈现文案。

        隐私模式开启时统一返回不含资料名称、路径、具体内容的通用提示；不把原始
        异常串、校验 reason、写回失败原因经状态栏 / tooltip / 通知旁路展示。隐私关闭
        时保留原有诊断信息；空值回退通用兜底，不造成虚假成功。
        """
        if not self._privacy:
            return _text(detail) or _FALLBACK_REASON
        return PRIVACY_ERROR

    def stat_line(self, count: int, total: Optional[int] = None) -> str:
        """统计行：隐私模式不暴露具体数量，返回通用计数表达。"""
        if not self._privacy:
            if total is not None and total != count:
                return f"共 {count} 条（库内 {total} 条）"
            return f"共 {count} 条"
        return PRIVACY_STAT_COUNT


def _text(text: Optional[str]) -> str:
    if text is None:
        return ""
    return str(text)
