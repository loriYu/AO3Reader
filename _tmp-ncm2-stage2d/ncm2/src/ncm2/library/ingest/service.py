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

import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from sqlalchemy import select

from ..models import COMPLETION_UNKNOWN
from ..orm import (
    CANDIDATE_STATUS_DIFFERENT,
    CANDIDATE_STATUS_PENDING,
    CANDIDATE_STATUS_SAME,
    DISTINCT_STATUS_ACTIVE,
    DISTINCT_STATUS_REVOKED,
    BookFileRow,
    BookRow,
    CandidateRow,
    DistinctPairRow,
)
from ...core.hash_service import HashService
from . import dedupe
from .archive import (
    DEFAULT_LIMITS,
    ArchiveError,
    ExtractLimits,
    NESTED_OK,
    NESTED_TOOL_MISSING,
    NESTED_WRONG_PASSWORD,
    archive_is_encrypted,
    extract_zip,
    rar_unsupported_reason,
)
from ...config import LEGACY_DATA_ROOT, PROD_DATA_ROOT
from .clean import clean_body, clean_summary
from .completion import analyze_chapters, detect_completion
from .encoding import EncodingError, decode_bytes
from .metadata import extract_meta
from .ignore import is_ignored_path
from . import versioning
from .source_policy import SourcePolicy, SourcePolicyError
from .models import (
    REJECT_ACCESS_DENIED,
    REJECT_CORRUPT,
    REJECT_FORMAT_UNSUPPORTED,
    REJECT_PATH_BLOCKED,
    STATE_CANDIDATE,
    STATE_DUPLICATE,
    STATE_FAILED,
    STATE_ARCHIVE,
    STATE_INGESTED,
    STATE_SKIPPED,
    STATE_UNSUPPORTED,
    STATE_UNRELIABLE,
    ExtractedMeta,
    IngestItemResult,
    IngestReport,
)

_TXT_SUFFIX = ".txt"
_ZIP_SUFFIX = ".zip"
_RAR_SUFFIX = ".rar"
_UNSUPPORTED_ARCHIVE_SUFFIXES = {".7z", ".tar", ".gz", ".bz2", ".xz"}
_SIDECAR_SUFFIX = ".json"


