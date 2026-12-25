"""书库服务：书籍主记录、正文/番外、文件、存储位置，以及书库列表与导出。"""
from __future__ import annotations

import csv
import json
import os
import queue
import re
import shutil
import threading
import time
from datetime import date as _date, datetime, timedelta as _timedelta
from pathlib import Path

from ..constants import Completion, ContentKind, LocationKind
from ..db.models import ArchiveMark, Book, BookContent, BookFile, Candidate, FileLocation
from sqlalchemy import func, select, text
from sqlalchemy.orm import selectinload
from ..core.util import as_local_time, force_unlink, pinyin_key
from .identify import (author_from_body, clean_author, normalize, parse_filename, similar,
                       to_simplified)
from .mojibake import decode_inline, decode_mojibake
from .naming import build_name, sanitize, versioned_name
from . import tagging
from .reasons import (
    CATEGORY_AUTHOR,
    CATEGORY_NAME,
    CATEGORY_SAME,
    CATEGORY_STATUS,
    CATEGORY_TITLE,
    CATEGORY_VERSION,
    category_of,
    categories_of,
    drop_category,
    split_reasons,
)

# 人工确认书名/作者/完结状态只能消掉这几类问题；版本差异、疑似重复、疑似番外
# 以及任何未识别的原因，都还需要用户继续处理，不能跟着确认一起消失。
CONFIRM_CLEARED_CATEGORIES = frozenset({
    CATEGORY_AUTHOR, CATEGORY_TITLE, CATEGORY_STATUS, CATEGORY_NAME,
})

# 重识别后能顺手勾掉的确认理由：这些只是"当时没认出来"，认出来就不该再拦人
REASON_AUTHOR_MISSING_RE = re.compile(r"作者(缺失|没识别|未识别|不明|为空)|无法确定作者")
REASON_TITLE_MISSING_RE = re.compile(r"书名(缺失|没识别|未识别|不明|为空)|无法确定书名|无法解析出书名")
# 「书名冲突 / 作者冲突」：现在规则是文件名为主、元数据只补缺，这类冲突不再拦人
REASON_CONFLICT_RE = re.compile(r"(?:书名|作者)冲突")
# 就绪占位原因：识别已经齐全、只等点头入库。它不是待解决的毛病，人工确认后应当放行，
# 不能按「其他原因」一直留在待确认里（否则批量确认永远 0 入库）。
REASON_READY_RE = re.compile(r"识别结果已齐|等你确认入库")

# 书库列表专用窄查询：一列不多取，避免把 head_sample / tail_sample 拖进内存
LIST_BOOKS_SQL = text(
    """
    SELECT b.book_id, b.title, b.author, b.completion, b.needs_archive, b.archive_name,
           b.update_seq, b.needs_confirm, b.confirm_reason, b.confirmed, b.updated_at,
           f.file_id, f.is_current, f.format, f.current_name, f.original_name,
           f.chars, f.chapter_count, f.update_seq, f.size,
           l.kind, l.path, l.state, b.tags, b.summary, f.source_ref, b.created_at, b.tail_signal,
           b.rating, b.body_cleaned, b.body_cleaned_at, b.rating_reason
    FROM books b
    LEFT JOIN book_contents c ON c.book_id = b.book_id
    LEFT JOIN book_files f ON f.content_id = c.content_id
    LEFT JOIN file_locations l ON l.file_id = f.file_id
    WHERE b.deleted_at IS NULL
    """
)

# 待确认页专用：只查需要确认的书（几百本），不再把整库拼一遍
LIST_PENDING_SQL = text(LIST_BOOKS_SQL.text.replace(
    "WHERE b.deleted_at IS NULL",
    "WHERE b.deleted_at IS NULL AND b.needs_confirm = 1")
    + " ORDER BY b.sort_title, b.sort_author, b.book_id")


def prune_confirm_reason(reason: str, title: str, author: str) -> str:
    """去掉已经不需要拦人的理由：作者/书名缺失被补上、以及文件名字段与元数据的冲突。"""
    parts = [part.strip() for part in (reason or "").split("；") if part.strip()]
    kept = []
    for part in parts:
        if author and REASON_AUTHOR_MISSING_RE.search(part):
            continue
        if title and REASON_TITLE_MISSING_RE.search(part):
            continue
        if REASON_CONFLICT_RE.search(part):
            continue          # 以文件名为主，冲突不再是理由
        kept.append(part)
    return "；".join(kept)[:255]


def book_title_core(title: str) -> str:
    """书名主体：去掉「(双性)、[BDSM]、【总攻】」这类括号说明后归一化。

    查重和「疑似重复」待确认分组都用这一个口径，避免两处规则对不上。
    """
    return normalize(re.sub(r"[\(（\[［【『][^\)）\]］】』]*[\)）\]］】』]", "", title or ""))


_ORIGINAL_AUTHOR_RE = re.compile(
    r"(?:作者|作家|著者|者)\s*[：:∶﹕꞉︰;；]\s*([^\s，,。；;.【】\[\]（）()《》<>/\\|]+)"
)
_ORIGINAL_BY_RE = re.compile(
    r"[bB][yY]\s*[：:]?\s*([^\s，,。；;.【】\[\]（）()《》<>/\\|]+)"
)
_FILE_AUTHOR_SUFFIX_RE = re.compile(r"\s*[\(（]\d+[\)）]\s*$")
_FILE_AUTHOR_BRACKET_RE = re.compile(r"\s*[\(（][^\)）]*[\)）]\s*$")


def _clean_file_author(value: str) -> str:
    text = (value or "").strip()
    text = re.sub(r"\.(?:txt|epub|mobi|azw3?|pdf)$", "", text, flags=re.I)
    text = _FILE_AUTHOR_SUFFIX_RE.sub("", text)
    # 文件名作者后面常跟「（完结+番外全）（1v2 ntr）（短篇合集）」这类说明，
    # 逐层剥掉再比，避免同一个人因为备注不同被误判成「作者不同」。
    while True:
        stripped = _FILE_AUTHOR_BRACKET_RE.sub("", text)
        if stripped == text:
            break
        text = stripped
    return clean_author(text)


def file_author_from_name(current_name: str, original_name: str, book_title: str) -> str:
    """从单个版本的文件名里取这一版自己的作者。

    `books.author` 是整本书的主记录作者，版本对比里不能拿它填所有版本：
    同一书名下可能混进 `书名 - 甲.txt` 和 `书名 - 乙.txt`，必须让用户看到差异。
    认不出就留空，界面显示「未知」，不要用主记录作者冒充。
    """
    stem = Path(current_name or "").stem
    titles = [t for t in (book_title or "", sanitize(book_title or "")) if t]
    for title in titles:
        prefix = f"{title} - "
        if stem.startswith(prefix):
            author = _clean_file_author(stem[len(prefix):])
            if author:
                return author
    text = Path(original_name or "").stem
    for pattern in (_ORIGINAL_AUTHOR_RE, _ORIGINAL_BY_RE):
        match = pattern.search(text)
        if match:
            author = _clean_file_author(match.group(1))
            if author:
                return author
    return ""


AUTHOR_STATE_SAME = "same"
AUTHOR_STATE_DIFFERENT = "different"
AUTHOR_STATE_UNKNOWN = "unknown"


def author_state_of(files: list[dict]) -> str:
    """一组版本/候选的作者状态：一致、不同（含有的版本作者缺失）、全未知。"""
    values = [str(row.get("file_author") or "").strip() for row in files]
    known = [value for value in values if value]
    if not known:
        return AUTHOR_STATE_UNKNOWN
    # 用 author_key_of 归一：繁简（老婆餅/老婆饼）、尾部 ~补番、s 都不能算两个人。
    if len({author_key_of(value) for value in known}) > 1 or len(known) < len(values):
        return AUTHOR_STATE_DIFFERENT
    return AUTHOR_STATE_SAME


_AUTHOR_SEP_RE = re.compile(r"[~～\-—–_·|、,，/／]+")


def author_key_of(value: str) -> str:
    """作者归一，只用来判断「是不是同一个人」。

    `未甜海` / `未甜海s`、`阿里里呀` / `阿里里呀~补番`、`黑马王子` / `黑马王子-桑落落`
    在文件名里其实都是同一个作者；不归一，就会把「同一本的两个版本」误判成撞名的两本书。
    """
    text = (value or "").strip()
    if not text:
        return ""
    head = _AUTHOR_SEP_RE.split(text)[0]
    key = normalize(head)
    key = re.sub(r"[^\w\u4e00-\u9fff]+", "", key)
    # 「未甜海s」这种尾部多一个字母的写法，当成同一个人
    if len(key) > 2 and key[-1] in ("s", "S"):
        key = key[:-1]
    return key


def name_conflict_of(files: list[dict]) -> tuple[int, float, bool]:
    """同名不同书的判定：组里有几种作者、字数差几倍、是否疑似撞名。

    同一本的不同版本，字数一般不会差到两倍以上；差好几倍、作者又对不上，
    基本就是撞名的两本/三本书，拿「一键定版」处理会把别的书移进回收站。
    """
    keys = {author_key_of(str(row.get("file_author") or "")) for row in files}
    keys.discard("")
    has_unknown = any(not author_key_of(str(row.get("file_author") or "")) for row in files)
    chars = [int(row.get("chars") or 0) for row in files]
    chars = [value for value in chars if value > 0]
    ratio = (max(chars) / min(chars)) if len(chars) > 1 and min(chars) else 1.0
    # 两种以上明确作者，或者一种作者 + 有的版本连作者都没识别出来（常见的撞名形态）
    conflict = ratio >= 2.0 and (len(keys) >= 2 or (len(keys) == 1 and has_unknown))
    return len(keys), round(ratio, 1), conflict


_TRAILING_BRACKET_TAG_RE = re.compile(r"[\(（\[［【『]([^\)）\]］】』]{1,40})[\)）\]］】』]\s*$")


def strip_merged_trailing_tag(old_title: str, new_title: str) -> str:
    """旧书名尾部挂着标签、原文件名却把标签直接粘在书名后面时，把标签摘掉。

    `兽世种江山[种田]` 的原文件名是 `《兽世种江山种田》`，重识别只能得到
    `兽世种江山种田`，归一化后和旧书名（去掉方括号）一样，于是被判成“无需改”。
    只在「新书名 = 旧书名主体 + 尾部标签」时触发，真实书名里的括号不碰。
    """
    match = _TRAILING_BRACKET_TAG_RE.search(old_title or "")
    if not match:
        return new_title
    core = old_title[: match.start()].strip()
    tag = match.group(1).strip()
    if core and tag and normalize(new_title) == normalize(core + tag):
        return core
    return new_title


def serial_prefer_old(row: dict) -> bool:
    """连载新旧版默认建议：旧版没写更号时，新版字数或章节更少就先留旧版。

    旧版有明确更号（更10）时不看字数，仍按更号新者为新版；
    旧版没写更号（更号=0 是未知，不是第 0 更）才用字数/章节兜底。
    """
    if row.get("is_completion_update"):
        return False
    if int(row.get("cur_seq") or 0) > 0:
        return False
    new_chars = int(row.get("new_chars") or 0)
    cur_chars = int(row.get("cur_chars") or 0)
    new_chapter = int(row.get("new_chapter") or 0)
    cur_chapter = int(row.get("cur_chapter") or 0)
    if cur_chars:
        # 旧版没写更号时，只看正文总量：新版字数更少就先留旧版。
        # 新字数更多但章节数少，可能只是并章/分章，不因此否掉新版。
        if new_chars < cur_chars:
            return True
        return new_chars == cur_chars and new_chapter < cur_chapter
    if cur_chapter and new_chapter < cur_chapter:
        return True
    return False


def _cloud_trash_label(cloud_total, cloud_state) -> str:
    """回收站列表云端列：无记录 -／在正式目录 有／已软回收进网盘回收站 已收。"""
    if not int(cloud_total or 0):
        return "-"
    return "已收" if cloud_state == "trashed" else "有"


# 「已归档」判定：老库只有 book_archive_marks，新归档只写 books.archive_name，
# 两边任一命中就算已归档，否则刚归档完筛「未归档」还会把它们算进去。
_ARCHIVED_SQL = (
    "(EXISTS (SELECT 1 FROM book_archive_marks m WHERE m.book_id = b.book_id)"
    " OR COALESCE(b.archive_name, '') <> '')"
)


