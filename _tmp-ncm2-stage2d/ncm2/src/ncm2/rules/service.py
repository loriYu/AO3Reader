"""规则诊断编排服务（只读闭环：内建规则 → 匹配 → 广告诊断 → 候选建议 → 结果）。

硬边界：
- 不访问 / 写入数据库，不写文件，不触发云端取回 / 上传 / 对账；
- 只读取选定本地资料用于诊断，不修改原件；
- 结果中的候选 / 建议均为只读线索，不回填书目、不自动裁决；
- 规则集版本与摘要来自 :mod:`rules.constants`，规则清单变化时摘要随之变化，
  旧预览不得沿用旧版本结果。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from ..library import orm
from ..library.ingest.encoding import EncodingError, decode_bytes
from . import ad_diagnosis, adlexicon, constants, suggestion


class DiagnosisReadError(RuntimeError):
    """只读读取 / 解码失败（读取失败、编码不可救等）。"""


class RuleDiagnosisService:
    """规则识别与只读诊断编排。

    ``gateway`` 为可选的只读本地文件网关（``LocalFileGateway.read_bytes``）；
    不传时在隔离夹具内直接按只读方式打开文件。受保护写方法 / 装配凭证不在本层使用。

    ``rule_store`` 为可选的动态广告规则词库仓储（:class:`rule_store.AdRuleStore`）。
    注入后，启用的用户规则在诊断入口并入本次不可变快照；规则变更立即参与后续新资料
    诊断，并进入规则摘要。未注入时行为与 P1-B 完全一致（仅内建规则 + 显式 extra）。
    """

    def __init__(self, gateway: Any = None, rule_store: Any = None) -> None:
        self._gateway = gateway
        self._rule_store = rule_store

    # ---- 只读读取 ----

    def _read_bytes(self, path: str | Path) -> bytes:
        target = Path(path)
        if self._gateway is not None:
            try:
                return self._gateway.read_bytes(target)
            except Exception as exc:  # 网关读取失败统一转为只读读取错误
                raise DiagnosisReadError(f"读取失败: {exc}") from exc
        try:
            return target.read_bytes()
        except OSError as exc:
            raise DiagnosisReadError(f"读取失败: {exc}") from exc

    def diagnose_file(
        self,
        path: str | Path,
        *,
        existing_summary: str = "",
        existing_tags: Any = None,
        existing_platform: str = "",
        extra_ad_keywords: Any = (),
        extra_ad_patterns: Any = (),
    ) -> dict[str, Any]:
        """只读读取本地资料并诊断；读取 / 解码失败返回 ``read_error`` 结构，不抛给 UI 崩溃。"""
        try:
            data = self._read_bytes(path)
            decoded = decode_bytes(data)
            body = decoded.text
            source_name = Path(path).name
        except (DiagnosisReadError, EncodingError, OSError, UnicodeDecodeError) as exc:
            return {
                "rule_set_version": constants.RULE_SET_VERSION,
                "rule_digest": constants.rule_digest(),
                "source_name": Path(path).name,
                "read_error": str(exc),
                "body_issues": [],
                "head_issues": [],
                "summary_diagnosis": {},
                "suggestion": {},
                "completion": {},
            }
        return self.diagnose_text(
            body,
            source_name=source_name,
            existing_summary=existing_summary,
            existing_tags=existing_tags,
            existing_platform=existing_platform,
            extra_ad_keywords=extra_ad_keywords,
            extra_ad_patterns=extra_ad_patterns,
        )

    # ---- 纯文本诊断 ----

    def diagnose_text(
        self,
        text: str,
        *,
        source_name: str = "",
        existing_summary: str = "",
        existing_tags: Any = None,
        existing_platform: str = "",
        extra_ad_keywords: Any = (),
        extra_ad_patterns: Any = (),
    ) -> dict[str, Any]:
        """对纯文本样本跑规则匹配、广告诊断与候选建议，返回只读结果结构。

        额外广告词 / 正则在入口统一规范化为一份不可变快照，正文、书头、简介、
        候选建议共用同一份显式快照；持久化词库规则按 ``target`` 部位分组，仅对
        对应部位生效。摘要基于本次各部位实际参与的规则分组计算。
        """
        body = str(text or "")
        words = list(extra_ad_keywords)
        patterns = list(extra_ad_patterns)

        # 持久化词库按部位分组快照；未注入 store 时三组均为空快照。
        target_ctxs: dict[str, adlexicon.DiagnosisContext]
        if self._rule_store is not None:
            target_ctxs = self._rule_store.diagnosis_target_contexts()
        else:
            empty = adlexicon.build_context()
            target_ctxs = {
                orm.AD_RULE_TARGET_BODY: empty,
                orm.AD_RULE_TARGET_HEAD: empty,
                orm.AD_RULE_TARGET_SUMMARY: empty,
            }

        def _merged(part: str) -> adlexicon.DiagnosisContext:
            """合并显式全局 extra 与该部位适用的词库规则为一份不可变快照。"""
            part_ctx = target_ctxs[part]
            return adlexicon.build_context(
                [*part_ctx.keywords, *words],
                [*part_ctx.patterns, *patterns],
            )

        body_ctx = _merged(orm.AD_RULE_TARGET_BODY)
        head_ctx = _merged(orm.AD_RULE_TARGET_HEAD)
        summary_ctx = _merged(orm.AD_RULE_TARGET_SUMMARY)

        body_issues = ad_diagnosis.diagnose_body(
            body,
            extra_ad_keywords=body_ctx.keywords,
            extra_ad_patterns=body_ctx.patterns,
        )
        head_issues = ad_diagnosis.diagnose_head(
            body,
            extra_ad_keywords=head_ctx.keywords,
            extra_ad_patterns=head_ctx.patterns,
        )

        summary_text = existing_summary or _first_summary(body)
        summary_diag = ad_diagnosis.diagnose_summary(
            summary_text,
            extra_ad_keywords=summary_ctx.keywords,
            extra_ad_patterns=summary_ctx.patterns,
        )
        suggestion_result = suggestion.suggest(
            source_name,
            body,
            existing_summary=existing_summary,
            existing_tags=existing_tags,
            existing_platform=existing_platform,
            extra_ad_keywords=summary_ctx.keywords,
            extra_ad_patterns=summary_ctx.patterns,
        )

        # 摘要按部位分组记录本次评估到的词库规则；被范围排除的规则不进对应分组。
        store_rules = {
            part: {"keywords": ctx.keywords, "patterns": ctx.patterns}
            for part, ctx in target_ctxs.items()
        }
        return {
            "rule_set_version": constants.RULE_SET_VERSION,
            "rule_digest": constants.compute_rule_digest(
                extra_keywords=words,
                extra_patterns=patterns,
                store_rules=store_rules,
            ),
            "source_name": source_name,
            "read_error": "",
            "body_issues": body_issues,
            "head_issues": head_issues,
            "summary_diagnosis": summary_diag,
            "suggestion": suggestion_result,
            "completion": suggestion_result.get("completion", {}),
        }

    def current_rule_signature(self) -> tuple[str, str]:
        """返回当前规则集 ``(版本, 完整摘要)``；与正文内容无关，供旧扫描记录一致性核验。

        摘要口径与 :meth:`diagnose_text` 落库的 ``rule_digest`` 一致：纳入内建
        规则 / 词典与持久化词库按部位分组的规则。旧扫描记录的版本或摘要与当前不一致
        时，必须拒绝套用新规则，要求重新扫描。
        """
        if self._rule_store is not None:
            target_ctxs = self._rule_store.diagnosis_target_contexts()
            store_rules = {
                part: {"keywords": ctx.keywords, "patterns": ctx.patterns}
                for part, ctx in target_ctxs.items()
            }
        else:
            store_rules = {}
        return (
            constants.RULE_SET_VERSION,
            constants.compute_rule_digest(store_rules=store_rules),
        )


def _first_summary(body: str) -> str:
    """从正文首段粗略取简介候选（仅线索，不覆盖入库简介）。"""
    for line in (body or "").split("\n"):
        line = line.strip()
        if line:
            return line[:200]
    return ""


# 重新导出广告词库模块（纯函数上下文传参；规则词库持久化见 rule_store）。
__all__ = ["RuleDiagnosisService", "DiagnosisReadError", "adlexicon", "constants", "rule_store"]
