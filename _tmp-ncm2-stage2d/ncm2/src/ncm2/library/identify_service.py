"""B2-b/2：识别命名 / 简介重提取只读建议与受控批量写回编排服务。

本层在 B2-b/1 已迁入的纯识别引擎（:mod:`ingest.identify` / ``title_clean`` /
``intro_clean`` / ``recognition``）之上，对接隔离库真实资料，形成完整闭环：

- **只读建议**：按「当前选中资料 / 全部符合条件资料 / 单个资料包」三种作用域，
  逐本给出拟议书名、作者、简介候选及原值、识别来源、置信度、风险与原因；
  扫描全程不落库、不改原始数据；
- **受控预览 / 应用 / 撤销**：复用既有 :class:`LibraryWriter` 的
  ``preview_edit / apply_edit / undo``、准入审计与乐观并发快照闸门；不另建绕过
  安全链路的写入通道；逐本报告成功 / 失败 / 跳过，单本失败不伪装整批成功；
- **简介重提取**：从当前有效来源重读正文开头（复用既有只读预览解码），经
  广告诊断给出候选简介，``intro_clean.judge`` 判定 changed / same / empty /
  still_ad；空简介、相同简介、仍含广告的结果不得覆盖；用户勾选确认后才回填。

安全边界：
- 只在隔离 SQLite / 虚构资料上验证完整闭环；不连接 NCM1 正式库、正式资料目录或云端；
- 不解除生产授权、PolicyGate、审计与 fail-closed 门禁；
- 预览只读，不得用当前库内容反推冒充已确认预览快照；
- 归档包内条目、EPUB / PDF / MOBI 等在当前模型下无可核验凭据时维持跳过并记差异。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from sqlalchemy import select

from ..security.grant_binding import AuthorizationBinding
from . import models, tags as tags_mod
from .ingest import intro_clean, source_platform, tag_taxonomy, title_clean, txt_meta
from .ingest.identify import FileParse, author_from_body, identify
from .orm import BookFileRow, BookRow, BookVersionRow, VERSION_STATUS_CURRENT
from .reextract_service import TAG_CHANGED, TAG_EMPTY, TAG_PROTECTED, TAG_SAME
from .writer import LibraryWriter

#: 平台候选状态：与标签四态同口径（可覆盖 / 无变化 / 取不到 / 已有值受保护）。
PLATFORM_CHANGED = TAG_CHANGED
PLATFORM_SAME = TAG_SAME
PLATFORM_EMPTY = TAG_EMPTY
PLATFORM_PROTECTED = TAG_PROTECTED


@dataclass(frozen=True)
class IdentifySuggestion:
    """单本识别命名只读建议（展示用；不写库）。"""

    book_id: str
    old_title: str
    old_author: str
    old_summary: str
    proposed_title: str
    proposed_author: str
    title_source: str
    author_source: str
    confidence: float
    risk: str
    reasons: tuple[str, ...] = ()
    changed_fields: tuple[str, ...] = ()
    needs_confirm: bool = False
    updated_at: str | None = None
    readable: bool = True
    note: str = ""
    # 番外线索（对齐 N1 末 20 章标题 ∨ 尾部 2000 字判定）；只读建议，不回写库。
    has_extra: bool = False


@dataclass(frozen=True)
class SummarySuggestion:
    """单本简介重提取只读候选（展示用；不写库）。"""

    book_id: str
    old_summary: str
    new_summary: str
    status: str  # intro_clean JUDGE_*
    reasons: tuple[str, ...] = ()
    updated_at: str | None = None
    readable: bool = True
    note: str = ""
    # 预览时的来源身份留痕（源文件指纹 / 大小），用于回填前复核正文是否已变化。
    source_sha256: str = ""
    source_size: int = 0


@dataclass(frozen=True)
class TagSuggestion:
    """单本标签只读候选（展示用；不写库）。"""

    book_id: str
    old_tags: str
    new_tags: str
    status: str  # TAG_CHANGED / TAG_SAME / TAG_EMPTY / TAG_PROTECTED
    reasons: tuple[str, ...] = ()
    updated_at: str | None = None
    readable: bool = True
    source_sha256: str = ""
    source_size: int = 0


@dataclass(frozen=True)
class PlatformSuggestion:
    """单本来源平台只读候选（展示用；不写库）。"""

    book_id: str
    old_platform: str
    new_platform: str
    status: str  # PLATFORM_CHANGED / PLATFORM_SAME / PLATFORM_EMPTY / PLATFORM_PROTECTED
    reasons: tuple[str, ...] = ()
    updated_at: str | None = None
    readable: bool = True
    source_sha256: str = ""
    source_size: int = 0


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _tag_key(tag: dict[str, str]) -> tuple[str, str]:
    return (str(tag.get("g") or ""), str(tag.get("t") or ""))


def _tag_set(text: str) -> set[tuple[str, str]]:
    return {_tag_key(t) for t in tags_mod.parse_tags(text)}


class IdentifyService:
    """识别命名 / 简介候选只读编排与受控写回编排。

    参数:
        db: 隔离数据库实例。
        writer: 通用受控写回编排服务（预览 / 应用 / 撤销 / 记录）。
        preview_service: 既有只读正文预览服务（简介重提取复用其解码样例）；
            缺省时简介候选标记为不可读，不影响书名 / 作者识别。
    """

    def __init__(
        self,
        db: Any,
        writer: LibraryWriter,
        preview_service: Any = None,
    ) -> None:
        self._db = db
        self._writer = writer
        self._preview = preview_service

    # ------------------------------------------------------------------
    # 只读建议：书名 / 作者
    # ------------------------------------------------------------------

    def suggest(
        self,
        book_ids: Sequence[str] | None = None,
        package_path: str | None = None,
    ) -> list[IdentifySuggestion]:
        """三作用域只读识别建议。

        - ``book_ids`` 非空：当前选中资料；
        - ``book_ids`` 为空且 ``package_path`` 非空：单个资料包内成员（按当前来源
          路径前缀匹配，守卫内复核）；
        - 两者皆空：全部符合条件资料。

        只读：不写库、不改动原始元数据；无法定位文件时仍给出基于当前元数据的建议。
        """
        wanted = set(book_ids or [])
        rows = self._rows(wanted, package_path)
        suggestions: list[IdentifySuggestion] = []
        for row in rows:
            suggestions.append(self._suggest_one(row))
        return suggestions

    def suggest_summaries(self, book_ids: Sequence[str] | None = None) -> list[SummarySuggestion]:
        """只读简介重提取候选；无可用预览服务 / 读取失败时记原因，不抛断整批。"""
        wanted = set(book_ids or [])
        rows = self._rows(wanted, None)
        results: list[SummarySuggestion] = []
        for row in rows:
            results.append(self._suggest_summary(row))
        return results

    def suggest_tags(self, book_ids: Sequence[str] | None = None) -> list[TagSuggestion]:
        """只读标签候选；文件名括号 / 正文头部 / 简介抽取，归并去重分组。"""
        wanted = set(book_ids or [])
        rows = self._rows(wanted, None)
        return [self._suggest_tag(row) for row in rows]

    def suggest_platforms(self, book_ids: Sequence[str] | None = None) -> list[PlatformSuggestion]:
        """只读来源平台候选；三级识别（文件名 → 包名/目录名 → 正文首尾水印）。"""
        wanted = set(book_ids or [])
        rows = self._rows(wanted, None)
        return [self._suggest_platform(row) for row in rows]

    # ------------------------------------------------------------------
    # 受控预览
    # ------------------------------------------------------------------

    def preview(self, choices: dict[str, dict[str, Any]]) -> Any:
        """书名 / 作者批量预览：逐本只读核验差异与并发快照，不落库。

        ``choices`` 为 ``{book_id: {"title": ..., "author": ...}}``；逐本独立草稿，
        不共用同一个 draft。
        """
        entries = []
        for book_id, draft in choices.items():
            entries.append(self._writer.preview_edit(book_id, dict(draft)))
        return models.PreviewResult(op_type=models.OP_IDENTIFY_BATCH, entries=tuple(entries))

    def preview_summaries(self, choices: dict[str, dict[str, Any]]) -> Any:
        """简介候选批量预览：逐本只读核验 ``summary`` 差异。"""
        entries = []
        for book_id, draft in choices.items():
            entries.append(self._writer.preview_edit(book_id, {"summary": draft.get("summary", "")}))
        return models.PreviewResult(op_type=models.OP_SUMMARY_REEXTRACT, entries=tuple(entries))

    # ------------------------------------------------------------------
    # 受控应用（逐本独立结果）
    # ------------------------------------------------------------------

    def apply(
        self,
        choices: dict[str, dict[str, Any]],
        *,
        scope: dict[str, str] | None = None,
        binding: AuthorizationBinding | None = None,
        task_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """逐本受控写回书名 / 作者；``scope`` 为已确认预览的 book_id→更新时间白名单。

        缺白名单、快照缺失或对象不在白名单内即拒绝该本；不自动重试避免重复副作用。
        """
        return self._apply(
            choices, scope=scope, binding=binding, task_id=task_id,
            op_type=models.OP_IDENTIFY_BATCH,
        )

    def apply_summaries(
        self,
        choices: dict[str, dict[str, Any]],
        *,
        scope: dict[str, Any] | None = None,
        binding: AuthorizationBinding | None = None,
        task_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """逐本受控回填简介；服务层强制复核候选可回填状态，不依赖 UI 隐藏按钮。

        独立拒绝条件（任一不满足即拒绝，不产生成功记录 / 不写库）：
        - 已确认预览白名单缺失或对象不在白名单；
        - 重新从当前来源复核，候选状态必须为 ``changed``（empty / same / still_ad 一律拒绝）；
        - 自动提取候选原样回填；人工修改值必须重新通过 ``intro_clean.judge`` 复核
          （非空、与旧简介不同、无广告残留），偏离安全口径即拒绝；
        - 预览后旧简介已变（``updated_at`` / 旧简介快照不一致）→ 要求重新预览；
        - 预览后正文来源身份（指纹 / 大小）已变 → 拒绝使用旧候选；
        - 复核全程只读，不修改原始正文或简介。
        """
        results: list[dict[str, Any]] = []
        scope_missing = scope is None or not scope
        for book_id, draft in choices.items():
            chosen = str(draft.get("summary", ""))
            if scope_missing:
                results.append(self._result(book_id, False, "denied", "缺少已确认预览范围白名单"))
                continue
            raw_snap = scope.get(book_id)
            if raw_snap is None:
                results.append(self._result(book_id, False, "denied", "对象不在已确认预览范围内"))
                continue
            snap = self._normalize_snapshot(raw_snap)

            with self._db.session() as s:
                row = s.get(BookRow, book_id)
                if row is None:
                    results.append(self._result(book_id, False, "denied", "资料不存在"))
                    continue
                current_updated = _iso(row.updated_at)
                current_old_summary = row.summary or ""

            # 重新从当前来源复核候选状态与内容（只读），并按磁盘当前内容核验来源身份。
            fresh = self._fresh_summary_check(book_id)
            current_identity = self._live_identity(book_id)

            if fresh.status != intro_clean.JUDGE_CHANGED:
                results.append(self._result(
                    book_id, False, "denied",
                    f"候选状态为 {fresh.status}，未通过重提取覆盖判定（empty/same/still_ad 不得覆盖）",
                ))
                continue
            # 区分自动提取候选与人工修改候选：人工修改值必须重新跑非空 / 与旧简介不同 /
            # 广告残留复核；任一不通过即拒绝，不放宽广告安全判断。
            edited = chosen.strip() != (fresh.new_summary or "").strip()
            if edited:
                rejudged = intro_clean.judge(current_old_summary, chosen)
                if rejudged != intro_clean.JUDGE_CHANGED:
                    results.append({
                        "book_id": book_id, "ok": False, "outcome": "denied",
                        "reason": (f"人工修改候选未通过复核（{rejudged}）：空内容 / 与旧简介相同 / "
                                   "仍含广告均不得覆盖"),
                        "changed": False, "edited": True,
                    })
                    continue
            if snap.get("old_summary") is not None and snap["old_summary"] != current_old_summary:
                results.append(self._result(
                    book_id, False, "denied", "预览后旧简介已变更，请重新预览后再确认",
                ))
                continue
            if snap.get("updated_at") is not None and snap["updated_at"] != current_updated:
                results.append(self._result(
                    book_id, False, "denied", "预览后旧简介已变更，请重新预览后再确认",
                ))
                continue
            # 来源身份按磁盘当前内容复核：不可读 / 缺失 / 指纹不可靠即拒绝；
            # 预览时留下的指纹也必须可信，否则视为过期候选，要求重新预览。
            if not current_identity["ok"]:
                results.append(self._result(
                    book_id, False, "denied",
                    f"来源文件无法取得可靠指纹，拒绝回填：{current_identity['note']}",
                ))
                continue
            if not snap.get("source_sha256"):
                results.append(self._result(
                    book_id, False, "denied", "预览时来源身份不可核验，请重新预览后再确认",
                ))
                continue
            if (snap["source_sha256"] != current_identity["sha256"]
                    or snap["source_size"] != current_identity["size"]):
                results.append(self._result(
                    book_id, False, "denied", "预览后正文来源已变化，拒绝使用旧候选",
                ))
                continue

            res = self._writer.apply_edit(
                book_id, {"summary": chosen}, op_type=models.OP_SUMMARY_REEXTRACT,
                task_id=task_id, expected_updated_at=current_updated, binding=binding,
            )
            results.append({
                "book_id": book_id,
                "ok": res.ok,
                "outcome": res.outcome.value,
                "reason": res.reason,
                "changed": bool(res.payload and res.payload.get("changed")),
                "edited": edited,
            })
        return results

    # ------------------------------------------------------------------
    # 受控预览 / 白名单：标签 / 平台
    # ------------------------------------------------------------------

    def tag_scope(self, suggestions: Sequence[TagSuggestion]) -> dict[str, dict[str, Any]]:
        """把已确认预览的标签候选整理成回填白名单快照（旧标签 / 更新时间 / 来源身份 / 新候选）。

        可写标签：``changed``（旧标签为空）或 ``protected``（旧标签非空、新标签不同，
        待显式覆盖）；``same`` / ``empty`` 不进入白名单。
        """
        return {
            s.book_id: {
                "updated_at": s.updated_at,
                "source_sha256": s.source_sha256,
                "source_size": s.source_size,
                "new_tags": s.new_tags,
                "old_tags": s.old_tags,
                "tag_status": s.status,
            }
            for s in suggestions
            if s.status in (TAG_CHANGED, TAG_PROTECTED)
        }

    def platform_scope(self, suggestions: Sequence[PlatformSuggestion]) -> dict[str, dict[str, Any]]:
        """把已确认预览的平台候选整理成回填白名单快照。"""
        return {
            s.book_id: {
                "updated_at": s.updated_at,
                "source_sha256": s.source_sha256,
                "source_size": s.source_size,
                "new_platform": s.new_platform,
                "old_platform": s.old_platform,
                "platform_status": s.status,
            }
            for s in suggestions
            if s.status in (PLATFORM_CHANGED, PLATFORM_PROTECTED)
        }

    # ------------------------------------------------------------------
    # 受控应用：标签 / 平台（逐本独立结果，复用既有 Writer 与门禁）
    # ------------------------------------------------------------------

    def apply_tags(
        self,
        choices: dict[str, dict[str, Any]],
        *,
        scope: dict[str, Any] | None = None,
        binding: AuthorizationBinding | None = None,
        task_id: str | None = None,
        override_tags: bool = False,
    ) -> list[dict[str, Any]]:
        """逐本受控回填标签（单字段链路，供独立调用 / 测试）。

        独立拒绝条件（任一不满足即拒绝，不产生成功记录 / 不写库）：
        - 已确认预览白名单缺失或对象不在白名单；
        - 写回必须绑定预览快照候选：传入标签与快照 ``new_tags`` 不一致、或实时重扫
          候选与快照不一致，一律拒绝并要求重新预览；不得以 book_id 在白名单内就写入
          未确认标签；``override_tags=True`` 仅表示允许覆盖已有非空标签，不构成绕过
          预览候选确认的授权；
        - 已有非空标签且未明确选择覆盖时跳过；``empty`` 候选拒绝，``same`` 跳过；
        - 预览后旧标签 / 更新时间 / 来源身份已变 → 拒绝或要求重新预览。
        """
        return self._apply_meta(
            tag_choices=choices, plat_choices={},
            tag_scope=scope, plat_scope={},
            binding=binding, task_id=task_id,
            override_tags=override_tags, override_platform=False,
        )

    def apply_platforms(
        self,
        choices: dict[str, dict[str, Any]],
        *,
        scope: dict[str, Any] | None = None,
        binding: AuthorizationBinding | None = None,
        task_id: str | None = None,
        override_platform: bool = False,
    ) -> list[dict[str, Any]]:
        """逐本受控回填来源平台；口径与标签受控写回一致。

        平台线索只是普通元数据，不作为打星 / 清洗 / 删除 / 上传等危险操作的授权依据。
        """
        return self._apply_meta(
            tag_choices={}, plat_choices=choices,
            tag_scope={}, plat_scope=scope,
            binding=binding, task_id=task_id,
            override_tags=False, override_platform=override_platform,
        )

    def apply_meta(
        self,
        tag_choices: dict[str, dict[str, Any]],
        plat_choices: dict[str, dict[str, Any]],
        *,
        tag_scope: dict[str, Any] | None = None,
        plat_scope: dict[str, Any] | None = None,
        binding: AuthorizationBinding | None = None,
        task_id: str | None = None,
        override_tags: bool = False,
        override_platform: bool = False,
    ) -> list[dict[str, Any]]:
        """同书标签 + 平台合并受控回填。

        同一本书的标签与平台在**单次** ``writer.apply_edit`` 内合并写回，避免先后
        两次写回把 ``updated_at`` 推后、使第二次乐观并发快照误判为过期；门禁、候选
        双绑定、来源指纹 / 旧值 / 并发复核口径与单字段链路完全一致。
        """
        return self._apply_meta(
            tag_choices=tag_choices, plat_choices=plat_choices,
            tag_scope=tag_scope, plat_scope=plat_scope,
            binding=binding, task_id=task_id,
            override_tags=override_tags, override_platform=override_platform,
        )

    # ------------------------------------------------------------------ 内部写回

    def _apply_meta(
        self,
        tag_choices: dict[str, dict[str, Any]],
        plat_choices: dict[str, dict[str, Any]],
        *,
        tag_scope: dict[str, Any] | None,
        plat_scope: dict[str, Any] | None,
        binding: AuthorizationBinding | None,
        task_id: str | None,
        override_tags: bool,
        override_platform: bool,
    ) -> list[dict[str, Any]]:
        ids = list(dict.fromkeys(list(tag_choices.keys()) + list(plat_choices.keys())))
        results: list[dict[str, Any]] = []
        for book_id in ids:
            want_tag = book_id in tag_choices
            want_plat = book_id in plat_choices
            if want_tag and not tag_scope:
                results.append(self._result(book_id, False, "denied", "缺少已确认预览范围白名单"))
                continue
            if want_plat and not plat_scope:
                results.append(self._result(book_id, False, "denied", "缺少已确认预览范围白名单"))
                continue

            tag_snap_raw = tag_scope.get(book_id) if want_tag else None
            plat_snap_raw = plat_scope.get(book_id) if want_plat else None
            if want_tag and tag_snap_raw is None:
                results.append(self._result(book_id, False, "denied", "对象不在已确认预览范围内"))
                continue
            if want_plat and plat_snap_raw is None:
                results.append(self._result(book_id, False, "denied", "对象不在已确认预览范围内"))
                continue

            with self._db.session() as s:
                row = s.get(BookRow, book_id)
                if row is None:
                    results.append(self._result(book_id, False, "denied", "资料不存在"))
                    continue
                current_updated = _iso(row.updated_at)
                current_old_tags = row.tags or ""
                current_old_platform = (row.source_platform or "").strip()

            fresh_tag = self._suggest_tag(self._row(book_id))
            fresh_plat = self._suggest_platform(self._row(book_id))
            current_identity = self._live_identity(book_id)

            # ---- 标签字段复核 ----
            tag_draft: str | None = None
            tag_skip_reason = ""
            if want_tag:
                snap = self._normalize_snapshot_tag(tag_snap_raw)
                if fresh_tag.status == TAG_EMPTY:
                    results.append(self._result(book_id, False, "denied", "标签候选为空，不得覆盖"))
                    continue
                if fresh_tag.status == TAG_SAME:
                    tag_skip_reason = "标签与当前一致，无需修改"
                elif current_old_tags.strip() and not override_tags:
                    tag_skip_reason = "已有标签，默认保护，未覆盖标签（需明确选择覆盖）"
                else:
                    snap_set = _tag_set(snap.get("new_tags") or "")
                    chosen_set = _tag_set(tag_choices[book_id].get("tags"))
                    fresh_set = _tag_set(fresh_tag.new_tags)
                    if not snap_set:
                        results.append(self._result(book_id, False, "denied", "预览快照标签候选为空，请重新预览"))
                        continue
                    if chosen_set != snap_set:
                        results.append(self._result(
                            book_id, False, "denied",
                            "传入标签与已确认预览候选不一致，请重新预览后再确认"))
                        continue
                    if fresh_set != snap_set:
                        results.append(self._result(
                            book_id, False, "denied",
                            "预览后标签候选已变化，请重新预览后再确认"))
                        continue
                    if snap.get("old_tags") is not None and snap["old_tags"] != current_old_tags:
                        results.append(self._result(
                            book_id, False, "denied", "预览后旧标签已变更，请重新预览后再确认"))
                        continue
                    tag_draft = str(snap["new_tags"] or "")
                    if not tag_draft.strip():
                        results.append(self._result(book_id, False, "denied", "标签候选为空，不得覆盖"))
                        continue

            # ---- 平台字段复核 ----
            plat_draft: str | None = None
            plat_skip_reason = ""
            if want_plat:
                snap_p = self._normalize_snapshot_platform(plat_snap_raw)
                if fresh_plat.status == PLATFORM_EMPTY:
                    results.append(self._result(book_id, False, "denied", "平台候选为空，不得覆盖"))
                    continue
                if fresh_plat.status == PLATFORM_SAME:
                    plat_skip_reason = "平台与当前一致，无需修改"
                elif current_old_platform and not override_platform:
                    plat_skip_reason = "已有平台值，默认保护，未覆盖平台（需明确选择覆盖）"
                else:
                    snap_platform = (snap_p.get("new_platform") or "").strip()
                    chosen_platform = str(plat_choices[book_id].get("source_platform") or "").strip()
                    if not snap_platform:
                        results.append(self._result(book_id, False, "denied", "预览快照平台候选为空，请重新预览"))
                        continue
                    if chosen_platform != snap_platform:
                        results.append(self._result(
                            book_id, False, "denied",
                            "传入平台与已确认预览候选不一致，请重新预览后再确认"))
                        continue
                    if fresh_plat.new_platform.strip() != snap_platform:
                        results.append(self._result(
                            book_id, False, "denied", "预览后平台候选已变化，请重新预览后再确认"))
                        continue
                    if snap_p.get("old_platform") is not None and snap_p["old_platform"] != current_old_platform:
                        results.append(self._result(
                            book_id, False, "denied", "预览后旧平台已变更，请重新预览后再确认"))
                        continue
                    plat_draft = snap_platform

            # ---- 共享快照 / 并发 / 来源身份复核 ----
            if want_tag and tag_draft is not None:
                snap = self._normalize_snapshot_tag(tag_snap_raw)
                if snap.get("updated_at") is not None and snap["updated_at"] != current_updated:
                    results.append(self._result(book_id, False, "denied", "预览后记录已变更，请重新预览后再确认"))
                    continue
            if want_plat and plat_draft is not None:
                snap_p = self._normalize_snapshot_platform(plat_snap_raw)
                if snap_p.get("updated_at") is not None and snap_p["updated_at"] != current_updated:
                    results.append(self._result(book_id, False, "denied", "预览后记录已变更，请重新预览后再确认"))
                    continue
            if not current_identity["ok"]:
                results.append(self._result(
                    book_id, False, "denied",
                    f"来源文件无法取得可靠指纹，拒绝回填：{current_identity['note']}"))
                continue

            # 来源身份逐字段独立核验：标签快照、平台快照分别与当前实时来源身份比对，
            # 任一快照缺可靠 SHA256 / size 无效 / size 不符 / 身份不可信，整本拒绝
            # 本次合并写回，不得只写入其中一个字段；不允许一份快照代表另一份通过核验。
            def _identity_matches(snap: dict[str, Any]) -> tuple[bool, str]:
                if not snap.get("source_sha256"):
                    return False, "预览时来源身份不可核验，请重新预览后再确认"
                size = snap.get("source_size")
                # 缺失 / None / 非整数 / 布尔 / 负数均视为无效 size；明确提供的整数 0
                # 是合法 0 字节文件大小，仍允许。
                if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                    return False, "预览快照来源大小不可核验，请重新预览后再确认"
                if (snap["source_sha256"] != current_identity["sha256"]
                        or size != current_identity["size"]):
                    return False, "预览后正文来源已变化，拒绝使用旧候选"
                return True, ""

            if tag_draft is not None:
                tag_ok, tag_reason = _identity_matches(
                    self._normalize_snapshot_tag(tag_snap_raw))
                if not tag_ok:
                    results.append(self._result(book_id, False, "denied", tag_reason))
                    continue
            if plat_draft is not None:
                plat_ok, plat_reason = _identity_matches(
                    self._normalize_snapshot_platform(plat_snap_raw))
                if not plat_ok:
                    results.append(self._result(book_id, False, "denied", plat_reason))
                    continue

            draft: dict[str, str] = {}
            if tag_draft is not None:
                draft["tags"] = tag_draft
            if plat_draft is not None:
                draft["source_platform"] = plat_draft
            if not draft:
                results.append({
                    "book_id": book_id, "ok": True, "outcome": "skipped",
                    "reason": "；".join(r for r in (tag_skip_reason, plat_skip_reason) if r)
                    or "无可写回字段",
                    "changed": False,
                    "protected_tags": bool(tag_skip_reason and current_old_tags.strip()),
                    "protected_platform": bool(plat_skip_reason and current_old_platform),
                })
                continue

            res = self._writer.apply_edit(
                book_id, draft, op_type=models.OP_IDENTIFY_BATCH,
                task_id=task_id, expected_updated_at=current_updated, binding=binding,
            )
            results.append({
                "book_id": book_id,
                "ok": res.ok,
                "outcome": res.outcome.value,
                "reason": res.reason,
                "changed": bool(res.payload and res.payload.get("changed")),
            })
        return results

    @staticmethod
    def _normalize_snapshot(raw: Any) -> dict[str, Any]:
        """兼容旧格式：scope 值为更新时间字符串时只保留 updated_at 字段。"""
        if isinstance(raw, str):
            return {"updated_at": raw, "source_sha256": "", "source_size": 0,
                    "new_summary": "", "old_summary": None}
        if isinstance(raw, dict):
            return {
                "updated_at": raw.get("updated_at"),
                "source_sha256": raw.get("source_sha256", ""),
                "source_size": raw.get("source_size", 0),
                "new_summary": raw.get("new_summary", ""),
                "old_summary": raw.get("old_summary"),
            }
        return {}

    @staticmethod
    def _normalize_snapshot_tag(raw: Any) -> dict[str, Any]:
        if isinstance(raw, str):
            return {"updated_at": raw, "source_sha256": "", "source_size": None,
                    "new_tags": "", "old_tags": None}
        if isinstance(raw, dict):
            return {
                "updated_at": raw.get("updated_at"),
                "source_sha256": raw.get("source_sha256", ""),
                # 缺失 size 保留为 None，不伪装成有效 0；有效性由身份复核判定。
                "source_size": raw.get("source_size", None),
                "new_tags": raw.get("new_tags", ""),
                "old_tags": raw.get("old_tags"),
            }
        return {}

    @staticmethod
    def _normalize_snapshot_platform(raw: Any) -> dict[str, Any]:
        if isinstance(raw, str):
            return {"updated_at": raw, "source_sha256": "", "source_size": None,
                    "new_platform": "", "old_platform": None}
        if isinstance(raw, dict):
            return {
                "updated_at": raw.get("updated_at"),
                "source_sha256": raw.get("source_sha256", ""),
                # 缺失 size 保留为 None，不伪装成有效 0；有效性由身份复核判定。
                "source_size": raw.get("source_size", None),
                "new_platform": raw.get("new_platform", ""),
                "old_platform": raw.get("old_platform"),
            }
        return {}

    def _row(self, book_id: str) -> BookRow:
        with self._db.session() as s:
            row = s.get(BookRow, book_id)
            if row is None:
                raise KeyError(book_id)
            return row

    def _fresh_summary_check(self, book_id: str) -> SummarySuggestion:
        with self._db.session() as s:
            row = s.get(BookRow, book_id)
            if row is None:
                return SummarySuggestion(
                    book_id=book_id, old_summary="", new_summary="",
                    status=intro_clean.JUDGE_EMPTY, reasons=("资料不存在",),
                )
            return self._suggest_summary(row)

    def undo(self, op_id: str, *, task_id: str | None = None,
             binding: AuthorizationBinding | None = None) -> Any:
        """撤销本次识别 / 简介回填（复用既有受控撤销；冲突检测在网关）。"""
        return self._writer.undo(op_id, task_id=task_id, binding=binding)

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _rows(self, wanted: set[str], package_path: str | None) -> list[BookRow]:
        with self._db.session() as s:
            stmt = select(BookRow).order_by(BookRow.book_id)
            rows = list(s.scalars(stmt).all())
        if wanted:
            rows = [r for r in rows if r.book_id in wanted]
        if package_path:
            kept: list[BookRow] = []
            for r in rows:
                with self._db.session() as s:
                    path = self._resolve_local_path(s, r.book_id)
                if self._is_within_package(path, package_path):
                    kept.append(r)
            rows = kept
        return rows

    @staticmethod
    def _is_within_package(child: str | None, root: str | None) -> bool:
        """严格祖先 / 同包判断：规范化后用 ``relative_to``，不做字符串前缀包含。

        - 根目录本身及其真正子目录匹配；
        - 仅有相同字符串前缀、实际不在该目录下的路径（如 ``/A`` 与相邻目录 ``/AB``）
          不匹配；
        - 路径解析异常 / 符号链接越出根目录时一律判为不匹配，不扩大单包范围。
        """
        if not child or not root:
            return False
        try:
            root_p = Path(root).resolve(strict=False)
            child_p = Path(child).resolve(strict=False)
            child_p.relative_to(root_p)
            return True
        except (ValueError, OSError, TypeError):
            return False

    def _suggest_one(self, row: BookRow) -> IdentifySuggestion:
        with self._db.session() as s:
            stats = self._stats_for(s, row.book_id)
            filename = self._display_name(s, row.book_id)
            old_title = row.title or ""
            old_author = row.author or ""
            old_summary = row.summary or ""
            updated_at = _iso(row.updated_at)

        # 只读扫描通道一次打开、一次顺序扫描，同时提供开头受限样例、末 20 条章节
        # 标题与尾部 2000 字符：NCM1 五组头部规则据此补充标题 / 作者候选；番外线索
        # 对齐 N1 parse_txt 的「末 20 章标题 ∨ 尾部 2000 字」。预览服务未装配 /
        # 不可读时保守留空，不猜测、不绕过 PathGuard，也不用最后一章重复填充或
        # 虚构章节列表。本服务不再额外调用 preview() 二次打开同一本文件。
        chapter_titles: list[str] = []
        preview_tail = ""
        preview_head = ""
        if self._preview is not None:
            chapter_titles, preview_tail, preview_head = self._preview.scan_extra(row.book_id)

        meta_title, meta_author = "", ""
        if preview_head:
            body_title, body_author = txt_meta.extract_title_author(preview_head)
            # 库内已有标题 / 作者受保护：正文规则候选只补空值，不覆盖已有值。
            meta_title = body_title if not old_title else ""
            meta_author = body_author if not old_author else ""
        has_extra = txt_meta.detect_extra(chapter_titles, preview_tail)

        parse = FileParse(
            ok=bool(filename),
            chars=stats["chars"],
            chapter_count=stats["chapter_count"],
            last_chapter=stats["last_chapter"],
            chapter_titles=chapter_titles,
            head_sample=preview_head,
            meta_title=meta_title,
            meta_author=meta_author,
            has_extra=has_extra,
        )
        ident = identify(filename or old_title, parse)

        # 服务层对齐 N1 reidentify 的正文兜底口径：正文规则抽出的作者在本服务统一
        # 标记为「正文首段」，与既有作者兜底展示口径一致。
        if ident.author_source == "正文":
            ident.author_source = "正文首段"

        # 文件名 / 正文规则都没认出作者、且数据库原有作者也为空时，才复用只读预览
        # 通道取正文首段样例做作者兜底（对齐 NCM1 library.py 入库 / 识别兜底）。数据库
        # 已有作者时保留原值，正文首段不得覆盖；预览服务未装配、来源不可读或读取失败
        # 时同样保守保留原作者，不猜测、不绕过 PathGuard。文件名作者优先级最高。
        if not ident.author and not old_author and preview_head:
            body_author = author_from_body(preview_head)
            if body_author:
                ident.author = body_author
                ident.author_source = "正文首段"

        proposed_title = ident.title or old_title
        proposed_author = ident.author or old_author

        # 书名清理：在识别出的书名上再走一遍标题规整（对齐 NCM1 titleclean）。
        cleaned_title, title_notes, risk = title_clean.clean_title(proposed_title, proposed_author)
        if cleaned_title:
            proposed_title = cleaned_title

        changed_fields: list[str] = []
        if proposed_title != old_title and proposed_title:
            changed_fields.append("title")
        if proposed_author != old_author and proposed_author:
            changed_fields.append("author")

        reasons = tuple(ident.reasons) + tuple(title_notes)
        return IdentifySuggestion(
            book_id=row.book_id,
            old_title=old_title,
            old_author=old_author,
            old_summary=old_summary,
            proposed_title=proposed_title,
            proposed_author=proposed_author,
            title_source=ident.title_source or "文件名",
            author_source=ident.author_source or "文件名",
            confidence=round(ident.confidence, 3),
            risk=risk,
            reasons=reasons,
            changed_fields=tuple(changed_fields),
            needs_confirm=bool(ident.needs_confirm),
            updated_at=updated_at,
            readable=bool(filename),
            note="" if filename else "无本地来源文件名，建议基于当前元数据生成",
            has_extra=bool(ident.has_extra),
        )

    def _suggest_summary(self, row: BookRow) -> SummarySuggestion:
        old_summary = row.summary or ""
        updated_at = _iso(row.updated_at)
        identity = self._live_identity(row.book_id)
        if not identity["ok"]:
            # 来源当前内容无法取得可靠指纹：候选不可信，留空指纹，应用时 fail-closed。
            return SummarySuggestion(
                book_id=row.book_id, old_summary=old_summary, new_summary="",
                status=intro_clean.JUDGE_EMPTY, reasons=(identity["note"] or "来源不可核验",),
                updated_at=updated_at, readable=False,
                source_sha256="", source_size=0,
            )
        if self._preview is None:
            return SummarySuggestion(
                book_id=row.book_id, old_summary=old_summary, new_summary="",
                status=intro_clean.JUDGE_EMPTY, reasons=("预览服务未装配，无法重提取简介",),
                updated_at=updated_at, readable=False,
                source_sha256=identity["sha256"], source_size=identity["size"],
            )
        preview = self._preview.preview(row.book_id)
        if not getattr(preview, "ok", False):
            return SummarySuggestion(
                book_id=row.book_id, old_summary=old_summary, new_summary="",
                status=intro_clean.JUDGE_EMPTY,
                reasons=(getattr(preview, "note", "正文样例读取失败") or "正文样例读取失败",),
                updated_at=updated_at, readable=False,
                source_sha256=identity["sha256"], source_size=identity["size"],
            )
        head = getattr(preview, "head", "") or ""
        if not head.strip():
            return SummarySuggestion(
                book_id=row.book_id, old_summary=old_summary, new_summary="",
                status=intro_clean.JUDGE_EMPTY, reasons=("正文开头为空，无法提取简介",),
                updated_at=updated_at, readable=True,
                source_sha256=identity["sha256"], source_size=identity["size"],
            )
        from ..rules import ad_diagnosis

        diag = ad_diagnosis.diagnose_summary(head)
        new_summary = (diag.get("cleaned_suggestion") or "").strip()
        status = intro_clean.judge(old_summary, new_summary)
        reasons: list[str] = []
        if diag.get("suspected_ad"):
            reasons.append("候选简介仍含广告 / 站点统计线索，需人工复核")
        if status == intro_clean.JUDGE_STILL_AD:
            reasons.append("仍含广告，不得覆盖")
        return SummarySuggestion(
            book_id=row.book_id, old_summary=old_summary, new_summary=new_summary,
            status=status, reasons=tuple(reasons), updated_at=updated_at, readable=True,
            source_sha256=identity["sha256"], source_size=identity["size"],
        )

    def _preview_context(self, row: BookRow) -> dict[str, Any]:
        """只读拉取正文样例与来源身份；返回 identity / head / tail / filename / parent_name。

        identity 不可信、预览服务未装配或读取失败时，head / tail 保守留空，应用层
        fail-closed；不猜、不绕过 PathGuard。
        """
        identity = self._live_identity(row.book_id)
        if not identity["ok"]:
            return {"identity": identity, "head": "", "tail": "", "filename": "",
                    "parent_name": "", "preview_ok": False, "note": identity["note"]}
        if self._preview is None:
            return {"identity": identity, "head": "", "tail": "", "filename": "",
                    "parent_name": "", "preview_ok": False,
                    "note": "预览服务未装配，无法读取正文样例"}
        preview = self._preview.preview(row.book_id)
        if not getattr(preview, "ok", False):
            return {"identity": identity, "head": "", "tail": "", "filename": "",
                    "parent_name": "", "preview_ok": False,
                    "note": getattr(preview, "note", "正文样例读取失败") or "正文样例读取失败"}
        head = getattr(preview, "head", "") or ""
        tail = getattr(preview, "tail", "") or ""
        with self._db.session() as s:
            filename = self._display_name(s, row.book_id)
            rel_path = self._resolve_local_path(s, row.book_id)
        parent_name = Path(rel_path).parent.name if rel_path else ""
        return {"identity": identity, "head": head, "tail": tail, "filename": filename,
                "parent_name": parent_name, "preview_ok": True, "note": ""}

    def _suggest_tag(self, row: BookRow) -> TagSuggestion:
        old_tags = row.tags or ""
        updated_at = _iso(row.updated_at)
        ctx = self._preview_context(row)
        identity = ctx["identity"]
        if not identity["ok"]:
            return TagSuggestion(
                book_id=row.book_id, old_tags=old_tags, new_tags="",
                status=TAG_EMPTY, reasons=(identity["note"] or "来源不可核验",),
                updated_at=updated_at, readable=False, source_sha256="", source_size=0,
            )
        if not ctx["preview_ok"] or not ctx["head"].strip():
            return TagSuggestion(
                book_id=row.book_id, old_tags=old_tags, new_tags="",
                status=TAG_EMPTY, reasons=(ctx["note"] or "正文样例不可读，无法抽取标签",),
                updated_at=updated_at, readable=False,
                source_sha256=identity["sha256"], source_size=identity["size"],
            )
        new_list = tag_taxonomy.extract_tags(ctx["head"], ctx["filename"], row.summary or "")
        new_tags = tags_mod.serialize_tags(new_list)
        old_set = _tag_set(old_tags)
        new_set = {_tag_key(t) for t in new_list}
        if not new_list:
            status = TAG_EMPTY
        elif old_set == new_set:
            status = TAG_SAME
        elif old_tags.strip():
            status = TAG_PROTECTED
        else:
            status = TAG_CHANGED
        reasons: list[str] = []
        if status == TAG_PROTECTED:
            reasons.append("已有标签，默认保护；明确选择覆盖后才写回")
        return TagSuggestion(
            book_id=row.book_id, old_tags=old_tags, new_tags=new_tags,
            status=status, reasons=tuple(reasons), updated_at=updated_at,
            readable=True, source_sha256=identity["sha256"], source_size=identity["size"],
        )

    def _suggest_platform(self, row: BookRow) -> PlatformSuggestion:
        old_platform = (row.source_platform or "").strip()
        updated_at = _iso(row.updated_at)
        ctx = self._preview_context(row)
        identity = ctx["identity"]
        if not identity["ok"]:
            return PlatformSuggestion(
                book_id=row.book_id, old_platform=old_platform, new_platform="",
                status=PLATFORM_EMPTY, reasons=(identity["note"] or "来源不可核验",),
                updated_at=updated_at, readable=False, source_sha256="", source_size=0,
            )
        if not ctx["preview_ok"] and not ctx["filename"]:
            return PlatformSuggestion(
                book_id=row.book_id, old_platform=old_platform, new_platform="",
                status=PLATFORM_EMPTY, reasons=(ctx["note"] or "正文样例不可读，无法识别平台",),
                updated_at=updated_at, readable=False,
                source_sha256=identity["sha256"], source_size=identity["size"],
            )
        new_platform = source_platform.detect_source(
            ctx["filename"], ctx["parent_name"], ctx["head"], ctx["tail"],
        )
        if not new_platform:
            status = PLATFORM_EMPTY
        elif old_platform == new_platform:
            status = PLATFORM_SAME
        elif old_platform:
            status = PLATFORM_PROTECTED
        else:
            status = PLATFORM_CHANGED
        reasons: list[str] = []
        if status == PLATFORM_PROTECTED:
            reasons.append("已有平台值，默认保护；明确选择覆盖后才写回")
        return PlatformSuggestion(
            book_id=row.book_id, old_platform=old_platform, new_platform=new_platform,
            status=status, reasons=tuple(reasons), updated_at=updated_at,
            readable=True, source_sha256=identity["sha256"], source_size=identity["size"],
        )

    def summary_scope(self, suggestions: Sequence[SummarySuggestion]) -> dict[str, dict[str, Any]]:
        """把已确认预览的候选整理成回填白名单快照（旧简介更新时间 + 来源身份）。"""
        return {
            s.book_id: {
                "updated_at": s.updated_at,
                "source_sha256": s.source_sha256,
                "source_size": s.source_size,
                "new_summary": s.new_summary,
                "old_summary": s.old_summary,
            }
            for s in suggestions
            if s.status == intro_clean.JUDGE_CHANGED
        }

    def _apply(
        self,
        choices: dict[str, dict[str, Any]],
        *,
        scope: dict[str, str] | None,
        binding: AuthorizationBinding | None,
        task_id: str | None,
        op_type: str,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        scope_missing = scope is None or not scope
        for book_id, draft in choices.items():
            if scope_missing:
                results.append(self._result(book_id, False, "denied", "缺少已确认预览范围白名单"))
                continue
            snapshot = scope.get(book_id)
            if snapshot is None:
                results.append(self._result(book_id, False, "denied", "对象不在已确认预览范围内"))
                continue
            res = self._writer.apply_edit(
                book_id, dict(draft), op_type=op_type, task_id=task_id,
                expected_updated_at=snapshot, binding=binding,
            )
            results.append({
                "book_id": book_id,
                "ok": res.ok,
                "outcome": res.outcome.value,
                "reason": res.reason,
                "changed": bool(res.payload and res.payload.get("changed")),
            })
        return results

    @staticmethod
    def _result(book_id: str, ok: bool, outcome: str, reason: str) -> dict[str, Any]:
        return {"book_id": book_id, "ok": ok, "outcome": outcome,
                "reason": reason, "changed": False}

    # ---- 资料 / 文件留痕解析（对齐 completion_scan_service 只读口径）----

    @staticmethod
    def _current_version(s: Any, book_id: str) -> BookVersionRow | None:
        versions = list(s.scalars(
            select(BookVersionRow)
            .where(BookVersionRow.book_id == book_id)
            .order_by(BookVersionRow.created_at.desc(), BookVersionRow.version_id.asc())
        ).all())
        if not versions:
            return None
        return next((v for v in versions if v.status == VERSION_STATUS_CURRENT), versions[0])

    def _live_identity(self, book_id: str) -> dict[str, Any]:
        """按磁盘当前内容核验来源身份（SHA256 + 字节数），fail-closed。

        不采信数据库缓存的 SHA256 / size；来源核验服务未装配、路径越界、文件
        缺失 / 不可读 / 哈希失败时返回 ``ok=False``，调用方必须拒绝回填。
        """
        if self._preview is None:
            return {"ok": False, "sha256": "", "size": 0,
                    "note": "来源核验服务未装配"}
        fn = getattr(self._preview, "source_fingerprint", None)
        if fn is None:
            return {"ok": False, "sha256": "", "size": 0,
                    "note": "来源核验服务不提供文件指纹"}
        try:
            return fn(book_id)
        except Exception as exc:  # 兜底：任何异常都按不可核验处理
            return {"ok": False, "sha256": "", "size": 0,
                    "note": f"来源指纹核验异常: {exc}"}

    def _stats_for(self, s: Any, book_id: str) -> dict[str, Any]:
        version = self._current_version(s, book_id)
        if version is not None:
            return {"chars": version.chars or 0, "chapter_count": version.chapter_count or 0,
                    "last_chapter": version.last_chapter or ""}
        file_row = s.scalars(
            select(BookFileRow).where(BookFileRow.book_id == book_id)
        ).first()
        if file_row is not None:
            return {"chars": file_row.chars or 0, "chapter_count": file_row.chapter_count or 0,
                    "last_chapter": file_row.last_chapter or ""}
        return {"chars": 0, "chapter_count": 0, "last_chapter": ""}

    def _resolve_local_path(self, s: Any, book_id: str) -> str:
        version = self._current_version(s, book_id)
        if version is not None and version.source_path:
            return version.source_path
        file_row = s.scalars(
            select(BookFileRow).where(BookFileRow.book_id == book_id)
        ).first()
        return file_row.source_path if file_row is not None else ""

    def _display_name(self, s: Any, book_id: str) -> str:
        version = self._current_version(s, book_id)
        if version is not None and version.original_name:
            return version.original_name
        file_row = s.scalars(
            select(BookFileRow).where(BookFileRow.book_id == book_id)
        ).first()
        if file_row is not None and file_row.original_name:
            return file_row.original_name
        path = self._resolve_local_path(s, book_id)
        return Path(path).name if path else ""
