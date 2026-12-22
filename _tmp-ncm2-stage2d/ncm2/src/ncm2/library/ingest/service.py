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
    STATE_UNRELIABLE,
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
        # 入库受理根：只接受 Library 资料目录。守卫根集合虽同时含 archive / temp，
        # 但这些目录不作为普通入库来源；来源根在此单独收窄。
        self._source_root = Path(paths.library).resolve(strict=False)

    # ---- 路径安全（R1）----

    def _within_source_root(self, resolved: Path) -> bool:
        return resolved == self._source_root or self._source_root in resolved.parents

    def _safe_resolve(self, raw: Path) -> tuple[Path | None, str]:
        """逐个候选路径过守卫并收窄到来源根。

        - 符号链接（文件 / 目录）一律拒绝、不跟随；
        - 守卫越界 / 非法字符 / NUL 拒绝；
        - 解析后必须落在 Library 来源根内；
        返回 (resolved, "") 或 (None, 拒绝原因)。
        """
        p = Path(raw)
        if p.is_symlink():
            return None, "拒绝符号链接：不跟随软链文件 / 软链目录"
        try:
            resolved = self._guard.resolve(p)
        except Exception as exc:  # 路径越界 / 非法：留痕拒绝
            return None, f"路径被守卫拒绝: {exc}"
        if not self._within_source_root(resolved):
            return None, "来源根目录之外：入库只受理 Library 资料目录"
        return resolved, ""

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
            resolved, reason = self._safe_resolve(Path(str(raw)))
            if resolved is None:
                unsupported.append((Path(str(raw)), reason))
                continue
            if resolved.is_dir():
                # 递归枚举的每个子项都重新过守卫 / 来源根；软链条目在此被拒绝，
                # 不凭 is_file() 跟随读取。
                for child in sorted(resolved.rglob("*")):
                    child_res, child_reason = self._safe_resolve(child)
                    if child_res is None:
                        unsupported.append((child, child_reason))
                        continue
                    if child_res.is_dir():
                        continue
                    self._classify(child_res, collected, unsupported)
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
        # 读取前二次复核（TOCTOU）：收集阶段与读取阶段之间路径若被替换 / 越界，
        # 在此重新过守卫与来源根。剩余边界：未做 inode / mtime 快照比对，
        # 该能力由执行入口 snapshot 复核覆盖，本轮 ingest 未接入，记为已知局限。
        safe, guard_reason = self._safe_resolve(path)
        if safe is None:
            return self._failed(path, guard_reason)
        try:
            data = safe.read_bytes()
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

        # R2：编码可信度不达标 → 不落正常入库记录，保留身份指纹与原因，待人工复核。
        if not decoded.reliable:
            return IngestItemResult(
                source_path=str(path), original_name=path.name, state=STATE_UNRELIABLE,
                book_id="", sha256=sha, size=size,
                encoding=decoded.encoding, encoding_resolved=decoded.resolved,
                encoding_reliable=False, needs_confirm=True,
                reason="编码可信度不足（疑似乱码 / latin-1 兜底可读性不达门槛），未入库，待人工复核",
            )

        body = decoded.text
        meta = extract_meta(path, body)
        cleaned_body = clean_body(body)
        summary = clean_summary(meta.summary)

        # 完结状态：sidecar 显式给定为可信值；否则结尾关键词推断，推断结果须人工复核。
        completion_inferred = meta.completion == COMPLETION_UNKNOWN
        completion = meta.completion if not completion_inferred else detect_completion(cleaned_body)
        if completion_inferred and completion == COMPLETION_UNKNOWN:
            completion_inferred = False

        with self._db.session() as s:
            ded = dedupe.lookup(s, sha, meta.title, meta.author)

        if ded.state == dedupe.STATE_DUPLICATE:
            # R4：不重复建 BookRow；为既有书籍补登新来源文件记录（同 book_id 多来源）。
            self._register_source(ded.existing_book_id, path, sha, size)
            return IngestItemResult(
                source_path=str(path), original_name=path.name, state=STATE_DUPLICATE,
                book_id=ded.existing_book_id, sha256=sha, size=size,
                encoding=decoded.encoding, encoding_resolved=decoded.resolved,
                encoding_reliable=True, title=meta.title, author=meta.author,
                completion=completion, completion_inferred=completion_inferred,
                reason=ded.reason,
            )

        is_candidate = ded.state == dedupe.STATE_CANDIDATE
        needs_confirm = (
            is_candidate or meta.author_pending or completion_inferred
            or completion == COMPLETION_UNKNOWN
        )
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
            encoding_reliable=True, title=meta.title, author=meta.author,
            completion=completion, completion_inferred=completion_inferred,
            needs_confirm=needs_confirm, reason=ded.reason,
            candidate_of=ded.existing_book_id,
        )

    def _register_source(self, book_id: str, path: Path, sha: str, size: int) -> bool:
        """为既有书籍补登一条新来源文件记录；同路径已登记则不重复插入。"""
        now = datetime.now()
        with self._db.session() as s:
            exists = s.scalars(
                select(BookFileRow).where(
                    BookFileRow.book_id == book_id,
                    BookFileRow.source_path == str(path),
                )
            ).first()
            if exists is not None:
                return False
            s.add(BookFileRow(
                file_id=uuid.uuid4().hex,
                book_id=book_id,
                source_path=str(path),
                sha256=sha,
                size=size,
                original_name=path.name,
                created_at=now,
                updated_at=now,
            ))
        return True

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
                # R5：本轮只做换行 / 空行等排版规整，未做广告 / 引流 / 水印精洗；
                # 不得把规整骨架标记为完整精洗完成，body_cleaned 保持 False。
                body_cleaned=False,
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
