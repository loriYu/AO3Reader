"""本地入库流水线编排服务（隔离库 / 隔离资料目录）。

受理链路：文件 / 文件夹 → 路径守卫校验 → 枚举分类 → 读字节 + 内容指纹 → 编码探测回收
→ 元数据提取（文件名 + 同名 JSON 配对）→ 正文 / 简介规整 → 完结识别 → 查重候选 →
幂等落库（books + book_files）。

边界与口径：
- 只读本地隔离资料目录；不连真实云盘、不写正式库、不触碰归档 / 备份目录；
- 正文不入台账表（设计口径：不把大段文件内容入表），book_files 只记身份与内容指纹；
- 单条失败不阻断其余条目；同路径同哈希幂等跳过；候选不自动合并 / 覆盖；
- 解压（ZIP / RAR）、完整广告规则清洗、章节结构解析归后续批次，本轮标记 unsupported /
  保守判定，不冒充已完成。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from sqlalchemy import select

from ..models import COMPLETION_UNKNOWN
from ..orm import BookFileRow, BookRow
from ...core.hash_service import HashService
from . import dedupe
from .clean import clean_body, clean_summary
from .completion import detect_completion
from .encoding import EncodingError, decode_bytes
from .metadata import extract_meta
from .models import (
    STATE_CANDIDATE,
    STATE_DUPLICATE,
    STATE_FAILED,
    STATE_INGESTED,
    STATE_SKIPPED,
    STATE_UNSUPPORTED,
    ExtractedMeta,
    IngestItemResult,
    IngestReport,
)

_TXT_SUFFIX = ".txt"
_ARCHIVE_SUFFIXES = {".zip", ".rar", ".7z", ".tar", ".gz"}
_SIDECAR_SUFFIX = ".json"


class IngestService:
    """隔离本地入库编排服务。"""

    def __init__(
        self,
        db: Any,
        guard: Any,
        paths: Any,
        hash_service: HashService | None = None,
    ) -> None:
        self._db = db
        self._guard = guard
        self._paths = paths
        self._hash = hash_service or HashService()

    # ---- 受理入口 ----

    def import_paths(
        self,
        raw_paths: Iterable[str],
        task_id: str | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> IngestReport:
        """受理文件 / 文件夹路径集合，返回整批导入报告。"""
        collected: list[Path] = []
        unsupported: list[tuple[Path, str]] = []

        for raw in raw_paths:
            if raw is None or str(raw).strip() == "":
                continue
            try:
                resolved = self._guard.resolve(str(raw))
            except Exception as exc:  # 路径越界 / 非法：记失败条目，不阻断其余
                unsupported.append((Path(str(raw)), f"路径被拒绝: {exc}"))
                continue
            if resolved.is_dir():
                for p in sorted(resolved.rglob("*")):
                    if p.is_file():
                        self._classify(p, collected, unsupported)
            elif resolved.is_file():
                self._classify(resolved, collected, unsupported)
            else:
                unsupported.append((resolved, "路径不存在或不可访问"))

        items: list[IngestItemResult] = []
        for path in collected:
            if cancel_check is not None and cancel_check():
                break
            items.append(self._ingest_file(path, task_id))

        for path, reason in unsupported:
            items.append(IngestItemResult(
                source_path=str(path), original_name=path.name,
                state=STATE_UNSUPPORTED, reason=reason,
            ))
        return IngestReport(tuple(items))

    # ---- 分类 ----

    def _classify(
        self, path: Path, collected: list[Path], unsupported: list[tuple[Path, str]],
    ) -> None:
        suffix = path.suffix.lower()
        if suffix == _TXT_SUFFIX:
            collected.append(path)
        elif suffix == _SIDECAR_SUFFIX:
            return  # sidecar 随同名 TXT 配对，不单独入库
        elif suffix in _ARCHIVE_SUFFIXES:
            unsupported.append((path, "压缩包解压归后续批次，本轮不受理"))
        else:
            unsupported.append((path, f"暂不支持的文件类型: {suffix or '无扩展名'}"))

    # ---- 单条处理 ----

    def _ingest_file(self, path: Path, task_id: str | None) -> IngestItemResult:
        try:
            return self._process_one(path, task_id)
        except Exception as exc:  # 未预期异常：留痕失败，不中断整批
            return IngestItemResult(
                source_path=str(path), original_name=path.name,
                state=STATE_FAILED, reason=f"未预期异常: {exc}",
            )

    def _process_one(self, path: Path, task_id: str | None) -> IngestItemResult:
        try:
            data = path.read_bytes()
        except OSError as exc:
            return self._failed(path, f"读取失败: {exc}")

        size = len(data)
        sha = self._hash.hash_bytes(data)

        # 路径级幂等：同 source_path 且内容哈希已登记 → 跳过。
        with self._db.session() as s:
            existing = s.scalars(
                select(BookFileRow).where(
                    BookFileRow.source_path == str(path),
                    BookFileRow.sha256 == sha,
                )
            ).first()
        if existing is not None:
            return IngestItemResult(
                source_path=str(path), original_name=path.name, state=STATE_SKIPPED,
                book_id=existing.book_id, sha256=sha, size=size,
                reason="同路径同哈希已登记，幂等跳过",
            )

        try:
            decoded = decode_bytes(data)
        except EncodingError as exc:
            return self._failed(path, str(exc), sha=sha, size=size)

        body = decoded.text
        meta = extract_meta(path, body)
        cleaned_body = clean_body(body)
        summary = clean_summary(meta.summary)
        completion = meta.completion if meta.completion != COMPLETION_UNKNOWN else detect_completion(cleaned_body)

        with self._db.session() as s:
            ded = dedupe.lookup(s, sha, meta.title, meta.author)

        if ded.state == dedupe.STATE_DUPLICATE:
            return IngestItemResult(
                source_path=str(path), original_name=path.name, state=STATE_DUPLICATE,
                book_id=ded.existing_book_id, sha256=sha, size=size,
                encoding=decoded.encoding, encoding_resolved=decoded.resolved,
                title=meta.title, author=meta.author, completion=completion, reason=ded.reason,
            )

        is_candidate = ded.state == dedupe.STATE_CANDIDATE
        needs_confirm = is_candidate or meta.author_pending or completion == COMPLETION_UNKNOWN
        title_flagged = is_candidate
        book_id = self._persist(
            meta=meta, summary=summary, sha=sha, size=size, path=path,
            completion=completion, needs_confirm=needs_confirm, title_flagged=title_flagged,
        )

        return IngestItemResult(
            source_path=str(path), original_name=path.name,
            state=STATE_CANDIDATE if is_candidate else STATE_INGESTED,
            book_id=book_id, sha256=sha, size=size,
            encoding=decoded.encoding, encoding_resolved=decoded.resolved,
            title=meta.title, author=meta.author, completion=completion,
            reason=ded.reason, candidate_of=ded.existing_book_id,
        )

    def _persist(
        self,
        *,
        meta: ExtractedMeta,
        summary: str,
        sha: str,
        size: int,
        path: Path,
        completion: str,
        needs_confirm: bool,
        title_flagged: bool,
    ) -> str:
        book_id = uuid.uuid4().hex
        file_id = uuid.uuid4().hex
        now = datetime.now()
        with self._db.session() as s:
            s.add(BookRow(
                book_id=book_id,
                title=meta.title,
                author=meta.author,
                sort_title="",
                sort_author="",
                summary=summary,
                tags=meta.tags,
                series=meta.series,
                completion=completion,
                rating=0,
                confirmed=False,
                needs_confirm=needs_confirm,
                source_platform=meta.source_platform,
                body_cleaned=True,
                title_flagged=title_flagged,
                author_pending=meta.author_pending,
                created_at=now,
                updated_at=now,
            ))
            s.add(BookFileRow(
                file_id=file_id,
                book_id=book_id,
                source_path=str(path),
                sha256=sha,
                size=size,
                original_name=path.name,
                created_at=now,
                updated_at=now,
            ))
        return book_id

    def _failed(self, path: Path, reason: str, sha: str = "", size: int = 0) -> IngestItemResult:
        return IngestItemResult(
            source_path=str(path), original_name=path.name, state=STATE_FAILED,
            sha256=sha, size=size, reason=reason,
        )
