"""动态广告规则词库持久化与管理（C1，隔离库）。

本层承接 P1-B 的只读诊断上下文：用户可维护的广告规则（关键词 / 短语 / 正则）落本地
隔离库持久化，重启后继续有效；新规则在诊断入口即时参与新资料诊断，并进入规则摘要。

边界（与任务书、闭环回执一致）：
- 规则只参与只读诊断 / 扫描，不自动改写任何已入库资料；
- 本批不实现旧资料重扫、清洗预览、旧资料写回、单本 / 批量清洗；
- 规则不写 ``rules.json``，持久化体系统一走隔离 SQLite；
- 不缓存跨调用可变词表：每次诊断从库内取启用规则快照，规则变更立即生效；
- 复用 P1-B 的不可变 ``DiagnosisContext`` 与并发隔离，不另造一套诊断系统。

Fail-closed 口径（纠正 NCM1 ``load()`` 损坏静默回退默认的反例）：
- 库不可读、行字段越界 / 缺失、类型非法时抛 :class:`RuleStoreError`；
- 不伪装成正常空表、不静默丢弃用户规则、不把损坏数据当作默认规则继续诊断。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from ..library import orm
from . import adlexicon, engine

#: 规则类型 / 适用范围白名单（与 ORM 常量对齐）。
_RULE_TYPES = orm._AD_RULE_TYPES
_RULE_TARGETS = orm._AD_RULE_TARGETS

#: 单条规则文本长度上限（与正则校验 300 字符口径一致；关键词同样受控）。
_MAX_PATTERN_LEN = 300


class RuleStoreError(RuntimeError):
    """规则词库读取 / 校验 / 持久化失败；损坏或不可用时不得静默回退空表。"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class RuleView:
    """一条规则的只读投影（不可变快照，供界面展示与诊断装配）。"""

    id: str
    name: str
    rule_type: str
    pattern: str
    target: str
    enabled: bool
    priority: int
    source: str
    version: int
    feedback: str
    created_at: Optional[datetime]
    updated_at: Optional[datetime]


def _validate(
    rule_type: str,
    pattern: str,
    target: str,
) -> None:
    """规则入参合法性校验；不通过抛 :class:`RuleStoreError`。"""
    if rule_type not in _RULE_TYPES:
        raise RuleStoreError(f"非法规则类型：{rule_type}")
    if target not in _RULE_TARGETS:
        raise RuleStoreError(f"非法适用范围：{target}")
    text = str(pattern or "").strip()
    if not text:
        raise RuleStoreError("规则内容不能为空")
    if len(text) > _MAX_PATTERN_LEN:
        raise RuleStoreError(f"规则内容过长（超过 {_MAX_PATTERN_LEN} 字符）")
    if rule_type == orm.AD_RULE_TYPE_REGEX:
        ok, reason = engine.check_pattern(text)
        if not ok:
            raise RuleStoreError(reason or "正则不合法")


