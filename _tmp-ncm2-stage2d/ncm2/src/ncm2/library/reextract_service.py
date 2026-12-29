"""P3-B-2 G2：简介 / 标签批量重抽只读编排与受控写回。

在 B1 迁入的 :mod:`ingest.tag_taxonomy` 纯函数之上，对接隔离库真实资料，形成
「逐本只读预览 → 用户确认 → 受控写回」闭环：

- **只读候选**：按选中范围或全部符合条件资料，回到当前版本正文开头重抽简介与
  标签候选，展示旧 / 新简介、旧 / 新标签与跳过原因；扫描全程不落库、不改原始数据；
- **受控写回**：复用既有 :class:`LibraryWriter` 的预览 / 应用 / 乐观并发 / 准入审计
  链路，不另造平行写入通道；简介候选沿用四态保守判定（empty / same / still_ad
  不得覆盖）；标签默认保护已有非空 / 人工编辑结果，仅在明确选择覆盖时才写回；
- **写回复核**：应用前重新从当前来源复核候选状态与来源身份（指纹 / 大小 / 更新
  时间），来源变化、并发变更、候选无效一律拒绝或跳过，不得误记成功。

安全边界：只在隔离 SQLite / 虚构夹具上验证完整闭环；不连正式库、正式资料目录或
云端；不解除 PolicyGate / 审计 / fail-closed 门禁；归档包内条目、EPUB / PDF 等
无可核验凭据时维持跳过并记差异。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from sqlalchemy import select

from ..security.grant_binding import AuthorizationBinding
from . import models, tags as tags_mod
from .ingest import intro_clean, tag_taxonomy
from .orm import BookFileRow, BookRow, BookVersionRow, VERSION_STATUS_CURRENT
from .writer import LibraryWriter

#: 标签候选状态：可覆盖 / 无变化 / 取不到 / 已有标签受保护。
TAG_CHANGED = "changed"
TAG_SAME = "same"
TAG_EMPTY = "empty"
TAG_PROTECTED = "protected"


@dataclass(frozen=True)
class ReextractCandidate:
    """单本简介 / 标签重抽只读候选（展示用；不写库）。"""

    book_id: str
    title: str
    old_summary: str
    new_summary: str
    old_tags: str
    new_tags: str
    summary_status: str
    tag_status: str
    reasons: tuple[str, ...] = ()
    updated_at: str | None = None
    source_sha256: str = ""
    source_size: int = 0
    readable: bool = True
    note: str = ""


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _tag_key(tag: dict[str, str]) -> tuple[str, str]:
    return (str(tag.get("g") or ""), str(tag.get("t") or ""))


def _tag_set(text: str) -> set[tuple[str, str]]:
    return {_tag_key(t) for t in tags_mod.parse_tags(text)}


class ReextractService:
    """简介 / 标签批量重抽编排（只读候选 + 受控写回委派）。"""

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
    # 只读候选
    # ------------------------------------------------------------------

    def scan(self, book_ids: Sequence[str] | None = None) -> list[ReextractCandidate]:
        """按范围生成重抽候选。

        - ``book_ids`` 非空：当前选中资料；
        - 为空：全部符合条件资料（旧简介非空且仍带广告线索，对齐 N1 ``candidates``）。

        只读：不写库、不改动原始元数据；无法定位 / 读取时记原因，不抛断整批。
        """
        wanted = set(book_ids or [])
        with self._db.session() as s:
            rows = list(s.scalars(select(BookRow).order_by(BookRow.book_id)).all())
        if wanted:
            rows = [r for r in rows if r.book_id in wanted]
        else:
            rows = [r for r in rows if (r.summary or "").strip() and intro_clean.has_ad(r.summary or "")]
        return [self._build(row) for row in rows]

    # ------------------------------------------------------------------
    # 受控预览 / 白名单
    # ------------------------------------------------------------------

    def preview(self, choices: dict[str, dict[str, Any]]) -> Any:
        """批量预览：逐本只读核验简介 / 标签差异，不落库。"""
        entries = []
        for book_id, draft in choices.items():
            entries.append(self._writer.preview_edit(book_id, dict(draft)))
        return models.PreviewResult(op_type=models.OP_SUMMARY_REEXTRACT, entries=tuple(entries))

    def scope(self, candidates: Sequence[ReextractCandidate]) -> dict[str, dict[str, Any]]:
        """把已预览候选整理成回填白名单快照（旧值 / 更新时间 / 来源身份 / 新候选）。

        白名单按「存在有效可写差异」独立判断简介与标签：
        - 简介可写：``summary_status == changed``；
        - 标签可写：``tag_status == changed``（旧标签为空）或 ``protected``（旧标签非空、
          新标签不同，属待显式覆盖候选）。

        进入白名单不等于自动覆盖：``protected`` 标签仍须在 ``apply(..., override_tags=True)``
        明确授权后才写回；``same`` / ``empty`` 标签不产生无意义写回。简介与标签互不阻断：
        简介 ``same`` 不阻止用户明确确认的标签覆盖。
        """
        out: dict[str, dict[str, Any]] = {}
        for c in candidates:
            tag_eligible = c.tag_status in (TAG_CHANGED, TAG_PROTECTED)
            if c.summary_status != intro_clean.JUDGE_CHANGED and not tag_eligible:
                continue
            out[c.book_id] = {
                "updated_at": c.updated_at,
                "source_sha256": c.source_sha256,
                "source_size": c.source_size,
                "new_summary": c.new_summary,
                "old_summary": c.old_summary,
                "old_tags": c.old_tags,
                "new_tags": c.new_tags,
                "tag_status": c.tag_status,
            }
        return out

    # ------------------------------------------------------------------
    # 受控应用
    # ------------------------------------------------------------------

    def apply(
        self,
        choices: dict[str, dict[str, Any]],
        *,
        scope: dict[str, Any] | None = None,
        binding: AuthorizationBinding | None = None,
        task_id: str | None = None,
        override_tags: bool = False,
    ) -> list[dict[str, Any]]:
        """逐本受控回填简介 / 标签。

        独立拒绝条件（任一不满足即拒绝，不产生成功记录 / 不写库）：
        - 已确认预览白名单缺失或对象不在白名单；
        - 重新从当前来源复核，简介候选必须为 ``changed``（empty / same / still_ad 拒绝）；
        - 标签写回必须绑定预览快照候选：传入标签与快照 ``new_tags`` 不一致、或实时
          重扫候选与快照不一致，一律拒绝并要求重新预览；不得以 book_id 在白名单内
          就写入未确认的标签；``override_tags=True`` 仅表示允许覆盖已有非空标签，
          不构成绕过预览候选确认的授权；
        - 已有非空标签且未明确选择覆盖时，标签字段跳过、只回填简介；
        - 预览后旧简介 / 旧标签 / 更新时间已变 → 要求重新预览；
        - 预览后正文来源身份（指纹 / 大小）已变 → 拒绝使用旧候选；
        - 复核全程只读，不修改原始正文或简介 / 标签。
        """
        results: list[dict[str, Any]] = []
        scope_missing = scope is None or not scope
        for book_id, draft in choices.items():
            chosen_summary = draft.get("summary")
            chosen_tags = draft.get("tags")
            if scope_missing:
                results.append(self._denied(book_id, "缺少已确认预览范围白名单"))
                continue
            snap_raw = scope.get(book_id)
            if snap_raw is None:
                results.append(self._denied(book_id, "对象不在已确认预览范围内"))
                continue
            snap = self._normalize_snapshot(snap_raw)

            with self._db.session() as s:
                row = s.get(BookRow, book_id)
                if row is None:
                    results.append(self._denied(book_id, "资料不存在"))
                    continue
                current_updated = _iso(row.updated_at)
                current_old_summary = row.summary or ""
                current_old_tags = row.tags or ""

            fresh = self._build(self._row(book_id))
            current_identity = self._live_identity(book_id)

            # ---- 简介复核 ----
            write_summary = chosen_summary is not None
            if write_summary and fresh.summary_status != intro_clean.JUDGE_CHANGED:
                results.append(self._denied(
                    book_id,
                    f"简介候选状态为 {fresh.summary_status}，未通过重抽覆盖判定"
                    "（empty/same/still_ad 不得覆盖）",
                ))
                continue
            summary_draft = None
            if write_summary:
                edited = str(chosen_summary or "").strip() != (fresh.new_summary or "").strip()
                if edited:
                    rejudged = intro_clean.judge(current_old_summary, str(chosen_summary or ""))
                    if rejudged != intro_clean.JUDGE_CHANGED:
                        results.append(self._denied(
                            book_id, f"人工修改简介候选未通过复核（{rejudged}）"))
                        continue
                summary_draft = str(chosen_summary or "")

            # ---- 标签复核（默认保护已有非空标签）----
            write_tags = chosen_tags is not None
            protected = bool(current_old_tags.strip()) and not override_tags
            if write_tags and protected:
                write_tags = False
                tag_reason = "已有标签，默认保护，未覆盖标签（需明确选择覆盖）"
            elif write_tags and fresh.tag_status == TAG_EMPTY:
                results.append(self._denied(book_id, "标签候选为空，不得覆盖"))
                continue
            elif write_tags and fresh.tag_status == TAG_SAME:
                write_tags = False
                tag_reason = "标签与当前一致，无需修改"
            else:
                tag_reason = ""
            tag_draft = None
            if write_tags:
                snap_tag_set = _tag_set(snap.get("new_tags") or "")
                chosen_set = _tag_set(chosen_tags)
                fresh_set = _tag_set(fresh.new_tags)
                if not snap_tag_set:
                    results.append(self._denied(book_id, "预览快照标签候选为空，请重新预览"))
                    continue
                if chosen_set != snap_tag_set:
                    results.append(self._denied(
                        book_id, "传入标签与已确认预览候选不一致，请重新预览后再确认"))
                    continue
                if fresh_set != snap_tag_set:
                    results.append(self._denied(
                        book_id, "预览后标签候选已变化，请重新预览后再确认"))
                    continue
                tag_draft = str(snap["new_tags"] or "")
                if not tag_draft.strip():
                    results.append(self._denied(book_id, "标签候选为空，不得覆盖"))
                    continue

            # ---- 快照 / 并发复核 ----
            if snap.get("old_summary") is not None and snap["old_summary"] != current_old_summary:
                results.append(self._denied(book_id, "预览后旧简介已变更，请重新预览后再确认"))
                continue
            if snap.get("old_tags") is not None and snap["old_tags"] != current_old_tags:
                results.append(self._denied(book_id, "预览后旧标签已变更，请重新预览后再确认"))
                continue
            if snap.get("updated_at") is not None and snap["updated_at"] != current_updated:
                results.append(self._denied(book_id, "预览后记录已变更，请重新预览后再确认"))
                continue
            if not current_identity["ok"]:
                results.append(self._denied(
                    book_id, f"来源文件无法取得可靠指纹，拒绝回填：{current_identity['note']}"))
                continue
            if not snap.get("source_sha256"):
                results.append(self._denied(book_id, "预览时来源身份不可核验，请重新预览后再确认"))
                continue
            if (snap["source_sha256"] != current_identity["sha256"]
                    or snap["source_size"] != current_identity["size"]):
                results.append(self._denied(book_id, "预览后正文来源已变化，拒绝使用旧候选"))
                continue

            draft: dict[str, Any] = {}
            if summary_draft is not None:
                draft["summary"] = summary_draft
            if tag_draft is not None:
                draft["tags"] = tag_draft
            if not draft:
                results.append({
                    "book_id": book_id, "ok": True, "outcome": "skipped",
                    "reason": tag_reason or "无可写回字段", "changed": False,
                    "protected_tags": protected,
                })
                continue

            res = self._writer.apply_edit(
                book_id, draft, op_type=models.OP_SUMMARY_REEXTRACT,
                task_id=task_id, expected_updated_at=current_updated, binding=binding,
            )
            results.append({
                "book_id": book_id,
                "ok": res.ok,
                "outcome": res.outcome.value,
                "reason": res.reason,
                "changed": bool(res.payload and res.payload.get("changed")),
                "protected_tags": protected,
                "tag_reason": tag_reason,
            })
        return results

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _build(self, row: BookRow) -> ReextractCandidate:
        old_summary = row.summary or ""
        old_tags = row.tags or ""
        updated_at = _iso(row.updated_at)
        reasons: list[str] = []
        identity = self._live_identity(row.book_id)

        if not identity["ok"]:
            return ReextractCandidate(
                book_id=row.book_id, title=row.title or "", old_summary=old_summary,
                new_summary="", old_tags=old_tags, new_tags="",
                summary_status=intro_clean.JUDGE_EMPTY, tag_status=TAG_EMPTY,
                reasons=(identity["note"] or "来源不可核验",), updated_at=updated_at,
                source_sha256="", source_size=0, readable=False,
            )

        if self._preview is None:
            return ReextractCandidate(
                book_id=row.book_id, title=row.title or "", old_summary=old_summary,
                new_summary="", old_tags=old_tags, new_tags="",
                summary_status=intro_clean.JUDGE_EMPTY, tag_status=TAG_EMPTY,
                reasons=("预览服务未装配，无法重抽简介 / 标签",), updated_at=updated_at,
                source_sha256=identity["sha256"], source_size=identity["size"], readable=False,
            )

        preview = self._preview.preview(row.book_id)
        if not getattr(preview, "ok", False):
            return ReextractCandidate(
                book_id=row.book_id, title=row.title or "", old_summary=old_summary,
                new_summary="", old_tags=old_tags, new_tags="",
                summary_status=intro_clean.JUDGE_EMPTY,
                reasons=(getattr(preview, "note", "正文样例读取失败") or "正文样例读取失败",),
                updated_at=updated_at, source_sha256=identity["sha256"],
                source_size=identity["size"], readable=False,
            )

        head = getattr(preview, "head", "") or ""
        if not head.strip():
            return ReextractCandidate(
                book_id=row.book_id, title=row.title or "", old_summary=old_summary,
                new_summary="", old_tags=old_tags, new_tags="",
                summary_status=intro_clean.JUDGE_EMPTY,
                reasons=("正文开头为空，无法提取简介",), updated_at=updated_at,
                source_sha256=identity["sha256"], source_size=identity["size"], readable=True,
            )

        original_name = self._display_name(row.book_id)
        new_summary = tag_taxonomy.summary_of(head)
        new_tag_list = tag_taxonomy.extract_tags(head, original_name)
        new_tags = tags_mod.serialize_tags(new_tag_list)

        summary_status = intro_clean.judge(old_summary, new_summary)
        if summary_status == intro_clean.JUDGE_STILL_AD:
            reasons.append("候选简介仍含广告 / 站点统计线索，需人工复核")

        old_set = _tag_set(old_tags)
        new_set = {_tag_key(t) for t in new_tag_list}
        if not new_tag_list:
            tag_status = TAG_EMPTY
        elif old_set == new_set:
            tag_status = TAG_SAME
        elif old_tags.strip():
            tag_status = TAG_PROTECTED
        else:
            tag_status = TAG_CHANGED
        if tag_status == TAG_PROTECTED:
            reasons.append("已有标签，默认保护；明确选择覆盖后才写回")

        return ReextractCandidate(
            book_id=row.book_id, title=row.title or "", old_summary=old_summary,
            new_summary=new_summary, old_tags=old_tags, new_tags=new_tags,
            summary_status=summary_status, tag_status=tag_status,
            reasons=tuple(reasons), updated_at=updated_at,
            source_sha256=identity["sha256"], source_size=identity["size"], readable=True,
        )

    @staticmethod
    def _normalize_snapshot(raw: Any) -> dict[str, Any]:
        if isinstance(raw, str):
            return {"updated_at": raw, "source_sha256": "", "source_size": 0,
                    "new_summary": "", "old_summary": None, "old_tags": None, "new_tags": ""}
        if isinstance(raw, dict):
            return {
                "updated_at": raw.get("updated_at"),
                "source_sha256": raw.get("source_sha256", ""),
                "source_size": raw.get("source_size", 0),
                "new_summary": raw.get("new_summary", ""),
                "old_summary": raw.get("old_summary"),
                "old_tags": raw.get("old_tags"),
                "new_tags": raw.get("new_tags", ""),
            }
        return {}

    def _row(self, book_id: str) -> BookRow:
        with self._db.session() as s:
            row = s.get(BookRow, book_id)
            if row is None:
                raise KeyError(book_id)
            return row

    def _live_identity(self, book_id: str) -> dict[str, Any]:
        if self._preview is None:
            return {"ok": False, "sha256": "", "size": 0, "note": "来源核验服务未装配"}
        fn = getattr(self._preview, "source_fingerprint", None)
        if fn is None:
            return {"ok": False, "sha256": "", "size": 0, "note": "来源核验服务不提供文件指纹"}
        try:
            return fn(book_id)
        except Exception as exc:  # 兜底：任何异常都按不可核验处理
            return {"ok": False, "sha256": "", "size": 0, "note": f"来源指纹核验异常: {exc}"}

    def _current_version(self, s: Any, book_id: str) -> BookVersionRow | None:
        versions = list(s.scalars(
            select(BookVersionRow)
            .where(BookVersionRow.book_id == book_id)
            .order_by(BookVersionRow.created_at.desc(), BookVersionRow.version_id.asc())
        ).all())
        if not versions:
            return None
        return next((v for v in versions if v.status == VERSION_STATUS_CURRENT), versions[0])

    def _display_name(self, book_id: str) -> str:
        with self._db.session() as s:
            version = self._current_version(s, book_id)
            if version is not None and version.original_name:
                return version.original_name
            file_row = s.scalars(
                select(BookFileRow).where(BookFileRow.book_id == book_id)
            ).first()
            if file_row is not None and file_row.original_name:
                return file_row.original_name
            return ""

    @staticmethod
    def _denied(book_id: str, reason: str) -> dict[str, Any]:
        return {"book_id": book_id, "ok": False, "outcome": "denied",
                "reason": reason, "changed": False}
