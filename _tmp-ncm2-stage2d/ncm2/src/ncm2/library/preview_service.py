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

import codecs
from collections import deque
from pathlib import Path
from typing import Any

from sqlalchemy import select

from ..core.hash_service import HashError, HashService
from ..core.path_guard import PathGuard, PathGuardError
from ..db.database import Database
from .ingest.completion import match_chapter_line
from .ingest.encoding import DecodedText, EncodingError, decode_bytes
from .ingest.source_policy import SourcePolicyError
from .models import BookPreview
from .orm import BookFileRow, BookVersionRow, VERSION_STATUS_CURRENT

HEAD_BYTES = 64 * 1024
TAIL_BYTES = 16 * 1024
HEAD_CHARS = 800
TAIL_CHARS = 400

# 番外扫描内存保留口径：章节标题只保留末 20 条；正文尾部保留 2000 字符；
# 单行缓存设上限，超长单行按正文行丢弃，不累计完整正文。
SCAN_KEEP_TITLES = 20
SCAN_TAIL_CHARS = 2000
# 章节标题为短行（既有规则 ≤30 字符），256 字符留足余量；超出即视为正文长行。
SCAN_PENDING_MAX = 256
SCAN_READ_CHUNK = 64 * 1024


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
        # 最近一次扫描的 pending 单行缓存峰值（测试钩子；只读口径，不参与业务判定）。
        self.last_pending_max = 0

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

    def scan_extra(self, book_id: str) -> tuple[list[str], str, str]:
        """单次打开、单次顺序扫描，返回 ``(末 20 章标题, 尾部 2000 字符, 开头样例)``。

        一次读取同时产出三类结果：开头受限样例（长度遵守既有 ``HEAD_CHARS`` 限制）、
        末 20 条真实章节标题、尾部 2000 字符；同一本资料只经过这一个读取入口。
        路径守卫复核 / 读取 / 编码探测 / 解码 / 扫描任一失败时返回
        ``([], "", "")``，调用方不得把空样本当作「无番外」的可信证据，也不得构造
        虚假章节标题、头部或尾部样本。

        内存保留：章节标题有界保留末 20 条（FIFO 淘汰最早标题）；单行缓存严格有界，
        超长行进入丢弃状态直到换行；正文只累计尾部 2000 字符与开头 ``HEAD_CHARS``
        字符，不把整本载入内存。
        编码探测口径与既有受限预览一致：按头部样例经既有候选顺序探测；流内后续字节
        按探测到的编码增量解码，非法字节以替换符兜底，不改变既有编码识别语义。
        """
        p = self._guarded_file(book_id)
        if p is None:
            self.last_pending_max = 0
            return [], "", ""
        try:
            return self._scan_one_pass(p)
        except (OSError, EncodingError, UnicodeError, LookupError):
            self.last_pending_max = 0
            return [], "", ""

    def _scan_one_pass(self, p: Path) -> tuple[list[str], str, str]:
        """顺序扫描一次完成章节标题收集、尾部窗口与开头样例维护；不累计完整正文。"""
        titles: deque[str] = deque(maxlen=SCAN_KEEP_TITLES)
        tail = ""
        head = ""
        pending = ""
        discard = False
        pending_max = 0

        def feed(text: str) -> None:
            nonlocal pending, tail, head, discard, pending_max
            i = 0
            n = len(text)
            while i < n:
                if discard:
                    # 超长行剩余内容：整段忽略，直到真正遇到换行才退出丢弃状态。
                    nl = text.find("\n", i)
                    if nl == -1:
                        i = n
                        break
                    discard = False
                    i = nl + 1
                    continue

                nl = text.find("\n", i)
                if nl == -1:
                    # 本行在当前块内无换行：按剩余容量有界追加，不整段先入缓存。
                    room = SCAN_PENDING_MAX - len(pending)
                    if room <= 0:
                        discard = True
                        pending = ""
                        continue
                    take = min(room, n - i)
                    pending += text[i:i + take]
                    pending_max = max(pending_max, len(pending))
                    if take < n - i:
                        # 同一行剩余字符超出缓存上限：进入丢弃状态，后缀不再作为候选。
                        discard = True
                        pending = ""
                    i = n
                else:
                    line_part = text[i:nl]
                    if len(pending) + len(line_part) > SCAN_PENDING_MAX:
                        # 本行超长：整行不作为章节候选；换行结束本超长行，退出丢弃。
                        pending = ""
                        discard = False
                        i = nl + 1
                        continue
                    pending += line_part
                    pending_max = max(pending_max, len(pending))
                    line = pending
                    pending = ""
                    if match_chapter_line(line):
                        titles.append(line.strip())
                    i = nl + 1

            tail = (tail + text)[-SCAN_TAIL_CHARS:]
            if len(head) < HEAD_CHARS:
                head = (head + text)[:HEAD_CHARS]

        with p.open("rb") as f:
            head_bytes = f.read(HEAD_BYTES)
            if not head_bytes:
                self.last_pending_max = 0
                return [], "", ""
            decoded = decode_bytes(head_bytes)
            enc = decoded.encoding or "utf-8"
            decoder = codecs.getincrementaldecoder(enc)(errors="replace")
            feed(decoder.decode(head_bytes))
            while True:
                chunk = f.read(SCAN_READ_CHUNK)
                if not chunk:
                    break
                feed(decoder.decode(chunk))
            feed(decoder.decode(b"", final=True))
            if not discard and pending.strip() and match_chapter_line(pending):
                titles.append(pending.strip())

        self.last_pending_max = pending_max
        return list(titles), tail[-SCAN_TAIL_CHARS:], head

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