def _row_to_view(row: orm.AdRuleRow) -> RuleView:
    """ORM 行 → 只读投影；字段越界 / 缺失视为库损坏，fail-closed。"""
    try:
        rule_type = str(row.rule_type or "")
        target = str(row.target or "")
        if rule_type not in _RULE_TYPES or target not in _RULE_TARGETS:
            raise ValueError(f"行 {row.id} 类型 / 范围越界")
        return RuleView(
            id=str(row.id),
            name=str(row.name or ""),
            rule_type=rule_type,
            pattern=str(row.pattern or ""),
            target=target,
            enabled=bool(row.enabled),
            priority=int(row.priority),
            source=str(row.source or "manual"),
            version=int(row.version),
            feedback=str(row.feedback or ""),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
    except (TypeError, ValueError, AttributeError) as exc:
        raise RuleStoreError(f"规则行损坏：{exc}") from exc


class AdRuleStore:
    """广告规则词库仓储（CRUD + 诊断上下文装配）。

    短事务会话由 :class:`Database.session` 串行化；本层不持有跨会话缓存。
    """

    def __init__(self, database: Any) -> None:
        self._db = database

    # ---- 读取 ----

    def list_rules(self) -> list[RuleView]:
        """列出全部规则，按 ``(priority, id)`` 稳定排序（对齐 NCM1 ``enabled_rules``）。"""
        try:
            with self._db.session() as s:
                rows = list(s.scalars(select(orm.AdRuleRow).order_by(
                    orm.AdRuleRow.priority, orm.AdRuleRow.id,
                )))
            return [_row_to_view(row) for row in rows]
        except SQLAlchemyError as exc:
            raise RuleStoreError(f"读取规则词库失败：{exc}") from exc

    def get_rule(self, rule_id: str) -> Optional[RuleView]:
        """按 ID 取规则；不存在返回 ``None``；库损坏抛 :class:`RuleStoreError`。"""
        try:
            with self._db.session() as s:
                row = s.get(orm.AdRuleRow, str(rule_id))
                if row is None:
                    return None
                return _row_to_view(row)
        except SQLAlchemyError as exc:
            raise RuleStoreError(f"读取规则失败：{exc}") from exc

    # ---- 写入 ----

    def upsert_rule(
        self,
        *,
        rule_type: str,
        pattern: str,
        name: str = "",
        target: str = orm.AD_RULE_TARGET_ALL,
        enabled: bool = True,
        priority: int = 100,
        source: str = "manual",
        feedback: str = "",
        rule_id: Optional[str] = None,
    ) -> str:
        """新增或更新一条规则，返回规则 ID。

        - 传入 ``rule_id`` 且存在：更新内容，``version`` 递增，创建时间保留；
        - 不传 ID 或 ID 不存在：新建规则；
        - 入参不合法抛 :class:`RuleStoreError`，不落库。
        """
        _validate(rule_type, pattern, target)
        pattern_text = str(pattern or "").strip()
        try:
            with self._db.session() as s:
                row: Optional[orm.AdRuleRow] = None
                if rule_id:
                    row = s.get(orm.AdRuleRow, str(rule_id))
                if row is None:
                    row = orm.AdRuleRow(
                        id=f"u-{uuid.uuid4().hex}",
                        created_at=_now(),
                    )
                    s.add(row)
                row.name = str(name or "").strip()[:200]
                row.rule_type = rule_type
                row.pattern = pattern_text
                row.target = target
                row.enabled = bool(enabled)
                row.priority = int(priority)
                row.source = str(source or "manual").strip()[:32]
                row.feedback = str(feedback or "")
                row.version = int(row.version) + 1 if row.version else 1
                row.updated_at = _now()
                rule_id = str(row.id)
            return rule_id
        except SQLAlchemyError as exc:
            raise RuleStoreError(f"保存规则失败：{exc}") from exc

    def set_enabled(self, rule_id: str, enabled: bool) -> bool:
        """启用 / 停用规则；规则不存在返回 ``False``。"""
        try:
            with self._db.session() as s:
                row = s.get(orm.AdRuleRow, str(rule_id))
                if row is None:
                    return False
                row.enabled = bool(enabled)
                row.updated_at = _now()
                row.version = int(row.version) + 1 if row.version else 1
            return True
        except SQLAlchemyError as exc:
            raise RuleStoreError(f"更新规则启停失败：{exc}") from exc

    def delete_rule(self, rule_id: str) -> bool:
        """删除规则；规则不存在返回 ``False``。"""
        try:
            with self._db.session() as s:
                row = s.get(orm.AdRuleRow, str(rule_id))
                if row is None:
                    return False
                s.delete(row)
            return True
        except SQLAlchemyError as exc:
            raise RuleStoreError(f"删除规则失败：{exc}") from exc

    # ---- 诊断上下文 ----

    #: 部位 → 该部位适用的规则目标集合（``all`` 规则对全部部位生效）。
    _TARGET_SCOPE: dict[str, frozenset[str]] = {
        orm.AD_RULE_TARGET_BODY: frozenset({orm.AD_RULE_TARGET_ALL, orm.AD_RULE_TARGET_BODY}),
        orm.AD_RULE_TARGET_HEAD: frozenset({orm.AD_RULE_TARGET_ALL, orm.AD_RULE_TARGET_HEAD}),
        orm.AD_RULE_TARGET_SUMMARY: frozenset({orm.AD_RULE_TARGET_ALL, orm.AD_RULE_TARGET_SUMMARY}),
    }

    def _enabled_views(self) -> list[RuleView]:
        """当前全部启用规则（按稳定排序）；停用规则不进入诊断快照。"""
        return [view for view in self.list_rules() if view.enabled]

    @staticmethod
    def _build_context(views: list[RuleView]) -> adlexicon.DiagnosisContext:
        """把一组启用规则装配为不可变快照：关键词归 ``keywords``，正则归 ``patterns``。"""
        keywords: list[str] = []
        patterns: list[str] = []
        for view in views:
            if view.rule_type == orm.AD_RULE_TYPE_REGEX:
                patterns.append(view.pattern)
            else:
                keywords.append(view.pattern)
        return adlexicon.build_context(keywords, patterns)

    def diagnosis_context(self) -> adlexicon.DiagnosisContext:
        """取当前全部启用规则，装配为一份不可变诊断快照（扁平、不分部位）。

        关键词 / 短语归入 ``keywords``（子串、忽略大小写）；正则归入 ``patterns``
        （``search``、忽略大小写）。停用规则不进入快照。本方法每次从库内现取，
        不使用跨调用缓存；装配结果与 P1-B ``DiagnosisContext`` 完全兼容。

        部位过滤请使用 :meth:`diagnosis_target_contexts`；扁平口径保留仅供兼容，
        不参与按部位生效的诊断链路。
        """
        return self._build_context(self._enabled_views())

    def diagnosis_target_contexts(self) -> dict[str, adlexicon.DiagnosisContext]:
        """按诊断部位装配分组快照，范围字段真正参与诊断。

        返回 ``{body, head, summary}`` 三组不可变快照：

        - ``all`` 规则对三个部位都生效；
        - ``body`` 规则只进 ``body``；``head`` 只进 ``head``；``summary`` 只进 ``summary``；
        - 某部位分组不含被其范围排除的规则，诊断该部位时不会误用其他部位规则。

        每组均为 :class:`adlexicon.DiagnosisContext`；本方法每次从库内现取，不缓存。
        """
        enabled = self._enabled_views()
        return {
            target: self._build_context([v for v in enabled if v.target in scope])
            for target, scope in self._TARGET_SCOPE.items()
        }