class IngestService:
    """隔离本地入库编排服务。"""

    def __init__(
        self,
        db: Any,
        guard: Any,
        paths: Any,
        hash_service: HashService | None = None,
        limits: ExtractLimits = DEFAULT_LIMITS,
        *,
        source_read_mode: str = "strict",
        excluded_roots: Iterable[str | Path] | None = None,
        zip_flow: Any = None,
    ) -> None:
        self._db = db
        self._guard = guard
        self._paths = paths
        self._hash = hash_service or HashService()
        self._limits = limits
        # B-4：ZIP 密码解压编排器（可注入；未接入时加密 ZIP 保守跳过，不试空口令、不遍历全库）。
        self._zip_flow = zip_flow
        # 解压临时目录清理失败记录（路径 / 异常 / 任务标识），供后续恢复处理；
        # 仅作留痕，不改变入库归类，也不把清理失败误报为入库成功。
        self.cleanup_failures: list[dict[str, str]] = []
        # 入库受理根：只接受 Library 资料目录（strict 口径）。守卫根集合虽同时含
        # archive / temp，但这些目录不作为普通入库来源；来源根在此单独收窄。
        self._source_root = Path(paths.library).resolve(strict=False)
        # 来源读取策略：strict（默认 / 生产口径）保持既有收窄；wide（隔离试用）允许
        # 用户自选本机普通目录作为只读来源，正式 / 生产目录与重解析点仍排除。
        self._source_mode = source_read_mode
        self._source_policy = SourcePolicy(
            source_read_mode,
            guard=guard,
            source_root=self._source_root,
            excluded_roots=excluded_roots or (LEGACY_DATA_ROOT, PROD_DATA_ROOT),
        )

    # ---- 路径安全（R1）----

    def _safe_resolve(self, raw: Path) -> tuple[Path | None, str, str]:
        """逐个候选路径过来源策略复核。

        返回 (resolved, reason, reject_kind)；成功时 reason / kind 为空。
        符号链接 / junction、越界、非法字符、UNC / 设备名、排除根一律拒绝。
        """
        try:
            resolved = self._source_policy.resolve_source(raw)
        except SourcePolicyError as exc:
            return None, str(exc), exc.kind
        except Exception as exc:  # 其余守卫 / 解析异常：按路径安全策略拒绝留痕
            return None, f"路径被守卫拒绝: {exc}", REJECT_PATH_BLOCKED
        return resolved, "", ""

    def _resolve_in_scope(self, raw: Path, scope: Path) -> tuple[Path | None, str]:
        """复核解压产物落在任务级临时目录 scope 内（写侧守卫，不放宽到根外）。"""
        p = Path(raw)
        if p.is_symlink():
            return None, "拒绝符号链接：不跟随软链文件 / 软链目录"
        try:
            resolved = self._guard.resolve(p)
        except Exception as exc:
            return None, f"路径被守卫拒绝: {exc}"
        root = Path(scope).resolve(strict=False)
        if resolved != root and root not in resolved.parents:
            return None, "产物越出解压临时目录范围"
        return resolved, ""

    # ---- 受理入口 ----

    def import_paths(
        self,
        raw_paths: Iterable[str],
        task_id: str | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> IngestReport:
        """受理文件 / 文件夹路径集合，返回整批导入报告。"""
        collected: list[tuple[Path, Any]] = []
        archives: list[tuple[Path, Any]] = []
        unsupported: list[tuple[Path, str, str]] = []

        for raw in raw_paths:
            if raw is None or str(raw).strip() == "":
                continue
            resolved, reason, kind = self._safe_resolve(Path(str(raw)))
            if resolved is None:
                unsupported.append((Path(str(raw)), reason, kind))
                continue
            # 直选入口统一忽略判定：守卫 / 软链检查通过后再判忽略，命中则不进入
            # 文件 / 目录分支，不进 imported、unsupported、failed 任一分类。
            if is_ignored_path(resolved):
                continue
            if resolved.is_dir():
                # 递归枚举的每个子项都重新过来源策略；软链条目在此被拒绝，
                # 不凭 is_file() 跟随读取。忽略目录整棵子树剪枝，不继续向下扫描。
                pending: list[Path] = [resolved]
                found_files: list[Path] = []
                while pending:
                    current = pending.pop()
                    try:
                        children = sorted(current.iterdir(), key=lambda p: p.name)
                    except OSError as exc:
                        unsupported.append((
                            current, f"目录枚举失败: {exc}", REJECT_ACCESS_DENIED,
                        ))
                        continue
                    dirs: list[Path] = []
                    for child in children:
                        child_res, child_reason, child_kind = self._safe_resolve(child)
                        if child_res is None:
                            unsupported.append((child, child_reason, child_kind))
                            continue
                        if is_ignored_path(child_res):
                            continue
                        if child_res.is_dir():
                            dirs.append(child_res)
                        else:
                            found_files.append(child_res)
                    # 逆序入栈，保持按目录名 / 文件名升序的遍历顺序。
                    pending.extend(reversed(dirs))
                # 与既有 rglob 全路径排序口径一致：文件按路径字符串升序后再分类。
                for child_res in sorted(found_files, key=lambda p: str(p)):
                    self._classify(child_res, collected, archives, unsupported)
            elif resolved.is_file():
                self._classify(resolved, collected, archives, unsupported)
            else:
                unsupported.append((
                    resolved, "路径不存在或不可访问", REJECT_ACCESS_DENIED,
                ))

        items: list[IngestItemResult] = []
        for path, snap in collected:
            if cancel_check is not None and cancel_check():
                break
            items.append(self._ingest_file(path, task_id, snapshot=snap))

        for path, snap in archives:
            if cancel_check is not None and cancel_check():
                break
            items.extend(self._ingest_archive(path, task_id, cancel_check, snapshot=snap))

        for path, reason, kind in unsupported:
            items.append(IngestItemResult(
                source_path=str(path), original_name=path.name,
                state=STATE_UNSUPPORTED, reason=reason, reject_kind=kind,
            ))
        return IngestReport(tuple(items))

    # ---- 分类 ----

    def _classify(
        self,
        path: Path,
        collected: list[tuple[Path, Any]],
        archives: list[tuple[Path, Any]],
        unsupported: list[tuple[Path, str, str]],
    ) -> None:
        snap = self._source_policy.snapshot(path)
        suffix = path.suffix.lower()
        if suffix == _TXT_SUFFIX:
            collected.append((path, snap))
        elif suffix == _SIDECAR_SUFFIX:
            return  # sidecar 随同名 TXT 配对，不单独入库
        elif suffix == _ZIP_SUFFIX:
            archives.append((path, snap))
        elif suffix == _RAR_SUFFIX:
            unsupported.append((path, rar_unsupported_reason(), REJECT_FORMAT_UNSUPPORTED))
        elif suffix in _UNSUPPORTED_ARCHIVE_SUFFIXES:
            unsupported.append((
                path, "压缩包格式本批暂不受理，待后续批次",
                REJECT_FORMAT_UNSUPPORTED,
            ))
        else:
            unsupported.append((
                path, f"暂不支持的文件类型: {suffix or '无扩展名'}",
                REJECT_FORMAT_UNSUPPORTED,
            ))

    # ---- 单条处理 ----

    def _ingest_file(
        self,
        path: Path,
        task_id: str | None,
        scope: Path | None = None,
        source_label: str = "",
        snapshot: Any = None,
        archive_name: str = "",
        parent_name: str = "",
    ) -> IngestItemResult:
        try:
            return self._process_one(
                path, task_id, scope=scope, source_label=source_label,
                snapshot=snapshot, archive_name=archive_name, parent_name=parent_name,
            )
        except SourcePolicyError as exc:
            return self._failed(path, str(exc), kind=exc.kind)
        except Exception as exc:  # 未预期异常：留痕失败，不中断整批
            return IngestItemResult(
                source_path=source_label or str(path), original_name=path.name,
                state=STATE_FAILED, reason=f"未预期异常: {exc}",
                reject_kind=REJECT_CORRUPT,
            )

    def _process_one(
        self,
        path: Path,
        task_id: str | None,
        scope: Path | None = None,
        source_label: str = "",
        snapshot: Any = None,
        archive_name: str = "",
        parent_name: str = "",
    ) -> IngestItemResult:
        # 读取前二次复核：收集阶段与读取阶段之间路径若被替换 / 越界，
        # 在此重新过守卫与边界；有快照时再复核身份（inode / mtime / size / 重解析），
        # 不接受检查后被无检查替换的来源文件。
        if scope is not None:
            safe, guard_reason = self._resolve_in_scope(path, scope)
            if safe is None:
                return self._failed(path, guard_reason, kind=REJECT_PATH_BLOCKED)
        else:
            safe, guard_reason, guard_kind = self._safe_resolve(path)
            if safe is None:
                return self._failed(path, guard_reason, kind=guard_kind)
        if snapshot is not None:
            self._source_policy.verify(safe, snapshot)
        # 落库溯源标识：解压产物用「归档包::条目相对路径」，不依赖被清理的临时目录；
        # 普通文件用绝对路径。
        display = source_label or str(path)
        try:
            data = safe.read_bytes()
        except OSError as exc:
            return self._failed(path, f"读取失败: {exc}", kind=REJECT_ACCESS_DENIED)

        size = len(data)
        sha = self._hash.hash_bytes(data)

        # 路径级幂等：同 source_path 且内容哈希已登记 → 跳过。
        with self._db.session() as s:
            existing = s.scalars(
                select(BookFileRow).where(
                    BookFileRow.source_path == display,
                    BookFileRow.sha256 == sha,
                )
            ).first()
        if existing is not None:
            return IngestItemResult(
                source_path=display, original_name=path.name, state=STATE_SKIPPED,
                book_id=existing.book_id, sha256=sha, size=size,
                reason="同路径同哈希已登记，幂等跳过",
            )

        try:
            decoded = decode_bytes(data)
        except EncodingError as exc:
            return self._failed(path, str(exc), sha=sha, size=size, kind=REJECT_CORRUPT)

        # R2：编码可信度不达标 → 不落正常入库记录，保留身份指纹与原因，待人工复核。
        if not decoded.reliable:
            why = decoded.unreliable_reason or "编码可信度不足"
            return IngestItemResult(
                source_path=display, original_name=path.name, state=STATE_UNRELIABLE,
                book_id="", sha256=sha, size=size,
                encoding=decoded.encoding, encoding_resolved=decoded.resolved,
                encoding_reliable=False, needs_confirm=True,
                reason=f"编码可信度不足（{why}），未入库，待人工复核",
            )

        body = decoded.text
        meta = extract_meta(
            path, body, archive_name=archive_name,
            parent_name=parent_name or path.parent.name,
        )
        cleaned_body = clean_body(body)
        summary = clean_summary(meta.summary)

        # 完结状态：sidecar 显式给定为可信值；否则结尾关键词推断，推断结果须人工复核。
        completion_inferred = meta.completion == COMPLETION_UNKNOWN
        completion = meta.completion if not completion_inferred else detect_completion(cleaned_body)
        if completion_inferred and completion == COMPLETION_UNKNOWN:
            completion_inferred = False

        # A2 章节扫描只读线索：只留痕信号 / 原因 / 证据位置，不回写 books.completion。
        signal = analyze_chapters(cleaned_body)
        signal_evidence = tuple(
            {"line_no": e.line_no, "kind": e.kind, "text": e.text}
            for e in signal.evidence
        )
        # 版本比较展示统计（只读留痕，不据此自动定版）：去空白字数、章节数、末章标题。
        chars = len("".join(cleaned_body.split()))
        chapter_count = signal.chapter_count
        last_chapter = signal.evidence[-1].text if signal.evidence else ""

        # 查重前取当前待入库资料对应的既有稳定身份（同来源路径已登记的书）：
        # 再处理 / 版本更新场景下，该身份作为 self_book_id 透传给查重，使免查重对
        # 严格限定在「当前主体 ↔ 既有书」之间，并避免自身与自身比对；查不到既有
        # 身份时传 None（保守：不套用任何排除对，按正常规则查重）。
        with self._db.session() as s:
            existing_file = s.scalars(
                select(BookFileRow).where(BookFileRow.source_path == display)
            ).first()
            self_book_id = existing_file.book_id if existing_file is not None else None
            existing_file_id = existing_file.file_id if existing_file is not None else ""
            ded = dedupe.lookup(
                s, sha, meta.title, meta.author, self_book_id=self_book_id,
            )

        # 同一路径再处理：路径既有身份优先于题名 / 作者查重。
        # 首次导入路径走下方新建 / 既有书补来源分支。
        if existing_file is not None:
            conflict = (
                ded.state == dedupe.STATE_DUPLICATE
                and ded.existing_book_id != self_book_id
            ) or (
                ded.state == dedupe.STATE_CANDIDATE
                and ded.existing_book_id != self_book_id
            )
            if conflict:
                # 路径身份与查重归属冲突：保守记 uncertain，不更新文件指纹、
                # 不切换当前版本，交人工对照；不得据此错误合并两本资料。
                self._register_path_uncertain(
                    self_book_id, path, display, sha, size, task_id, ded.reason,
                    chars=chars, chapter_count=chapter_count, last_chapter=last_chapter,
                )
                return IngestItemResult(
                    source_path=display, original_name=path.name, state=STATE_CANDIDATE,
                    book_id=self_book_id, sha256=sha, size=size,
                    encoding=decoded.encoding, encoding_resolved=decoded.resolved,
                    encoding_reliable=True, title=meta.title, author=meta.author,
                    meta_title=meta.meta_title,
                    completion=completion, completion_inferred=completion_inferred,
                    completion_signal=signal.state, completion_reason=signal.reason,
                    chapter_count=signal.chapter_count, evidence=signal_evidence,
                    needs_confirm=True, candidate_of=ded.existing_book_id,
                    reason="路径既有身份与查重归属冲突：保守记 uncertain，待人工对照，未自动切换版本",
                )

            # 身份可靠（查重未指向另一本不同资料）：同路径内容变化，同一事务内
            # 更新既有文件指纹并登记版本变更（旧 current 转历史，新版置 current）。
            self._apply_path_update(
                self_book_id, path, display, sha, size, existing_file_id, task_id,
                chars=chars, chapter_count=chapter_count, last_chapter=last_chapter,
            )
            return IngestItemResult(
                source_path=display, original_name=path.name, state=STATE_INGESTED,
                book_id=self_book_id, sha256=sha, size=size,
                encoding=decoded.encoding, encoding_resolved=decoded.resolved,
                encoding_reliable=True, title=meta.title, author=meta.author,
                meta_title=meta.meta_title,
                completion=completion, completion_inferred=completion_inferred,
                completion_signal=signal.state, completion_reason=signal.reason,
                chapter_count=signal.chapter_count, evidence=signal_evidence,
                needs_confirm=meta.author_pending or completion_inferred
                or completion == COMPLETION_UNKNOWN,
                reason="同一路径内容变化：自动登记版本变更（旧版转历史，新版置 current）",
            )

        if ded.state == dedupe.STATE_DUPLICATE:
            # R4：不重复建 BookRow；为既有书籍补登新来源文件记录（同 book_id 多来源）。
            self._register_source(
                ded.existing_book_id, path, display, sha, size,
                chars=chars, chapter_count=chapter_count, last_chapter=last_chapter,
            )
            return IngestItemResult(
                source_path=display, original_name=path.name, state=STATE_DUPLICATE,
                book_id=ded.existing_book_id, sha256=sha, size=size,
                encoding=decoded.encoding, encoding_resolved=decoded.resolved,
                encoding_reliable=True, title=meta.title, author=meta.author,
                meta_title=meta.meta_title,
                completion=completion, completion_inferred=completion_inferred,
                completion_signal=signal.state, completion_reason=signal.reason,
                chapter_count=signal.chapter_count, evidence=signal_evidence,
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
            source_path=display,
            completion=completion, needs_confirm=needs_confirm, title_flagged=title_flagged,
            chars=chars, chapter_count=chapter_count, last_chapter=last_chapter,
        )
        if is_candidate:
            self._record_candidate(
                new_book_id=book_id,
                existing_book_id=ded.existing_book_id,
                meta=meta,
                basis=ded.basis,
                reason=ded.reason,
                sha=sha,
                task_id=task_id,
            )

        return IngestItemResult(
            source_path=display, original_name=path.name,
            state=STATE_CANDIDATE if is_candidate else STATE_INGESTED,
            book_id=book_id, sha256=sha, size=size,
            encoding=decoded.encoding, encoding_resolved=decoded.resolved,
            encoding_reliable=True, title=meta.title, author=meta.author,
            meta_title=meta.meta_title,
            completion=completion, completion_inferred=completion_inferred,
            completion_signal=signal.state, completion_reason=signal.reason,
            chapter_count=signal.chapter_count, evidence=signal_evidence,
            needs_confirm=needs_confirm, reason=ded.reason,
            candidate_of=ded.existing_book_id,
            tags_extracted=meta.tags_extracted,
            platform_extracted=meta.platform_extracted,
        )

    def _register_source(
        self, book_id: str, path: Path, source_path: str, sha: str, size: int,
        *, chars: int = 0, chapter_count: int = 0, last_chapter: str = "",
    ) -> bool:
        """为既有书籍补登一条新来源文件记录；同路径已登记则不重复插入。"""
        now = datetime.now()
        with self._db.session() as s:
            exists = s.scalars(
                select(BookFileRow).where(
                    BookFileRow.book_id == book_id,
                    BookFileRow.source_path == source_path,
                )
            ).first()
            if exists is not None:
                return False
            s.add(BookFileRow(
                file_id=uuid.uuid4().hex,
                book_id=book_id,
                source_path=source_path,
                sha256=sha,
                size=size,
                original_name=path.name,
                chars=chars,
                chapter_count=chapter_count,
                last_chapter=last_chapter,
                created_at=now,
                updated_at=now,
            ))
            # C-1：同内容不同路径——保留来源路径关系，不重复制造内容实体。
            versioning.record_other_path(
                s, book_id=book_id, source_path=source_path, sha=sha, size=size,
                original_name=path.name, chars=chars, chapter_count=chapter_count,
                last_chapter=last_chapter,
            )
        return True

    def _apply_path_update(
        self,
        book_id: str,
        path: Path,
        source_path: str,
        sha: str,
        size: int,
        existing_file_id: str,
        task_id: str | None,
        *,
        chars: int = 0,
        chapter_count: int = 0,
        last_chapter: str = "",
    ) -> str:
        """同一路径内容变化：同一事务内更新既有文件指纹并登记版本变更。

        文件指纹更新与版本记录在同一 session 内提交；中途异常整体回滚，不留下
        「指纹已更新、版本未更新」或反过来的半成品。版本变更规则见 ``versioning``。
        """
        now = datetime.now()
        with self._db.session() as s:
            file_row = s.get(BookFileRow, existing_file_id)
            if file_row is None:
                return ""
            file_row.sha256 = sha
            file_row.size = size
            file_row.original_name = path.name
            file_row.chars = chars
            file_row.chapter_count = chapter_count
            file_row.last_chapter = last_chapter
            file_row.updated_at = now
            row = versioning.record_change(
                s, book_id=book_id, source_path=source_path, sha=sha, size=size,
                original_name=path.name, task_id=task_id,
                chars=chars, chapter_count=chapter_count, last_chapter=last_chapter,
            )
            return row.version_id

    def _register_path_uncertain(
        self,
        book_id: str,
        path: Path,
        source_path: str,
        sha: str,
        size: int,
        task_id: str | None,
        note: str,
        *,
        chars: int = 0,
        chapter_count: int = 0,
        last_chapter: str = "",
    ) -> None:
        """路径身份与查重归属冲突：同事务登记 uncertain 线索，不更新指纹、不切 current。"""
        with self._db.session() as s:
            versioning.record_uncertain(
                s, book_id=book_id, source_path=source_path, sha=sha, size=size,
                original_name=path.name, task_id=task_id, note=note,
                chars=chars, chapter_count=chapter_count, last_chapter=last_chapter,
            )

    def _persist(
        self,
        *,
        meta: ExtractedMeta,
        summary: str,
        sha: str,
        size: int,
        path: Path,
        source_path: str,
        completion: str,
        needs_confirm: bool,
        title_flagged: bool,
        chars: int = 0,
        chapter_count: int = 0,
        last_chapter: str = "",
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
                source_path=source_path,
                sha256=sha,
                size=size,
                original_name=path.name,
                chars=chars,
                chapter_count=chapter_count,
                last_chapter=last_chapter,
                created_at=now,
                updated_at=now,
            ))
            # C-1：首版版本留痕（current / initial），与书、文件身份同事务落库。
            versioning.record_initial(
                s, book_id=book_id, source_path=source_path, sha=sha, size=size,
                original_name=path.name, task_id=None,
                chars=chars, chapter_count=chapter_count, last_chapter=last_chapter,
            )
        return book_id

    # ---- 候选记录与免查重对（IN-next-A，隔离库）----

    def _record_candidate(
        self, *, new_book_id: str, existing_book_id: str, meta: ExtractedMeta,
        basis: str, reason: str, sha: str, task_id: str | None,
    ) -> None:
        """候选命中落 ``candidates``；同对已有记录则幂等不重复插入。"""
        now = datetime.now()
        with self._db.session() as s:
            exists = s.scalars(
                select(CandidateRow).where(
                    CandidateRow.new_book_id == new_book_id,
                    CandidateRow.existing_book_id == existing_book_id,
                )
            ).first()
            if exists is not None:
                return
            s.add(CandidateRow(
                candidate_id=uuid.uuid4().hex,
                new_book_id=new_book_id,
                existing_book_id=existing_book_id,
                title_norm=meta.normalized_title,
                author_norm=meta.normalized_author,
                match_basis=basis,
                status=CANDIDATE_STATUS_PENDING,
                reason=reason,
                sha256=sha,
                task_id=task_id,
                created_at=now,
            ))

    def list_candidates(self, status: str | None = None) -> list[dict[str, Any]]:
        """读候选记录（供后续 UI 候选对照）；只读，不做合并 / 覆盖。"""
        with self._db.session() as s:
            stmt = select(CandidateRow).order_by(CandidateRow.created_at)
            if status:
                stmt = stmt.where(CandidateRow.status == status)
            rows = s.scalars(stmt).all()
            return [
                {
                    "candidate_id": r.candidate_id,
                    "new_book_id": r.new_book_id,
                    "existing_book_id": r.existing_book_id,
                    "title_norm": r.title_norm,
                    "author_norm": r.author_norm,
                    "match_basis": r.match_basis,
                    "status": r.status,
                    "reason": r.reason,
                    "sha256": r.sha256,
                    "task_id": r.task_id or "",
                    "created_at": r.created_at.isoformat() if r.created_at else "",
                    "resolved_at": r.resolved_at.isoformat() if r.resolved_at else "",
                    "resolved_by": r.resolved_by,
                    "note": r.note,
                }
                for r in rows
            ]

    def _get_book(self, session: Any, book_id: str) -> BookRow | None:
        return session.get(BookRow, book_id)

    # ---- 版本留痕与同版识别（C-1，隔离库）----

    def _version_dict(self, r: Any) -> dict[str, Any]:
        return {
            "version_id": r.version_id,
            "book_id": r.book_id,
            "source_path": r.source_path,
            "sha256": r.sha256,
            "size": r.size,
            "status": r.status,
            "relation": r.relation,
            "basis": r.basis,
            "parent_version_id": r.parent_version_id,
            "original_name": r.original_name,
            "task_id": r.task_id or "",
            "created_at": r.created_at.isoformat() if r.created_at else "",
        }

    def list_versions(self, book_id: str) -> list[dict[str, Any]]:
        """列出某本书全部版本（含历史），按观测时间升序；只读，不合并 / 覆盖。"""
        with self._db.session() as s:
            return [self._version_dict(r) for r in versioning.list_versions(s, book_id)]

    def get_current_version(self, book_id: str) -> dict[str, Any] | None:
        """取当前有效版本；无 current 返回 None。"""
        with self._db.session() as s:
            r = versioning.get_current(s, book_id)
            return self._version_dict(r) if r is not None else None

    def register_version_change(
        self,
        book_id: str,
        source_path: str,
        sha: str,
        size: int,
        original_name: str = "",
        task_id: str | None = None,
    ) -> str:
        """登记同路径内容变化为新版本：旧 current 转历史，新内容置 current。

        书不存在或指纹为空时不建版本、返回空串（保守，不抛异常中断调用方）。
        同内容已登记则复用既有版本，不重复建行。
        """
        if not book_id or not sha:
            return ""
        with self._db.session() as s:
            if self._get_book(s, book_id) is None:
                return ""
            row = versioning.record_change(
                s, book_id=book_id, source_path=source_path, sha=sha, size=size,
                original_name=original_name, task_id=task_id,
            )
            return row.version_id

    def register_version_uncertain(
        self,
        book_id: str,
        source_path: str,
        sha: str,
        size: int,
        original_name: str = "",
        task_id: str | None = None,
        note: str = "",
    ) -> str:
        """登记身份待确认的版本线索（uncertain），不切换当前版本。"""
        if not book_id or not sha:
            return ""
        with self._db.session() as s:
            row = versioning.record_uncertain(
                s, book_id=book_id, source_path=source_path, sha=sha, size=size,
                original_name=original_name, task_id=task_id, note=note,
            )
            return row.version_id

    def register_distinct(
        self, book_a: str, book_b: str, reason: str = "", task_id: str | None = None,
    ) -> str:
        """登记两本既有书为不同书（免查重对，无序）。

        两本书必须已在隔离库；缺任一记录则不建对、返回空串（不抛异常中断调用方）。
        已存在生效对则复用并更新原因，不重复插入；撤销对后重新登记视为重新生效。
        """
        if not book_a or not book_b or book_a == book_b:
            return ""
        low, high = sorted((book_a, book_b))
        now = datetime.now()
        with self._db.session() as s:
            if self._get_book(s, low) is None or self._get_book(s, high) is None:
                return ""
            existing = s.scalars(
                select(DistinctPairRow).where(
                    DistinctPairRow.book_a == low,
                    DistinctPairRow.book_b == high,
                )
            ).first()
            if existing is not None:
                existing.status = DISTINCT_STATUS_ACTIVE
                existing.reason = reason
                existing.task_id = task_id
                existing.revoked_at = None
                return existing.pair_id
            pair_id = uuid.uuid4().hex
            s.add(DistinctPairRow(
                pair_id=pair_id, book_a=low, book_b=high,
                status=DISTINCT_STATUS_ACTIVE, reason=reason,
                task_id=task_id, created_at=now,
            ))
            return pair_id

    def resolve_candidate(
        self, candidate_id: str, decision: str,
        resolved_by: str = "", note: str = "",
    ) -> bool:
        """人工对照裁定候选：``same`` 确认同书；``different`` 确认不同书并登记免查重对。

        本方法只更新候选状态与（不同书时）建排除对；不合并、不删除、不覆盖既有
        资料。候选不存在或决策非法时返回 False，不抛异常中断调用方。
        """
        now = datetime.now()
        with self._db.session() as s:
            row = s.get(CandidateRow, candidate_id)
            if row is None:
                return False
            if decision == "same":
                row.status = CANDIDATE_STATUS_SAME
            elif decision == "different":
                row.status = CANDIDATE_STATUS_DIFFERENT
                self._activate_distinct_in_session(s, row.new_book_id, row.existing_book_id, note)
            else:
                return False
            row.resolved_at = now
            row.resolved_by = resolved_by
            row.note = note
        return True

    def _activate_distinct_in_session(
        self, session: Any, book_a: str, book_b: str, reason: str = "",
    ) -> None:
        low, high = sorted((book_a, book_b))
        existing = session.scalars(
            select(DistinctPairRow).where(
                DistinctPairRow.book_a == low,
                DistinctPairRow.book_b == high,
            )
        ).first()
        now = datetime.now()
        if existing is not None:
            existing.status = DISTINCT_STATUS_ACTIVE
            existing.revoked_at = None
            if reason:
                existing.reason = reason
            return
        session.add(DistinctPairRow(
            pair_id=uuid.uuid4().hex, book_a=low, book_b=high,
            status=DISTINCT_STATUS_ACTIVE, reason=reason, created_at=now,
        ))

    def revoke_distinct(self, pair_id: str) -> bool:
        """撤销一条免查重对（置 revoked 留痕，不物理删除）。"""
        with self._db.session() as s:
            row = s.get(DistinctPairRow, pair_id)
            if row is None or row.status == DISTINCT_STATUS_REVOKED:
                return False
            row.status = DISTINCT_STATUS_REVOKED
            row.revoked_at = datetime.now()
        return True

    # ---- 压缩包受理与安全解压（D7-IN-2）----

    def _archive_label(self, path: Path) -> str:
        """归档包相对 Library 的溯源名（无法相对化时退回文件名）。"""
        try:
            return str(path.relative_to(self._source_root))
        except ValueError:
            return path.name

    #: 条目级路径安全策略关键词（归 path_blocked）；其余条目策略拒绝归 format_unsupported。
    _MEMBER_PATH_BLOCKED_KEYWORDS = (
        "符号链接条目", "条目名", "父目录穿越", "绝对路径", "盘符", "UNC",
        "反斜杠", "非法字符", "越出解压目录", "重复目标路径",
    )

    def _member_skip_kind(self, reason: str) -> str:
        if any(k in reason for k in self._MEMBER_PATH_BLOCKED_KEYWORDS):
            return REJECT_PATH_BLOCKED
        return REJECT_FORMAT_UNSUPPORTED

    def _ingest_archive(
        self,
        path: Path,
        task_id: str | None,
        cancel_check: Callable[[], bool] | None,
        snapshot: Any = None,
    ) -> list[IngestItemResult]:
        # 归档包本身仍走来源策略复核；解压产物在任务级唯一临时目录内复核。
        safe, reason, kind = self._safe_resolve(path)
        if safe is None:
            return [self._failed(path, reason, kind=kind)]
        if snapshot is not None:
            try:
                self._source_policy.verify(safe, snapshot)
            except SourcePolicyError as exc:
                return [self._failed(path, str(exc), kind=exc.kind)]

        if safe.suffix.lower() != _ZIP_SUFFIX:
            return [IngestItemResult(
                source_path=str(path), original_name=path.name,
                state=STATE_UNSUPPORTED, reason=rar_unsupported_reason(),
                reject_kind=REJECT_FORMAT_UNSUPPORTED,
            )]

        label = self._archive_label(safe)
        extract_dir: Path = Path(self._paths.temp) / "ingest-extract" / uuid.uuid4().hex
        results: list[IngestItemResult] = []
        try:
            extract_dir.mkdir(parents=True, exist_ok=True)
            if archive_is_encrypted(safe):
                results.extend(self._run_encrypted_flow(
                    safe, path, task_id, cancel_check, extract_dir,
                ))
                return results
            try:
                archive = extract_zip(safe, extract_dir, self._limits)
            except ArchiveError as exc:
                results.append(IngestItemResult(
                    source_path=str(path), original_name=path.name,
                    state=STATE_FAILED, reason=f"归档损坏或不可读: {exc}",
                    reject_kind=REJECT_CORRUPT,
                ))
                return results

            # 限额中止：已落临时目录产物一律不入库，整包按失败留痕，临时目录随后清理。
            if archive.truncated:
                results.append(IngestItemResult(
                    source_path=str(path), original_name=path.name, state=STATE_FAILED,
                    reason=f"解压限额中止，产物未入库: {archive.truncate_reason}",
                    reject_kind=REJECT_CORRUPT,
                ))
                for name, why in archive.skipped:
                    results.append(IngestItemResult(
                        source_path=f"{label}::{name}", original_name=Path(name).name,
                        state=STATE_UNSUPPORTED, reason=why,
                        reject_kind=self._member_skip_kind(why),
                    ))
                for name, why in archive.failed:
                    results.append(IngestItemResult(
                        source_path=f"{label}::{name}", original_name=Path(name).name,
                        state=STATE_FAILED, reason=why,
                        reject_kind=REJECT_CORRUPT,
                    ))
                return results

            # 条目级安全 / 策略拒绝留痕（穿越、软链、加密、嵌套归档、重复目标路径等）。
            for name, why in archive.skipped:
                results.append(IngestItemResult(
                    source_path=f"{label}::{name}", original_name=Path(name).name,
                    state=STATE_UNSUPPORTED, reason=why,
                    reject_kind=self._member_skip_kind(why),
                ))
            # 条目级损坏失败留痕（CRC 不符 / 截断 / 不支持算法 / 解压流错误）。
            for name, why in archive.failed:
                results.append(IngestItemResult(
                    source_path=f"{label}::{name}", original_name=Path(name).name,
                    state=STATE_FAILED, reason=why,
                    reject_kind=REJECT_CORRUPT,
                ))

            products: list[IngestItemResult] = []
            archive_stem = Path(label).stem
            for target, rel in archive.extracted:
                if cancel_check is not None and cancel_check():
                    break
                rel_parent = Path(rel).parent.as_posix()
                products.append(self._ingest_file(
                    target, task_id, scope=extract_dir, source_label=f"{label}::{rel}",
                    archive_name=archive_stem, parent_name=rel_parent,
                ))

            results.append(self._archive_summary(path, label, products))
            results.extend(products)
            return results
        except Exception as exc:  # 未预期异常：留痕失败，不逃出并中断整个批次
            results.append(IngestItemResult(
                source_path=str(path), original_name=path.name,
                state=STATE_FAILED, reason=f"归档处理未预期异常: {exc}",
                reject_kind=REJECT_CORRUPT,
            ))
            return results
        finally:
            # 任务级临时目录：成功 / 失败 / 中止均整体清理。清理失败须留痕
            # （路径 / 异常 / 任务标识），不冒充已清理成功，也不把清理失败误报为
            # 入库成功；清理失败不改变超限整包不入库的语义。
            try:
                shutil.rmtree(extract_dir, ignore_errors=False)
            except OSError as exc:
                error = f"{type(exc).__name__}: {exc}"
                self.cleanup_failures.append({
                    "task_id": task_id or "",
                    "path": str(extract_dir),
                    "label": label,
                    "error": error,
                })
                results.append(IngestItemResult(
                    source_path=str(path), original_name=path.name, state=STATE_FAILED,
                    reason=f"临时目录清理失败（未误报入库成功）: 路径={extract_dir}; "
                           f"异常={error}; 任务={task_id or ''}",
                    reject_kind=REJECT_ACCESS_DENIED,
                ))

    # ---- B-4：加密 ZIP 解压流程 ----

    def _run_encrypted_flow(
        self,
        safe: Path,
        path: Path,
        task_id: str | None,
        cancel_check: Callable[[], bool] | None,
        extract_dir: Path,
    ) -> list[IngestItemResult]:
        """加密 ZIP 经 B-4 编排器解压；未接入编排器时保守跳过，不试空口令、不删原包。"""
        label = self._archive_label(safe)
        if self._zip_flow is None:
            return [IngestItemResult(
                source_path=str(path), original_name=path.name,
                state=STATE_UNSUPPORTED,
                reason="加密 ZIP 需要密码：当前导入未接入密码处理流程，已跳过（未尝试空口令、未删除原包）",
                reject_kind=REJECT_FORMAT_UNSUPPORTED,
            )]

        try:
            unpack = self._zip_flow.unpack(safe, extract_dir)
        except Exception as exc:  # 未预期异常：留痕失败，不逃出批次，不删原包
            return [self._failed(path, f"加密 ZIP 解压未预期异常: {type(exc).__name__}", kind=REJECT_CORRUPT)]

        if unpack.status != NESTED_OK:
            return [IngestItemResult(
                source_path=str(path), original_name=path.name,
                state=STATE_FAILED, reason=self._encrypted_fail_reason(unpack.status, unpack.reason),
                reject_kind=REJECT_CORRUPT,
            )]

        products: list[IngestItemResult] = []
        archive_stem = Path(label).stem
        for target in (*unpack.novels, *unpack.others):
            if cancel_check is not None and cancel_check():
                break
            products.append(
                self._ingest_file(
                    target, task_id, scope=extract_dir, source_label=f"{label}::{target.name}",
                    archive_name=archive_stem, parent_name=Path(target).parent.as_posix(),
                )
            )
        skipped = [
            IngestItemResult(
                source_path=f"{label}::{rel}", original_name=Path(rel).name,
                state=STATE_UNSUPPORTED, reason=why, reject_kind=self._member_skip_kind(why),
            )
            for rel, why in unpack.skipped
        ]
        return [
            self._archive_summary(path, label, products, save_note=unpack.save_note),
            *products, *skipped,
        ]

    @staticmethod
    def _encrypted_fail_reason(status: str, reason: str) -> str:
        """脱敏失败原因：只保留分类与既有可读短信息，不拼口令。"""
        if status == NESTED_WRONG_PASSWORD:
            return "加密 ZIP 密码不正确（口令被拒绝），未删除原包"
        if status == NESTED_TOOL_MISSING:
            return "未找到 7-Zip，无法解压加密 ZIP（与密码错误分开归类）"
        detail = f"：{reason}" if reason else ""
        return f"加密 ZIP 解压未成功（{status}）{detail}，未删除原包"

    def _archive_summary(
        self, path: Path, label: str, products: list[IngestItemResult],
        save_note: str = "",
    ) -> IngestItemResult:
        counts = {st: sum(1 for p in products if p.state == st) for st in (
            STATE_INGESTED, STATE_DUPLICATE, STATE_CANDIDATE, STATE_SKIPPED,
            STATE_UNSUPPORTED, STATE_UNRELIABLE, STATE_FAILED,
        )}
        detail = "，".join(f"{k} {v}" for k, v in counts.items() if v > 0) or "无产物"
        reason = f"归档解压 {len(products)} 个产物：{detail}"
        if save_note:
            reason = f"{reason}；{save_note}"
        # 归档容器记账条目：不建书、不计入正文入库计数。
        return IngestItemResult(
            source_path=str(path), original_name=path.name, state=STATE_ARCHIVE,
            reason=reason,
        )

    def _failed(
        self, path: Path, reason: str, sha: str = "", size: int = 0,
        kind: str = REJECT_CORRUPT,
    ) -> IngestItemResult:
        return IngestItemResult(
            source_path=str(path), original_name=path.name, state=STATE_FAILED,
            sha256=sha, size=size, reason=reason, reject_kind=kind,
        )
