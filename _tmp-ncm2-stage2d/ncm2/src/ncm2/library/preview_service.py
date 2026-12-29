"""资料正文只读预览（本地当前版本 TXT 首尾样例）。

职责：按资料标识定位当前版本登记的本地文件，经路径守卫复核后只读读出受限的
开头 / 结尾样例并做编码识别，供详情页核对正文。

只读边界（严格保持）：
- 不写数据库、不改动任何业务记录；
- 不写 / 删 / 移动 / 覆盖本地文件，不触发归档、清洗或云端动作；
- 路径先经 ``PathGuard`` 限定在隔离资料 / 归档 / 临时根内；
- 只读取受限字节数（开头 ``HEAD_BYTES``、结尾 ``TAIL_BYTES``），不把整本载入内存；
- 仅支持本地 TXT 文本样例；EPUB / MOBI / PDF / AZW 等解析后端在本批维持 unsupported，
  归档包内条目正文预览不在本批范围。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import select

from ..core.hash_service import HashError, HashService
from ..core.path_guard import PathGuard, PathGuardError
from ..db.database import Database
from .ingest.completion import analyze_chapters
from .ingest.encoding import DecodedText, EncodingError, decode_bytes
from .ingest.source_policy import SourcePolicyError
from .models import BookPreview
from .orm import BookFileRow, BookVersionRow, VERSION_STATUS_CURRENT

HEAD_BYTES = 64 * 1024
TAIL_BYTES = 16 * 1024
HEAD_CHARS = 800
TAIL_CHARS = 400


def _read_bounded(p: Path) -> tuple[bytes, bytes]:
    """只读开头与结尾受限字节；文件不大于开头预算时返回全文、空结尾。"""
    size = p.stat().st_size
    with p.open("rb") as f:
        head = f.read(HEAD_BYTES)
        if size <= HEAD_BYTES:
            return head, b""
        f.seek(max(0, size - TAIL_BYTES))
        tail = f.read(TAIL_BYTES)
        return head, tail


class PreviewService:
    """本地资料正文只读预览服务：只读取回样例，不回写库、不动文件。"""

    def __init__(self, db: Database, paths: Any, *, read_policy: Any = None) -> None:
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

    def preview(self, book_id: str) -> BookPreview:
        """返回某书本地当前版本的正文首尾样例；不可用情形一律 ``ok=False`` 并给原因。"""
        if not book_id:
            return BookPreview(
                ok=False, book_id="", path="", encoding="", size=0,
                head="", tail="", note="缺少资料标识", reliable=False,
            )

        source_path = self._resolve_local_path(book_id)
        if not source_path:
            return BookPreview(
                ok=False, book_id=book_id, path="", encoding="", size=0,
                head="", tail="", note="无本地文件记录（历史 / 归档版本本批不提供预览）",
                reliable=False,
            )

        try:
            p = self._resolve_path(source_path)
        except PathGuardError as exc:
            return BookPreview(
                ok=False, book_id=book_id, path=source_path, encoding="", size=0,
                head="", tail="", note=f"路径复核拒绝: {exc}", reliable=False,
            )
        if not p.exists():
            return BookPreview(
                ok=False, book_id=book_id, path=source_path, encoding="", size=0,
                head="", tail="", note="本地文件缺失", reliable=False,
            )
        if p.is_dir():
            return BookPreview(
                ok=False, book_id=book_id, path=source_path, encoding="", size=0,
                head="", tail="", note="路径是目录，不是正文文件", reliable=False,
            )

        try:
            size = p.stat().st_size
            head, tail = _read_bounded(p)
        except OSError as exc:
            return BookPreview(
                ok=False, book_id=book_id, path=source_path, encoding="", size=0,
                head="", tail="", note=f"读取失败: {exc}", reliable=False,
            )

        decoded = decode_bytes(head) if head else DecodedText(
            text="", encoding="", resolved=False, reliable=True,
        )
        head_text = decoded.text[:HEAD_CHARS]
        tail_text = self._decode_tail(tail, decoded.encoding)
        note = self._note(decoded, size)
        return BookPreview(
            ok=True, book_id=book_id, path=source_path, encoding=decoded.encoding,
            size=size, head=head_text, tail=tail_text, note=note,
            reliable=decoded.reliable,
        )

    def local_path(self, book_id: str) -> str | None:
        """返回可安全打开的本地当前版本文件路径；不可用情形返回 ``None``。

        仅做路径守卫复核与存在性校验，不读取正文、不写库、不改动文件；
        归档包内条目、云端副本不在本地打开范围。
        """
        p = self._guarded_file(book_id)
        return str(p) if p is not None else None

    def source_fingerprint(self, book_id: str) -> dict[str, Any]:
        """按磁盘当前内容计算来源文件身份（SHA256 + 字节数），只读、fail-closed。

        指纹以守卫复核后的当前文件实际字节为准，不采信数据库缓存的 SHA / 大小；
        路径越界、文件缺失、是目录、无法读取或哈希失败时返回 ``ok=False``，
        调用方必须拒绝回填，不得把空指纹当作可信身份。
        """
        p = self._guarded_file(book_id)
        if p is None:
            return {"ok": False, "sha256": "", "size": 0,
                    "note": "来源文件缺失 / 越界 / 不可读"}
        try:
            size = p.stat().st_size
            sha = HashService().hash_file(p)
        except (HashError, OSError) as exc:
            return {"ok": False, "sha256": "", "size": 0,
                    "note": f"来源指纹计算失败: {exc}"}
        return {"ok": True, "sha256": sha, "size": size, "note": ""}

    # ---- 内部 ----

    def _read_decoded(self, book_id: str) -> DecodedText | None:
        """守卫复核后只读解码当前版本正文；任一失败返回 ``None``，不写库、不动文件。"""
        p = self._guarded_file(book_id)
        if p is None:
            return None
        try:
            return decode_bytes(p.read_bytes())
        except (OSError, EncodingError):
            return None

    def chapter_titles(self, book_id: str) -> list[str]:
        """只读返回正文按出现顺序识别出的章节标题列表（末 20 章由 detect_extra 截取）。

        复用既有章节扫描 :func:`analyze_chapters`；路径守卫复核 / 读取 / 解码 / 章节扫描
        任一失败时返回空列表，调用方必须保守处理，不得把空样本当作「无番外」的可信证据。
        """
        decoded = self._read_decoded(book_id)
        if decoded is None:
            return []
        return [e.text for e in analyze_chapters(decoded.text).evidence]

    def body_tail(self, book_id: str, n: int = 2000) -> str:
        """只读返回正文尾部 ``n`` 字符（对齐 N1 parse_txt 的尾部 2000 字番外线索窗口）。

        守卫复核 / 读取 / 解码失败时返回空串，调用方不得把空尾部当作「无番外」的可信证据。
        """
        decoded = self._read_decoded(book_id)
        return "" if decoded is None else decoded.text[-n:]

    def _guarded_file(self, book_id: str) -> Path | None:
        """守卫复核后存在的本地文件；越界 / 缺失 / 目录返回 ``None``。"""
        source_path = self._resolve_local_path(book_id)
        if not source_path:
            return None
        try:
            p = self._resolve_path(source_path)
        except PathGuardError:
            return None
        if not p.exists() or p.is_dir():
            return None
        return p

    def _resolve_local_path(self, book_id: str) -> str:
        """优先取当前版本登记的本地路径；回退到文件记录路径。"""
        with self._db.session() as s:
            versions = list(
                s.scalars(
                    select(BookVersionRow)
                    .where(BookVersionRow.book_id == book_id)
                    .order_by(BookVersionRow.created_at.desc(), BookVersionRow.version_id.asc())
                ).all()
            )
            current = next(
                (v for v in versions if v.status == VERSION_STATUS_CURRENT),
                versions[0] if versions else None,
            )
            if current is not None and current.source_path:
                return current.source_path
            file_row = s.scalars(
                select(BookFileRow).where(BookFileRow.book_id == book_id)
            ).first()
            return file_row.source_path if file_row is not None else ""

    @staticmethod
    def _decode_tail(tail: bytes, encoding: str) -> str:
        if not tail:
            return ""
        try:
            text = tail.decode(encoding, errors="replace")
        except LookupError:
            text = tail.decode("utf-8", errors="replace")
        # 结尾样例保留最后 TAIL_CHARS 字符，避免末段被截断。
        return text[-TAIL_CHARS:]

    @staticmethod
    def _note(decoded: DecodedText, size: int) -> str:
        notes: list[str] = [f"编码 {decoded.encoding or '未知'} · {size} 字节"]
        if not decoded.reliable:
            notes.append("编码可信度不足，样例可能为乱码；本批不提供手动编码切换")
        return "；".join(notes)
