"""完结扫描只读建议服务（B1 档 1，不写回任何元数据）。

职责边界（对齐任务书 §四 / §七）：
- 只扫描本地可安全读取的当前版本资料；路径先经 ``PathGuard`` 复核；
- 三值建议（已完结 / 未完结 / 未知）复用 ``ingest/completion.detect_completion``
  既有口径，不另造一套冲突判断；NCM1 结尾信号（收束语 / 作者收尾语 / 末章标题）
  只作为命中线索留痕；
- 不调用 Writer，不改 ``books.completion``、标题、标签、简介或其他元数据，不触发
  归档 / 清洗 / 覆盖 / 删除；扫描前后文件字节与数量保持不变；
- 归档包内条目、云端挂载盘在 NCM2 当前数据模型下无可核验凭据，本批安全跳过并记差异；
  RAR / 7z / EPUB / PDF 等继续维持 unsupported，不进入扫描。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from sqlalchemy import select

from ..core.path_guard import PathGuard, PathGuardError
from . import models
from .ingest.completion import analyze_chapters, detect_completion
from .ingest.source_policy import SourcePolicyError
from .ingest.completion_signals import (
    ONGOING_TAG_RE,
    WRITABLE,
    classify,
)
from .ingest.encoding import EncodingError, decode_bytes
from .orm import BookFileRow, BookRow, BookVersionRow, VERSION_STATUS_CURRENT

_MAX_BYTES = 2 * 1024 * 1024
_TAIL_BYTES = 400 * 1024
_TXT_SUFFIX = ".txt"


class CompletionScanService:
    """完结扫描只读编排：取候选 → 读本地正文 → 三值建议 + 信号留痕。"""

    def __init__(self, db: Any, paths: Any, *, read_policy: Any = None) -> None:
        self._db = db
        self._guard = PathGuard([paths.library, paths.archive, paths.temp])
        # 试用 wide 口径下，已登记来源路径可回读；strict 口径仍走既有守卫根。
        self._read_policy = read_policy

    def _resolve_path(self, source_path: str) -> Path:
        if self._read_policy is not None:
            try:
                return self._read_policy.resolve_read(source_path)
            except SourcePolicyError as exc:
                raise PathGuardError(str(exc)) from exc
        return self._guard.resolve(source_path)

    # ------------------------------------------------------------------
    # 只读入口
    # ------------------------------------------------------------------

    def scan(
        self,
        book_ids: Optional[list[str]] = None,
        cancel_check: Optional[Any] = None,
        progress: Optional[Any] = None,
    ) -> list[models.CompletionScanResult]:
        """批量扫描候选资料；返回每本的只读建议（不落库、不改文件）。"""
        wanted = set(book_ids or [])
        rows = self._candidate_rows()
        results: list[models.CompletionScanResult] = []
        total = len(rows)
        for index, row in enumerate(rows, 1):
            if cancel_check and cancel_check():
                break
            if wanted and row.book_id not in wanted:
                continue
            results.append(self.scan_one(row.book_id))
            if progress and (index % 10 == 0 or index == total):
                progress(index, total)
        return results

    def scan_one(self, book_id: str) -> models.CompletionScanResult:
        """扫描单本；任何读取 / 判定失败都落「未知」并记录原因，不抛断整批。"""
        with self._db.session() as s:
            row = s.get(BookRow, book_id)
            if row is None:
                return models.CompletionScanResult(
                    book_id=book_id, title="", author="", current_completion="",
                    suggestion=models.SCAN_SUGGEST_UNKNOWN, ncm1_suggestion="",
                    matched_signal="", evidence_location="", reason="资料不存在",
                    chars=0, chapter_count=0, last_chapter="", tail_excerpt="",
                    tail_source="", readable=False,
                )
            stats = self._stats_for(s, book_id)
            source_path = self._resolve_local_path(s, book_id)
            title, author, current_completion = row.title or "", row.author or "", row.completion or ""

        if not source_path:
            return self._unknown(
                book_id, title, author, current_completion, stats,
                reason="无本地当前版本文件记录（归档 / 云端位置本批不扫描）",
            )

        try:
            p = self._resolve_path(source_path)
        except PathGuardError as exc:
            return self._unknown(
                book_id, title, author, current_completion, stats,
                reason=f"路径复核拒绝: {exc}",
            )
        if not p.exists():
            return self._unknown(
                book_id, title, author, current_completion, stats,
                reason="本地文件缺失",
            )
        if p.is_dir():
            return self._unknown(
                book_id, title, author, current_completion, stats,
                reason="路径是目录，不是正文文件",
            )
        if p.suffix.lower() != _TXT_SUFFIX:
            return self._unknown(
                book_id, title, author, current_completion, stats,
                reason=f"格式不支持（{p.suffix.lower() or '无扩展名'}），跳过扫描",
            )

        try:
            raw = self._read_bounded(p)
            decoded = decode_bytes(raw)
            body = decoded.text
        except EncodingError as exc:
            return self._unknown(
                book_id, title, author, current_completion, stats,
                reason=f"编码 / 读取失败: {exc}",
            )
        except OSError as exc:
            return self._unknown(
                book_id, title, author, current_completion, stats,
                reason=f"读取失败: {exc}",
            )

        return self._judge(
            book_id, title, author, current_completion, stats, source_path, body,
        )

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _candidate_rows(self) -> list[BookRow]:
        """候选范围：当前版本、完结状态为未完结 / 未知；一本一行。"""
        with self._db.session() as s:
            stmt = select(BookRow).where(
                BookRow.completion.in_(
                    (models.COMPLETION_UNFINISHED, models.COMPLETION_UNKNOWN)
                )
            ).order_by(BookRow.book_id)
            return list(s.scalars(stmt).all())

    def _stats_for(self, s: Any, book_id: str) -> dict[str, Any]:
        version = self._current_version(s, book_id)
        if version is not None:
            return {
                "chars": version.chars or 0,
                "chapter_count": version.chapter_count or 0,
                "last_chapter": version.last_chapter or "",
            }
        file_row = s.scalars(
            select(BookFileRow).where(BookFileRow.book_id == book_id)
        ).first()
        if file_row is not None:
            return {
                "chars": file_row.chars or 0,
                "chapter_count": file_row.chapter_count or 0,
                "last_chapter": file_row.last_chapter or "",
            }
        return {"chars": 0, "chapter_count": 0, "last_chapter": ""}

    @staticmethod
    def _current_version(s: Any, book_id: str) -> Optional[BookVersionRow]:
        versions = list(s.scalars(
            select(BookVersionRow)
            .where(BookVersionRow.book_id == book_id)
            .order_by(BookVersionRow.created_at.desc(), BookVersionRow.version_id.asc())
        ).all())
        if not versions:
            return None
        return next((v for v in versions if v.status == VERSION_STATUS_CURRENT), versions[0])

    def _resolve_local_path(self, s: Any, book_id: str) -> str:
        version = self._current_version(s, book_id)
        if version is not None and version.source_path:
            return version.source_path
        file_row = s.scalars(
            select(BookFileRow).where(BookFileRow.book_id == book_id)
        ).first()
        return file_row.source_path if file_row is not None else ""

    @staticmethod
    def _read_bounded(p: Path) -> bytes:
        size = p.stat().st_size
        with p.open("rb") as f:
            if size > _MAX_BYTES:
                f.seek(max(0, size - _TAIL_BYTES))
            return f.read()

    def _judge(
        self,
        book_id: str,
        title: str,
        author: str,
        current_completion: str,
        stats: dict[str, Any],
        source_path: str,
        body: str,
    ) -> models.CompletionScanResult:
        chars = stats["chars"]
        chapter_count = stats["chapter_count"]
        last_chapter = stats["last_chapter"]

        verdict = detect_completion(body)
        signal = analyze_chapters(body)
        chapter_titles = [ev.text for ev in signal.evidence]
        ncm1_suggestion, _confidence, why = classify(
            body[-6000:], last_chapter, chapter_count, chars,
            chapter_titles=chapter_titles,
        )

        ongoing = bool(ONGOING_TAG_RE.search(f"{title} {last_chapter}"))
        if ongoing:
            why = f"标题 / 末章带连载更号；{why}"

        if verdict == models.COMPLETION_UNFINISHED:
            suggestion = models.SCAN_SUGGEST_UNFINISHED
            reason = "结尾命中未完标记（待续 / 未完）"
        elif verdict == models.COMPLETION_FINISHED and ncm1_suggestion in WRITABLE:
            suggestion = models.SCAN_SUGGEST_FINISHED
            reason = ""
        elif verdict == models.COMPLETION_FINISHED:
            # 三值判完结，但 NCM1 信号不落在完结可确认档：证据不充分，保守未知。
            suggestion = models.SCAN_SUGGEST_UNKNOWN
            reason = f"三值判断与 NCM1 信号不一致（{ncm1_suggestion}），待人工核对"
        else:
            suggestion = models.SCAN_SUGGEST_UNKNOWN
            reason = why or "结尾无完结 / 未完标记，证据不足"

        evidence_line = f"第 {signal.evidence[-1].line_no} 行" if signal.evidence else ""
        location = f"本地当前版本：{source_path}"
        if last_chapter:
            location += f"｜末章：{last_chapter}"
        if evidence_line:
            location += f"｜{evidence_line}"

        tail_excerpt = "".join(body[-120:].split())
        return models.CompletionScanResult(
            book_id=book_id, title=title, author=author,
            current_completion=current_completion,
            suggestion=suggestion, ncm1_suggestion=ncm1_suggestion,
            matched_signal=why, evidence_location=location, reason=reason,
            chars=chars, chapter_count=chapter_count, last_chapter=last_chapter,
            tail_excerpt=tail_excerpt, tail_source="本地当前版本", readable=True,
        )

    @staticmethod
    def _unknown(
        book_id: str,
        title: str,
        author: str,
        current_completion: str,
        stats: dict[str, Any],
        reason: str,
    ) -> models.CompletionScanResult:
        return models.CompletionScanResult(
            book_id=book_id, title=title, author=author,
            current_completion=current_completion,
            suggestion=models.SCAN_SUGGEST_UNKNOWN, ncm1_suggestion="",
            matched_signal="", evidence_location="", reason=reason,
            chars=stats["chars"], chapter_count=stats["chapter_count"],
            last_chapter=stats["last_chapter"], tail_excerpt="",
            tail_source="", readable=False,
        )