class LibraryService:
    def __init__(self, db, rules=None):
        self.db = db
        self.rules = rules
        # 本地文件 stat 缓存。2000 本每 2 秒全量 stat 要 2-3 秒（Windows 单次 stat 很贵），
        # 会把 UI 线程彻底堵死，所以这里只查缓存、miss 就丢给后台线程慢慢补。
        self._stat_cache: dict[str, tuple[float, bool, int]] = {}
        self._stat_lock = threading.Lock()
        self._stat_queue: "queue.Queue[str]" = queue.Queue()
        self._stat_queued: set[str] = set()
        self._stat_worker: threading.Thread | None = None
        self._stat_ttl = 120.0
        self._stat_version = 0
        self._list_cache: dict[tuple, tuple] = {}
        self._pending_cache: dict[tuple, tuple] = {}   # 待确认页专用缓存
        # 版本对比组：待整理页来回切「列表/版本对比」时不要每次重查 300 本
        self._version_pending_cache: dict[tuple, tuple] = {}
        self._tag_counts_cache: dict[tuple, list] = {}
        self._archive_mark_stamp: tuple | None = None

    def _ensure_stat_worker(self) -> None:
        if self._stat_worker is not None and self._stat_worker.is_alive():
            return
        with self._stat_lock:
            if self._stat_worker is not None and self._stat_worker.is_alive():
                return

            def loop() -> None:
                while True:
                    try:
                        path = self._stat_queue.get(timeout=1.0)
                    except queue.Empty:
                        continue
                    try:
                        ok, size = True, os.stat(path).st_size
                    except OSError:
                        ok, size = False, 0
                    with self._stat_lock:
                        old = self._stat_cache.get(path)
                        changed = old is None or old[1] != ok or old[2] != size
                        self._stat_cache[path] = (time.monotonic(), ok, size)
                        self._stat_queued.discard(path)
                        if changed:
                            self._stat_version += 1

            worker = threading.Thread(target=loop, daemon=True, name="ncm-stat")
            worker.start()
            self._stat_worker = worker

    def _stat(self, path: str) -> tuple[bool | None, int]:
        """(是否存在, 大小)。没探过就是 (None, 0)，交给后台线程，绝不在 UI 线程里 stat。"""
        if not path:
            return False, 0
        now = time.monotonic()
        with self._stat_lock:
            hit = self._stat_cache.get(path)
            too_many = len(self._stat_cache) > 50000
        if hit is not None:
            age = now - hit[0]
            if age < self._stat_ttl:
                if age > self._stat_ttl * 0.7 and path not in self._stat_queued:
                    self._stat_queued.add(path)
                    self._stat_queue.put(path)
                return hit[1], hit[2]
        if too_many:
            with self._stat_lock:
                self._stat_cache.clear()
        if path not in self._stat_queued:
            # 小库（几百本以内）直接同步 stat，保证「本地文件缺失」立刻准确；
            # 上千本时一律丢后台，UI 线程一次 stat 都不做。
            if len(self._stat_cache) + len(self._stat_queued) < 100:
                try:
                    ok, size = True, os.stat(path).st_size
                except OSError:
                    ok, size = False, 0
                with self._stat_lock:
                    old = self._stat_cache.get(path)
                    if old is None or old[1] != ok or old[2] != size:
                        self._stat_version += 1
                    self._stat_cache[path] = (time.monotonic(), ok, size)
                return ok, size
            self._stat_queued.add(path)
            self._stat_queue.put(path)
        return None, 0

    def counts(self) -> dict:
        """书库总数与待确认数（纯 SQL count，扫列不用逐本算）。

        书库页每次刷新都要这两个数；原来是两条 COUNT 各扫一遍全表，
        几十万本时每次刷新都要几百毫秒。合成一条、并按 5 秒缓存：
        导入/确认后最多 5 秒内更新，翻页滚动完全不再重复计数。
        """
        cached = getattr(self, "_counts_cache", None)
        now = time.monotonic()
        if cached is not None and now - cached[0] < 5.0:
            return dict(cached[1])
        with self.db.session() as s:
            # 显式指定部分索引：不指定时 SQLite 会挑 ix_books_live_updated，
            # 每数一行都回表看 needs_confirm，32k 本要 150ms。
            # ix_books_pub_title 的谓词和这里完全一致，是纯索引计数。
            try:
                published = s.execute(text(
                    "SELECT COUNT(*) FROM books INDEXED BY ix_books_pub_title "
                    "WHERE deleted_at IS NULL AND needs_confirm = 0"
                )).scalar() or 0
            except Exception:  # noqa: BLE001 - 索引还没建好就退回普通计数
                published = s.execute(text(
                    "SELECT COUNT(*) FROM books "
                    "WHERE deleted_at IS NULL AND needs_confirm = 0"
                )).scalar() or 0
            pending = s.execute(text(
                "SELECT COUNT(*) FROM books "
                "WHERE deleted_at IS NULL AND needs_confirm = 1"
            )).scalar() or 0
        result = {"total": int(published) + int(pending), "pending": int(pending),
                  "in_library": int(published)}
        self._counts_cache = (now, result)
        return dict(result)

    # ---------- 查找 ----------
    def find_existing_book(self, title: str, author: str) -> Book | None:
        with self.db.session() as s:
            if title:
                exact = (
                    s.query(Book)
                    .filter(Book.title == title, Book.deleted_at.is_(None))
                    .order_by(Book.created_at.asc())
                    .first()
                )
                if exact is not None and (not author or not exact.author or similar(exact.author, author)):
                    book = exact
                    s.expunge(book)
                    return book
            if author:
                candidates = (s.query(Book)
                              .filter(Book.author == author, Book.deleted_at.is_(None))
                              .limit(500).all())
            else:
                candidates = s.query(Book).filter(Book.deleted_at.is_(None)).limit(500).all()
            for book in candidates:
                if similar(book.title, title):
                    s.expunge(book)
                    return book
        return None

    def get_book(self, book_id: str) -> Book | None:
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is not None:
                s.expunge(book)
            return book

    # ---------- 新建 ----------
    def create_book(self, title: str, author: str, summary: str = "", completion: str = "未知",
                    title_source: str = "", author_source: str = "", needs_confirm: bool = False,
                    confirm_reason: str = "", candidates: list[dict] | None = None,
                    update_seq: int = 0, update_source: str = "") -> str:
        with self.db.session() as s:
            book = Book(
                title=title, author=author, summary=summary, completion=completion,
                title_source=title_source, author_source=author_source,
                needs_confirm=needs_confirm, confirm_reason=confirm_reason,
                update_seq=int(update_seq or 0), update_source=update_source,
            )
            s.add(book)
            s.flush()
            book_id = book.book_id
            for cand in candidates or []:
                s.add(
                    Candidate(
                        book_id=book_id,
                        field=cand.get("field", "title"),
                        value=str(cand.get("value", ""))[:2000],
                        source_kind=cand.get("source_kind", ""),
                        confidence=float(cand.get("confidence", 0)),
                    )
                )
        return book_id

    def ensure_content(self, book_id: str, kind: str = ContentKind.MAIN, title: str = "", seq: int = 0) -> str:
        with self.db.session() as s:
            content = (
                s.query(BookContent)
                .filter(BookContent.book_id == book_id, BookContent.kind == kind, BookContent.seq == seq)
                .first()
            )
            if content is None:
                content = BookContent(book_id=book_id, kind=kind, title=title[:255], seq=seq)
                s.add(content)
                s.flush()
            return content.content_id

    # ---------- 文件 ----------
    def find_file(self, content_id: str, fmt: str, sha256: str = "") -> dict | None:
        with self.db.session() as s:
            query = s.query(BookFile).filter(BookFile.content_id == content_id)
            if sha256:
                row = query.filter(BookFile.sha256 == sha256).first()
                if row is not None:
                    return self._file_dict(row)
            row = query.filter(BookFile.format == fmt).order_by(BookFile.created_at.desc()).first()
            return self._file_dict(row) if row else None

    @staticmethod
    def _file_dict(row: BookFile) -> dict:
        return {
            "file_id": row.file_id,
            "format": row.format,
            "size": row.size,
            "sha256": row.sha256,
            "chars": row.chars,
            "chapter_count": row.chapter_count,
            "first_chapter": row.first_chapter,
            "last_chapter": row.last_chapter,
            "current_name": row.current_name,
            "is_current": row.is_current,
            "update_seq": row.update_seq or 0,
        }

    def add_file(self, content_id: str, parse, ident, file_path: Path, current_name: str,
                 original_name: str, source_ref: str = "", is_current: bool = True,
                 compare_note: str = "") -> str:
        with self.db.session() as s:
            row = BookFile(
                content_id=content_id,
                format=(parse.fmt or Path(current_name).suffix.lstrip(".")).lower(),
                size=file_path.stat().st_size if Path(file_path).exists() else 0,
                sha256="",
                chars=parse.chars,
                chars_no_space=parse.chars_no_space,
                chinese_chars=parse.chinese_chars,
                chapter_count=parse.chapter_count,
                first_chapter=parse.first_chapter[:255],
                last_chapter=parse.last_chapter[:255],
                encoding=parse.encoding,
                version_tag="、".join(ident.version_tags),
                quality_flags="、".join(ident.quality_tags),
                volume_info=ident.volume_label,
                volume_index=ident.volume_index,
                update_seq=int(getattr(ident, "update_seq", 0) or 0),
                original_name=original_name[:400],
                current_name=current_name[:400],
                parse_state=parse.state,
                parse_note=(parse.error or parse.note)[:2000],
                head_sample=parse.head_sample[:2000],
                # 取尾部的「最后」2000 字：以前写的是 [:2000]，把最后 5000 字的第一段存下来了，
                # 结尾的「全书完」永远进不了库，完结判断只能靠文件名。
                tail_sample=parse.tail_sample[-2000:],
                source_ref=source_ref[:2000],
                is_current=is_current,
                compare_note=compare_note[:2000],
            )
            s.add(row)
            s.flush()
            return row.file_id

    def set_file_sha(self, file_id: str, sha256: str, size: int | None = None) -> None:
        with self.db.session() as s:
            row = s.get(BookFile, file_id)
            if row is not None:
                row.sha256 = sha256
                if size is not None:
                    row.size = size

    def add_location(self, file_id: str, kind: str, path: str, state: str = "pending",
                     size: int = 0, sha256: str = "", account_id: int | None = None, note: str = "") -> str:
        with self.db.session() as s:
            row = FileLocation(
                file_id=file_id, kind=kind, path=path, state=state, size=size,
                sha256=sha256, account_id=account_id, note=note,
            )
            s.add(row)
            s.flush()
            return row.location_id

    def find_file_by_path(self, path: str) -> dict | None:
        with self.db.session() as s:
            loc = s.query(FileLocation).filter(FileLocation.path == path).order_by(FileLocation.created_at.desc()).first()
            if loc is None:
                return None
            file_row = s.get(BookFile, loc.file_id)
            if file_row is None:
                return None
            info = self._file_dict(file_row)
            info["location_id"] = loc.location_id
            info["location_kind"] = loc.kind
            return info

    # ---------- 列表 ----------
    def _pending_stamp(self) -> tuple:
        """待确认页专用的轻指纹：只看待确认书的数量和最近更新时间。

        以前复用数据库文件 mtime，后台任务每写一次任务进度都会让 900 本的整页缓存失效；
        任务进度并不改书，没必要因此重拼整张表。
        """
        with self.db.session() as s:
            count, latest = s.execute(
                select(func.count(Book.book_id), func.max(Book.updated_at))
                .where(Book.deleted_at.is_(None), Book.needs_confirm.is_(True))
            ).one()
        return (int(count or 0), str(latest or ""))

    def _db_stamp(self) -> tuple:
        """数据库文件的修改指纹：任何写入都会改 wal，用它判断能不能直接复用上次的书库快照。"""
        stamp = []
        for suffix in ("", "-wal"):
            try:
                st = os.stat(str(self.db.db_path) + suffix)
                stamp.append((st.st_mtime_ns, st.st_size))
            except OSError:
                stamp.append((0, 0))
        return tuple(stamp)

    def _assemble(self, db_rows, archived_ids: set[str] | None = None) -> list[dict]:
        """把窄查询的行拼成界面用的 dict（不含搜索与排序）。书库页和待确认页共用。"""
        from ..constants import ArchiveState

        archived_ids = archived_ids or set()
        rows: list[dict] = []
        book_meta: dict[str, dict] = {}
        books_order: list[dict] = []
        by_file: dict[str, dict] = {}
        for row in db_rows:
            book_id = row[0]
            meta = book_meta.get(book_id)
            if meta is None:
                meta = book_meta[book_id] = {
                    "book_id": book_id,
                    "title": row[1] or "",
                    "author": row[2] or "",
                    "completion": row[3] or "",
                    "needs_archive": bool(row[4]),
                    "archive_name": row[5] or "",
                    "book_seq": int(row[6] or 0),
                    "needs_confirm": bool(row[7]),
                    "confirm_reason": row[8] or "",
                    "confirmed": bool(row[9]),
                    "updated_at": row[10],
                    "created_at": row[26] if len(row) > 26 else None,
                    "tail_signal": row[27] if len(row) > 27 else "",
                    "rating": int(row[28] or 0) if len(row) > 28 else 0,
                    "body_cleaned": bool(row[29]) if len(row) > 29 else False,
                    "rating_reason": row[31] if len(row) > 31 else "",
                    "tags": tagging.parse_json(row[23] if len(row) > 23 else ""),
                    "summary": row[24] if len(row) > 24 else "",
                    "source_ref": "",
                    "files": [],
                }
                books_order.append(meta)
            file_id = row[11]
            if not file_id:
                continue
            info = by_file.get(file_id)
            if info is None:
                info = by_file[file_id] = {
                    "is_current": bool(row[12]),
                    "format": row[13] or "",
                    "current_name": row[14] or "",
                    "original_name": row[15] or "",
                    "chars": int(row[16] or 0),
                    "chapters": int(row[17] or 0),
                    "seq": int(row[18] or 0),
                    "size": int(row[19] or 0),
                    "source_ref": row[25] if len(row) > 25 else "",
                    "locations": [],
                }
                meta["files"].append(info)
            if info.get("source_ref") and not meta.get("source_ref"):
                meta["source_ref"] = info["source_ref"]
            if row[20]:
                info["locations"].append((row[20], row[21] or "", row[22] or ""))

        for meta in books_order:
            formats: set[str] = set()
            chars, chapters = 0, 0
            cloud_state, backup_state = "-", "-"
            names: list[str] = []
            originals: list[str] = []
            size_bytes = 0
            size_known = False
            local_missing = False
            current_uploaded = None
            current_has_local = None
            has_named_cloud = False
            files = meta["files"]
            cur_seq = max([f["seq"] for f in files if f["is_current"]] or [0])
            other_seq = max([f["seq"] for f in files if not f["is_current"]] or [0])
            pending_seq = other_seq if other_seq > cur_seq else 0
            for file_row in files:
                if file_row["is_current"]:
                    formats.add((file_row["format"] or "").upper())
                    if file_row["current_name"]:
                        names.append(file_row["current_name"])
                    if file_row["original_name"]:
                        originals.append(decode_mojibake(file_row["original_name"]))
                    local_locs = [loc for loc in file_row["locations"] if loc[0] == LocationKind.LOCAL]
                    # 当前版有没有「同名且已校验」的云端副本 —— 和「上传待上传」同一套口径，
                    # 决定这一行云端列写「待上传」还是「-」
                    want_name = file_row["current_name"] or file_row["original_name"]
                    uploaded_this = bool(local_locs) and any(
                        loc[0] == LocationKind.CLOUD
                        and loc[2] == "verified"
                        and os.path.basename(str(loc[1] or "").replace("\\", "/")) == want_name
                        for loc in file_row["locations"]
                    )
                    current_uploaded = bool(current_uploaded) or uploaded_this
                    current_has_local = bool(current_has_local) or bool(local_locs)
                    if local_locs:
                        found_size = None
                        all_missing = True
                        for loc in local_locs:
                            ok, st_size = self._stat(loc[1])
                            if ok is True:
                                found_size = max(found_size or 0, st_size)
                                all_missing = False
                            elif ok is None:
                                all_missing = False   # 还没探过，不敢说缺失
                        if found_size is not None:
                            size_bytes = max(size_bytes, found_size)
                            size_known = True
                        elif all_missing:
                            local_missing = True
                            if file_row["size"]:
                                size_bytes = max(size_bytes, file_row["size"])
                                size_known = True
                        elif file_row["size"]:
                            size_bytes = max(size_bytes, file_row["size"])
                            size_known = True
                    elif file_row["size"]:
                        size_bytes = max(size_bytes, file_row["size"])
                        size_known = True
                        local_missing = True
                chars = max(chars, file_row["chars"] or 0)
                chapters = max(chapters, file_row["chapters"] or 0)
                for loc in file_row["locations"]:
                    if loc[0] == LocationKind.CLOUD:
                        cloud_state = loc[2]
                        if (loc[2] or "").strip():
                            has_named_cloud = True
                    elif loc[0] == LocationKind.BACKUP:
                        backup_state = loc[2]
            if (
                cloud_state in ("", "-")
                and current_has_local
                and current_uploaded is False
                and not has_named_cloud
            ):
                # 一条有效云端记录都没有、当前版还有本地文件：就是排队等传的那批
                cloud_state = "pending"
            if meta["needs_archive"]:
                archive_state = ArchiveState.PENDING
            elif meta["book_id"] in archived_ids:
                archive_state = ArchiveState.DONE
            else:
                archive_state = ArchiveState.NONE
            rows.append(
                {
                    "book_id": meta["book_id"],
                    "title": meta["title"],
                    "author": meta["author"],
                    "completion": meta["completion"],
                    "formats": " / ".join(sorted(formats)) or "-",
                    "files": "、".join(names[:2]) + ("…" if len(names) > 2 else ""),
                    "original": "、".join(originals[:2]) + ("…" if len(originals) > 2 else ""),
                    "original_names": originals,
                    "chars": chars,
                    "chapters": chapters,
                    "cloud": cloud_state,
                    "backup": backup_state,
                    "size": size_bytes if size_known else 0,
                    "local_missing": local_missing,
                    "archive": archive_state,
                    "archive_name": meta["archive_name"],
                    "update_seq": int(meta["book_seq"] or 0),
                    "pending_seq": int(pending_seq or 0),
                    "needs_confirm": meta["needs_confirm"],
                    "confirm_reason": decode_inline(meta["confirm_reason"] or ""),
                    "confirmed": meta["confirmed"],
                    "updated_at": meta["updated_at"],
                    "created_at": meta.get("created_at"),
                    "tail_signal": meta.get("tail_signal") or "",
                    "tags": [item["t"] for item in meta.get("tags") or []],
                    "tag_text": "、".join(item["t"] for item in meta.get("tags") or []),
                    "summary": meta.get("summary") or "",
                    "source_ref": meta.get("source_ref") or "",
                    "rating": int(meta.get("rating") or 0),
                    "body_cleaned": bool(meta.get("body_cleaned")),
                    "rating_reason": meta.get("rating_reason") or "",
                }
            )
        return rows

    def list_books(self, search: str = "", sort_key: str = "title",
                   archived_ids: set[str] | None = None, filters: dict | None = None,
                   sort_desc: bool | None = None) -> list[dict]:
        """书库列表。search 支持多关键词（空格分隔，全部命中才算）；filters 为完结/归档下拉。

        sort_desc=None 保持旧默认方向；True/False 是界面点列头后明确的方向。
        """
        from ..constants import ArchiveState

        archived_ids = archived_ids or set()
        filters = filters or {}
        cache_key = (
            search or "", sort_key, sort_desc,
            filters.get("completion") or "", filters.get("archive") or "",
            filters.get("tag") or "",
            len(archived_ids), hash(frozenset(archived_ids)),
            self._db_stamp(), self._stat_version // 500,
        )
        cached = self._list_cache.get(cache_key)
        if cached is not None:
            return list(cached)
        self._ensure_stat_worker()
        # 窄查询：只取列表要用的列。以前用 ORM 把 BookFile 整行拉出来，连带 head_sample /
        # tail_sample 这些 2000 字的大字段，7000 本就 2 秒起；换成纯列查询只要 0.1 秒左右。
        with self.db.session() as s:
            db_rows = list(s.execute(LIST_BOOKS_SQL))
        rows = self._assemble(db_rows, archived_ids)
        needles = [token for token in (search or "").lower().split() if token]
        if needles:
            rows = [
                r for r in rows
                if all(token in f"{r['title']} {r['author']} {r.get('tag_text', '')}".lower()
                       for token in needles)
            ]
        if filters:
            wanted_completion = filters.get("completion") or ""
            wanted_archive = filters.get("archive") or ""
            wanted_tag = filters.get("tag") or ""
            if wanted_completion:
                rows = [r for r in rows if (r["completion"] or "") == wanted_completion]
            if wanted_archive:
                rows = [r for r in rows if r["archive"] == wanted_archive]
            if wanted_tag == "__none__":
                rows = [r for r in rows if not r.get("tags")]
            elif wanted_tag:
                rows = [r for r in rows if wanted_tag in (r.get("tags") or [])]
        completion_order = {"已完结": 0, "未完结": 1, "未知": 2}

        if sort_key == "author":
            rows.sort(key=lambda r: (pinyin_key(r["author"]), pinyin_key(r["title"])),
                      reverse=bool(sort_desc))
        elif sort_key == "completion":
            rows.sort(key=lambda r: (completion_order.get(r["completion"] or "", 3),
                                     pinyin_key(r["title"])), reverse=bool(sort_desc))
        elif sort_key in ("chars", "chapters", "size"):
            field = {"chars": "chars", "chapters": "chapters", "size": "size"}[sort_key]
            descending = True if sort_desc is None else bool(sort_desc)
            rows.sort(key=lambda r: ((-(r[field] or 0) if descending else (r[field] or 0)),
                                     pinyin_key(r["title"])))
        elif sort_key == "updated":
            descending = True if sort_desc is None else bool(sort_desc)
            rows.sort(key=lambda r: (r["updated_at"] or ""), reverse=descending)
        elif sort_key == "cloud":
            rows.sort(key=lambda r: (r["cloud"], pinyin_key(r["title"])), reverse=bool(sort_desc))
        elif sort_key == "archive":
            rows.sort(key=lambda r: (r["archive"], pinyin_key(r["title"])), reverse=bool(sort_desc))
        elif sort_key == "seq":
            descending = True if sort_desc is None else bool(sort_desc)
            if descending:
                rows.sort(key=lambda r: (-(r.get("pending_seq") or r.get("update_seq") or 0),
                                         pinyin_key(r["title"])))
            else:
                rows.sort(key=lambda r: ((r.get("pending_seq") or r.get("update_seq") or 0),
                                         pinyin_key(r["title"])))
        else:
            rows.sort(key=lambda r: (pinyin_key(r["title"]), pinyin_key(r["author"])),
                      reverse=bool(sort_desc))
        if len(self._list_cache) > 6:
            self._list_cache.clear()
        self._list_cache[cache_key] = tuple(rows)
        return rows

    # ---------- 百万级书库：只查一页 ----------
    @staticmethod
    def _like_token(token: str) -> str:
        return "%" + token.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

    def sync_archive_marks(self, archived_ids: set[str]) -> None:
        """把 7z 归档索引镜像进 SQL 表，分页筛选/排序才能走 EXISTS。

        归档索引本身是 JSON；用 Python set 去过滤百万行既慢又占内存。这里整表重写，
        只在索引集合真的变了时才动数据库。
        """
        stamp = (len(archived_ids), hash(frozenset(archived_ids)))
        if stamp == self._archive_mark_stamp:
            return
        with self.db.session() as s:
            s.execute(ArchiveMark.__table__.delete())
            if archived_ids:
                s.execute(
                    ArchiveMark.__table__.insert(),
                    [{"book_id": book_id} for book_id in archived_ids if book_id],
                )
        self._archive_mark_stamp = stamp

    # 云端/备份筛选的临时表名。按 (book_id, state) 建主键，一行=一次位置记录。
    _LOC_TEMP = {LocationKind.CLOUD: "loc_cloud_state", LocationKind.BACKUP: "loc_backup_state"}
    _PENDING_TEMP = "loc_cloud_pending"

    def _build_location_cache(self, s, kind: str) -> str:
        """把某类位置（云/备份）的 book_id → state 一次性落进临时表。

        以前筛选写成「每本书都跑一遍 EXISTS」，SQLite 会把 file_locations 放在外层：
        30,923 本书 × 22,706 条云记录 ≈ 7 亿次比对，界面直接「未响应」。
        现在先跑一次集合，再按主键 EXISTS，30k 行只要 0.2 秒左右。
        """
        name = self._LOC_TEMP[kind]
        s.execute(text(f"DROP TABLE IF EXISTS temp.{name}"))
        s.execute(
            text(
                f"CREATE TEMP TABLE {name} ("
                "book_id TEXT NOT NULL, state TEXT NOT NULL, PRIMARY KEY (book_id, state))"
            )
        )
        s.execute(
            text(
                f"INSERT OR IGNORE INTO temp.{name}(book_id, state) "
                "SELECT DISTINCT c.book_id, l.state FROM book_contents c "
                "JOIN book_files f ON f.content_id = c.content_id "
                "JOIN file_locations l ON l.file_id = f.file_id "
                "WHERE l.kind = :kind AND l.state IS NOT NULL AND l.state <> ''"
            ),
            {"kind": kind},
        )
        return name

    def _build_pending_cache(self, s, state_table: str | None = None) -> str:
        """「待上传」筛选的临时表。

        以前这里重写了一遍和 upload.pending_files() 几乎相同的重查询（还带路径后缀
        比较），一次要 3.6 秒。现在直接复用那份待上传清单（本身按库指纹缓存），
        只把 book_id 灌进临时表，通常在 0.3 秒内，且和底栏「待上传」数字严格一致。
        """
        name = self._PENDING_TEMP
        s.execute(text(f"DROP TABLE IF EXISTS temp.{name}"))
        s.execute(text(f"CREATE TEMP TABLE {name} (book_id TEXT PRIMARY KEY)"))
        try:
            upload = getattr(self, "upload", None)
            items = upload.pending_files() if upload is not None else []
        except Exception:  # noqa: BLE001
            items = []
        book_ids = {item.get("book_id") for item in items if item.get("book_id")}
        if book_ids:
            s.execute(
                text(f"INSERT OR IGNORE INTO temp.{name}(book_id) VALUES (:book_id)"),
                [{"book_id": book_id} for book_id in book_ids],
            )
        return name

    def _prepare_location_cache(self, s, filters: dict | None, sort_key: str = "") -> dict:
        """只给真正用到「云端/备份」的筛选和排序建临时表，其他刷新不多花时间。"""
        filters = filters or {}
        columns = filters.get("columns") or {}
        tables: dict[str, str] = {}
        for kind in (LocationKind.CLOUD, LocationKind.BACKUP):
            spec = columns.get(kind)
            values = [str(v) for v in ((spec or {}).get("values") or [])]
            # 只选了「待上传(pending)」时不需要再建云端状态表，它由 pending 清单代替
            only_pending = bool(values) and set(values) == {"pending"} and kind == LocationKind.CLOUD
            used_filter = bool(spec and spec.get("op") == "in" and values) and not only_pending
            used_sort = sort_key == kind
            if used_filter or used_sort:
                tables[kind] = self._build_location_cache(s, kind)
        if "pending" in [str(v) for v in (((columns.get(LocationKind.CLOUD) or {}).get("values")) or [])]:
            tables["cloud_pending"] = self._build_pending_cache(
                s, tables.get(LocationKind.CLOUD)
            )
        return tables

    def _book_search_ready(self) -> bool:
        """FTS trigram 搜索表可用吗（老库/未迁移时退回 LIKE 全表扫）。"""
        cached = getattr(self, "_fts_ready", None)
        if cached is not None:
            return cached
        ready = False
        try:
            with self.db.session() as s:
                ready = bool(s.execute(text(
                    "SELECT 1 FROM sqlite_master WHERE name = 'book_search'"
                )).first())
        except Exception:  # noqa: BLE001
            ready = False
        self._fts_ready = ready
        return ready

    def _page_where(self, search: str, filters: dict | None,
                    loc_tables: dict | None = None) -> tuple[str, dict]:
        """书库分页的 WHERE。只碰 books 表，COUNT 和取 ID 两处共用同一套条件。"""
        filters = filters or {}
        clauses = ["b.deleted_at IS NULL", "b.needs_confirm = 0"]
        params: dict = {}
        tokens = [token for token in (search or "").lower().split() if token]
        fts = self._book_search_ready() if tokens else False
        for index, token in enumerate(tokens):
            key = f"q{index}"
            if fts:
                # trigram 索引直接把 LIKE '%词%' 推进虚拟表，几十万本也是毫秒级；
                # 这里不能带 ESCAPE（带了 SQLite 就不下推，退回整表扫），
                # 用户真输了 % / _ 就当通配符，不影响书名搜索的日常用法。
                clauses.append(
                    f"b.rowid IN (SELECT rowid FROM book_search WHERE body LIKE :{key})"
                )
                params[key] = "%" + token + "%"
            else:
                clauses.append(
                    f"LOWER(b.title || ' ' || b.author || ' ' || b.tags) LIKE :{key} ESCAPE '\\'"
                )
                params[key] = self._like_token(token)
        wanted_completion = filters.get("completion") or ""
        if wanted_completion:
            clauses.append("b.completion = :completion")
            params["completion"] = wanted_completion
        wanted_archive = filters.get("archive") or ""
        if wanted_archive == "待归档":
            clauses.append("b.needs_archive = 1")
        elif wanted_archive == "已归档":
            clauses.append(_ARCHIVED_SQL)
        elif wanted_archive == "未归档":
            clauses.append("b.needs_archive = 0")
            clauses.append("NOT " + _ARCHIVED_SQL)
        wanted_tag = filters.get("tag") or ""
        if wanted_tag == "__none__":
            clauses.append("(b.tags IS NULL OR b.tags = '' OR b.tags = '[]')")
        elif wanted_tag:
            clauses.append("b.tags LIKE :tag ESCAPE '\\'")
            params["tag"] = "%" + wanted_tag.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

        # 表头逐列筛选。UI 传 {"title": {...}, "chars": {...}}，这里翻译成 SQL。
        columns = filters.get("columns") or {}
        stat_expr = {
            "chars": "b.stat_chars",
            "chapters": "b.stat_chapters",
            "size": "b.stat_size",
        }
        for seq, (key, spec) in enumerate(columns.items()):
            if not isinstance(spec, dict):
                continue
            op = spec.get("op")
            p = f"cf{seq}"
            if key in ("title", "author", "tag") and op in (
                "contains", "equals", "not_contains"
            ):
                value = str(spec.get("value") or "")
                if not value:
                    continue
                field = "b.title" if key == "title" else ("b.author" if key == "author" else "b.tags")
                expr = f"LOWER(COALESCE({field}, ''))"
                if op == "equals":
                    clauses.append(f"{expr} = :{p}")
                    params[p] = value.lower()
                else:
                    clauses.append(
                        f"{expr} {'NOT LIKE' if op == 'not_contains' else 'LIKE'} "
                        f":{p} ESCAPE '\\'"
                    )
                    params[p] = self._like_token(value.lower())
            elif key == "tag" and op == "none":
                clauses.append("(b.tags IS NULL OR b.tags = '' OR b.tags = '[]')")
            elif key == "format" and op in ("contains", "equals", "not_contains"):
                value = str(spec.get("value") or "")
                if not value:
                    continue
                match = "=" if op == "equals" else "LIKE"
                sub = (
                    "SELECT 1 FROM book_contents c JOIN book_files f "
                    "ON f.content_id = c.content_id "
                    "WHERE c.book_id = b.book_id AND f.is_current = 1 "
                    "AND LOWER(COALESCE(f.format, '')) "
                    f"{match} :{p} ESCAPE '\\'"
                )
                if op == "not_contains":
                    clauses.append(f"NOT EXISTS ({sub})")
                    params[p] = self._like_token(value.lower())
                else:
                    clauses.append(f"EXISTS ({sub})")
                    params[p] = value.lower() if op == "equals" else self._like_token(value.lower())
            elif key == "completion" and op == "in":
                values = [str(v) for v in (spec.get("values") or []) if v]
                if values:
                    marks = []
                    for i, value in enumerate(values):
                        mark = f"{p}_{i}"
                        marks.append(f":{mark}")
                        params[mark] = value
                    clauses.append(f"b.completion IN ({', '.join(marks)})")
            elif key == "rating" and op == "in":
                values = [int(v) for v in (spec.get("values") or []) if str(v).isdigit()]
                if values:
                    marks = []
                    for i, value in enumerate(values):
                        mark = f"{p}_{i}"
                        marks.append(f":{mark}")
                        params[mark] = value
                    clauses.append(f"b.rating IN ({', '.join(marks)})")
            elif key == "cleaned" and op == "in":
                values = [str(v) for v in (spec.get("values") or []) if v]
                if "cleaned" in values:
                    clauses.append("b.body_cleaned = 1")
                if "unclean" in values:
                    clauses.append("COALESCE(b.body_cleaned, 0) = 0")
            elif key == "seq" and op == "range":
                low, high = spec.get("min"), spec.get("max")
                if low is not None:
                    clauses.append(f"COALESCE(b.update_seq, 0) >= :{p}_min")
                    params[f"{p}_min"] = int(low)
                if high is not None:
                    clauses.append(f"COALESCE(b.update_seq, 0) <= :{p}_max")
                    params[f"{p}_max"] = int(high)
            elif key == "created_at" and op == "range":
                # 时间戳是 'YYYY-MM-DD HH:MM:SS.ffffff' 文本，字典序与时间序一致；
                # 上限用次日 00:00:00 排他，避免漏掉当天 23:59:59.xxx 的微秒。
                low = str(spec.get("min") or "").strip()
                high = str(spec.get("max") or "").strip()
                if low:
                    clauses.append(f"b.created_at >= :{p}_min")
                    params[f"{p}_min"] = f"{low} 00:00:00"
                if high:
                    try:
                        nxt = (_date.fromisoformat(high) + _timedelta(days=1)).isoformat()
                    except ValueError:
                        nxt = high
                    clauses.append(f"b.created_at < :{p}_max")
                    params[f"{p}_max"] = f"{nxt} 00:00:00"
            elif key in stat_expr and op == "range":
                low, high = spec.get("min"), spec.get("max")
                if low is not None:
                    clauses.append(f"COALESCE({stat_expr[key]}, 0) >= :{p}_min")
                    params[f"{p}_min"] = int(low)
                if high is not None:
                    clauses.append(f"COALESCE({stat_expr[key]}, 0) <= :{p}_max")
                    params[f"{p}_max"] = int(high)
            elif key == "archive" and op == "in":
                values = [str(v) for v in (spec.get("values") or []) if v]
                parts = []
                if "待归档" in values:
                    parts.append("b.needs_archive = 1")
                if "已归档" in values:
                    parts.append(_ARCHIVED_SQL)
                if "未归档" in values:
                    parts.append(
                        "b.needs_archive = 0 AND NOT " + _ARCHIVED_SQL
                    )
                if parts:
                    clauses.append("(" + " OR ".join(parts) + ")")
            elif key in ("cloud", "backup") and op == "in":
                values = [str(v) for v in (spec.get("values") or []) if v]
                if not values:
                    continue
                table = (loc_tables or {}).get(key)
                pending_table = (loc_tables or {}).get("cloud_pending")
                bad_states_all = {"failed", "cleanup_ready", "stale", "trashed"}
                want_verified = "verified" in values
                want_empty = "empty" in values
                want_bad = "bad" in values
                raw = [v for v in values if v not in ("verified", "empty", "bad", "-")]
                bad_states = sorted((set(raw) | (bad_states_all if want_bad else set())) & bad_states_all)
                other_states = sorted(set(raw) - bad_states_all)
                if not table:
                    # 没有状态表时，云端「未到位/待上传」兜底走待上传清单
                    if key == "cloud" and ("pending" in raw or want_empty) and pending_table:
                        clauses.append(
                            f"EXISTS (SELECT 1 FROM temp.{pending_table} t WHERE t.book_id = b.book_id)"
                        )
                    continue
                parts = []
                if want_verified:
                    parts.append(
                        f"EXISTS (SELECT 1 FROM temp.{table} t WHERE t.book_id = b.book_id AND t.state = 'verified')"
                    )
                if "-" in values:
                    parts.append(
                        f"NOT EXISTS (SELECT 1 FROM temp.{table} t WHERE t.book_id = b.book_id)"
                    )
                if bad_states:
                    marks = []
                    for i, state in enumerate(bad_states):
                        mark = f"{p}_b{i}"
                        marks.append(f":{mark}")
                        params[mark] = state
                    parts.append(
                        f"EXISTS (SELECT 1 FROM temp.{table} t WHERE t.book_id = b.book_id "
                        f"AND t.state IN ({', '.join(marks)}))"
                    )
                if other_states:
                    marks = []
                    for i, state in enumerate(other_states):
                        mark = f"{p}_o{i}"
                        marks.append(f":{mark}")
                        params[mark] = state
                    parts.append(
                        f"EXISTS (SELECT 1 FROM temp.{table} t WHERE t.book_id = b.book_id "
                        f"AND t.state IN ({', '.join(marks)}))"
                    )
                if want_empty:
                    # 未到位：不存在已校验记录
                    parts.append(
                        f"NOT EXISTS (SELECT 1 FROM temp.{table} t WHERE t.book_id = b.book_id AND t.state = 'verified')"
                    )
                if parts:
                    clauses.append("(" + " OR ".join(parts) + ")")
        return " AND ".join(clauses), params

    def _page_order(self, sort_key: str, sort_desc: bool,
                    loc_tables: dict | None = None) -> list[str]:
        """排序表达式（逐项加方向，不能只给最后一个加）。派生列用相关子查询。"""
        cloud_table = (loc_tables or {}).get(LocationKind.CLOUD)
        if cloud_table:
            # 用临时表按主键取，别在 ORDER BY 里再跑一遍全库相关子查询
            cloud_sql = (
                f"(SELECT MAX(t.state) FROM temp.{cloud_table} t WHERE t.book_id = b.book_id)"
            )
        else:
            cloud_sql = (
                "(SELECT MAX(CASE WHEN l.kind = 'cloud' THEN l.state END) "
                " FROM book_contents c JOIN book_files f ON f.content_id = c.content_id "
                " LEFT JOIN file_locations l ON l.file_id = f.file_id "
                " WHERE c.book_id = b.book_id)"
            )
        stat_sql = {
            "chars": "b.stat_chars",
            "chapters": "b.stat_chapters",
            "size": "b.stat_size",
        }
        archive_sql = (
            "CASE WHEN b.needs_archive = 1 THEN 1 "
            f"WHEN {_ARCHIVED_SQL} THEN 2 "
            "ELSE 0 END"
        )
        title = "b.sort_title"
        author = "b.sort_author"
        if sort_key == "author":
            return [author, title]
        if sort_key == "completion":
            return [
                "CASE b.completion WHEN '已完结' THEN 0 WHEN '未完结' THEN 1 ELSE 2 END",
                title,
            ]
        if sort_key in stat_sql:
            return [stat_sql[sort_key]]
        if sort_key == "seq":
            return ["COALESCE(b.update_seq,0)"]
        if sort_key == "archive":
            return [archive_sql]
        if sort_key == "rating":
            return ["b.rating"]
        if sort_key == "cloud":
            return [cloud_sql]
        if sort_key == "updated":
            return ["COALESCE(b.updated_at,'')"]
        if sort_key == "created_at":
            return ["COALESCE(b.created_at,'')"]
        return [title, author]

    def list_books_page(self, search: str = "", sort_key: str = "title",
                        filters: dict | None = None, sort_desc: bool = False,
                        offset: int = 0, limit: int = 200,
                        archived_ids: set[str] | None = None,
                        known_total: int | None = None) -> tuple[int, list[dict]]:
        """只取一页，返回 (筛选后的总数, 这一页的行)。"""
        offset = max(0, int(offset))
        limit = max(1, min(1000, int(limit)))
        filters = filters or {}
        if archived_ids is not None and (
            (filters.get("archive") in ("已归档", "未归档")) or sort_key == "archive"
            or "archive" in (filters.get("columns") or {})
        ):
            self.sync_archive_marks(archived_ids)
        with self.db.session() as s:
            loc_tables = self._prepare_location_cache(s, filters, sort_key)
            where, params = self._page_where(search, filters, loc_tables)
            if known_total is None:
                total = int(s.execute(
                    text(f"SELECT COUNT(*) FROM books b WHERE {where}"), params
                ).scalar() or 0)
            else:
                total = max(0, int(known_total))
            if offset >= total:
                return total, []
            order = self._page_order(sort_key, bool(sort_desc), loc_tables)
            # 按字数/章数/大小排序：统计值已经存在 books 上（文件增删改由触发器维护），
            # 直接走部分索引，几十万本也不用每次聚会 book_files。
            direction = "DESC" if sort_desc else "ASC"
            order_sql = ", ".join(f"{expr} {direction}" for expr in order)
            # 同值时按 book_id 继续排：方向跟主排序一致，索引可以整体正/反向扫描；
            # 写死 ASC 会让 SQLite 为第二排序键再建临时 B 树，深翻页多花一倍时间。
            id_rows = s.execute(
                text(
                    f"SELECT b.book_id FROM books b WHERE {where} "
                    f"ORDER BY {order_sql}, b.book_id {direction} LIMIT :limit OFFSET :offset"
                ),
                {**params, "limit": limit, "offset": offset},
            ).all()
        ids = [row[0] for row in id_rows]
        rows = self.books_by_ids(ids, archived_ids)
        by_id = {row["book_id"]: row for row in rows}
        return total, [by_id[book_id] for book_id in ids if book_id in by_id]

    def list_book_ids(self, search: str = "", filters: dict | None = None,
                      archived_ids: set[str] | None = None) -> list[str]:
        """当前筛选结果的全部 book_id；只给「全选筛选结果」用，不拼显示行。"""
        filters = filters or {}
        if archived_ids is not None and (
            filters.get("archive") in ("已归档", "未归档")
            or "archive" in (filters.get("columns") or {})
        ):
            self.sync_archive_marks(archived_ids)
        with self.db.session() as s:
            loc_tables = self._prepare_location_cache(s, filters)
            where, params = self._page_where(search, filters, loc_tables)
            rows = s.execute(
                text(
                    f"SELECT b.book_id FROM books b WHERE {where} "
                    "ORDER BY b.sort_title, b.book_id"
                ),
                params,
            ).all()
        return [row[0] for row in rows]

    def books_by_ids(self, book_ids: list[str], archived_ids: set[str] | None = None) -> list[dict]:
        """按 book_id 取完整列表行；分块避免 SQLite 变量数上限。"""
        wanted = [book_id for book_id in dict.fromkeys(book_ids) if book_id]
        if not wanted:
            return []
        result: list[dict] = []
        chunk_size = 500
        for start in range(0, len(wanted), chunk_size):
            chunk = wanted[start:start + chunk_size]
            placeholders = ",".join(f":id{i}" for i in range(len(chunk)))
            sql = LIST_BOOKS_SQL.text.replace(
                "WHERE b.deleted_at IS NULL",
                f"WHERE b.deleted_at IS NULL AND b.book_id IN ({placeholders})",
            )
            with self.db.session() as s:
                db_rows = list(s.execute(text(sql), {f"id{i}": book_id for i, book_id in enumerate(chunk)}))
            result.extend(self._assemble(db_rows, archived_ids))
        return result

    def pending_books(self, fresh: bool = False) -> list[dict]:
        """只查 needs_confirm 的书。

        以前是先把 7000+ 本全拼一遍再筛，待确认页每次刷新都白跑一两秒；
        现在直接带 needs_confirm 条件查，只拼那几百本。
        fresh=True 时强制丢掉缓存（导入核对窗打开前要用数据库里的最新书名/作者）。
        """
        if fresh:
            self._pending_cache.clear()
        stamp = (self._pending_stamp(), self._stat_version // 2000)
        cached = self._pending_cache.get(stamp)
        if cached is not None:
            return list(cached)
        self._ensure_stat_worker()
        with self.db.session() as s:
            db_rows = list(s.execute(LIST_PENDING_SQL))
        # 排序交给 SQL 的 sort_title/sort_author（导入时已算好拼音键）：
        # 以前这里对 300 本逐条算 pinyin_key，首次打开要多花 0.3–0.4 秒。
        rows = self._assemble(db_rows)
        if len(self._pending_cache) > 3:
            self._pending_cache.clear()
        self._pending_cache[stamp] = tuple(rows)
        return rows

    def book_detail(self, book_id: str) -> dict | None:
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                return None
            contents = []
            for content in book.contents:
                files = []
                for file_row in content.files:
                    files.append(
                        {
                            "file_id": file_row.file_id,
                            "format": file_row.format,
                            "size": file_row.size,
                            "chars": file_row.chars,
                            "chapter_count": file_row.chapter_count,
                            "first_chapter": file_row.first_chapter,
                            "last_chapter": file_row.last_chapter,
                            "current_name": file_row.current_name,
                            "original_name": file_row.original_name,
                            "parse_state": file_row.parse_state,
                            "parse_note": file_row.parse_note,
                            "is_current": file_row.is_current,
                            "compare_note": file_row.compare_note,
                            "created_at": file_row.created_at,
                            "locations": [
                                {"kind": loc.kind, "path": loc.path, "state": loc.state,
                                 "size": loc.size, "retain_until": loc.retain_until,
                                 "note": loc.note}
                                for loc in file_row.locations
                            ],
                        }
                    )
                contents.append({"content_id": content.content_id, "kind": content.kind,
                                 "title": content.title, "files": files})
            candidates = [
                {"field": c.field, "value": c.value, "source_kind": c.source_kind,
                 "confidence": c.confidence, "confirmed": c.confirmed}
                for c in s.query(Candidate).filter(Candidate.book_id == book_id).all()
            ]
            return {
                "book_id": book.book_id,
                "title": book.title,
                "author": book.author,
                "summary": book.summary,
                "tags": [item["t"] for item in tagging.parse_json(book.tags)],
                "completion": book.completion,
                "title_source": book.title_source,
                "author_source": book.author_source,
                "needs_confirm": book.needs_confirm,
                "confirm_reason": book.confirm_reason,
                "confirmed": book.confirmed,
                "note": book.note,
                "created_at": book.created_at,
                "contents": contents,
                "candidates": candidates,
            }

    # ---------- 人工确认 ----------
    def confirm_book(self, book_id: str, title: str | None = None, author: str | None = None,
                     completion: str | None = None, note: str | None = None) -> bool:
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                return False
            if title is not None and title.strip():
                book.title = title.strip()[:255]
                book.title_source = "人工确认"
            if author is not None:
                book.author = clean_author(author)[:255]
                book.author_source = "人工确认"
            if completion:
                book.completion = completion
            if note is not None:
                book.note = note
            # 一条待确认原因可能同时包含作者缺失和版本冲突。人工只改了书名/作者/
            # 完结状态，版本差异、疑似重复、疑似番外并没有做选择，必须继续留在
            # 待确认中心，否则会带着错误版本直接进书库。
            # 「识别结果已齐，等你确认入库」只是就绪占位、不是毛病，确认后直接放行。
            stays = [
                reason for reason in split_reasons(book.confirm_reason or "")
                if category_of(reason) not in CONFIRM_CLEARED_CATEGORIES
                and not REASON_READY_RE.search(reason)
            ]
            book.confirmed = True
            book.needs_confirm = bool(stays)
            book.confirm_reason = "；".join(stays)[:255]
            self._pending_cache.clear()
            return not stays

    def is_needs_confirm(self, book_id: str) -> bool:
        with self.db.session() as s:
            book = s.get(Book, book_id)
            # 回收站里的书不再阻塞任务
            return bool(book and book.needs_confirm and book.deleted_at is None)

    def pending_book_ids(self) -> set[str]:
        """还在待确认里的书 id（一次查完，批量确认后判断任务能不能放行用）。"""
        with self.db.session() as s:
            rows = s.query(Book.book_id).filter(
                Book.needs_confirm == True, Book.deleted_at.is_(None)  # noqa: E712
            ).all()
            return {r[0] for r in rows}

    # ---------- 只剩一版的「版本差异」 ----------
    def stale_version_books(self) -> list[dict]:
        """原因是版本差异、实际却只剩一个文件的待确认书。

        这类书没有第二版可比，版本对比表也放不进去（要 ≥2 个文件），
        于是永远留在待确认里，把待整理的总数撑得很高。原因应视为失效。
        """
        out: list[dict] = []
        sql = text(
            """
            SELECT b.book_id, b.title, b.confirm_reason,
                   (SELECT COUNT(*) FROM book_contents c
                      JOIN book_files f ON f.content_id = c.content_id
                     WHERE c.book_id = b.book_id) AS file_n
              FROM books b
             WHERE b.needs_confirm = 1 AND b.deleted_at IS NULL
            """
        )
        with self.db.session() as s:
            # 以前逐本懒加载 contents→files，300 本要 0.3–0.7 秒；
            # 现在一条 SQL 带文件数，只对「版本差异」原因做字符串判断。
            rows = s.execute(sql).all()
        for row in rows:
            reasons = split_reasons(row.confirm_reason or "")
            if not any(category_of(r) == CATEGORY_VERSION for r in reasons):
                continue
            file_n = int(row.file_n or 0)
            if file_n >= 2:
                continue
            out.append({
                "book_id": row.book_id,
                "title": row.title or "",
                "reason": row.confirm_reason or "",
                "files": file_n,
            })
        return out

    def clear_version_reasons(self, book_id: str) -> dict:
        """删掉这本书原因里的「版本差异」类条目；没别的原因就放它出待确认。

        别的类（作者缺失、疑似重复…）一律保留，仍然留在待确认。
        """
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                return {"book_id": book_id, "cleared": False, "stays": []}
            stays = split_reasons(drop_category(book.confirm_reason or "", CATEGORY_VERSION))
            book.confirm_reason = "；".join(stays)[:255]
            book.confirmed = True
            book.needs_confirm = bool(stays)
            self._pending_cache.clear()
            return {"book_id": book_id, "cleared": not stays, "stays": stays}

    # ---------- 人工认定「这是两本不同的书」 ----------
    def record_distinct_pair(self, book_a: str, book_b: str, note: str = "") -> None:
        """记一笔「这两本已人工确认不是同一本」，查重时不再把它们凑成一组。"""
        from sqlalchemy.exc import OperationalError

        from ..db.models import BookDistinctPair

        if not book_a or not book_b or book_a == book_b:
            return
        first, second = sorted((book_a, book_b))
        for attempt in (1, 2):
            try:
                with self.db.session() as s:
                    exists = s.query(BookDistinctPair).filter(
                        BookDistinctPair.book_a == first, BookDistinctPair.book_b == second
                    ).first()
                    if exists is not None:
                        return
                    s.add(BookDistinctPair(book_a=first, book_b=second,
                                           note=(note or "")[:255]))
                return
            except OperationalError:
                # 老库还没建这张表：先补建再写一次
                if attempt == 2:
                    raise
                self.db.create_all()

    def record_distinct_group(self, book_ids: list[str], note: str = "") -> int:
        """把一组「同名但确实是不同的书」两两记成已确认不同，返回新增对数。"""
        ids = [book_id for book_id in dict.fromkeys(book_ids) if book_id]
        if len(ids) < 2:
            return 0
        before = len(self.distinct_pairs())
        for index, left in enumerate(ids):
            for right in ids[index + 1:]:
                self.record_distinct_pair(left, right, note)
        return max(0, len(self.distinct_pairs()) - before)

    def confirm_distinct(self, book_ids: list[str],
                         note: str = "人工确认：同名但是不同的书") -> dict:
        """把一组同名书一次认定成「不同的书」：记不同书对、清掉查重原因、放回书库。

        只擦「疑似重复」这一类原因；作者缺失、版本差异等别的毛病照旧留着。
        调用方拿到 released 后还要跑 finalize_files 归位改名。
        """
        from ..core.logs import audit

        ids = [book_id for book_id in dict.fromkeys(book_ids) if book_id]
        result: dict = {"released": [], "blocked": [], "pairs": 0, "books": []}
        if not ids:
            return result

        # 按书名主体再分一次组：只把同一主体的书记成「不同书」，
        # 用户跨组多选时不会把真正无关的两本配成一对。
        with self.db.session() as s:
            rows = s.query(Book.book_id, Book.title).filter(Book.book_id.in_(ids)).all()
        titles = {row[0]: (row[1] or "") for row in rows}
        buckets: dict[str, list[str]] = {}
        for book_id in ids:
            title = titles.get(book_id, "")
            core = book_title_core(title) or normalize(title)
            if core:
                buckets.setdefault(core, []).append(book_id)
        for group_ids in buckets.values():
            if len(group_ids) >= 2:
                result["pairs"] += self.record_distinct_group(group_ids, note)

        with self.db.session() as s:
            for book_id in ids:
                book = s.get(Book, book_id)
                if book is None or book.deleted_at is not None:
                    continue
                stays = split_reasons(drop_category(book.confirm_reason or "", CATEGORY_SAME))
                book.confirm_reason = "；".join(stays)[:255]
                book.confirmed = True
                book.needs_confirm = bool(stays)
                result["books"].append(book_id)
                if stays:
                    result["blocked"].append(book_id)
                else:
                    result["released"].append(book_id)
        self._pending_cache.clear()
        audit(self.db, "library", "confirm_distinct",
              f"确认不同书：{len(result['released'])} 本放行、"
              f"{len(result['blocked'])} 本还有别的原因",
              detail=f"新增不同书记录 {result['pairs']} 对")
        return result

    def distinct_pairs(self) -> set[frozenset[str]]:
        """全部「已确认不同」的书对。查重分组时把这些边去掉。"""
        from sqlalchemy.exc import OperationalError

        from ..db.models import BookDistinctPair

        try:
            with self.db.session() as s:
                rows = s.query(BookDistinctPair.book_a, BookDistinctPair.book_b).all()
        except OperationalError:
            return set()      # 老库还没这张表，等于没有免查重记录
        return {frozenset((a, b)) for a, b in rows}

    @staticmethod
    def split_known_distinct(items: list, pairs: set[frozenset[str]], keep_single: bool = False) -> list[list]:
        """把画出「已确认不同」的书从同一组里分出去，返回还能放在一起的组。

        A、B 手动拆过（已记成两本不同），之后新来一本 C 跟两本都撞名：
        不能把 A、B 又凑回一组，也不该让 C 同时挂两边，所以按出现顺序归到第一个
        不冲突的组——结果是 {A, C} 加 B 单独一个（单独的不再提示）。
        """
        def book_id_of(item) -> str:
            value = getattr(item, "book_id", None)
            if value:
                return value
            try:
                return item["book_id"]
            except (TypeError, KeyError):
                return ""

        groups: list[list] = []
        for item in items:
            bid = book_id_of(item)
            if not bid:
                continue
            placed = False
            for group in groups:
                if all(frozenset((bid, book_id_of(member))) not in pairs for member in group):
                    group.append(item)
                    placed = True
                    break
            if not placed:
                groups.append([item])
        if keep_single:
            return groups
        return [group for group in groups if len(group) >= 2]

    def scan_same_books(self) -> list[dict]:
        """扫全库书名主体相同的书，给人工核对；只提示，不自动合并、不删除。

        主体 = 去掉书名里的括号说明（(双性)、[BDSM]、【总攻】）后归一化。
        同名书可能是同一本的不同版本/重复导入，也可能只是撞名，所以只做分组。
        """
        q = text(
            """
            SELECT b.book_id, b.title, b.author, b.completion,
                   f.chars, f.chapter_count, f.size, f.format, f.current_name, l.path
            FROM books b
            LEFT JOIN book_contents c ON c.book_id = b.book_id
            LEFT JOIN book_files f ON f.content_id = c.content_id AND f.is_current = 1
            LEFT JOIN file_locations l ON l.file_id = f.file_id AND l.kind = 'local'
            WHERE b.deleted_at IS NULL AND COALESCE(b.needs_confirm, 0) = 0
            """
        )
        with self.db.session() as s:
            rows = list(s.execute(q))
        books: dict[str, dict] = {}
        for row in rows:
            book_id = row[0]
            info = books.get(book_id)
            if info is None:
                info = books[book_id] = {
                    "book_id": book_id, "title": row[1] or "", "author": row[2] or "",
                    "completion": row[3] or "", "chars": 0, "chapters": 0,
                    "size": 0, "format": row[7] or "", "name": row[8] or "", "path": row[9] or "",
                }
            info["chars"] = max(info["chars"], int(row[4] or 0))
            info["chapters"] = max(info["chapters"], int(row[5] or 0))
            info["size"] = max(info["size"], int(row[6] or 0))
            if row[9] and not info["path"]:
                info["path"] = row[9]

        groups: dict[str, list[dict]] = {}
        for info in books.values():
            title = info["title"] or ""
            core = book_title_core(info["title"])
            if not core or len(core) < 2:
                continue
            groups.setdefault(core, []).append(info)

        result = []
        pairs = self.distinct_pairs()
        for core, grouped in groups.items():
            # 手动拆过的两本会被记成「已确认不同」，这里先切掉，免得下次扫描又冒出来
            for items in self.split_known_distinct(grouped, pairs):
                if len(items) < 2:
                    continue
                exact = len({normalize(i["title"]) for i in items}) == 1
                authors = {normalize(i["author"]) for i in items if i["author"]}
                same_author = len(authors) <= 1
                # 原文不同、归一后相同，且其中有繁体字：这就是繁简两版，单独说清楚
                script_diff = exact and len({i["title"] for i in items}) > 1 and any(
                    to_simplified(i["title"]) != i["title"] for i in items
                )
                if script_diff and same_author:
                    reason = "书名繁简体不同（同一本的两种写法），作者相同/未填"
                elif script_diff:
                    reason = "书名繁简体不同（同一本的两种写法），作者不同"
                elif exact and same_author:
                    reason = "书名完全相同，作者相同/未填"
                elif exact:
                    reason = "书名完全相同，作者不同"
                elif same_author:
                    reason = "书名主体相同（括号/标签不同），作者相同/未填"
                else:
                    reason = "书名主体相同（括号/标签不同），作者不同"
                items.sort(key=lambda i: (-i["chars"], pinyin_key(i["title"]), pinyin_key(i["author"])))
                result.append({
                    "key": core,
                    "title": items[0]["title"],
                    "reason": reason,
                    "books": items,
                    "max_chars": max(i["chars"] for i in items),
                    "same_author": same_author,
                })
        result.sort(key=lambda g: (0 if g["same_author"] else 1,
                                   -len(g["books"]), -g["max_chars"], g["title"]))
        return result

    def send_to_pending(self, book_ids: list[str], reason: str = "疑似同一本书（查重）",
                        signal: str = "") -> int:
        """把书从书库退回待确认，让用户改书名/作者或删重复。

        文件不动：仍在原书库目录里。确认时 finalize_files 看到已经在目标目录，会直接跳过移动。
        这是「软退回」——书库列表按 needs_confirm 过滤，所以它会从书库消失，出现在待确认中心。
        signal：扫尾判定的命中信号，落 `tail_signal` 留档给人工判。
        """
        from ..core.logs import audit

        ids = list(dict.fromkeys(book_ids))
        if not ids:
            return 0
        sent = 0
        with self.db.session() as s:
            books = s.query(Book).filter(
                Book.book_id.in_(ids), Book.deleted_at.is_(None)
            ).all()
            for book in books:
                if book.needs_confirm:
                    # 已经在待处理：只补本次命中信号（旧信号为空时），理由不重复追加；不计入本次 sent。
                    if signal and not (book.tail_signal or ""):
                        book.tail_signal = (signal or "")[:255]
                    continue
                book.needs_confirm = True
                book.confirmed = False
                if signal:
                    book.tail_signal = (signal or "")[:255]
                old_reason = (book.confirm_reason or "").strip()
                book.confirm_reason = (
                    f"{old_reason}；{reason}" if old_reason and reason not in old_reason else reason
                )[:255]
                sent += 1
        if sent:
            audit(self.db, "library", "same_book_pending",
                  f"查重：{sent} 本退回待确认（文件未移动）")
        return sent

    def return_to_library(self, book_ids: list[str], clear_signal: bool = True) -> dict:
        """把待处理书退回书库：清待确认标记与原因，文件不动。

        用于扫尾误判、或想重新判定时，把书从待整理放回书库列表。只动待确认标记、
        原因和命中信号，不删文件、不改书名作者完结状态。
        """
        from ..core.logs import audit

        ids = [book_id for book_id in dict.fromkeys(book_ids) if book_id]
        result: dict = {"released": []}
        if not ids:
            return result
        with self.db.session() as s:
            for book_id in ids:
                book = s.get(Book, book_id)
                if book is None or book.deleted_at is not None:
                    continue
                book.needs_confirm = False
                book.confirmed = True
                book.confirm_reason = ""
                if clear_signal:
                    book.tail_signal = ""
                result["released"].append(book_id)
        self._pending_cache.clear()
        audit(self.db, "library", "return_to_library",
              f"退回书库 {len(result['released'])} 本（文件未移动）")
        return result

    # ---------- 按文件名重新识别 ----------
    def reidentify(self, book_id: str, apply: bool = False,
                   title_override: str | None = None,
                   author_override: str | None = None,
                   name_rule: dict | None = None) -> dict | None:
        """拿登记的原文件名重跑识别规则。

        apply=False 只返回「旧 → 新」对照（给界面预览），apply=True 才落库。
        title_override / author_override 是用户在对照表里手改后的值，优先于规则结果。
        name_rule 是「本包专用正则」：只这一次用，不写进全局规则库。
        改完不碰 confirmed / needs_confirm，免得把待确认的书悄悄放行。
        """
        if self.rules is None:
            return None
        from ..core.logs import audit

        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None or book.deleted_at is not None:
                return None
            names = [f.original_name or f.current_name
                     for content in book.contents for f in content.files]
            if not names:
                return None
            best: tuple[str, object] | None = None
            for name in names:
                if not name:
                    continue
                # 先修乱码再解析：`í╢╗¿╠∩└ε╧┬í╖╫≈╒▀ú║Easychild` 解成《花田错下》作者：Easychild
                # 才认得出书名和作者，否则这一批永远救不回来
                ident = parse_filename(decode_mojibake(name), self.rules, name_rule=name_rule)
                if best is None or (ident.author and not getattr(best[1], "author", "")):
                    best = (name, ident)
                if ident.author:
                    break          # 认出作者的优先，别被另一卷的弱结果盖掉
            if best is None:
                return None
            name, ident = best
            # 文件名里没写作者的，去正文首段找「作者：xxx」——
            # 待确认里作者空着的书有一大半是这种情况，光看文件名永远救不回来
            if not ident.author:
                for content in book.contents:
                    for f in content.files:
                        found = author_from_body(f.head_sample or "")
                        if found:
                            ident.author = found
                            ident.author_source = "正文首段"
                            break
                    if ident.author:
                        break
            old_title, old_author = book.title or "", book.author or ""
            if title_override is not None:
                new_title = (title_override or "").strip() or old_title
            else:
                new_title = strip_merged_trailing_tag(old_title, ident.title or old_title)
            if author_override is not None:
                new_author = (author_override or "").strip()
            else:
                new_author = ident.author or old_author
            # 书名里剥掉的括号标签顺手落进标签列；已有标签不覆盖、不重复。
            existing_tags = tagging.parse_json(book.tags)
            existing_tag_names = {item["t"] for item in existing_tags}
            tags_new = [
                item for item in tagging.extract_tags("", name)
                if item["t"] not in existing_tag_names
            ]
            # 这里不能用 similar()：它把「魅魔的庄园」和「魅魔的庄园by蜀七」当成同一本，
            # 这正是要修的错，所以按归一化后是否完全相同来判
            changed_title = bool(new_title and normalize(new_title) != normalize(old_title))
            changed_author = normalize(new_author) != normalize(old_author)
            # 规则：文件名为主、元数据补充 —— 重识别就按文件名覆盖，不再护着元数据书名
            if apply and (changed_title or changed_author):
                if changed_title:
                    book.title = new_title[:255]
                    book.title_source = "文件名（重新识别）"
                if changed_author:
                    book.author = new_author[:255]
                    book.author_source = (
                        "人工填写（重新识别）" if author_override is not None
                        else f"{ident.author_source or '文件名'}（重新识别）"
                    )
                if tags_new:
                    book.tags = tagging.as_json(existing_tags + tags_new)
            if apply:
                # 原文件名本身是乱码（GBK 被当西文编码）的，顺手把记录里的名字也修好，
                # 不然列表上那一列永远是 `í╢▓╢╖τí╖BY…`
                for content in book.contents:
                    for f in content.files:
                        fixed_name = decode_mojibake(f.original_name or "")
                        if fixed_name and fixed_name != f.original_name:
                            f.original_name = fixed_name
                pruned = prune_confirm_reason(decode_inline(book.confirm_reason or ""),
                                              book.title or "", book.author or "")
                if pruned != (book.confirm_reason or ""):
                    book.confirm_reason = pruned
                # 原因被剪干净了、书却仍挂在待确认：不给个理由它会在「按原因分类」里消失，
                # 用户会以为书被弄丢了（0.4.14 修的就是这个）
                if book.needs_confirm and not (book.confirm_reason or "").strip():
                    book.confirm_reason = "识别结果已齐（书名和作者都有），等你确认入库"

        row = {
            "book_id": book_id, "evidence": decode_mojibake(name),
            "title_old": old_title, "title_new": new_title, "title_changed": changed_title,
            "author_old": old_author, "author_new": new_author, "author_changed": changed_author,
            "tags_new": tags_new, "changed": changed_title or changed_author,
        }
        if apply and row["changed"]:
            tag_text = "、".join(item["t"] for item in tags_new)
            audit(self.db, "library", "reidentify",
                  f"按文件名重新识别《{old_title}》by {old_author or '未知'}",
                  detail=f"书名 {old_title} → {new_title}；作者 {old_author or '空'} → {new_author or '空'}；"
                         f"标签 +{tag_text or '无'}；依据文件名 {name}")
        return row

    def set_completion(self, book_id: str, completion: str) -> bool:
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None or book.deleted_at is not None:
                return False  # 回收站里的书不改，先恢复再说
            book.completion = completion
            return True

    def set_rating(self, book_ids: list[str], rating: int) -> int:
        """人工改星（方案 A）：0=清除评星，2=普通，3=重点。

        1=待删是程序判定的处置标记，由定级扫描写入、走待删队列，人工不改这个档。
        回收站跳过。
        """
        rating = int(rating)
        if rating not in (0, 2, 3):
            rating = 0
        from ..core.logs import audit
        updated = 0
        titles: list[str] = []
        with self.db.session() as s:
            for book_id in dict.fromkeys(book_ids):
                book = s.get(Book, book_id)
                if book is None or book.deleted_at is not None:
                    continue
                book.rating = rating
                book.rating_reason = ""
                updated += 1
                if len(titles) < 5:
                    titles.append(book.title)
        if updated:
            label = {0: "清除评星", 2: "普通", 3: "重点"}[rating]
            audit(self.db, "library", "set_rating",
                  f"人工改星 {label}：{updated} 本（" + "、".join(titles) + ("…" if updated > 5 else "") + ")")
        return updated

    def mark_body_cleaned(self, book_id: str) -> None:
        """清洗闭环成功后置已去广告标记（留痕时间）。"""
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None or book.deleted_at is not None:
                return
            book.body_cleaned = True
            book.body_cleaned_at = datetime.utcnow()

    # ---------- 连载更新 ----------
    def serial_update_pending(self) -> list[dict]:
        """找出「同书同格式存在多份、其中一份更新序号更大」的待定情况。

        每本书给出：当前版本、候选新版、两边更号/字数/章节，供导入完成后统一弹窗逐本确认。
        """
        rows: list[dict] = []
        with self.db.session() as s:
            books = s.query(Book).filter(Book.deleted_at.is_(None)).all()
            for book in books:
                for content in book.contents:
                    files = list(content.files)
                    current = next((f for f in files if f.is_current), None)
                    cur_seq = (current.update_seq or 0) if current else 0
                    if len(files) < 2:
                        continue
                    for other in files:
                        if other.is_current or (other.update_seq or 0) <= 0:
                            continue        # 没写更号的候选不算更新
                        if (other.update_seq or 0) <= cur_seq:
                            continue            # 新版没比当前更新，不算更新
                        row = {
                            "book_id": book.book_id,
                            "content_id": content.content_id,
                            "title": book.title,
                            "author": book.author,
                            "completion": book.completion,
                            "cur_file_id": current.file_id if current else "",
                            "cur_seq": cur_seq,
                            "cur_chars": current.chars if current else 0,
                            "cur_chapter": current.chapter_count if current else 0,
                            "cur_name": current.current_name if current else "",
                            "new_file_id": other.file_id,
                            "new_seq": other.update_seq or 0,
                            "new_chars": other.chars or 0,
                            "new_chapter": other.chapter_count or 0,
                            "new_name": other.current_name or "",
                        }
                        if serial_prefer_old(row):
                            row["verdict"] = "新版字数或章节偏少，建议先留旧版"
                        elif (other.chars or 0) >= (current.chars if current else 0) * 0.95:
                            row["verdict"] = "建议采用新版"
                        else:
                            row["verdict"] = "新版字数偏少，留意"
                        rows.append(row)
        return rows

    def apply_serial_choice(self, book_id: str, keep_file_id: str, drop_file_id: str,
                            safety=None, library_root=None, drop_to_trash: bool = True) -> dict:
        """按用户选择留一份：留下的设为当前，舍弃的那份移入回收站（可恢复），不留两份当前版本。

        文件移动全放在事务外——Safety.move 自己会往日志表写记录，
        跟事务里还没提交的写锁撞上就是 database is locked（真库里已经撞过两次）。
        """
        from ..core.logs import audit
        from ..db.models import FileLocation

        result = {"title": "", "kept": "", "dropped": "", "moved": [], "failed": []}
        root = Path(library_root) if library_root else Path(getattr(self, "library_root", "") or ".")
        jobs = []      # (location_id, src, dest_dir, reason, state, 是否属于被舍弃的那份)

        # 1) 短事务，只读：列清单。先挪舍弃的那份，把书名目录里的位置腾出来
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                raise ValueError("书籍不存在")
            result["title"] = book.title
            keep = s.get(BookFile, keep_file_id) if keep_file_id else None
            drop = s.get(BookFile, drop_file_id) if drop_file_id else None
            home = root / (sanitize(book.title) or "未命名")
            trash_dir = root / self.TRASH_DIR / "_连载旧版" / (sanitize(book.title) or "未命名")
            if drop is not None and drop_to_trash and (keep is None or drop.file_id != keep.file_id):
                for loc in drop.locations:
                    if loc.kind != LocationKind.LOCAL or not Path(loc.path).exists():
                        continue
                    src = Path(loc.path)
                    if src.parent.name == "_连载旧版":
                        continue
                    jobs.append((loc.location_id, src, trash_dir,
                                 f"连载更新舍弃旧版（{src.name}）", "trashed", True))
            if keep is not None:
                for loc in keep.locations:
                    if loc.kind != LocationKind.LOCAL or not Path(loc.path).exists():
                        continue
                    src = Path(loc.path)
                    if src.parent == home:
                        continue
                    jobs.append((loc.location_id, src, home,
                                 f"连载更新保留新版（{src.name}）", "", False))

        # 2) 事务外挪文件
        done = []
        for loc_id, src, dest_dir, reason, state, is_drop in jobs:
            try:
                dest_dir.mkdir(parents=True, exist_ok=True)
                target = dest_dir / src.name
                if target.exists():
                    target = (safety.unique_path(target) if safety is not None
                              else target.with_name(f"{target.stem}(2){target.suffix}"))
                new_path = (safety.move(src, target, reason=reason) if safety is not None
                            else Path(shutil.move(str(src), str(target))))
                done.append((loc_id, str(new_path), state, is_drop))
                result["moved"].append(str(new_path))
            except Exception as exc:  # noqa: BLE001
                result["failed"].append(f"{src.name}：{exc}")

        # 3) 短事务，写回路径 / 当前版 / 更号 / 待确认原因
        with self.db.session() as s:
            book = s.get(Book, book_id)
            keep = s.get(BookFile, keep_file_id) if keep_file_id else None
            drop = s.get(BookFile, drop_file_id) if drop_file_id else None
            for loc_id, new_path, state, _is_drop in done:
                loc = s.get(FileLocation, loc_id)
                if loc is None:
                    continue
                loc.path = new_path
                if state:
                    loc.state = state
            if keep is not None:
                for content in book.contents:
                    for file_row in content.files:
                        file_row.is_current = file_row.file_id == keep.file_id
                keep.is_current = True
                for _loc_id, new_path, _state, is_drop in done:
                    if not is_drop:
                        keep.current_name = Path(new_path).name
                result["kept"] = keep.current_name or ""
                book.update_seq = int(keep.update_seq or 0)
                book.update_source = "人工确认（连载更新）"
            if drop is not None and (keep is None or drop.file_id != keep.file_id):
                drop.is_current = False
                result["dropped"] = drop.current_name or ""
            if book.needs_confirm and "版本差异待确认" in (book.confirm_reason or ""):
                pruned = prune_confirm_reason(book.confirm_reason or "", book.title or "", book.author or "")
                stays = [r for r in (pruned or "").split("；") if r and "版本差异" not in r]
                book.confirm_reason = "；".join(stays)[:255]
                book.needs_confirm = bool(stays)
        audit(self.db, "library", "serial_update",
              f"连载更新《{result['title']}》：保留 {result['kept'] or '—'}，舍弃 {result['dropped'] or '—'}",
              detail="；".join(result["moved"]) or "未移动文件")
        return result

    # ---------- 版本差异（逐版对比、一键定版） ----------
    def version_pending_books(self, exclude_book_ids: set[str] | None = None) -> list[dict]:
        """把待确认里的「版本差异」和「疑似重复」都摊平成对比表，一版/一本一行。

        版本差异是同一本书里的多个文件；查重退回待确认的是多本独立的书，名字主体相同，
        以前只按 book_id 分组，所以 1141 本疑似重复在版本对比里显示 0 本。这里把同主体的
        多本书聚成一组，files 里每一项带上自己的 book_id，定版时保留选中那本、其余进回收站。
        """
        rows: list[dict] = []
        try:
            stamp = self._db_stamp()
        except Exception:  # noqa: BLE001
            stamp = None
        cache_key = (stamp, tuple(sorted(exclude_book_ids or ())))
        if stamp is not None:
            cached = self._version_pending_cache.get(cache_key)
            if cached is not None:
                return list(cached)
        duplicate_groups: dict[str, list[Book]] = {}
        with self.db.session() as s:
            query = s.query(Book).filter(
                Book.deleted_at.is_(None), Book.needs_confirm.is_(True)
            )
            if exclude_book_ids:
                query = query.filter(~Book.book_id.in_(exclude_book_ids))
            books = (
                query.options(
                    selectinload(Book.contents)
                    .selectinload(BookContent.files)
                    .selectinload(BookFile.locations)
                )
                .all()
            )

            def file_row_of(book: Book, content: BookContent, file_row: BookFile) -> dict:
                local_path = ""
                local_state = ""
                archive_path = ""
                archive_inner = ""
                cloud_path = ""
                for loc in file_row.locations:
                    if loc.kind == LocationKind.LOCAL and loc.path and loc.state != "trashed":
                        if not local_path:
                            local_path = loc.path
                            local_state = loc.state or ""
                    elif (loc.kind == LocationKind.ARCHIVE and loc.state == "verified"
                          and loc.path and loc.note):
                        if not archive_path:
                            archive_path = loc.path
                            archive_inner = loc.note
                    elif loc.kind == LocationKind.CLOUD and loc.state == "verified" and loc.path:
                        if not cloud_path:
                            cloud_path = loc.path
                return {
                    "file_id": file_row.file_id,
                    "book_id": book.book_id,
                    "book_title": book.title,
                    "book_author": book.author,
                    "file_author": file_author_from_name(
                        file_row.current_name or "", file_row.original_name or "", book.title or ""
                    ),
                    "kind": content.kind,
                    "format": file_row.format,
                    "size": file_row.size or 0,
                    "chars": file_row.chars or 0,
                    "chapter_count": file_row.chapter_count or 0,
                    "first_chapter": file_row.first_chapter or "",
                    "last_chapter": file_row.last_chapter or "",
                    "is_current": bool(file_row.is_current),
                    "update_seq": file_row.update_seq or 0,
                    "current_name": file_row.current_name or "",
                    "original_name": file_row.original_name or "",
                    "compare_note": file_row.compare_note or "",
                    "parse_state": file_row.parse_state or "",
                    "head_sample": (file_row.head_sample or "")[:1500],
                    "path": local_path,
                    "local_state": local_state,
                    "archive_path": archive_path,
                    "archive_inner": archive_inner,
                    "cloud_path": cloud_path,
                }

            for book in books:
                reason = book.confirm_reason or ""
                if "疑似同一本书" in reason or "查重" in reason:
                    core = book_title_core(book.title) or normalize(book.title or "")
                    if core and len(core) >= 2:
                        duplicate_groups.setdefault(core, []).append(book)
                if CATEGORY_VERSION not in categories_of(reason):
                    continue
                files = []
                for content in book.contents:
                    for file_row in content.files:
                        files.append(file_row_of(book, content, file_row))
                if len(files) < 2:
                    continue      # 只剩一版了，没必要再比
                files.sort(key=lambda f: (not f["is_current"], -f["chars"], -f["chapter_count"]))
                author_kinds, char_ratio, conflict = name_conflict_of(files)
                rows.append({
                    "group_id": f"book:{book.book_id}",
                    "kind": "versions",
                    "book_id": book.book_id,
                    "book_ids": [book.book_id],
                    "title": book.title,
                    "author": book.author,
                    "author_state": author_state_of(files),
                    "author_kinds": author_kinds,
                    "char_ratio": char_ratio,
                    "name_conflict": conflict,
                    "completion": book.completion,
                    "confirm_reason": reason,
                    "files": files,
                })

            # 查重退回待确认：同书名主体的一组多本，每本各 1 份文件也要能逐本比
            pairs = self.distinct_pairs()
            dup_groups: list[tuple[str, list]] = []
            for core, grouped_books in duplicate_groups.items():
                components = self.split_known_distinct(grouped_books, pairs, keep_single=True)
                for index, component in enumerate(components):
                    # 单本也保留：书库里那本没作者时，查重会把「同名不同作者」的那本单独标成
                    # 疑似重复。以前只有 ≥2 本才建组，这 4 本在页面上就凭空消失了，
                    # 用户点「疑似重复 4」却一行都看不到。
                    if component:
                        dup_groups.append((core if index == 0 else f"{core}#{index}", component))
            for group_key, group_books in dup_groups:
                group_books = sorted(
                    group_books,
                    key=lambda b: (-max((f.chars or 0 for c in b.contents for f in c.files), default=0),
                                   pinyin_key(b.title or ""), pinyin_key(b.author or "")),
                )
                files = []
                for index, book in enumerate(group_books, 1):
                    book_files = [file_row_of(book, content, file_row)
                                  for content in book.contents for file_row in content.files]
                    book_files.sort(key=lambda f: (not f["is_current"], -f["chars"],
                                                   -f["chapter_count"]))
                    for version_index, file_row in enumerate(book_files, 1):
                        # 查重组里每本候选自己的主记录作者最可靠；文件名作者作兜底。
                        file_row["file_author"] = (book.author or file_row.get("file_author") or "").strip()
                        file_row["tag"] = f"候选{index}"
                        if len(book_files) > 1:
                            file_row["tag"] += f" · 第{version_index}版"
                        files.append(file_row)
                if not files:
                    continue
                lead = group_books[0]
                rows.append({
                    "group_id": f"dup:{group_key}",
                    "kind": "duplicates",
                    "book_id": lead.book_id,
                    "book_ids": [b.book_id for b in group_books],
                    "title": lead.title,
                    "author": lead.author,
                    "author_state": author_state_of(files),
                    "completion": lead.completion,
                    "confirm_reason": "疑似同一本书（查重）",
                    "files": files,
                })
        rows.sort(key=lambda r: pinyin_key(r["title"]))
        if stamp is not None:
            if len(self._version_pending_cache) > 2:
                self._version_pending_cache.clear()
            self._version_pending_cache[cache_key] = tuple(rows)
        return list(rows)

    def book_file_rows(self, book_id: str) -> list[dict]:
        """书库里的书摊平成版本表的 file 字典，只在界面上当“对手”显示。

        与 version_pending_books 里的 file_row_of 保持同一套字段；区别是这里只取
        当前版，避免书库里一本多版把疑似重复组撑成十几行。
        """
        with self.db.session() as s:
            book = (
                s.query(Book)
                .options(
                    selectinload(Book.contents)
                    .selectinload(BookContent.files)
                    .selectinload(BookFile.locations)
                )
                .filter(Book.book_id == book_id, Book.deleted_at.is_(None))
                .first()
            )
            if book is None:
                return []
            out: list[dict] = []
            for content in book.contents:
                for file_row in content.files:
                    if not file_row.is_current:
                        continue
                    local_path = ""
                    local_state = ""
                    archive_path = ""
                    archive_inner = ""
                    cloud_path = ""
                    for loc in file_row.locations:
                        if loc.kind == LocationKind.LOCAL and loc.path and loc.state != "trashed":
                            if not local_path:
                                local_path = loc.path
                                local_state = loc.state or ""
                        elif (loc.kind == LocationKind.ARCHIVE and loc.state == "verified"
                              and loc.path and loc.note):
                            if not archive_path:
                                archive_path = loc.path
                                archive_inner = loc.note
                        elif loc.kind == LocationKind.CLOUD and loc.state == "verified" and loc.path:
                            if not cloud_path:
                                cloud_path = loc.path
                    out.append({
                        "file_id": file_row.file_id,
                        "book_id": book.book_id,
                        "book_title": book.title,
                        "book_author": book.author,
                        "file_author": file_author_from_name(
                            file_row.current_name or "", file_row.original_name or "", book.title or ""
                        ),
                        "kind": content.kind,
                        "format": file_row.format,
                        "size": file_row.size or 0,
                        "chars": file_row.chars or 0,
                        "chapter_count": file_row.chapter_count or 0,
                        "first_chapter": file_row.first_chapter or "",
                        "last_chapter": file_row.last_chapter or "",
                        "is_current": True,
                        "update_seq": file_row.update_seq or 0,
                        "current_name": file_row.current_name or "",
                        "original_name": file_row.original_name or "",
                        "compare_note": file_row.compare_note or "",
                        "parse_state": file_row.parse_state or "",
                        "head_sample": (file_row.head_sample or "")[:1500],
                        "path": local_path,
                        "local_state": local_state,
                        "archive_path": archive_path,
                        "archive_inner": archive_inner,
                        "cloud_path": cloud_path,
                    })
            return out

    def same_title_candidates(self, book_id: str, limit: int = 20) -> list[str]:
        """待确认的书在书库里没作者时，查重会把「同名不同作者」判成疑似重复。

        这种组在待确认里只剩一本，扫书头无从对比；这里把书库里同名的书找出来，
        让「扫书头判同书」也能拿两边的文件头比。返回其它书的 book_id。
        """
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None or not (book.title or "").strip():
                return []
            core = book_title_core(book.title) or normalize(book.title)
            if len(core) < 2:
                return []
            rows = (
                s.query(Book)
                .filter(Book.deleted_at.is_(None), Book.book_id != book_id)
                .filter(Book.title == book.title)
                .all()
            )
            out = []
            for other in rows:
                other_core = book_title_core(other.title) or normalize(other.title or "")
                if other_core == core:
                    out.append(other.book_id)
                if len(out) >= limit:
                    break
            return out

    def apply_version_choice(self, book_id: str, keep_file_id: str,
                             safety=None, library_root=None, drop_to_trash: bool = True) -> dict:
        """留下选中那一份：同章节的其它版移入回收站「_连载旧版」，并清掉版本差异的待确认原因。

        文件移动全放在事务外做——Safety.move 自己会往日志表写记录，
        跟事务里还没提交的写锁撞上就会 database is locked。
        """
        from ..core.logs import audit
        from ..db.models import FileLocation

        result = {"title": "", "kept": "", "dropped": [], "moved": [], "failed": [],
                  "needs_confirm": True}
        root = Path(library_root) if library_root else Path(getattr(self, "library_root", "") or ".")

        # 1) 短事务，只读：把要挪的文件列成清单
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                raise ValueError("书籍不存在")
            keep = s.get(BookFile, keep_file_id) if keep_file_id else None
            if keep is None:
                raise ValueError("要保留的版本不存在")
            result["title"] = book.title
            home = root / (sanitize(book.title) or "未命名")
            trash_dir = root / self.TRASH_DIR / "_连载旧版" / (sanitize(book.title) or "未命名")
            jobs = []      # (location_id, src, dest_dir, reason, state, 显示名, 是否舍弃)
            for content in book.contents:
                if content.content_id != keep.content_id:
                    continue      # 只换「保留版」所在那一章节，别牵连正文/番外各自的当前版
                for file_row in content.files:
                    if file_row.file_id == keep.file_id or not drop_to_trash:
                        continue
                    for loc in file_row.locations:
                        if loc.kind != LocationKind.LOCAL or not Path(loc.path).exists():
                            continue
                        src = Path(loc.path)
                        if src.parent.name == "_连载旧版":
                            continue
                        shown = file_row.current_name or src.name
                        jobs.append((loc.location_id, src, trash_dir,
                                     f"版本对比舍弃另一版（{shown}）", "trashed", shown, True))
            for loc in keep.locations:
                if loc.kind != LocationKind.LOCAL or not Path(loc.path).exists():
                    continue
                src = Path(loc.path)
                # 定版保留的那份要按规范名落回书名目录：
                # 以前直接把原文件名搬回去，于是「xxx - 作者（番外）.txt」这种旧标识被一直带下去。
                desired = build_name(
                    book.title, book.author,
                    [t for t in (keep.version_tag or "").split("、") if t],
                    content.kind, keep.format or src.suffix.lstrip("."),
                )
                if src.name == desired and src.parent == home:
                    continue
                jobs.append((loc.location_id, src, home,
                             f"版本对比保留这版（{src.name}）", "", desired, False))

        # 2) 事务外挪文件
        done = []
        for loc_id, src, dest_dir, reason, state, shown, is_drop in jobs:
            try:
                dest_dir.mkdir(parents=True, exist_ok=True)
                target = dest_dir / (shown or src.name)   # 保留版用规范名，舍弃版保留原名
                if target.exists() and target.resolve() != src.resolve():
                    target = (safety.unique_path(target) if safety is not None
                              else target.with_name(f"{target.stem}(2){target.suffix}"))
                new_path = (safety.move(src, target, reason=reason) if safety is not None
                            else Path(shutil.move(str(src), str(target))))
                done.append((loc_id, str(new_path), state, shown, is_drop))
                result["moved"].append(str(new_path))
                if is_drop:
                    result["dropped"].append(shown)
            except Exception as exc:  # noqa: BLE001
                result["failed"].append(f"{src.name}：{exc}")

        # 3) 短事务，写回路径 / 当前版 / 待确认原因
        with self.db.session() as s:
            book = s.get(Book, book_id)
            keep = s.get(BookFile, keep_file_id)
            for loc_id, new_path, state, _shown, _drop in done:
                loc = s.get(FileLocation, loc_id)
                if loc is None:
                    continue
                loc.path = new_path
                if state:
                    loc.state = state
            keep_content = next(
                (c for c in book.contents if c.content_id == keep.content_id), None)
            if keep_content is not None:
                for file_row in keep_content.files:
                    file_row.is_current = file_row.file_id == keep.file_id
            for _loc_id, new_path, _state, _shown, is_drop in done:
                if not is_drop:
                    keep.current_name = Path(new_path).name
            keep.is_current = True
            result["kept"] = keep.current_name or ""
            if CATEGORY_VERSION in categories_of(book.confirm_reason or ""):
                pruned = prune_confirm_reason(book.confirm_reason or "", book.title or "", book.author or "")
                stays = split_reasons(drop_category(pruned, CATEGORY_VERSION))
                book.confirm_reason = "；".join(stays)[:255]
                book.needs_confirm = bool(stays)
            result["needs_confirm"] = bool(book.needs_confirm)
        audit(self.db, "library", "version_choose",
              f"版本对比《{result['title']}》：保留 {result['kept'] or '—'}，"
              f"舍弃 {len(result['dropped'])} 版",
              detail="；".join(result["moved"]) or "未移动文件")
        return result

    def split_version_into_book(self, book_id: str, file_id: str, title: str, author: str,
                                completion: str, safety=None, library_root=None,
                                confirm_two_books: bool = False,
                                distinguish_tag: str = "",
                                retained_file_id: str = "",
                                retained_author: str = "",
                                archive_service=None) -> dict:
        """把某个版本拆成一本独立的书，和原书共存。

        适用场景：书名一样但作者不同、书名不同，或书名/作者都相同（甚至都为空）
        但用户确认是两本不同的书。书名、作者都相同时不能自动判断，必须显式
        confirm_two_books 并给一个 distinguish_tag，否则本地/云端/ZIP 会共用同一路径。
        拆出的文件按「书名 - 作者」规范名落盘，区分标记只作为版本标签追加，不再自动加「（另本）」。
        本地候选版会移动文件；本地已清理、只剩云端/ZIP 的归档版只转数据库归属和远端位置，
        ZIP 内容不搬家，归档索引改挂到新书。拆当前版时会把留下的那一版提升为原书当前版。
        """
        from ..core.logs import audit
        from ..db.models import FileLocation

        root = Path(library_root) if library_root else Path(getattr(self, "library_root", "") or ".")
        new_title = (title or "").strip()
        if not new_title:
            raise ValueError("新书名不能为空")
        new_author = clean_author(author or "")[:255]
        new_completion = completion or "未知"
        target_dir = root / (sanitize(new_title) or "未命名")

        # 1) 只读检查：确认文件属于这本书、只有本地副本、目标名不撞车
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                raise ValueError("原书不存在")
            file_row = s.get(BookFile, file_id)
            if file_row is None:
                raise ValueError("要拆出的版本不存在")
            content = s.get(BookContent, file_row.content_id)
            if content is None or content.book_id != book_id:
                raise ValueError("这版不属于当前这本书")
            local_locs = [loc for loc in file_row.locations
                          if loc.kind == LocationKind.LOCAL and loc.path
                          and loc.state != "trashed" and Path(loc.path).exists()]
            remote_locs = [loc for loc in file_row.locations
                           if loc.kind in (LocationKind.CLOUD, LocationKind.ARCHIVE)
                           and loc.state not in ("trashed", "missing")]
            if not local_locs and not remote_locs:
                raise ValueError("这版既没有本地文件，也没有云端/ZIP 副本，无法拆分")
            if local_locs and remote_locs:
                raise ValueError(
                    "这版同时有本地和云端/ZIP 副本，拆分前要先处理远端副本；"
                    "目前只支持拆纯本地候选版，或本地已清理、只剩云端/ZIP 的归档版。"
                )
            src = Path(local_locs[0].path) if local_locs else None
            fmt = file_row.format or src.suffix.lstrip(".")
            tags = [t for t in (file_row.version_tag or "").split("、") if t]
            was_current = bool(file_row.is_current)
            kept_file = None
            kept_author = (book.author or "")
            if was_current:
                siblings = [f for f in content.files if f.file_id != file_row.file_id]
                if not siblings:
                    raise ValueError("这版是原书唯一的当前版，拆走后原书会没有正文，不能拆")
                if retained_file_id:
                    kept_file = next(
                        (f for f in siblings if f.file_id == retained_file_id), None,
                    )
                    if kept_file is None:
                        raise ValueError("要留给原书的那一版不存在或不属于这本书")
                else:
                    kept_file = max(
                        siblings,
                        key=lambda f: (
                            any(loc.kind == LocationKind.LOCAL and loc.path
                                and loc.state != "trashed" and Path(loc.path).exists()
                                for loc in f.locations),
                            int(f.chars or 0),
                        ),
                    )
                kept_author = clean_author(retained_author or "")[:255]
            same_title = normalize(new_title) == normalize(book.title or "")
            # 拆当前版后，原书会改用 kept_file 作为当前版；比较的是它留下的作者，
            # 不是马上要被换掉的整本 Book.author。留下的那版没作者时，原书作者不动，
            # 仍用原作者——这里必须按「实际会变成谁」比，否则两本会撞同一路径却不报错。
            effective_original_author = kept_author or (book.author or "")
            same_author = normalize(new_author or "") == normalize(effective_original_author or "")
            if same_title and same_author:
                if not confirm_two_books:
                    raise ValueError(
                        "书名和作者都一样（含都为空），系统无法自动判断是不是同一本。"
                        "如果确认是两本不同的书，请勾选「确认这是两本」并填一个区分标记；"
                        "否则请按同一本的两个版本处理。"
                    )
                marker = (distinguish_tag or "").strip()
                if not marker:
                    raise ValueError(
                        "书名和作者都一样时，必须填一个区分标记（例如版本名、编号或另一作者），"
                        "否则本地/云端/ZIP 会共用同一个路径。"
                    )
                tags.append(marker)
            if tags and tags[-1] and same_title and same_author:
                # 两本不同的书共用书名作者，只能靠区分标记区分路径
                new_name = versioned_name(new_title, new_author, [tags[-1]], content.kind, fmt)
            else:
                new_name = build_name(new_title, new_author, [], content.kind, fmt)
            if src is None and new_name != (file_row.current_name or ""):
                raise ValueError(
                    "这一版只剩云端/ZIP 副本，拆分时不能改文件名；"
                    "请保持原书名和作者不变，或改拆还有本地文件的另一版。"
                )
            target = target_dir / new_name
            if src is not None and target.exists() and target.resolve() != src.resolve():
                raise ValueError(
                    f"新书名目录里已经有同名文件「{new_name}」，换一个书名或作者再拆，"
                    "不然两本书还会撞在同一个路径上。"
                )
            new_version_tags = "、".join(tags)
            old_summary = book.summary or ""
            old_tags = book.tags or ""
            # 拆出去的那一版，简介/标签必须按它自己的正文重算；直接抄原书的会让
            # 两本书挂着同一段简介（用户实测就撞上过）。
            split_head = file_row.head_sample or ""
            split_original = file_row.original_name or ""
            kept_head = kept_file.head_sample if kept_file is not None else ""
            kept_original = (kept_file.original_name or "") if kept_file is not None else ""
            from .tagging import as_json, extract_tags, summary_of

            new_summary = summary_of(split_head, 300) if split_head.strip() else ""
            new_tags_json = as_json(extract_tags(split_head, split_original)) if split_head.strip() else ""
            kept_summary = summary_of(kept_head, 300) if kept_head.strip() else ""
            kept_tags_json = as_json(extract_tags(kept_head, kept_original)) if kept_head.strip() else ""
            old_series = book.series or ""
            old_note = book.note or ""
            old_update_seq = int(file_row.update_seq or 0)
            old_update_source = book.update_source or ""
            kind = content.kind
            seq = content.seq
            content_title = content.title or ""
            old_title = book.title
            old_author = book.author
            src_path = str(src) if src is not None else ""
            loc_id = local_locs[0].location_id if local_locs else ""
            archive_loc = next(
                (loc for loc in remote_locs if loc.kind == LocationKind.ARCHIVE), None,
            )
            has_archive = archive_loc is not None
            if has_archive and archive_service is None:
                raise ValueError("拆分归档版需要归档服务参与，当前没有可用的归档索引")

        # 2) 事务外移动文件；纯归档版没有本地可挪，远端副本随 file_row 一起转给新书。
        moved_from, moved_to = (Path(src_path) if src_path else None), target
        if moved_from is not None:
            try:
                if moved_from.resolve() != target.resolve():
                    if safety is not None:
                        moved_to = Path(safety.move(
                            moved_from, target,
                            reason=f"同名不同书拆分：{moved_from.name} → {new_title}",
                        ))
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(moved_from), str(target))
                        moved_to = target
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"移动拆出的文件失败：{exc}") from exc
        else:
            moved_to = Path(file_row.current_name or new_name)

        # 3) 短事务：新建 Book/Content，把这版挂过去，再清掉原书的版本差异原因
        try:
            with self.db.session() as s:
                book = s.get(Book, book_id)
                file_row = s.get(BookFile, file_id)
                content = s.get(BookContent, file_row.content_id)
                new_book = Book(
                    title=new_title, author=new_author,
                    summary=new_summary, tags=new_tags_json, series=old_series,
                    completion=new_completion, title_source="人工拆分",
                    author_source="人工拆分", confirmed=True, needs_confirm=False,
                    note=old_note, update_seq=old_update_seq, update_source=old_update_source,
                )
                s.add(new_book)
                s.flush()
                new_content = BookContent(
                    book_id=new_book.book_id, kind=kind, seq=seq, title=content_title,
                )
                s.add(new_content)
                s.flush()

                file_row.content_id = new_content.content_id
                file_row.is_current = True
                file_row.compare_note = ""
                file_row.current_name = moved_to.name
                file_row.version_tag = new_version_tags
                loc = next((l for l in file_row.locations if l.location_id == loc_id), None)
                if loc is not None:
                    loc.path = str(moved_to)
                    loc.state = "pending"
                    loc.note = "同名不同书拆分出的独立书，本地待上传"
                elif local_locs:
                    loc = FileLocation(file_id=file_row.file_id, kind=LocationKind.LOCAL,
                                       path=str(moved_to))
                    s.add(loc)
                    loc.state = "pending"
                    loc.note = "同名不同书拆分出的独立书，本地待上传"
                # 纯归档版本来就没有本地文件：云端/ZIP 位置随 file_row 一起挂到新书，
                # 不再造一个指向不存在路径的 local 记录。
                if has_archive:
                    new_book.archive_name = archive_loc.path or ""
                    new_book.needs_archive = False
                    from ..db.models import ArchiveMark
                    s.query(ArchiveMark).filter(ArchiveMark.book_id == book_id).delete()
                    s.add(ArchiveMark(book_id=new_book.book_id))
                    book.archive_name = ""

                if was_current and kept_file is not None:
                    # 拆走的正是原书当前版：必须把留下的那一版提升为当前版，
                    # 否则原书会没有 current 文件，后续阅读/更新都找不到正文。
                    for c in book.contents:
                        for sibling in c.files:
                            sibling.is_current = (sibling.file_id == kept_file.file_id)
                    if kept_author:
                        book.author = kept_author
                        book.author_source = "版本拆分保留"
                    # 原书留下来的那一版换了正文，简介/标签跟着它重算，别继续挂着被拆走那版的。
                    if kept_head.strip():
                        book.summary = kept_summary
                        book.tags = kept_tags_json

                # 原书里可能还剩多个版本：只有确实收拾到只剩一版时才清掉版本差异。
                # 已经被移进 _连载旧版 的历史版本不算，否则以前定过版的书永远清不掉原因。
                remaining = []
                for c in book.contents:
                    for f in c.files:
                        if f.file_id == file_row.file_id:
                            continue
                        active_local = any(
                            l.kind == LocationKind.LOCAL
                            and l.state not in ("trashed", "missing")
                            for l in f.locations
                        )
                        if f.is_current or active_local:
                            remaining.append(f)
                if len(remaining) <= 1:
                    pruned = prune_confirm_reason(book.confirm_reason or "", old_title, old_author)
                    stays = [r for r in (pruned or "").split("；")
                             if r and "版本差异" not in r and "版本比较" not in r]
                    book.confirm_reason = "；".join(stays)[:255]
                    book.needs_confirm = bool(stays)
                    if not stays:
                        book.confirmed = True

                new_book_id = new_book.book_id
                # 拆出来的两本已人工认定是两本不同的书，记一笔，下次查重不再把它们凑成一组
                from ..db.models import BookDistinctPair
                first, second = sorted((book_id, new_book_id))
                s.add(BookDistinctPair(book_a=first, book_b=second,
                                       note=f"手动拆书：{old_title}"))
                new_file_name = moved_to.name
                old_needs_confirm = bool(book.needs_confirm)
        except Exception as exc:  # noqa: BLE001
            # 数据库没写成，尽量把文件挪回原处，避免留下半截记录
            try:
                if (moved_from is not None and moved_from.exists() is False
                        and Path(moved_to).exists()):
                    Path(moved_to).parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(moved_to), str(moved_from))
            except Exception:  # noqa: BLE001
                pass
            raise ValueError(f"拆分写库失败：{exc}") from exc

        if has_archive and archive_service is not None:
            # ZIP 里的内容不搬家，只把索引里的书 id 改到新书；原书以后按当前版重新归档。
            try:
                index = archive_service.read_index()
                moved_any = False
                for entry in index.get("books") or []:
                    if entry.get("book_id") == book_id:
                        entry["book_id"] = new_book_id
                        entry["title"] = new_title
                        entry["author"] = new_author
                        moved_any = True
                if moved_any:
                    archive_service.write_index(index)
            except Exception as exc:  # noqa: BLE001
                import logging
                logging.getLogger("novelcloud").warning(
                    "拆分归档版后改写归档索引失败：%s", exc)

        result_path = str(moved_to)
        if not src_path:
            result_path = next(
                (loc.path for loc in remote_locs if loc.kind == LocationKind.CLOUD),
                archive_loc.path or "",
            )
        audit(self.db, "library", "split_same_name_book",
              f"同名不同书拆分：《{old_title}》→ 新书《{new_title}》",
              detail=f"文件 {new_file_name}；原书待确认={old_needs_confirm}；归档版={not src_path}")
        return {
            "book_id": new_book_id,
            "title": new_title,
            "author": new_author,
            "file_name": new_file_name,
            "path": result_path,
            "old_needs_confirm": old_needs_confirm,
            "remote_only": not bool(src_path),
        }

    def apply_duplicate_choice(self, keep_book_id: str, keep_file_id: str,
                               other_book_ids: list[str], safety=None,
                               library_root=None) -> dict:
        """查重定版：保留选中那一本，其余同名书整本移入回收站，保留本清掉重复原因。

        与 apply_version_choice 的区别：版本差异是同一本书里的多个文件，这里每个候选
        都是一本独立的 Book。保留本内部如果也有旧版本，先按版本规则收拾干净，再把其它
        Book 整本 trash（记录不删，文件进 Library\\_回收站，随时能恢复）。
        """
        from ..core.logs import audit

        result = {"title": "", "kept": "", "dropped": [], "failed": [],
                  "needs_confirm": True}
        root = Path(library_root) if library_root else Path(
            getattr(self, "library_root", "") or ".")

        with self.db.session() as s:
            keep_book = s.get(Book, keep_book_id)
            if keep_book is None:
                raise ValueError("要保留的书籍不存在")
            keep_file = s.get(BookFile, keep_file_id) if keep_file_id else None
            if keep_file is None:
                raise ValueError("要保留的文件不存在")
            if not any(f.file_id == keep_file_id
                       for content in keep_book.contents for f in content.files):
                raise ValueError("选中的文件不属于要保留的这本书")
            result["title"] = keep_book.title or ""
            result["kept"] = keep_file.current_name or ""

        # 1) 保留本内部如果还有多版，先按版本规则留这一份
        try:
            inner = self.apply_version_choice(
                keep_book_id, keep_file_id, safety, root,
            )
            result["kept"] = inner.get("kept") or result["kept"]
            result["failed"].extend(inner.get("failed") or [])
        except Exception as exc:  # noqa: BLE001
            result["failed"].append(f"保留本内部定版失败：{exc}")

        # 2) 其余同名书整本进回收站，记录保留、可恢复
        for book_id in dict.fromkeys(other_book_ids):
            if book_id == keep_book_id:
                continue
            try:
                trashed = self.trash_book(
                    book_id, safety, root,
                    reason=f"查重重复：保留《{result['title'] or '未命名'}》",
                )
                result["dropped"].append(trashed.get("title") or book_id)
                result["failed"].extend(trashed.get("failed") or [])
            except Exception as exc:  # noqa: BLE001
                result["failed"].append(f"{book_id}：{exc}")

        # 3) 保留本清掉「疑似同一本书/查重」这条原因；还有别的问题就继续留在待确认
        with self.db.session() as s:
            book = s.get(Book, keep_book_id)
            if book is not None:
                parts = [p.strip() for p in (book.confirm_reason or "").split("；") if p.strip()]
                stays = [p for p in parts if "疑似同一本书" not in p and "查重" not in p]
                book.confirm_reason = "；".join(stays)[:255]
                book.needs_confirm = bool(stays)
                book.confirmed = not bool(stays)
                result["needs_confirm"] = bool(book.needs_confirm)

        audit(self.db, "library", "duplicate_choose",
              f"查重定版《{result['title']}》：保留 {result['kept'] or '—'}，"
              f"其余 {len(result['dropped'])} 本移入回收站",
              detail="；".join(result["dropped"]) or "无其它同名书")
        return result

    def apply_duplicate_choices(self, keeps: list[dict], other_book_ids: list[str],
                                safety=None, library_root=None) -> dict:
        """查重定版（可同时留多本）：一组里勾中的候选各自定版，没勾的整本进回收站。

        一个「疑似重复」组里常常不是两本对一本：比如《"艳鬼"》里某一本自己就有 4 个版本，
        另一本才是撞名的不同书。只允许留一本就会把该留的那本也送进回收站，
        所以这里按「勾中几本就留几本」处理。
        """
        from ..core.logs import audit

        result = {"kept": [], "kept_book_ids": [], "dropped": [], "failed": [],
                  "needs_confirm": {}}
        root = Path(library_root) if library_root else Path(
            getattr(self, "library_root", "") or ".")
        kept_book_ids: list[str] = []
        for item in keeps or []:
            book_id = str(item.get("book_id") or "")
            file_id = str(item.get("file_id") or "")
            if not book_id or not file_id:
                result["failed"].append("有保留项缺少书籍或文件")
                continue
            kept_book_ids.append(book_id)
            # 这一本内部如果还有多个版本，先按版本规则留勾中的这一版
            try:
                inner = self.apply_version_choice(book_id, file_id, safety, root)
                result["kept"].append(inner.get("kept") or "")
                result["failed"].extend(inner.get("failed") or [])
            except Exception as exc:  # noqa: BLE001
                result["failed"].append(f"{book_id} 内部定版失败：{exc}")

        # 没勾中的候选整本进回收站，记录保留、可恢复
        for book_id in dict.fromkeys(other_book_ids or []):
            if book_id in kept_book_ids:
                continue
            try:
                trashed = self.trash_book(
                    book_id, safety, root,
                    reason="查重重复：保留勾中的候选",
                )
                result["dropped"].append(trashed.get("title") or book_id)
                result["failed"].extend(trashed.get("failed") or [])
            except Exception as exc:  # noqa: BLE001
                result["failed"].append(f"{book_id}：{exc}")

        # 留下的每本都清掉「疑似同一本书/查重」；还有别的问题就继续留在待确认
        with self.db.session() as s:
            for book_id in kept_book_ids:
                book = s.get(Book, book_id)
                if book is None:
                    continue
                parts = [p.strip() for p in (book.confirm_reason or "").split("；") if p.strip()]
                stays = [p for p in parts if "疑似同一本书" not in p and "查重" not in p]
                book.confirm_reason = "；".join(stays)[:255]
                book.needs_confirm = bool(stays)
                book.confirmed = not bool(stays)
                result["needs_confirm"][book_id] = bool(book.needs_confirm)

        result["kept_book_ids"] = kept_book_ids
        # 一组里留下多本 = 人工认定它们其实是不同的书。必须落成「已确认不同」，
        # 否则查重是全库重算，下次扫描还会把这组原样凑回来（上次 599 本重扫就是这么来的）。
        if len(kept_book_ids) >= 2:
            result["distinct_pairs"] = self.record_distinct_group(
                kept_book_ids, "查重定版：同一组里保留多本，确认不同")
        audit(self.db, "library", "duplicate_choose_many",
              f"查重定版：保留 {len(result['kept_book_ids'])} 本，"
              f"其余 {len(result['dropped'])} 本移入回收站",
              detail="；".join(result["dropped"]) or "无其它同名书")
        return result

    # ---------- 单本编辑 ----------
    def book_edit_info(self, book_id: str) -> dict | None:
        """编辑弹窗前取现状：当前书名/作者/完结、本地文件在不在、云端有哪些旧路径。"""
        from ..constants import LocationKind

        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                return None
            local, cloud = [], []
            originals: list[dict] = []
            for content in book.contents:
                for file_row in content.files:
                    name = (file_row.original_name or "").strip()
                    if name:
                        try:
                            name = decode_mojibake(name)
                        except Exception:  # noqa: BLE001
                            pass
                        originals.append({
                            "name": name,
                            "format": file_row.format or "",
                            "is_current": bool(file_row.is_current),
                        })
                    for loc in file_row.locations:
                        if loc.kind == LocationKind.LOCAL:
                            local.append({
                                "path": loc.path,
                                "exists": Path(loc.path).exists(),
                                "name": file_row.current_name or Path(loc.path).name,
                                "format": file_row.format,
                            })
                        elif loc.kind == LocationKind.CLOUD:
                            cloud.append({"path": loc.path, "state": loc.state, "size": loc.size})
            return {
                "book_id": book.book_id,
                "title": book.title,
                "author": book.author,
                "completion": book.completion,
                "update_seq": int(book.update_seq or 0),
                "tags": [item["t"] for item in tagging.parse_json(book.tags)],
                "tag_groups": {item["t"]: item["g"] for item in tagging.parse_json(book.tags)},
                "summary": book.summary or "",
                "local": local,
                "cloud": cloud,
                "originals": originals,
                "local_exists": any(item["exists"] for item in local),
                "has_cloud": bool(cloud),
            }

    def update_book_info(
        self, book_id: str, title: str, author: str, completion: str,
        safety=None, rename_local: bool = True, update_seq: int | str | None = None,
        tags: str | None = None, summary: str | None = None,
    ) -> dict:
        """改书名/作者/完结/更新至/标签/简介。本地文件在 → 按新规范名重命名；云端旧名只提示、不自动改。"""
        from ..core.logs import audit

        title = (title or "").strip()
        author = clean_author(author or "")
        if not title:
            raise ValueError("书名不能为空")
        seq = 0
        if update_seq not in (None, ""):
            text = str(update_seq).strip().lstrip("更")
            seq = int(text) if text.isdigit() else 0
        result = {"title": "", "author": "", "completion": "", "update_seq": seq,
                  "renamed": [], "failed": [], "cloud_paths": [], "local_exists": False}
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                raise ValueError("书籍不存在")
            old_title, old_author = book.title, book.author
            book.title = title[:255]
            book.author = author[:255]
            book.completion = completion
            book.update_seq = int(seq)
            book.update_source = "手动填写" if seq else ""
            if tags is not None:
                book.tags = tagging.as_json(tagging.normalize_manual(tags))
            if summary is not None:
                book.summary = (summary or "").strip()[:2000]
            if seq and completion != Completion.UNFINISHED:
                book.completion = Completion.UNFINISHED   # 有更号就是连载书
            result["title"], result["author"] = book.title, book.author
            result["completion"] = book.completion
            for content in book.contents:
                for file_row in content.files:
                    for loc in file_row.locations:
                        if loc.kind == LocationKind.CLOUD:
                            result["cloud_paths"].append(loc.path)
                        elif loc.kind == LocationKind.LOCAL and Path(loc.path).exists():
                            result["local_exists"] = True
        self._pending_cache.clear()

        if rename_local and safety is not None:
            result["renamed"] = self.rename_current_files(book_id, safety)
        audit(self.db, "library", "edit_book",
              f"编辑《{old_title}》by {old_author or '空'} → 《{title}》by {author or '空'}（{completion}）",
              detail="；".join(result["renamed"]) or "仅改元数据")
        return result


    # ---------- 标签 / 简介 ----------
    def apply_tags(self, book_id: str, head: str, original: str = "") -> dict:
        """按正文首段与原始文件名识别标签；简介只在空的时后补，不覆盖手改内容。"""
        tags = tagging.extract_tags(head or "", original or "")
        summ = tagging.summary_of(head or "")
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                return {"tags": [], "summary": ""}
            book.tags = tagging.as_json(tags)
            if summ and not (book.summary or "").strip():
                book.summary = summ
        return {"tags": [item["t"] for item in tags], "summary": summ}

    def regex_edit_books(self, book_ids: list[str], pattern: str, replacement: str = "",
                         target: str = "title", safety=None, rename: bool = True,
                         progress=None, should_stop=None, use_rules: bool = False) -> dict:
        """对选中书籍的书名/作者批量做正则替换。

        target: title / author / both。replacement 留空就是删除匹配内容。
        正则按 Python re 语法；替换里可以用 \\1、\\g<name>。
        use_rules=True 时不看 pattern，直接按「规则与词库」里启用的文件名规则逐条清洗。
        改完可按规范名重命名本地当前文件（rename=False 则只改数据库）。
        """
        import re as _re

        if not book_ids:
            raise ValueError("没有选中书")
        if target not in ("title", "author", "both"):
            raise ValueError("target 只能是 title / author / both")
        regex = None
        if use_rules:
            if self.rules is None:
                raise ValueError("规则库不可用")
            if not self.rules.enabled_rules("filename"):
                raise ValueError("没有启用的文件名规则")
        else:
            if not (pattern or "").strip():
                raise ValueError("正则不能为空")
            try:
                regex = _re.compile(pattern)
                # 空串先跑一次，提前把非法的 \\1 / \\g<name> 引用挡在写库之前
                regex.sub(replacement, "")
            except _re.error as exc:
                raise ValueError(f"正则无效：{exc}") from exc

        changed_ids: list[str] = []
        changes: list[dict] = []
        skipped: list[str] = []
        named_ids: list[str] = []
        total = len(book_ids)
        with self.db.session() as s:
            for index, book_id in enumerate(book_ids, 1):
                if should_stop and should_stop():
                    total = index - 1
                    break
                book = s.get(Book, book_id)
                if book is None or book.deleted_at is not None:
                    skipped.append("书籍不存在或已进回收站")
                    continue
                old_title = book.title or ""
                old_author = book.author or ""
                new_title, new_author = old_title, old_author
                if target in ("title", "both"):
                    if use_rules:
                        new_title = self.rules.apply(old_title, target="filename")
                    else:
                        new_title = regex.sub(replacement, old_title)
                    new_title = re.sub(r"\s{2,}", " ", new_title).strip()
                    if not new_title:
                        skipped.append(f"{old_title}：书名被替换为空，已跳过")
                        new_title = old_title
                if target in ("author", "both"):
                    if use_rules:
                        new_author = self.rules.apply(old_author, target="filename")
                    else:
                        new_author = regex.sub(replacement, old_author)
                    new_author = re.sub(r"\s{2,}", " ", new_author)
                    new_author = clean_author(new_author)
                row_changed = False
                if new_title != old_title:
                    book.title = new_title[:255]
                    book.title_source = "总规则" if use_rules else "批量正则"
                    row_changed = True
                if new_author != old_author:
                    book.author = new_author[:255]
                    book.author_source = "总规则" if use_rules else "批量正则"
                    row_changed = True
                if row_changed:
                    changed_ids.append(book_id)
                    changes.append({"book_id": book_id, "old_title": old_title,
                                    "new_title": new_title, "old_author": old_author,
                                    "new_author": new_author})
                if progress and (index % 50 == 0 or index == total):
                    progress(index, total)

        renamed: list[str] = []
        rename_failed: list[str] = []
        if rename and safety is not None:
            for index, book_id in enumerate(changed_ids, 1):
                if should_stop and should_stop():
                    break
                try:
                    got = self.rename_current_files(book_id, safety)
                    if got:
                        renamed.extend(got)
                except Exception as exc:  # noqa: BLE001
                    rename_failed.append(f"{book_id}：{exc}")
                if progress and changed_ids and index == len(changed_ids):
                    progress(total, total)
        from ..core.logs import audit

        detail = "；".join(
            f"{c['old_title']}→{c['new_title']}" if c["old_title"] != c["new_title"]
            else f"{c['old_author']}→{c['new_author']}"
            for c in changes[:20]
        )
        audit(self.db, "library", "regex_edit",
              f"批量正则：{len(changed_ids)}/{total} 本修改，重命名 {len(renamed)} 个文件",
              detail=detail + ("；…" if len(changes) > 20 else ""))
        return {"total": total, "changed": len(changed_ids), "ids": changed_ids,
                "changes": changes, "skipped": skipped,
                "renamed": renamed, "rename_failed": rename_failed}

    def retag_books(self, book_ids: list[str] | None = None, progress=None,
                    limit_summary: int = 300, should_stop=None,
                    only_empty: bool = False) -> dict:
        """批量（重）识别标签与简介。book_ids 为空表示全库在用书籍。

        先算完再一次性 executemany 写库：一万本逐本开 session 要几分钟，这样几秒。
        should_stop 返回 True 时中止，已算出的部分仍然写库。
        only_empty 为 True 时只补当前没有标签的书，不覆盖已有（含手工改过的）标签。
        """
        ids = set(book_ids or [])
        with self.db.session() as s:
            rows = list(s.execute(text("""
                SELECT b.book_id, f.head_sample, f.original_name, b.tags, b.summary
                  FROM books b
                  LEFT JOIN book_contents c ON c.book_id = b.book_id
                  LEFT JOIN book_files f ON f.content_id = c.content_id AND f.is_current = 1
                 WHERE b.deleted_at IS NULL
            """)))
        items: dict[str, tuple[str, str, str, str]] = {}
        for book_id, head, original, existing, summary in rows:
            if ids and book_id not in ids:
                continue
            if book_id in items:
                continue
            items[book_id] = (head or "", original or "", existing or "", summary or "")
        total = len(items)
        tag_rows, sum_rows = [], []
        tagged = with_summary = 0
        for index, (book_id, (head, original, existing, summary)) in enumerate(items.items(), 1):
            if should_stop and should_stop():
                total = index - 1
                break
            tags = tagging.extract_tags(head, original, summary)
            summ = tagging.summary_of(head, limit_summary)
            # only_empty：已有标签的书跳过；新算为空也不写空串覆盖。
            if only_empty and (existing.strip() or not tags):
                pass
            else:
                tag_rows.append((tagging.as_json(tags), book_id))
            if summ:
                sum_rows.append((summ, book_id))
            if tags:
                tagged += 1
            if summ:
                with_summary += 1
            if progress and (index % 500 == 0 or index == total):
                progress(index, total)
        with self.db.session() as s:
            if tag_rows:
                if only_empty:
                    s.execute(text("UPDATE books SET tags=:tags WHERE book_id=:book_id "
                                   "AND coalesce(tags,'')=''"),
                              [{"tags": t, "book_id": b} for t, b in tag_rows])
                else:
                    s.execute(text("UPDATE books SET tags=:tags WHERE book_id=:book_id"),
                              [{"tags": t, "book_id": b} for t, b in tag_rows])
            # 简介不覆盖已经手写过的内容，只补空
            if sum_rows:
                s.execute(text("UPDATE books SET summary=:summary "
                               "WHERE book_id=:book_id AND coalesce(summary,'')=''"),
                          [{"summary": sm, "book_id": b} for sm, b in sum_rows])
        from ..core.logs import audit

        audit(self.db, "library", "retag",
              f"标签识别：{tagged}/{total} 本有标签，{with_summary} 本有简介")
        return {"total": total, "tagged": tagged, "summary": with_summary, "done": total}

    def tag_counts(self) -> list[tuple[str, int]]:
        """标签 → 本数，给筛选下拉用（按库指纹缓存，别每次刷新都解析一万条 JSON）。"""
        stamp = self._db_stamp()
        cached = self._tag_counts_cache.get(stamp)
        if cached is not None:
            return list(cached)
        counts: dict[str, int] = {}
        with self.db.session() as s:
            for (raw,) in s.execute(text("SELECT tags FROM books WHERE deleted_at IS NULL")):
                for item in tagging.parse_json(raw):
                    counts[item["t"]] = counts.get(item["t"], 0) + 1
        ordered = [t for _g, t, _a in tagging.TAXONOMY]
        rank = {t: i for i, t in enumerate(ordered)}
        result = sorted(counts.items(), key=lambda kv: (rank.get(kv[0], len(rank)), -kv[1]))
        if len(self._tag_counts_cache) > 3:
            self._tag_counts_cache.clear()
        self._tag_counts_cache[stamp] = result
        return list(result)

    def flag_confirm(self, book_id: str, reason: str) -> None:
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                return
            book.needs_confirm = True
            reasons = [r for r in (book.confirm_reason or "").split("；") if r]
            if reason and reason not in reasons:
                reasons.append(reason)
            book.confirm_reason = "；".join(reasons)[:255]

    def add_candidates(self, book_id: str, candidates: list[dict]) -> None:
        if not candidates:
            return
        with self.db.session() as s:
            for cand in candidates:
                value = str(cand.get("value", "")).strip()
                if not value:
                    continue
                exists = (
                    s.query(Candidate)
                    .filter(Candidate.book_id == book_id, Candidate.field == cand.get("field", "title"),
                            Candidate.value == value)
                    .first()
                )
                if exists:
                    continue
                s.add(
                    Candidate(
                        book_id=book_id,
                        field=cand.get("field", "title"),
                        value=value[:2000],
                        source_kind=str(cand.get("source_kind", ""))[:40],
                        confidence=float(cand.get("confidence", 0)),
                    )
                )


    # ---------- 清单导出 ----------
    def export_list(self, target: str | Path, fmt: str = "csv") -> tuple[bool, str]:
        rows = self.list_books()
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            if fmt == "json":
                payload = [
                    {k: (str(v) if hasattr(v, "isoformat") else v) for k, v in row.items()}
                    for row in rows
                ]
                target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            elif fmt == "csv":
                with open(target, "w", encoding="utf-8-sig", newline="") as fh:
                    writer = csv.writer(fh)
                    writer.writerow(["书名", "作者", "完结状态", "标签", "格式", "字数", "章节数", "云端", "备份", "待确认"])
                    for row in rows:
                        writer.writerow([
                            row["title"], row["author"], row["completion"], row.get("tag_text", ""),
                            row["formats"],
                            row["chars"], row["chapters"], row["cloud"], row["backup"],
                            "是" if row["needs_confirm"] else "否",
                        ])
            else:
                return False, f"暂不支持的导出格式：{fmt}"
        except Exception as exc:  # noqa: BLE001
            return False, f"导出失败：{exc}"
        return True, f"已导出 {len(rows)} 条记录到 {target}"

    def finalize_files(self, book_id: str, safety, library_root) -> list[str]:
        """确认后归档：把文件从「_待确认」移到正式书库目录，并按最终书名/作者改名。"""
        changes: list[str] = []
        root = Path(library_root)
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                return changes
            target_dir = root / (sanitize(book.title) or "未命名")
            target_dir.mkdir(parents=True, exist_ok=True)
            for content in book.contents:
                for file_row in content.files:
                    if not file_row.is_current:
                        continue
                    new_name = build_name(
                        book.title, book.author,
                        [t for t in (file_row.version_tag or "").split("、") if t],
                        content.kind, file_row.format,
                    )
                    for loc in file_row.locations:
                        if loc.kind != LocationKind.LOCAL:
                            continue
                        old_path = Path(loc.path)
                        if not old_path.exists():
                            continue
                        dest = target_dir / new_name
                        if old_path.parent == target_dir and old_path.name == new_name:
                            continue
                        if dest.exists() and dest != old_path:
                            dest = safety.unique_path(dest)
                        try:
                            new_path = safety.move(
                                old_path, dest,
                                reason=f"确认后归档到书库（{old_path.name}）",
                            )
                        except Exception as exc:  # noqa: BLE001
                            changes.append(f"归档失败：{exc}")
                            continue
                        loc.path = str(new_path)
                        file_row.current_name = new_path.name
                        changes.append(f"{old_path.parent.name}/{old_path.name} → {new_path.parent.name}/{new_path.name}")
        for pending_dir in (root / "_待确认").glob("*"):
            if pending_dir.is_dir() and not any(pending_dir.iterdir()):
                try:
                    pending_dir.rmdir()
                except OSError:
                    pass
        return changes

    def rename_current_files(self, book_id: str, safety) -> list[str]:
        """书名/作者修改后，把当前文件重命名到新规范名。返回变更描述。"""
        changes: list[str] = []
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                return changes
            for content in book.contents:
                for file_row in content.files:
                    if not file_row.is_current:
                        continue
                    new_name = build_name(
                        book.title, book.author,
                        [t for t in (file_row.version_tag or "").split("、") if t],
                        content.kind, file_row.format,
                    )
                    if new_name == file_row.current_name:
                        continue
                    for loc in file_row.locations:
                        if loc.kind != LocationKind.LOCAL:
                            continue
                        old_path = Path(loc.path)
                        if not old_path.exists():
                            continue
                        target = old_path.parent / new_name
                        if target.exists() and target != old_path:
                            # 裸名被同书的旧版本文件占着：旧文件按自己的版本号改名让位
                            self._vacate_name(book, file_row, target, safety, changes)
                        try:
                            new_path = safety.move(old_path, target, reason=f"按规范重命名（{old_path.name}）")
                        except Exception as exc:  # noqa: BLE001
                            changes.append(f"重命名失败：{exc}")
                            continue
                        loc.path = str(new_path)
                        file_row.current_name = new_path.name
                        changes.append(f"{old_path.name} → {new_path.name}")
        return changes

    def _vacate_name(self, book, keep_file, target: Path, safety, changes: list[str]) -> None:
        """当前版本要占的裸名被同书旧版本占着时，把旧文件按自己的版本标签改名让位。

        旧文件没有版本标签就不动（交给 safety.move 的唯一名兜底），避免误改别的书。
        """
        for content in book.contents:
            for other in content.files:
                if other.file_id == keep_file.file_id:
                    continue
                tags = [t for t in (other.version_tag or "").split("、") if t]
                if not tags:
                    continue
                for oloc in other.locations:
                    if oloc.kind != LocationKind.LOCAL:
                        continue
                    if Path(oloc.path) != target:
                        continue
                    vname = versioned_name(book.title, book.author, tags, content.kind, other.format)
                    if vname == target.name:
                        continue
                    try:
                        moved = safety.move(target, target.parent / vname, reason=f"旧版本让位（{target.name}）")
                    except Exception as exc:  # noqa: BLE001
                        changes.append(f"旧版本让位失败：{exc}")
                        return
                    oloc.path = str(moved)
                    other.current_name = moved.name
                    changes.append(f"旧版本让位：{target.name} → {moved.name}")

    def vacate_local_path(self, target: Path, safety) -> list[str]:
        """导入落盘前，如果目标路径已被同书的旧版本占着，把旧文件按版本号改名让位。

        只处理同一本书的旧版本；占用者是别的书就不动，交由 safety.move 的唯一名兜底。
        """
        changes: list[str] = []
        if not target.exists():
            return changes
        with self.db.session() as s:
            loc = (
                s.query(FileLocation)
                .filter(FileLocation.path == str(target), FileLocation.kind == LocationKind.LOCAL)
                .order_by(FileLocation.created_at.desc())
                .first()
            )
            if loc is None:
                return changes
            file_row = s.get(BookFile, loc.file_id)
            if file_row is None:
                return changes
            content = s.get(BookContent, file_row.content_id)
            book = s.get(Book, content.book_id) if content else None
            if book is None:
                return changes
            tags = [t for t in (file_row.version_tag or "").split("、") if t]
            if not tags:
                return changes
            vname = versioned_name(book.title, book.author, tags, content.kind, file_row.format)
            if vname == target.name:
                return changes
            try:
                moved = safety.move(target, target.parent / vname, reason=f"旧版本让位（{target.name}）")
            except Exception as exc:  # noqa: BLE001
                changes.append(f"旧版本让位失败：{exc}")
                return changes
            loc.path = str(moved)
            file_row.current_name = moved.name
            changes.append(f"旧版本让位：{target.name} → {moved.name}")
        return changes

    # ---------- 回收站 ----------
    TRASH_DIR = "_回收站"

    def trash_book(self, book_id: str, safety, library_root, reason: str = "") -> dict:
        """把一本书移进回收站：本地文件挪到 <书库>/_回收站/<时间>_<书名>/，记录标记 deleted_at。

        数据库记录不删除，随时能恢复；云端副本一律不动。
        """
        from datetime import datetime, timezone

        from ..core.logs import audit

        root = Path(library_root)
        result = {"title": "", "moved": [], "missing": [], "failed": []}
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                raise ValueError("书籍不存在")
            if book.deleted_at is not None:
                raise ValueError("这本书已经在回收站里")
            title = book.title or "未命名"
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            folder = root / self.TRASH_DIR / f"{stamp}_{sanitize(title) or '未命名'}"
            result["title"] = title
            moved_targets: list[tuple[object, str]] = []
            origin_parents: set[Path] = set()
            for content in book.contents:
                for file_row in content.files:
                    for loc in file_row.locations:
                        if loc.kind != LocationKind.LOCAL:
                            continue
                        path = Path(loc.path)
                        if not path.exists():
                            result["missing"].append(loc.path)
                            continue
                        if safety is None:
                            result["failed"].append(f"{path}：缺少安全层，未移动")
                            continue
                        try:
                            folder.mkdir(parents=True, exist_ok=True)
                            new_path = safety.move(
                                path, folder / path.name,
                                reason=f"移入回收站（{title}）",
                            )
                        except Exception as exc:  # noqa: BLE001
                            result["failed"].append(f"{path}：{exc}")
                            continue
                        origin_parents.add(path.parent)
                        moved_targets.append((loc, str(new_path)))
                        result["moved"].append(str(new_path))
            for loc, new_path in moved_targets:
                loc.path = new_path
                loc.state = "trashed"
            book.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None)
            book.trash_reason = reason[:255]
            # 回收站只做暂存：进这里的都是重复副本或明确不要的书，不再打「待归档」，
            # 免得把垃圾压进 ZIP 归档包。要备份的书走正常归档，不从回收站归档。
            book.needs_archive = False

        # 原来的书名目录空了就删掉，别留一堆空壳
        for old_parent in origin_parents:
            self._prune_empty_dirs(old_parent, root)

        audit(self.db, "library", "trash_book",
              f"移入回收站《{result['title']}》：移动 {len(result['moved'])} 个文件", level="WARNING")
        return result

    def list_trash(self) -> list[dict]:
        """回收站列表。

        以前逐本走 ORM 懒加载 contents→files→locations，再对每个本地文件
        Path.exists() 一次；530 本要 750–950ms，而回收站页每 2 秒就刷一次。
        改成一条 SQL 聚合：本地文件「还在不在」直接看 location.state
        （归档删除/清理/待删的记作不在），不再逐个碰磁盘。
        """
        sql = text(
            """
            SELECT b.book_id, b.title, b.author, b.completion, b.deleted_at,
                   b.trash_reason, b.archive_name,
                   COALESCE(agg.local_total, 0)   AS local_total,
                   COALESCE(agg.local_present, 0) AS local_present,
                   COALESCE(agg.cloud_total, 0)   AS cloud_total,
                   agg.cloud_state
              FROM books b
              LEFT JOIN (
                   SELECT c.book_id,
                          SUM(CASE WHEN l.kind = 'local' THEN 1 ELSE 0 END) AS local_total,
                          SUM(CASE WHEN l.kind = 'local'
                                    AND l.state NOT IN ('archived_deleted', 'cleaned', 'pending_delete')
                                   THEN 1 ELSE 0 END) AS local_present,
                          SUM(CASE WHEN l.kind = 'cloud' THEN 1 ELSE 0 END) AS cloud_total,
                          MAX(CASE WHEN l.kind = 'cloud' THEN l.state END) AS cloud_state
                     FROM book_contents c
                     JOIN book_files f ON f.content_id = c.content_id
                     JOIN file_locations l ON l.file_id = f.file_id
                    WHERE c.book_id IN (SELECT book_id FROM books WHERE deleted_at IS NOT NULL)
                    GROUP BY c.book_id
              ) agg ON agg.book_id = b.book_id
             WHERE b.deleted_at IS NOT NULL
             ORDER BY b.deleted_at DESC
            """
        )
        with self.db.session() as s:
            rows = s.execute(sql).all()
        out = []
        for row in rows:
            local_total = int(row.local_total or 0)
            local_present = int(row.local_present or 0)
            # 这条 SQL 走的是原生 text()，SQLite 把 DATETIME 原样回成字符串；
            # 界面拿它 strftime 会 AttributeError，整页填到一半就断（表现为表格全空）。
            deleted_at = row.deleted_at
            if isinstance(deleted_at, str):
                try:
                    deleted_at = datetime.fromisoformat(deleted_at)
                except ValueError:
                    deleted_at = None
            # 库里存 UTC，列表上要给人看本地时间
            deleted_at = as_local_time(deleted_at)
            out.append({
                "book_id": row.book_id,
                "title": row.title,
                "author": row.author,
                "completion": row.completion,
                "deleted_at": deleted_at,
                "trash_reason": row.trash_reason,
                "files": f"{local_present}/{local_total}" if local_total else "无本地文件",
                "cloud": _cloud_trash_label(row.cloud_total, row.cloud_state),
                "needs_archive": False,
                "archive_name": row.archive_name or "",
            })
        return out

    def restore_book(self, book_id: str, safety, library_root) -> dict:
        """从回收站恢复：文件挪回 <书库>/<书名>/，清掉 deleted_at。"""
        from ..core.logs import audit

        root = Path(library_root)
        result = {"title": "", "restored": [], "failed": []}
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                raise ValueError("书籍不存在")
            if book.deleted_at is None:
                raise ValueError("这本书不在回收站里")
            title = book.title or "未命名"
            dest_dir = root / (sanitize(title) or "未命名")
            result["title"] = title
            restored: list[tuple[object, str, bool]] = []
            for content in book.contents:
                for file_row in content.files:
                    for loc in file_row.locations:
                        if loc.kind != LocationKind.LOCAL or loc.state != "trashed":
                            continue
                        path = Path(loc.path)
                        if not path.exists():
                            result["failed"].append(f"{path}：回收站里已找不到该文件")
                            continue
                        if safety is None:
                            result["failed"].append(f"{path}：缺少安全层，未恢复")
                            continue
                        dest = dest_dir / path.name
                        existed = dest.exists()
                        try:
                            dest_dir.mkdir(parents=True, exist_ok=True)
                            if existed:
                                dest = safety.unique_path(dest)
                            new_path = safety.move(path, dest, reason=f"从回收站恢复（{title}）")
                        except Exception as exc:  # noqa: BLE001
                            result["failed"].append(f"{path}：{exc}")
                            continue
                        restored.append((loc, str(new_path), existed))
                        result["restored"].append(str(new_path))
            for loc, new_path, existed in restored:
                loc.path = new_path
                loc.state = "pending"
                if existed:
                    loc.note = (loc.note or "") + "｜恢复时同名已存在，已加序号"
            book.deleted_at = None
            book.trash_reason = ""
            book.needs_archive = False   # 恢复即取消待归档标记
            # 恢复后仍需人工看一眼（书名/作者可能与书库里同名的书重名）
            if any(existed for _loc, _p, existed in restored):
                book.needs_confirm = True
                book.confirm_reason = "从回收站恢复时发现书库里有同名文件，已重命名，请核对"

        # 云端如果跟着进了回收站隔离目录，这里挪回正式目录
        restore_cloud = getattr(self, "cloud_restore", None)
        if restore_cloud is not None:
            try:
                result["cloud"] = restore_cloud(book_id)
            except Exception as exc:  # noqa: BLE001 - 云端恢复失败不影响本地恢复
                result["failed"].append(f"云端挪回失败：{exc}")

        audit(self.db, "library", "restore_book",
              f"从回收站恢复《{result['title']}》：恢复 {len(result['restored'])} 个文件", level="WARNING")
        return result

    def purge_book(self, book_id: str, safety, library_root, delete_cloud=None) -> dict:
        """彻底删除（清空回收站）：删本地文件（含回收站里的）+ 删数据库记录。

        默认云端不动。传入 delete_cloud 回调时，删除 DB 记录前先把云端路径交给它删，
        回调签名 delete_cloud(paths) -> (已删路径列表, 失败说明列表)。
        """
        from ..core.logs import audit

        result = {"title": "", "deleted_files": [], "failed": [],
                  "cloud_deleted": [], "cloud_kept": []}
        cloud_paths: list[str] = []
        with self.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                raise ValueError("书籍不存在")
            result["title"] = book.title
            paths = [loc.path for content in book.contents for file_row in content.files
                     for loc in file_row.locations if loc.kind == LocationKind.LOCAL]
            cloud_paths = [loc.path for content in book.contents for file_row in content.files
                           for loc in file_row.locations if loc.kind == LocationKind.CLOUD]

        root = Path(library_root).resolve()
        for raw in paths:
            path = Path(raw)
            if not path.exists():
                continue
            try:
                resolved = path.resolve()
                if root not in resolved.parents:
                    result["failed"].append(f"{path}：不在书库目录内，拒绝删除")
                    continue
                force_unlink(path)
                result["deleted_files"].append(raw)
            except Exception as exc:  # noqa: BLE001
                result["failed"].append(f"{path}：{exc}")

        if delete_cloud and cloud_paths:
            try:
                ok, bad = delete_cloud(list(cloud_paths))
                result["cloud_deleted"] = list(ok)
                done = set(ok)
                result["cloud_kept"] = [p for p in cloud_paths if p not in done]
                result["failed"].extend(bad)
            except Exception as exc:  # noqa: BLE001
                result["cloud_kept"] = list(cloud_paths)
                result["failed"].append(f"云端删除失败：{exc}")

        with self.db.session() as s:
            s.query(Candidate).filter(Candidate.book_id == book_id).delete()
            book = s.get(Book, book_id)
            if book is not None:
                s.delete(book)

        # 归档索引同步剔掉，否则「库里没了、索引里还在」，手机端还能摸到
        archive = getattr(self, "archive", None)
        if archive is not None:
            try:
                result["archive_removed"] = archive.drop_index_entries([book_id])
            except Exception as exc:  # noqa: BLE001 - 索引剔失败不影响删除本身
                result["failed"].append(f"归档索引剔除失败：{exc}")

        self._prune_trash_dirs(library_root)
        cloud_note = (f"云端删除 {len(result['cloud_deleted'])} 个"
                      if delete_cloud else "云端保留")
        audit(self.db, "library", "purge_book",
              f"彻底删除《{result['title']}》：删除 {len(result['deleted_files'])} 个本地文件，{cloud_note}",
              level="WARNING")
        return result

    def purge_all_trash(self, safety, library_root, delete_cloud=None) -> dict:
        total = {"books": 0, "files": 0, "cloud": 0, "failed": []}
        for row in self.list_trash():
            try:
                result = self.purge_book(row["book_id"], safety, library_root,
                                         delete_cloud=delete_cloud)
            except Exception as exc:  # noqa: BLE001
                total["failed"].append(f"{row['title']}：{exc}")
                continue
            total["books"] += 1
            total["files"] += len(result["deleted_files"])
            total["cloud"] += len(result["cloud_deleted"])
            total["failed"].extend(result["failed"])
        return total

    @staticmethod
    def _prune_empty_dirs(start, root) -> None:
        """从 start 一路向上删空目录，止于 root（root 本身永不删）。"""
        root = Path(root).resolve()
        parent = Path(start).resolve()
        while parent != root and root in parent.parents:
            try:
                if any(parent.iterdir()):
                    break
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent

    def _prune_trash_dirs(self, library_root) -> None:
        trash_root = Path(library_root) / self.TRASH_DIR
        if not trash_root.exists():
            return
        for child in trash_root.iterdir():
            if child.is_dir() and not any(child.iterdir()):
                try:
                    child.rmdir()
                except OSError:
                    pass

    def _trash_root(self) -> Path:
        return self._library_root() / self.TRASH_DIR

    def _library_root(self) -> Path:
        root = getattr(self, "library_root", None)
        if root is None:
            raise ValueError("未配置书库目录")
        return Path(root)

