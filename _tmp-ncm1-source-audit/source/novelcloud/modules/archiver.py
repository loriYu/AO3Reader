"""本地 ZIP 归档库。

归档规则（与用户确认的方案一致）：
* ``Archive/已完结/A.zip`` … ``Z.zip``、``未完结``、``完结未知`` 各 26 个字母包；
  数字和符号归 ``#`` 包。每个包内平铺文件，另带 ``_包内索引.json``。
* ZIP Deflate level 6；精排版 EPUB 单独进 ``Archive/精排版.zip``（仅存储）。
* 写入流程固定为：复制旧包到临时文件 → 追加 → 校验 → 原子替换。
  任一步失败都丢掉临时文件，旧包和源文件保持原样。
* 归档成功后只把本地位置标成 ``archive_pending_delete``，保留 3 天；
  到期且归档条目可验证时才删本地文件，书库记录与云端副本一律保留。
* 阅读优先从 ZIP 流式读 TXT；EPUB 由上层按需临时解压，不在这里落地。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
import warnings
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from uuid import uuid4

from ..constants import (
    ARCHIVE_CATEGORY_DIRS,
    ARCHIVE_EPUB_PACKAGE,
    ARCHIVE_INDEX_NAME,
    ARCHIVE_INNER_INDEX,
    ARCHIVE_RETAIN_DAYS,
    ARCHIVE_TMP_SUFFIX,
    ARCHIVE_ZIP_COMPRESSLEVEL,
    LocationKind,
)
from ..core.logs import audit, get_logger
from ..core.util import force_unlink, human_size, sha256_file

STAGE_DIR_NAME = "_tmp"
STALE_TMP_SECONDS = 6 * 60 * 60

# 单个归档包的上限：超过就拆号，避免一个 W.zip 动辄四五百 MB、每次更新整包重写。
# 这两个值同时决定「新书该进哪个分包」。
ARCHIVE_MAX_BOOKS = 200
ARCHIVE_MAX_BYTES = 100 * 1024 * 1024

# 同一进程里可能有多个任务线程同时改写归档；索引和包都按路径串行。
_INDEX_LOCK = threading.RLock()
_PACKAGE_LOCKS: dict[str, threading.RLock] = {}
_PACKAGE_LOCKS_GUARD = threading.Lock()


def _package_lock(package: Path) -> threading.RLock:
    key = os.path.normcase(str(package.resolve()))
    with _PACKAGE_LOCKS_GUARD:
        lock = _PACKAGE_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PACKAGE_LOCKS[key] = lock
        return lock


def _unique_temp(package: Path) -> Path:
    """每个写入者用自己的临时文件，避免两个任务抢同一个 ``B.tmp.zip``。"""
    return package.parent / (
        f"{package.stem}.{os.getpid()}.{threading.get_ident()}."
        f"{uuid4().hex[:8]}{ARCHIVE_TMP_SUFFIX}"
    )


def _unlink_quiet(path: Path) -> None:
    """Windows 上杀毒/索引器可能短暂占用临时文件，删不掉也不该让任务失败。"""
    for attempt in range(4):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            if attempt == 3:
                return
            time.sleep(0.2 * (attempt + 1))
        except OSError:
            return



class ArchiveError(Exception):
    """归档前置条件不满足 / 打包失败，需要用户处理。"""


def category_for_completion(completion: str) -> str:
    """数据库里的完结状态 → Archive 下的目录名。"""
    return ARCHIVE_CATEGORY_DIRS.get((completion or "").strip(), "完结未知")


def _first_letter_char(text: str) -> str:
    """跳过前导装饰字符（引号、括号、零宽、方向符、空白），返回第一个字母/数字字符。"""
    import unicodedata

    for ch in text:
        cat = unicodedata.category(ch)
        if cat[0] in ("L", "N"):
            return ch
    return ""


def letter_for_title(title: str) -> str:
    """书名 → A-Z / #。

    取第一个有意义字符所在位置的整段文本做拼音分词（不是只看单字），
    这样「重生」读 chong、「长夜」读 chang、「调教」读 diao、「刹那」读 cha，
    不会再被单字默认读音带偏。英文开头直接取首字母，数字和符号归 #。
    """
    text = (title or "").strip()
    if not text:
        return "#"
    head = _first_letter_char(text)
    if not head:
        return "#"
    if head.isascii():
        letter = head.upper() if head.isalpha() else ""
    else:
        letter = ""
        try:
            from pypinyin import lazy_pinyin

            pos = text.find(head)
            seg = text[pos:] if pos >= 0 else text
            syllables = lazy_pinyin(seg)
            letter = (syllables[0] if syllables else "")[:1].upper()
            if not (len(letter) == 1 and "A" <= letter <= "Z"):
                # 分词首音节不是拉丁字母（比如整段仍是符号）时退回首字符
                syllables = lazy_pinyin(head)
                letter = (syllables[0] if syllables else "")[:1].upper()
        except Exception:  # noqa: BLE001 - 没装 pypinyin 时退化成 ASCII 判断
            letter = ""
    if len(letter) == 1 and "A" <= letter <= "Z":
        return letter
    return "#"


def group_for_title(title: str) -> str:
    """兼容旧调用：返回新的单字母分组名。"""
    return letter_for_title(title)


def package_rel_path(completion: str, title: str) -> str:
    """返回 ``已完结/A.zip`` 这种相对 Archive 根的包路径。"""
    return f"{category_for_completion(completion)}/{letter_for_title(title)}.zip"


def _now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _safe_name(name: str, fallback: str = "未命名.txt") -> str:
    clean = "".join(ch for ch in (name or "") if ch not in '<>:"/\\|?*').strip()
    return clean or fallback


def _base_inner_name(name: str) -> str:
    """去掉重复后缀「 (1)」「 (2)」，用来判断两条是不是同一本书的不同版本。"""
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    import re as _re

    stem = _re.sub(r"\s*[\(（]\d+[\)）]$", "", stem)
    return stem + (dot + ext if dot else "")


def _unique_inner_name(existing: set[str], name: str, suffix: str) -> str:
    safe = _safe_name(name, "未命名.txt")
    if not Path(safe).suffix:
        safe = f"{safe}{suffix}"
    candidate = safe
    index = 1
    while candidate.lower() in existing:
        candidate = f"{Path(safe).stem} ({index}){Path(safe).suffix}"
        index += 1
    existing.add(candidate.lower())
    return candidate


class ArchiveService:
    """本地 ZIP 归档：追加 / 校验 / 索引 / 延迟删除。"""

    def __init__(self, ctx):
        self.ctx = ctx
        self.log = get_logger("novelcloud.archive")
        self._orphan_dropped = 0
        # 归档索引缓存：书库页每 2 秒都要问一次「哪些书已归档」，
        # 之前每次都把 2 万多条的 archive_index.json 重读重解析一遍（约 250ms）。
        # 用 mtime+size 判断文件有没有变，变了才重读。
        self._index_cache_key: tuple | None = None
        self._index_cache: dict | None = None
        self._archived_ids_key: tuple | None = None
        self._archived_ids: set[str] | None = None

    # ---------- 前置 ----------
    def available(self) -> tuple[bool, str]:
        return True, f"内置 ZIP 引擎已就绪（Deflate {ARCHIVE_ZIP_COMPRESSLEVEL}，无需 7-Zip）"

    def seven_zip(self) -> str | None:
        """旧界面/旧脚本兼容用；ZIP 归档本身不再依赖 7-Zip。"""
        from .archive import find_seven_zip

        return find_seven_zip(self.ctx.config.get("seven_zip_path", ""))

    def root(self) -> Path:
        custom = (self.ctx.config.get("archive_root") or "").strip()
        if custom:
            return Path(custom)
        return Path(self.ctx.config.dir("archive"))

    def stage_root(self) -> Path:
        return self.root() / STAGE_DIR_NAME

    def index_path(self) -> Path:
        return self.root() / ARCHIVE_INDEX_NAME

    def retain_days(self) -> int:
        try:
            return max(0, int(self.ctx.config.get("retain_local_days", ARCHIVE_RETAIN_DAYS)))
        except Exception:  # noqa: BLE001
            return ARCHIVE_RETAIN_DAYS

    # ---------- 分包选择 ----------
    # 大包按 ``W.zip`` → ``W-01.zip``、``W-02.zip`` … 拆号；新书优先塞还有余量的号。
    @staticmethod
    def package_prefix(category: str, letter: str) -> str:
        return f"{category}/{letter}"

    @classmethod
    def package_matches(cls, package_rel: str, category: str, letter: str) -> bool:
        """``W.zip`` / ``W-01.zip`` 都算 W 组；``WX.zip`` 不算。"""
        prefix = cls.package_prefix(category, letter)
        if not package_rel.startswith(prefix):
            return False
        tail = package_rel[len(prefix):]
        if not tail.endswith(".zip"):
            return False
        stem = tail[: -len(".zip")]
        if stem == "":
            return True
        return stem.startswith("-") and stem[1:].isdigit()

    @classmethod
    def chunk_no(cls, package_rel: str, category: str, letter: str) -> int:
        prefix = cls.package_prefix(category, letter)
        tail = package_rel[len(prefix):][: -len(".zip")]
        if tail.startswith("-") and tail[1:].isdigit():
            return int(tail[1:])
        return 0

    @staticmethod
    def package_usage(index: dict) -> dict[str, tuple[int, int]]:
        """包 → (书数, 字节数)。用索引里的名义大小，不碰磁盘。"""
        usage: dict[str, list[int]] = {}
        for entry in index.get("books") or []:
            pkg = str(entry.get("archive") or "")
            if not pkg:
                continue
            slot = usage.setdefault(pkg, [0, 0])
            slot[0] += 1
            slot[1] += sum(int(f.get("size") or 0) for f in (entry.get("files") or []))
        return {k: (v[0], v[1]) for k, v in usage.items()}

    def package_for(self, index: dict, category: str, letter: str,
                    book_id: str = "", size: int = 0) -> str:
        """给这本书挑一个包：已归档过的留在原包，新书挑还有余量的分包。"""
        usage = self.package_usage(index)
        return self._package_for_usage(index, usage, category, letter, book_id, size)

    def _package_for_usage(self, index: dict, usage: dict, category: str, letter: str,
                           book_id: str = "", size: int = 0) -> str:
        if book_id:
            for entry in index.get("books") or []:
                if entry.get("book_id") == book_id:
                    pkg = str(entry.get("archive") or "")
                    if pkg and self.package_matches(pkg, category, letter):
                        return pkg
                    break
        candidates = sorted(
            ((pkg, n, b) for pkg, (n, b) in usage.items()
             if self.package_matches(pkg, category, letter)),
            key=lambda item: self.chunk_no(item[0], category, letter),
        )
        for pkg, books, used in candidates:
            if books < ARCHIVE_MAX_BOOKS and used + int(size or 0) <= ARCHIVE_MAX_BYTES:
                return pkg
        if not candidates:
            # 这一组还没有任何包：第一包沿用老命名 ``W.zip``，超限后才拆 ``W-01.zip``。
            return f"{self.package_prefix(category, letter)}.zip"
        taken = {self.chunk_no(pkg, category, letter) for pkg, _n, _b in candidates}
        num = 1
        while num in taken:
            num += 1
        return f"{self.package_prefix(category, letter)}-{num:02d}.zip"

    def _index_and_usage(self) -> tuple[dict, dict]:
        """按 mtime 缓存索引和包用量：批量任务里不用每本都重读 16MB JSON。"""
        path = self.index_path()
        try:
            stamp = path.stat().st_mtime
        except OSError:
            stamp = 0.0
        cached = getattr(self, "_pkg_cache", None)
        if cached and cached[0] == stamp:
            return cached[1], cached[2]
        index = self.read_index()
        usage = self.package_usage(index)
        self._pkg_cache = (stamp, index, usage)
        return index, usage

    def package_for_cached(self, category: str, letter: str,
                           book_id: str = "", size: int = 0) -> str:
        """同 package_for，但走缓存并把这本书先记进用量，连续调用不会全挤进同一个包。"""
        index, usage = self._index_and_usage()
        pkg = self._package_for_usage(index, usage, category, letter, book_id, size)
        n, b = usage.get(pkg, (0, 0))
        usage[pkg] = (n + 1, b + int(size or 0))
        return pkg

    # ---------- 索引 ----------
    def archived_stamp(self) -> tuple:
        """索引文件的轻量指纹：只 stat 不读 16MB JSON，界面轮询时用它判断要不要重算。"""
        try:
            stat = self.index_path().stat()
        except OSError:
            return (0, 0)
        return (stat.st_mtime_ns, stat.st_size)

    def read_index(self) -> dict:
        path = self.index_path()
        try:
            stat = path.stat()
            key = (str(path), stat.st_mtime_ns, stat.st_size)
        except OSError:
            return {"version": 3, "updated_at": "", "books": []}
        if self._index_cache is not None and self._index_cache_key == key:
            return self._index_cache
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            self.log.warning("archive_index.json 读取失败：%s", exc)
            return {"version": 3, "updated_at": "", "books": [], "_broken": str(exc)}
        if not isinstance(data, dict) or "books" not in data:
            return {"version": 3, "updated_at": "", "books": [], "_broken": "结构异常"}
        self._index_cache_key = key
        self._index_cache = data
        return data

    def write_index(self, data: dict) -> None:
        root = self.root()
        root.mkdir(parents=True, exist_ok=True)
        data["updated_at"] = _now_text()
        data.setdefault("version", 3)
        path = self.index_path()
        with _INDEX_LOCK:
            tmp = path.with_suffix(f".{uuid4().hex[:8]}.json.tmp")
            try:
                tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp, path)
            finally:
                _unlink_quiet(tmp)
            # 缓存直接换成刚写的这份，省得下一跳再读盘
            try:
                stat = path.stat()
                self._index_cache_key = (str(path), stat.st_mtime_ns, stat.st_size)
                self._index_cache = data
            except OSError:
                self._index_cache_key = None
                self._index_cache = None
            self._archived_ids_key = None
            self._archived_ids = None
            self._snapshot_index()

    def _snapshot_index(self) -> None:
        """每日保留一份索引快照；只复制很小的 JSON，不复制几十 GB 的 ZIP。"""
        try:
            path = self.index_path()
            if not path.exists():
                return
            snap_dir = self.root() / "_snapshots"
            snap_dir.mkdir(parents=True, exist_ok=True)
            target = snap_dir / f"archive_index-{datetime.now().strftime('%Y%m%d')}.json"
            if not target.exists():
                shutil.copy2(path, target)
            # 只留最近 30 天，避免快照目录无限增长。
            snaps = sorted(snap_dir.glob("archive_index-*.json"))
            for old in snaps[:-30]:
                old.unlink(missing_ok=True)
        except OSError:
            pass

    def archived_book_ids(self) -> set[str]:
        data = self.read_index()
        if self._archived_ids is not None and self._archived_ids_key == self._index_cache_key:
            return self._archived_ids
        ids = {entry.get("book_id") for entry in data.get("books") or [] if entry.get("book_id")}
        self._archived_ids = ids
        self._archived_ids_key = self._index_cache_key
        return ids

    def lookup_book(self, book_id: str) -> dict | None:
        """按书 id 在归档索引里找包和包内文件名，供“查看文件”临时解压。"""
        for entry in self.read_index().get("books") or []:
            if entry.get("book_id") == book_id:
                return entry
        return None

    def restore_to_local(self, book_id: str) -> Path | None:
        """本地副本缺失时，从归档包把这本取回书库目录并登记本地位置。

        归档包里也没有这本书时返回 ``None``（调用方再回退到云端取回）。
        """
        from ..db.models import BookFile, FileLocation
        from .naming import sanitize

        entry = self.lookup_book(book_id)
        if not entry:
            return None
        files = entry.get("files") or []
        if not files:
            return None
        info = files[0]
        inner = str(info.get("inner_name") or "")
        file_id = info.get("file_id")
        if not inner or not file_id:
            return None
        package = self.root() / str(entry.get("archive") or "")
        if not package.is_file():
            return None
        data = self.read_entry_bytes(package, inner)

        title = entry.get("title") or ""
        target_dir = Path(self.ctx.library_root) / sanitize(title)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / inner
        if target.exists():
            target = self.ctx.safety.unique_path(target)
        part = target.with_suffix(target.suffix + ".part")
        part.write_bytes(data)
        os.replace(part, target)

        size = target.stat().st_size
        sha = sha256_file(target)
        with self.ctx.db.session() as s:
            file_row = s.get(BookFile, file_id)
            local = next(
                (l for l in file_row.locations if l.kind == LocationKind.LOCAL), None
            ) if file_row else None
            if local is not None:
                local.path, local.state, local.size, local.sha256 = str(target), "verified", size, sha
            else:
                s.add(FileLocation(
                    file_id=file_id, kind=LocationKind.LOCAL, path=str(target),
                    state="verified", size=size, sha256=sha,
                ))
            if file_row is not None:
                file_row.current_name = target.name
                file_row.size = size
                file_row.sha256 = sha
        audit(
            self.ctx.db, "archive", "restore_local",
            f"归档取回《{title}》→ {target.name}", detail=human_size(size),
        )
        return target

    def book_archive_row(self, book_id: str) -> dict | None:
        """按当前数据库状态生成这本文档的归档行，供改名后原地替换 ZIP 条目。"""
        from ..db.models import Book

        with self.ctx.db.session() as s:
            book = s.get(Book, book_id)
            if book is None or book.deleted_at is not None:
                return None
            return self._book_archive_row(book)

    # ---------- ZIP 基础读取 ----------
    def _read_inner_index(self, archive: Path) -> dict:
        if not archive.exists():
            return {}
        try:
            with zipfile.ZipFile(archive) as zf:
                raw = zf.read(ARCHIVE_INNER_INDEX)
        except (KeyError, zipfile.BadZipFile, OSError, RuntimeError):
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _list_names(self, archive: Path) -> list[str]:
        try:
            with zipfile.ZipFile(archive) as zf:
                return [info.filename for info in zf.infolist() if not info.is_dir()]
        except (zipfile.BadZipFile, OSError, RuntimeError):
            return []

    # ---------- 清理 ----------
    def cleanup_tmp(self) -> int:
        """清掉上次中断遗留的 ``*.tmp.zip`` 与 ``_tmp`` 暂存目录。

        只删 6 小时没有动过的文件/目录；正在被其他任务写入的临时包不能碰。
        """
        root = self.root()
        removed = 0
        cutoff = time.time() - STALE_TMP_SECONDS
        if root.exists():
            for child in root.rglob(f"*{ARCHIVE_TMP_SUFFIX}"):
                if not child.is_file():
                    continue
                try:
                    if child.stat().st_mtime < cutoff:
                        force_unlink(child)
                        removed += 1
                except OSError:
                    pass
        stage = self.stage_root()
        if stage.exists():
            for child in stage.iterdir():
                try:
                    if child.stat().st_mtime >= cutoff:
                        continue
                    if child.is_dir():
                        shutil.rmtree(child)
                    else:
                        force_unlink(child)
                except OSError:
                    pass
        return removed

    def _free_bytes(self) -> int:
        target = self.root()
        parent = target
        while not parent.exists() and parent.parent != parent:
            parent = parent.parent
        try:
            return shutil.disk_usage(str(parent)).free
        except Exception:  # noqa: BLE001
            return 0

    def _require_space(self, need: int) -> None:
        free = self._free_bytes()
        if free and need > free:
            raise ArchiveError(
                f"磁盘剩余空间不足：需要约 {human_size(need)}，当前可用 {human_size(free)}。"
                "已终止归档，源文件未动。"
            )

    def _existing_zip_bytes(self) -> int:
        root = self.root()
        if not root.exists():
            return 0
        return sum(p.stat().st_size for p in root.rglob("*.zip") if p.is_file())

    # ---------- 待归档清单 ----------
    def pending_books(self) -> list[dict]:
        """回收站里 ``needs_archive=True`` 的书（带本地源文件）。"""
        from ..constants import LocationKind as _Kind
        from ..db.models import Book

        rows: list[dict] = []
        with self.ctx.db.session() as s:
            books = (
                s.query(Book)
                .filter(Book.deleted_at.isnot(None), Book.needs_archive.is_(True))
                .all()
            )
            for book in books:
                files = []
                for content in book.contents:
                    for file_row in content.files:
                        for loc in file_row.locations:
                            if loc.kind != _Kind.LOCAL:
                                continue
                            path = Path(loc.path)
                            files.append(
                                {
                                    "file_id": file_row.file_id,
                                    "name": file_row.current_name or file_row.original_name or path.name,
                                    "path": loc.path,
                                    "exists": path.is_file(),
                                    "size": path.stat().st_size if path.is_file() else 0,
                                    "sha256": file_row.sha256 or "",
                                    "format": (file_row.format or "txt").lower(),
                                    "is_current": bool(file_row.is_current),
                                    "content_kind": content.kind,
                                }
                            )
                category = category_for_completion(book.completion)
                letter = letter_for_title(book.title)
                archive = (
                    ARCHIVE_EPUB_PACKAGE
                    if files and all((f.get("format") or "") == "epub" for f in files)
                    else f"{category}/{letter}.zip"
                )
                rows.append(
                    {
                        "book_id": book.book_id,
                        "title": book.title,
                        "author": book.author,
                        "completion": book.completion,
                        "category": category,
                        "letter": letter,
                        "group": letter,
                        "archive": archive,
                        "files": files,
                        "size": sum(f["size"] for f in files),
                    }
                )
        return rows

    # ---------- 打包 ----------
    def archive_books(
        self,
        book_ids: list[str],
        progress: Callable[[int, str], None] | None = None,
        *,
        include_active: bool = True,
    ) -> dict:
        """把这些书增量归档到 78 个字母 ZIP 包。

        只负责写包、写索引、登记归档位置并设置本地 3 天保留期；
        不在这里删除本地文件，也不删除书库记录。删除由
        :meth:`cleanup_archived_local` 在保留期到期后执行。
        """
        result = {
            "archived": [],
            "failed": [],
            "groups": [],
            "skipped": [],
            "archived_ids": [],
        }
        wanted = {bid for bid in book_ids if bid}
        if not wanted:
            return {**result, "note": "没有选中要归档的书"}

        with self.ctx.db.session() as s:
            from ..db.models import Book

            books = s.query(Book).filter(Book.book_id.in_(wanted)).all()
            if not include_active:
                books = [book for book in books if book.deleted_at is not None]
            pend = {row["book_id"]: row for row in self.pending_books()}
            targets: list[dict] = []
            for book in books:
                row = pend.get(book.book_id)
                if row is None:
                    # 不在回收站、但用户显式选中归档的书也允许；从数据库现取本地文件。
                    row = self._book_archive_row(book)
                if row is not None:
                    targets.append(row)

        tmp_dir = None
        if any(not f["exists"] and f.get("remote_path") for row in targets for f in row["files"]):
            # 本地副本早被上传后清理掉的书：从云端把原件拉回临时目录，归档完就删，
            # 这样「本地清理」和「ZIP 归档」两个策略不会互相吃文件。
            tmp_dir = Path(tempfile.mkdtemp(prefix="ncm-archive-fetch-"))
            if progress:
                progress(2, "本地副本已清理，先从云端取回原件…")
        for row in targets:
            for item in row["files"]:
                if item["exists"] or not item.get("remote_path"):
                    continue
                try:
                    from .upload import UploadRouter

                    acc_id = int(item.get("account_id") or 0)
                    if acc_id and self.ctx.accounts.get(acc_id) is None:
                        acc_id = 0
                    if not acc_id:
                        prim = self.ctx.accounts.primary()
                        acc_id = int(prim["id"]) if prim else 0
                    if not acc_id:
                        raise ArchiveError("没有可用的云端账户，先到设置里登录云盘")
                    router = UploadRouter(self.ctx, acc_id)
                    target_file = tmp_dir / f"{row['book_id'][:8]}-{Path(item['name']).name}"
                    router.webdav.download(item["remote_path"], target_file)
                    got = target_file.stat().st_size
                    expect = int(item.get("size") or 0)
                    if expect and got != expect:
                        raise ArchiveError(f"云端大小 {got} 与登记 {expect} 不一致")
                    item["path"] = str(target_file)
                    item["exists"] = True
                except Exception as exc:  # noqa: BLE001 - 单本失败不影响整批
                    result["failed"].append(f"{row['title']}：云端取回失败（{exc}）")
            row["size"] = sum(int(item.get("size") or 0) for item in row["files"] if item["exists"])

        for row in targets:
            if not any(f["exists"] for f in row["files"]):
                reason = "本地和云端都取不到原件" if any(f.get("remote_path") for f in row["files"]) \
                    else "没有本地源文件，云端也没有副本"
                result["skipped"].append(f"{row['title']}：{reason}，跳过")
        targets = [row for row in targets if any(f["exists"] for f in row["files"])]
        if not targets:
            if tmp_dir is not None:
                shutil.rmtree(tmp_dir, ignore_errors=True)
            return {**result, "note": "待归档的书都缺少源文件，未做任何改动"}

        need = sum(row["size"] for row in targets) + self._existing_zip_bytes() + 64 * 1024 * 1024
        self._require_space(need)

        by_package: dict[str, list[dict]] = {}
        with _INDEX_LOCK:
            index = self.read_index()
            # 大包已经拆号：按上限给每本书挑目标包，别全塞回 W.zip
            usage = self.package_usage(index)
            for row in targets:
                pkg = self._package_for_usage(
                    index, usage, row["category"], row["letter"],
                    row["book_id"], row["size"])
                slot = usage.get(pkg, (0, 0))
                usage[pkg] = (slot[0] + 1, slot[1] + int(row["size"] or 0))
                row["archive"] = pkg
                by_package.setdefault(pkg, []).append(row)
            existing_entries = {e.get("book_id"): e for e in index.get("books") or []}
            total = max(len(by_package), 1)
            for step, (package_rel, rows) in enumerate(sorted(by_package.items()), start=1):
                if progress:
                    progress(int((step - 1) / total * 90) + 5, f"归档 {package_rel}（{len(rows)} 本）")
                try:
                    entries = self._write_package(package_rel, rows, index)
                except ArchiveError as exc:
                    result["failed"].append(f"{package_rel}：{exc}")
                    continue
                if not entries:
                    result["skipped"].append(f"{package_rel}：没有可写入的文件")
                    continue
                for entry in entries:
                    existing_entries[entry["book_id"]] = entry
                    result["archived"].append(entry["title"])
                    result["archived_ids"].append(entry["book_id"])
                result["groups"].append(package_rel)

            if result["archived"]:
                index["books"] = list(existing_entries.values())
                self.write_index(index)
                done = [existing_entries[bid] for bid in result["archived_ids"] if bid in existing_entries]
                self._mark_archived(done)
                audit(
                    self.ctx.db,
                    "archive",
                    "archive_books",
                    f"本地 ZIP 归档 {len(result['archived'])} 本，包 {'、'.join(result['groups'])}",
                    level="WARNING",
                )
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        if progress:
            progress(100, "归档完成" if result["archived"] else "归档未完成")
        return result

    def _book_archive_row(self, book) -> dict | None:
        from ..constants import LocationKind as _Kind

        files = []
        for content in book.contents:
            for file_row in content.files:
                locals_ = [loc for loc in file_row.locations if loc.kind == _Kind.LOCAL]
                clouds = [
                    loc for loc in file_row.locations
                    if loc.kind == _Kind.CLOUD and loc.state == "verified"
                ]
                local_live = [loc for loc in locals_ if Path(loc.path).is_file()]
                if local_live:
                    for loc in local_live:
                        path = Path(loc.path)
                        files.append(
                            {
                                "file_id": file_row.file_id,
                                "name": file_row.current_name or file_row.original_name or path.name,
                                "path": loc.path,
                                "exists": True,
                                "size": path.stat().st_size,
                                "sha256": file_row.sha256 or "",
                                "format": (file_row.format or "txt").lower(),
                                "is_current": bool(file_row.is_current),
                                "content_kind": content.kind,
                            }
                        )
                elif clouds:
                    # 本地早被「上传后清理」删掉的书，只能从云端把原件取回来再归档。
                    loc = max(clouds, key=lambda item: int(item.size or 0))
                    files.append(
                        {
                            "file_id": file_row.file_id,
                            "name": file_row.current_name or file_row.original_name
                            or Path(loc.path).name,
                            "path": "",
                            "exists": False,
                            "remote_path": loc.path,
                            "account_id": loc.account_id,
                            "size": int(loc.size or 0),
                            "sha256": file_row.sha256 or "",
                            "format": (file_row.format or "txt").lower(),
                            "is_current": bool(file_row.is_current),
                            "content_kind": content.kind,
                        }
                    )
                elif locals_:
                    loc = locals_[0]
                    files.append(
                        {
                            "file_id": file_row.file_id,
                            "name": file_row.current_name or file_row.original_name
                            or Path(loc.path).name,
                            "path": loc.path,
                            "exists": False,
                            "size": 0,
                            "sha256": file_row.sha256 or "",
                            "format": (file_row.format or "txt").lower(),
                            "is_current": bool(file_row.is_current),
                            "content_kind": content.kind,
                        }
                    )
        if files and any(item["is_current"] for item in files):
            # 包内只放当前版本：旧版留在本地待确认区，不往 ZIP 里塞重复内容。
            files = [item for item in files if item["is_current"]]
        if not files:
            return None
        category = category_for_completion(book.completion)
        letter = letter_for_title(book.title)
        archive = (
            ARCHIVE_EPUB_PACKAGE
            if files and all((f.get("format") or "") == "epub" for f in files)
            else f"{category}/{letter}.zip"
        )
        return {
            "book_id": book.book_id,
            "title": book.title,
            "author": book.author,
            "completion": book.completion,
            "category": category,
            "letter": letter,
            "group": letter,
            "archive": archive,
            "files": files,
            "size": sum(f["size"] for f in files),
        }

    def _write_package(self, package_rel: str, rows: list[dict], index: dict) -> list[dict]:
        """包里已有这本书但内容变了（旧版已归档）→ 换成新版本，不是直接跳过。

        以前的实现碰到 ``book_id in known`` 就 continue，结果是：旧版早在包里，
        新版本永远进不去，书却还标着“已归档”。
        """
        inner = self._read_inner_index(self.root() / package_rel)
        known = {
            str(item.get("book_id")): item
            for item in (inner.get("books") or [])
            if item.get("book_id")
        }
        replace = []
        for row in rows:
            old = known.get(row["book_id"])
            if old is None:
                continue
            old_sig = {
                (int(f.get("size") or 0), str(f.get("sha256") or ""))
                for f in (old.get("files") or [])
            }
            new_sig = {
                (int(f.get("size") or 0), str(f.get("sha256") or ""))
                for f in row["files"] if f.get("exists")
            }
            if old_sig != new_sig:
                replace.append(old)
        if not replace:
            return self._append_package(package_rel, rows, index)
        replace_ids = {str(item.get("book_id")) for item in replace}
        exclude = {
            str(f.get("inner_name"))
            for item in replace
            for f in (item.get("files") or [])
            if f.get("inner_name")
        }
        write_rows = []
        old_file_ids = {
            str(f.get("file_id"))
            for item in replace
            for f in (item.get("files") or [])
            if f.get("file_id")
        }
        for row in rows:
            if row["book_id"] not in replace_ids and row["book_id"] in known:
                continue
            # 按 file_id 去掉旧条目本身；同名不算，换版后文件名常常一模一样。
            keep = [f for f in row["files"] if str(f.get("file_id")) not in old_file_ids]
            if keep:
                write_rows.append({**row, "files": keep})
        return self._rewrite_package(
            package_rel, write_rows,
            exclude_names=exclude, remove_book_ids=replace_ids,
        )

    def _append_package(self, package_rel: str, rows: list[dict], index: dict) -> list[dict]:
        package = self.root() / package_rel
        with _package_lock(package):
            return self._append_package_locked(package_rel, rows, index)

    def _append_package_locked(self, package_rel: str, rows: list[dict], index: dict) -> list[dict]:
        """复制旧包→追加→校验→原子替换，返回写入的索引条目。"""
        root = self.root()
        package = root / package_rel
        package.parent.mkdir(parents=True, exist_ok=True)
        tmp = _unique_temp(package)
        _unlink_quiet(tmp)
        is_epub_package = package_rel == ARCHIVE_EPUB_PACKAGE
        write_compression = zipfile.ZIP_STORED if is_epub_package else zipfile.ZIP_DEFLATED

        old_inner = self._read_inner_index(package)
        known: dict[str, dict] = {
            str(item.get("book_id")): item
            for item in (old_inner.get("books") or [])
            if item.get("book_id")
        }
        existing_names: set[str] = {name.lower() for name in self._list_names(package)}

        try:
            if package.exists():
                shutil.copy2(package, tmp)
            else:
                _unlink_quiet(tmp)
                with zipfile.ZipFile(
                    tmp, "w", compression=write_compression, compresslevel=ARCHIVE_ZIP_COMPRESSLEVEL
                ):
                    pass

            entries: list[dict] = []
            written_names: list[str] = []
            with zipfile.ZipFile(
                tmp, "a", compression=write_compression, compresslevel=ARCHIVE_ZIP_COMPRESSLEVEL
            ) as zf:
                for row in rows:
                    if row["book_id"] in known:
                        continue
                    file_entries = []
                    for file in row["files"]:
                        if not file["exists"]:
                            continue
                        src = Path(file["path"])
                        suffix = src.suffix or ".txt"
                        if (file.get("format") or "").lower() == "epub":
                            suffix = ".epub"
                        inner = _unique_inner_name(existing_names, file["name"], suffix)
                        zf.write(
                            src,
                            arcname=inner,
                            compress_type=write_compression,
                            compresslevel=ARCHIVE_ZIP_COMPRESSLEVEL,
                        )
                        written_names.append(inner)
                        file_entries.append(
                            {
                                "file_id": file["file_id"],
                                "inner_name": inner,
                                "size": file["size"],
                                "sha256": file.get("sha256") or "",
                                "format": (file.get("format") or suffix.lstrip(".")).lower(),
                                "is_current": bool(file.get("is_current")),
                                "content_kind": file.get("content_kind") or "main",
                            }
                        )
                    if not file_entries:
                        continue
                    entry = {
                        "book_id": row["book_id"],
                        "title": row["title"],
                        "author": row["author"],
                        "completion": row["completion"],
                        "category": row["category"],
                        "letter": row["letter"],
                        "archive": package_rel,
                        "files": file_entries,
                        "archived_at": _now_text(),
                    }
                    known[row["book_id"]] = entry
                    entries.append(entry)

                if not written_names:
                    return []

                inner = {
                    "version": 3,
                    "category": ("精排版" if is_epub_package else (rows[0]["category"] if rows else package.parent.name)),
                    "letter": ("" if is_epub_package else (rows[0]["letter"] if rows else package.stem)),
                    "updated_at": _now_text(),
                    "count": len(known),
                    "books": list(known.values()),
                }
                with warnings.catch_warnings():
                    warnings.filterwarnings("ignore", message="Duplicate name:.*", category=UserWarning)
                    zf.writestr(
                        ARCHIVE_INNER_INDEX,
                        json.dumps(inner, ensure_ascii=False, indent=2).encode("utf-8"),
                    )

            ok, why = self._verify_new_entries(tmp, written_names)
            if not ok:
                raise ArchiveError(why)
            os.replace(tmp, package)
            return entries
        finally:
            _unlink_quiet(tmp)

    @staticmethod
    def _copy_zip_entry(
        src: zipfile.ZipFile, info: zipfile.ZipInfo, dst: zipfile.ZipFile,
        on_bytes: Callable[[int], None] | None = None,
    ) -> None:
        """流式复制一个 ZIP 条目，避免把几百 MB 的整包读进内存。"""
        if info.is_dir():
            return
        new_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
        new_info.compress_type = info.compress_type
        new_info.external_attr = info.external_attr
        new_info.internal_attr = info.internal_attr
        new_info.create_system = info.create_system
        with src.open(info) as source, dst.open(new_info, "w") as target:
            while True:
                block = source.read(1024 * 1024)
                if not block:
                    break
                target.write(block)
                if on_bytes:
                    on_bytes(len(block))

    def _rewrite_package(
        self,
        package_rel: str,
        rows: list[dict],
        *,
        exclude_names: set[str] | None = None,
        remove_book_id: str = "",
        remove_book_ids: set[str] | None = None,
        progress: Callable[[int, str], None] | None = None,
        trim_entries: dict[str, set[str]] | None = None,
    ) -> list[dict]:
        package = self.root() / package_rel
        with _package_lock(package):
            return self._rewrite_package_locked(
                package_rel, rows,
                exclude_names=exclude_names, remove_book_id=remove_book_id,
                remove_book_ids=remove_book_ids,
                progress=progress, trim_entries=trim_entries)

    def _rewrite_package_locked(
        self,
        package_rel: str,
        rows: list[dict],
        *,
        exclude_names: set[str] | None = None,
        remove_book_id: str = "",
        remove_book_ids: set[str] | None = None,
        progress: Callable[[int, str], None] | None = None,
        trim_entries: dict[str, set[str]] | None = None,
    ) -> list[dict]:
        """重写一个归档包：剔除指定旧条目，再写入新条目；成功才原子替换。"""
        root = self.root()
        package = root / package_rel
        package.parent.mkdir(parents=True, exist_ok=True)
        tmp = _unique_temp(package)
        _unlink_quiet(tmp)
        trim = {str(k): {str(n) for n in v if n} for k, v in (trim_entries or {}).items()}
        exclude = {name for name in (exclude_names or set()) if name}
        for names in trim.values():
            exclude |= names
        exclude_lower = {name.lower() for name in exclude}
        is_epub_package = package_rel == ARCHIVE_EPUB_PACKAGE
        write_compression = zipfile.ZIP_STORED if is_epub_package else zipfile.ZIP_DEFLATED
        # 批量重写时一次要换掉包里好几本书，单本参数保留给老调用方
        removed_ids = {str(x) for x in (remove_book_ids or set()) if str(x)}
        if remove_book_id:
            removed_ids.add(str(remove_book_id))

        old_inner = self._read_inner_index(package)
        known: dict[str, dict] = {
            str(item.get("book_id")): item
            for item in (old_inner.get("books") or [])
            if item.get("book_id") and str(item.get("book_id")) not in removed_ids
        }
        for bid, drop in trim.items():
            item = known.get(bid)
            if item is not None:
                item["files"] = [
                    f for f in (item.get("files") or [])
                    if str(f.get("inner_name")) not in drop
                ]
        existing_names: set[str] = {name.lower() for name in self._list_names(package)} - {
            name.lower() for name in exclude
        }
        # 包里没有被内索引引用的条目（改名遗留的旧副本）趁重写顺手丢掉，
        # 否则孤儿条目会一直跟着包复制下去。list 为空时不敢乱删，保持原样。
        referenced: set[str] | None = None
        if known:
            referenced = {
                str(file.get("inner_name"))
                for item in known.values()
                for file in (item.get("files") or [])
                if file.get("inner_name")
            }
            referenced.add(ARCHIVE_INNER_INDEX)
        kept_files = 0
        entries: list[dict] = []
        written_names: list[str] = []
        empty_package = False
        total_bytes = 0
        done_bytes = 0
        last_pct = -1
        last_emit = 0.0

        if package.exists():
            with zipfile.ZipFile(package) as src:
                total_bytes = sum(
                    info.file_size for info in src.infolist()
                    if info.filename != ARCHIVE_INNER_INDEX
                    and info.filename.lower() not in exclude_lower
                )
        for row in rows:
            total_bytes += sum(
                int(file.get("size") or 0) for file in row["files"] if file.get("exists"))
        total_bytes = max(total_bytes, 1)

        def report_bytes(n: int) -> None:
            nonlocal done_bytes, last_pct, last_emit
            done_bytes += n
            now = time.monotonic()
            pct = min(99, int(done_bytes / total_bytes * 100))
            if progress and (pct >= last_pct + 3 or now - last_emit >= 2.0):
                last_pct, last_emit = pct, now
                progress(pct, f"重写 {package_rel} {pct}%（"
                             f"{human_size(done_bytes)} / {human_size(total_bytes)}）")

        try:
            with zipfile.ZipFile(tmp, "w", compression=write_compression,
                                 compresslevel=ARCHIVE_ZIP_COMPRESSLEVEL) as out:
                if package.exists():
                    with zipfile.ZipFile(package) as src:
                        for info in src.infolist():
                            if info.filename == ARCHIVE_INNER_INDEX or info.filename.lower() in exclude_lower:
                                continue
                            if referenced is not None and info.filename not in referenced:
                                self._orphan_dropped += 1
                                continue
                            self._copy_zip_entry(src, info, out, on_bytes=report_bytes)
                            kept_files += 1
                # 新包（这个字母/状态第一次归档）没有旧包可抄，只能从 rows 写；
                # 这一段以前缩在 if package.exists() 里面，新包会静默返回空列表。
                for row in rows:
                    file_entries = []
                    for file in row["files"]:
                        if not file["exists"]:
                            continue
                        source = Path(file["path"])
                        suffix = source.suffix or ".txt"
                        if (file.get("format") or "").lower() == "epub":
                            suffix = ".epub"
                        inner = _unique_inner_name(existing_names, file["name"], suffix)
                        out.write(source, arcname=inner,
                                  compress_type=write_compression,
                                  compresslevel=ARCHIVE_ZIP_COMPRESSLEVEL)
                        report_bytes(int(file.get("size") or 0))
                        written_names.append(inner)
                        file_entries.append({
                            "file_id": file["file_id"],
                            "inner_name": inner,
                            "size": file["size"],
                            "sha256": file.get("sha256") or "",
                            "format": (file.get("format") or suffix.lstrip(".")).lower(),
                            "is_current": bool(file.get("is_current")),
                            "content_kind": file.get("content_kind") or "main",
                        })
                    if not file_entries:
                        continue
                    entry = {
                        "book_id": row["book_id"],
                        "title": row["title"],
                        "author": row["author"],
                        "completion": row["completion"],
                        "category": row["category"],
                        "letter": row["letter"],
                        "archive": package_rel,
                        "files": file_entries,
                        "archived_at": _now_text(),
                    }
                    known[row["book_id"]] = entry
                    entries.append(entry)

                empty_package = not kept_files and not entries

                inner = {
                    "version": 3,
                    "category": ("精排版" if is_epub_package else (
                        rows[0]["category"] if rows else (old_inner.get("category") or package.parent.name))),
                    "letter": ("" if is_epub_package else (
                        rows[0]["letter"] if rows else (old_inner.get("letter") or package.stem))),
                    "updated_at": _now_text(),
                    "count": len(known),
                    "books": list(known.values()),
                }
                with warnings.catch_warnings():
                    warnings.filterwarnings("ignore", message="Duplicate name:.*", category=UserWarning)
                    out.writestr(ARCHIVE_INNER_INDEX,
                                 json.dumps(inner, ensure_ascii=False, indent=2).encode("utf-8"))

            if empty_package:
                package.unlink(missing_ok=True)
                return []
            if progress:
                progress(100, f"{package_rel} 已重写，校验新条目")

            ok, why = self._verify_new_entries(tmp, written_names)
            if not ok:
                raise ArchiveError(why)
            os.replace(tmp, package)
            return entries
        finally:
            _unlink_quiet(tmp)

    def replace_book_entry(self, book_id: str, row: dict,
                           progress: Callable[[int, str], None] | None = None) -> dict:
        """把一本书的归档条目替换成新版；同包原子重写，跨包先写新包再删旧包。"""
        with _INDEX_LOCK:
            return self._replace_book_entry_locked(book_id, row, progress=progress)

    def _replace_book_entry_locked(self, book_id: str, row: dict,
                                   progress: Callable[[int, str], None] | None = None) -> dict:
        if not row.get("files"):
            raise ArchiveError("新版没有可归档的本地文件")
        index = self.read_index()
        old = next((e for e in (index.get("books") or []) if e.get("book_id") == book_id), None)
        old_pkg = str((old or {}).get("archive") or "")
        old_names = {f.get("inner_name") for f in ((old or {}).get("files") or []) if f.get("inner_name")}
        new_pkg = str(row.get("archive") or "")
        if not new_pkg:
            raise ArchiveError("新版归档包路径为空")

        if old and old_pkg == new_pkg:
            entries = self._rewrite_package(
                new_pkg, [row], exclude_names=old_names, remove_book_id=book_id,
                progress=progress)
        else:
            new_inner = self._read_inner_index(self.root() / new_pkg)
            stale_new = next(
                (e for e in (new_inner.get("books") or []) if str(e.get("book_id")) == book_id), None)
            if stale_new:
                entries = self._rewrite_package(
                    new_pkg, [row],
                    exclude_names={f.get("inner_name") for f in (stale_new.get("files") or []) if f.get("inner_name")},
                    remove_book_id=book_id, progress=progress)
            else:
                entries = self._append_package(new_pkg, [row], index)
            if old:
                self._rewrite_package(old_pkg, [], exclude_names=old_names, remove_book_id=book_id)

        if not entries:
            raise ArchiveError("新版归档条目没有写入")
        new_entry = entries[0]
        index["books"] = [
            e for e in (index.get("books") or [])
            if e.get("book_id") != book_id
        ]
        index["books"].append(new_entry)
        self.write_index(index)
        self._mark_archived([new_entry])
        audit(self.ctx.db, "archive", "replace_book",
              f"归档更新《{new_entry.get('title')}》→ {new_pkg}",
              detail=f"旧包：{old_pkg or '无'}")
        return new_entry

    # ---------- 整本剔除 ----------
    def drop_index_entries(self, book_ids: list[str]) -> int:
        """只从归档索引里剔掉几本书（毫秒级）。包内条目留给 compact 清理。

        彻底删除时先走这一步：索引立刻和书库对齐，手机端/OPDS 马上看不到；
        包内残留条目不影响使用，下次「包内整理」或对账修复时随包重写丢掉。
        """
        ids = {str(x) for x in (book_ids or []) if x}
        if not ids:
            return 0
        with _INDEX_LOCK:
            index = self.read_index()
            entries = index.get("books") or []
            kept = [e for e in entries if str(e.get("book_id") or "") not in ids]
            removed = len(entries) - len(kept)
            if removed:
                index["books"] = kept
                self.write_index(index)
        return removed

    def rebuild_index(self, progress: Callable[[str], None] | None = None) -> dict:
        """以每个包内的 _包内索引.json 为准，重建外部索引；旧文件先备份。

        包内索引和包内文件是同一次原子写落盘的，包坏了索引跟着坏、包对就一定对，
        所以它是唯一真源；外部 archive_index.json 只是给人看的快查缓存，
        任何时候丢了都能用这里重建出来。
        """
        root = self.root()
        entries: list[dict] = []
        packages = 0
        failed: list[str] = []
        for package in sorted(root.rglob("*.zip")):
            rel = str(package.relative_to(root)).replace("\\", "/")
            try:
                inner = self._read_inner_index(package)
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{rel}：{exc}")
                continue
            books = [b for b in (inner.get("books") or []) if b.get("book_id")]
            if not books:
                continue
            packages += 1
            for b in books:
                item = dict(b)
                item["archive"] = rel
                entries.append(item)
            if progress:
                progress(f"重建索引：{rel}（{len(books)} 本）")
        path = self.index_path()
        backup = ""
        if path.exists():
            backup = str(path.with_name(f"{path.stem}.bak-{_now_text()}{path.suffix}"))
            try:
                shutil.copy2(path, backup)
            except Exception:  # noqa: BLE001
                backup = ""
        self.write_index({"version": 3, "books": entries})
        if progress:
            progress(f"外部索引已重建：{len(entries)} 本 / {packages} 个包")
        audit(self.ctx.db, "archive", "rebuild_index",
              f"按包内索引重建外部索引 {len(entries)} 本（{packages} 个包）",
              detail="；".join(failed[:5]) or "无失败")
        return {"books": len(entries), "packages": packages,
                "backup": backup, "failed": failed}

    def remove_book_entries(self, book_ids: list[str],
                            progress: Callable[[int, str], None] | None = None) -> dict:
        """把几本书从归档索引和包内**整本**剔除（彻底删除后调用）。

        返回 {removed: 剔了几本, packages: 重写过的包, failed: 失败说明}。
        包重写失败的那本保留索引条目，不让「索引说没了、包里还在」再新增一处不一致。
        """
        ids = {str(x) for x in (book_ids or []) if x}
        result = {"removed": 0, "packages": [], "failed": []}
        if not ids:
            return result
        with _INDEX_LOCK:
            index = self.read_index()
            entries = list(index.get("books") or [])
            plan: dict[str, dict] = {}
            for e in entries:
                bid = str(e.get("book_id") or "")
                if bid not in ids:
                    continue
                pkg = str(e.get("archive") or "")
                if not pkg:
                    ids.discard(bid)   # 没有包，索引里剔掉就行
                    continue
                group = plan.setdefault(pkg, {"ids": set(), "exclude": set()})
                group["ids"].add(bid)
                for file in (e.get("files") or []):
                    if file.get("inner_name"):
                        group["exclude"].add(str(file["inner_name"]))
            done: set[str] = set()
            for pkg, group in plan.items():
                try:
                    self._rewrite_package(pkg, [], exclude_names=group["exclude"],
                                          remove_book_ids=group["ids"], progress=progress)
                except Exception as exc:  # noqa: BLE001 - 单个包失败不影响其它包
                    result["failed"].append(f"{pkg}：{exc}")
                    for bid in group["ids"]:
                        ids.discard(bid)
                    continue
                result["packages"].append(pkg)
                done |= group["ids"]
            index["books"] = [e for e in entries
                              if str(e.get("book_id") or "") not in ids]
            self.write_index(index)
            result["removed"] = len(ids)
        audit(self.ctx.db, "archive", "remove_book_entries",
              f"归档里整本剔除 {result['removed']} 本（重写 {len(result['packages'])} 个包）",
              detail="；".join(result["failed"]) or "无失败")
        return result

    # ---------- 批量替换 ----------
    def replace_book_entries(self, rows: list[dict],
                             progress: Callable[[int, str], None] | None = None) -> dict[str, dict]:
        """一批书一起换归档条目：同一个包只重写一次，返回 book_id → 新条目。

        版本更新批量定版时用这个：以前 20 本落在同一个包里就要把几百 MB 复制 20 遍。
        """
        rows = [row for row in rows
                if row.get("book_id") and row.get("files") and row.get("archive")]
        if not rows:
            return {}
        if len(rows) == 1:
            entry = self.replace_book_entry(rows[0]["book_id"], rows[0], progress=progress)
            return {entry["book_id"]: entry}
        with _INDEX_LOCK:
            return self._replace_book_entries_locked(rows, progress=progress)

    def _replace_book_entries_locked(self, rows: list[dict],
                                     progress: Callable[[int, str], None] | None = None) -> dict[str, dict]:
        index = self.read_index()
        known = {str(e.get("book_id")): e for e in (index.get("books") or [])}
        # 一个包只排一次重写：既写新条目，也把这本书的旧条目剔掉
        plan: dict[str, dict] = {}
        for row in rows:
            book_id = str(row["book_id"])
            old = known.get(book_id) or {}
            old_pkg = str(old.get("archive") or "")
            new_pkg = str(row["archive"])
            group = plan.setdefault(new_pkg, {"rows": [], "exclude": set(), "ids": set()})
            group["rows"].append(row)
            group["ids"].add(book_id)
            if old_pkg == new_pkg:
                # 同包换版：只剔这本自己的旧条目
                for file in (old.get("files") or []):
                    if file.get("inner_name"):
                        group["exclude"].add(file["inner_name"])
            elif old_pkg:
                # 跨包搬家：旧包剔掉它的旧条目，新包只写不剔（同名条目可能是别的书）
                leftover = plan.setdefault(old_pkg, {"rows": [], "exclude": set(), "ids": set()})
                leftover["ids"].add(book_id)
                for file in (old.get("files") or []):
                    if file.get("inner_name"):
                        leftover["exclude"].add(file["inner_name"])

        total = len(plan)
        step = 0
        results: dict[str, dict] = {}

        def sub_progress() -> Callable[[int, str], None] | None:
            if progress is None:
                return None

            def emit(pct: int, msg: str) -> None:
                base = (step - 1) / max(1, total) * 100
                progress(int(base + max(0, min(100, pct)) / max(1, total)), msg)
            return emit

        for pkg, group in plan.items():
            step += 1
            try:
                entries = self._rewrite_package(
                    pkg, group["rows"], exclude_names=group["exclude"],
                    remove_book_ids=group["ids"], progress=sub_progress())
            except Exception as exc:  # noqa: BLE001
                if not group["rows"]:
                    # 只做清理的旧包失败无所谓，下次重写会自己掉
                    self.log.warning("清理旧包 %s 失败：%s", pkg, exc)
                    continue
                raise
            for entry in entries:
                results[str(entry["book_id"])] = entry

        missing = [row["book_id"] for row in rows if str(row["book_id"]) not in results]
        if missing:
            raise ArchiveError(f"{len(missing)} 本书的归档条目没有写进包里")
        new_entries = [results[str(row["book_id"])] for row in rows]
        replaced = set(results)
        index["books"] = [e for e in (index.get("books") or [])
                          if str(e.get("book_id")) not in replaced]
        index["books"].extend(new_entries)
        self.write_index(index)
        self._mark_archived(new_entries)
        audit(self.ctx.db, "archive", "replace_books_batch",
              f"批量更新归档 {len(new_entries)} 本，涉及 {len(plan)} 个包（原来要重写 {len(new_entries)} 次）")
        return results

    # ---------- 归档条目按当前库回刷 ----------
    @staticmethod
    def _entry_diff(old: dict, row: dict) -> list[str]:
        """对比归档旧条目与当前库生成的新行，返回不一致的字段名（空=一致）。"""
        diffs: list[str] = []
        for key in ("title", "author", "completion", "category", "letter", "archive"):
            if str(old.get(key) or "") != str(row.get(key) or ""):
                diffs.append(key)
        old_stems = {Path(f.get("inner_name") or "").stem for f in (old.get("files") or [])}
        new_stems = {Path(f.get("name") or "").stem for f in row["files"]}
        if old_stems != new_stems:
            diffs.append("name")
        return diffs

    def refresh_entries(self, progress: Callable[[int, str], None] | None = None,
                         dry_run: bool = True, sample_cap: int = 20) -> dict:
        """拿 DB 当前元数据回刷归档条目：标题/作者/完结/分类/字母/包路径/文件名不一致就替换。

        只处理本地有当前文件的归档书；纯云端副本（本地取不到文件、包内是旧正文）跳过。
        ``dry_run`` 只报差异不写包。
        """
        index = self.read_index()
        entries = index.get("books") or []
        report = {
            "dry_run": dry_run, "total": len(entries), "in_sync": 0, "changed": 0,
            "replaced": 0, "missing": 0, "remote_only": 0, "samples": [], "failed": [],
        }
        plan: list[dict] = []
        total = len(entries)
        for idx, old in enumerate(entries, start=1):
            if progress:
                progress(int(idx / max(1, total) * 100), f"核对 {old.get('title') or ''}")
            book_id = str(old.get("book_id") or "")
            if not book_id:
                continue
            # 归档条目本身就是有效记录；书即便还在回收站（deleted_at 非空）也要能回刷，
            # 所以不走带回收站过滤的 book_archive_row，直接取书走内部行生成。
            from ..db.models import Book
            with self.ctx.db.session() as s:
                book = s.get(Book, book_id)
                row = self._book_archive_row(book) if book is not None else None
            if row is None:
                report["missing"] += 1
                continue
            if not any(f.get("exists") for f in row["files"]):
                report["remote_only"] += 1
                continue
            diffs = self._entry_diff(old, row)
            if not diffs:
                report["in_sync"] += 1
                continue
            report["changed"] += 1
            if len(report["samples"]) < sample_cap:
                report["samples"].append({
                    "book_id": book_id, "title": row["title"], "author": row["author"],
                    "diff": diffs, "old": old.get("archive") or "", "new": row["archive"],
                })
            plan.append(row)

        if dry_run or not plan:
            return report
        try:
            self.replace_book_entries(
                plan, progress=lambda p, m: progress(p, m) if progress else None)
            report["replaced"] = len(plan)
        except Exception as exc:  # noqa: BLE001 - 单批失败保留原包，交 UI 展示
            report["failed"].append(str(exc))
        return report

    # ---------- 按包整理 ----------
    def compact_package(self, package_rel: str,
                        progress: Callable[[int, str], None] | None = None) -> dict:
        """重写一个包：只留内索引引用到的条目，顺手丢掉改名遗留的孤儿副本。"""
        with _INDEX_LOCK:
            return self._compact_package_locked(package_rel, progress=progress)

    def _compact_package_locked(self, package_rel: str,
                                progress: Callable[[int, str], None] | None = None) -> dict:
        result = {"package": package_rel, "dropped": 0, "freed": 0, "skipped": ""}
        package = self.root() / package_rel
        if not package.exists():
            result["skipped"] = "包不存在"
            return result
        inner = self._read_inner_index(package)
        if not (inner.get("books") or []):
            result["skipped"] = "包内索引为空，不敢整理"
            return result
        referenced = {
            str(file.get("inner_name"))
            for item in inner["books"]
            for file in (item.get("files") or [])
            if file.get("inner_name")
        }
        referenced.add(ARCHIVE_INNER_INDEX)
        names = self._list_names(package)
        orphans = [name for name in names if name not in referenced]
        if not orphans:
            result["skipped"] = "没有孤儿条目"
            return result
        with zipfile.ZipFile(package) as src:
            freed = sum(src.getinfo(name).file_size for name in orphans if name in src.namelist())
        before = package.stat().st_size
        self._orphan_dropped = 0
        self._rewrite_package_locked(package_rel, [], progress=progress)
        after = package.stat().st_size if package.exists() else 0
        result.update(dropped=self._orphan_dropped or len(orphans),
                      freed=max(0, before - after))
        audit(self.ctx.db, "archive", "compact",
              f"整理归档包 {package_rel}：去掉 {result['dropped']} 条孤儿，"
              f"省 {human_size(result['freed'])}", detail=f"解压后约 {human_size(freed)}")
        return result

    def compact_all(self, progress: Callable[[int, str], None] | None = None) -> dict:
        """按包逐个整理（一包只重写一次），返回汇总。"""
        packages = sorted({
            str((e or {}).get("archive") or "")
            for e in (self.read_index().get("books") or [])
        } - {""})
        summary = {"packages": len(packages), "rewritten": 0, "dropped": 0,
                   "freed": 0, "details": []}
        for i, pkg in enumerate(packages, 1):
            if progress:
                progress(int(i / max(1, len(packages)) * 100), f"整理 {pkg}（{i}/{len(packages)}）")
            try:
                row = self.compact_package(pkg, progress=progress)
            except Exception as exc:  # noqa: BLE001
                self.log.warning("整理 %s 失败：%s", pkg, exc)
                summary["details"].append({"package": pkg, "error": str(exc)})
                continue
            if row.get("dropped"):
                summary["rewritten"] += 1
                summary["dropped"] += int(row["dropped"])
                summary["freed"] += int(row["freed"])
            summary["details"].append(row)
        return summary

    # ---------- 拆包 ----------
    def plan_resplit(self, max_books: int = ARCHIVE_MAX_BOOKS,
                     max_bytes: int = ARCHIVE_MAX_BYTES) -> dict:
        """算出哪些字母组超限、要拆成几包；不碰磁盘。"""
        index = self.read_index()
        groups: dict[tuple[str, str], list[dict]] = {}
        for entry in index.get("books") or []:
            category = str(entry.get("category") or "")
            letter = str(entry.get("letter") or "")
            if not category or category == "精排版" or not letter:
                continue
            groups.setdefault((category, letter), []).append(entry)

        plan = {"groups": [], "packages_before": 0, "packages_after": 0, "bytes": 0,
                "books": 0, "skip": []}
        for (category, letter), entries in sorted(groups.items()):
            pkgs = {str(e.get("archive") or "") for e in entries}
            total_bytes = sum(int(f.get("size") or 0) for e in entries for f in (e.get("files") or []))
            needs = len(entries) > max_books or total_bytes > max_bytes or len(pkgs) > 1
            plan["packages_before"] += len(pkgs)
            if not needs:
                plan["packages_after"] += 1
                plan["skip"].append(f"{category}/{letter}")
                continue
            buckets: list[list[dict]] = []
            cur: list[dict] = []
            cur_bytes = 0
            for entry in sorted(entries, key=lambda e: (str(e.get("title") or ""), str(e.get("book_id") or ""))):
                size = sum(int(f.get("size") or 0) for f in (entry.get("files") or []))
                if cur and (len(cur) >= max_books or cur_bytes + size > max_bytes):
                    buckets.append(cur)
                    cur, cur_bytes = [], 0
                cur.append(entry)
                cur_bytes += size
            if cur:
                buckets.append(cur)
            plan["groups"].append({
                "category": category, "letter": letter, "books": len(entries),
                "bytes": total_bytes, "old": sorted(pkgs),
                "chunks": [len(b) for b in buckets],
                "names": [f"{category}/{letter}-{i:02d}.zip" for i in range(1, len(buckets) + 1)],
            })
            plan["packages_after"] += len(buckets)
            plan["bytes"] += total_bytes
            plan["books"] += len(entries)
        return plan

    def resplit_all(self, max_books: int = ARCHIVE_MAX_BOOKS,
                    max_bytes: int = ARCHIVE_MAX_BYTES,
                    progress: Callable[[int, str], None] | None = None) -> dict:
        """把超限的字母包按上限拆号，一包写一次，全部校验通过后才删旧包。

        只动本地 Archive：云端路径、OPDS、书库、索引字段都同步改，读起来没有变化。
        """
        plan = self.plan_resplit(max_books=max_books, max_bytes=max_bytes)
        if not plan["groups"]:
            return {"changed": 0, "packages": plan["packages_before"], "details": []}

        root = self.root()
        index = self.read_index()
        entries = index.get("books") or []
        by_id = {e.get("book_id"): e for e in entries}

        # 1) 把每个超限组重新排队，算出每本书要去哪个新包
        moves: dict[str, str] = {}
        chunks: dict[str, list[dict]] = {}
        for group in plan["groups"]:
            category, letter = group["category"], group["letter"]
            members = [e for e in entries
                       if str(e.get("category") or "") == category
                       and str(e.get("letter") or "") == letter]
            members.sort(key=lambda e: (str(e.get("title") or ""), str(e.get("book_id") or "")))
            bucket, cur, cur_bytes = 0, [], 0
            for entry in members:
                size = sum(int(f.get("size") or 0) for f in (entry.get("files") or []))
                if cur and (len(cur) >= max_books or cur_bytes + size > max_bytes):
                    chunks[f"{category}/{letter}-{bucket + 1:02d}.zip"] = cur
                    bucket += 1
                    cur, cur_bytes = [], 0
                cur.append(entry)
                cur_bytes += size
            if cur:
                chunks[f"{category}/{letter}-{bucket + 1:02d}.zip"] = cur

        total_chunks = len(chunks)
        done = 0
        details: list[dict] = []
        written: list[str] = []
        reused = 0
        for package_rel, members in chunks.items():
            done += 1
            if self._chunk_ready(package_rel, members):
                reused += 1
                for entry in members:
                    moves[entry["book_id"]] = package_rel
                written.append(package_rel)
                continue
            if progress:
                progress(int(done / max(1, total_chunks) * 90),
                         f"拆包 {package_rel}（{len(members)} 本，{done}/{total_chunks}）")
            names = self._write_split_package(package_rel, members)
            for entry, new_names in zip(members, names):
                moves[entry["book_id"]] = package_rel
            written.append(package_rel)
            details.append({"package": package_rel, "books": len(members)})

        # 2) 改索引（先写索引，再删旧包；中途断电也只会多几个旧包，不会丢条目）
        for book_id, package_rel in moves.items():
            entry = by_id.get(book_id)
            if entry is None:
                continue
            entry["archive"] = package_rel
        index["books"] = entries
        self.write_index(index)

        # 3) 同步数据库里的归档路径与 archive_name
        self._sync_split_paths(moves)

        # 4) 旧包确认没人引用后再删
        still_used = {str(e.get("archive") or "") for e in entries}
        removed = []
        for group in plan["groups"]:
            for old in group["old"]:
                if not old or old in still_used or old in written:
                    continue
                path = root / old
                if path.exists():
                    try:
                        force_unlink(path)
                        removed.append(old)
                    except OSError as exc:
                        self.log.warning("旧包删不掉 %s：%s", old, exc)
        audit(self.ctx.db, "archive", "resplit",
              f"归档拆包：{plan['packages_before']} → {len(still_used)} 个包，"
              f"删旧包 {len(removed)} 个")
        return {"changed": len(moves), "packages": len(still_used),
                "removed": removed, "details": details}

    def _chunk_ready(self, package_rel: str, members: list[dict]) -> bool:
        """拆到一半被打断时，已经写好的分包直接复用，别整批重来。"""
        path = self.root() / package_rel
        if not path.exists():
            return False
        try:
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
                inner = json.loads(zf.read(ARCHIVE_INNER_INDEX).decode("utf-8"))
        except Exception:  # noqa: BLE001
            return False
        if len(inner.get("books") or []) != len(members):
            return False
        for entry in members:
            for item in entry.get("files") or []:
                if str(item.get("inner_name") or "") not in names:
                    return False
        return True

    def _write_split_package(self, package_rel: str, members: list[dict]) -> list[list[str]]:
        """按目标包把成员的文件从各自旧包里搬出来，写成新包。返回每个成员写入的名字列表。"""
        root = self.root()
        package = root / package_rel
        package.parent.mkdir(parents=True, exist_ok=True)
        tmp = _unique_temp(package)
        written: set[str] = set()
        result: list[list[str]] = []
        try:
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED,
                                 compresslevel=ARCHIVE_ZIP_COMPRESSLEVEL) as dst:
                for entry in members:
                    names: list[str] = []
                    for item in entry.get("files") or []:
                        src_rel = str(entry.get("archive") or "")
                        inner = str(item.get("inner_name") or "")
                        if not src_rel or not inner:
                            continue
                        src_path = root / src_rel
                        if not src_path.exists():
                            raise ArchiveError(f"旧包不存在：{src_rel}")
                        with zipfile.ZipFile(src_path) as src:
                            try:
                                info = src.getinfo(inner)
                            except KeyError as exc:
                                raise ArchiveError(f"{src_rel} 里没有 {inner}") from exc
                            target_name = inner
                            if target_name in written:
                                stem, dot, ext = inner.rpartition(".")
                                n = 2
                                while target_name in written:
                                    target_name = f"{stem} ({n}).{ext}" if dot else f"{inner} ({n})"
                                    n += 1
                                item["inner_name"] = target_name
                            self._copy_zip_entry(src, info, dst)
                        written.add(target_name)
                        names.append(target_name)
                    result.append(names)
                    # 包内索引最后写，写之前先把这本书的条目塞进去
                inner_books = []
                for entry in members:
                    inner_books.append({
                        "book_id": entry.get("book_id"),
                        "title": entry.get("title"),
                        "author": entry.get("author"),
                        "completion": entry.get("completion"),
                        "category": entry.get("category"),
                        "letter": entry.get("letter"),
                        "archive": package_rel,
                        "files": entry.get("files") or [],
                        "archived_at": entry.get("archived_at") or _now_text(),
                    })
                first = members[0] if members else {}
                zf_inner = {
                    "version": 3,
                    "category": first.get("category") or "",
                    "letter": first.get("letter") or "",
                    "updated_at": _now_text(),
                    "count": len(inner_books),
                    "books": inner_books,
                }
                with warnings.catch_warnings():
                    warnings.filterwarnings("ignore", message="Duplicate name:.*", category=UserWarning)
                    dst.writestr(ARCHIVE_INNER_INDEX,
                                 json.dumps(zf_inner, ensure_ascii=False, indent=2).encode("utf-8"))
            ok, why = self._verify_new_entries(tmp, sorted(written))
            if not ok:
                raise ArchiveError(f"{package_rel} 校验失败：{why}")
            os.replace(tmp, package)
            return result
        finally:
            _unlink_quiet(tmp)

    def _sync_split_paths(self, moves: dict[str, str]) -> None:
        """把库里归档位置的路径/备注改成新包，books.archive_name 一起改。"""
        if not moves:
            return
        from ..db.models import Book
        root = str(self.root())
        with self.ctx.db.session() as s:
            for book_id, package_rel in moves.items():
                book = s.get(Book, book_id)
                if book is not None:
                    book.archive_name = package_rel
                for content in (book.contents if book is not None else []):
                    for file_row in content.files:
                        for loc in file_row.locations:
                            if loc.kind == LocationKind.ARCHIVE:
                                loc.path = str(Path(root) / package_rel)

    def _verify_new_entries(self, archive: Path, names: list[str]) -> tuple[bool, str]:
        """校验新追加条目的 CRC/大小，并确认包内索引可读；不重读历史大包全部内容。"""
        try:
            with zipfile.ZipFile(archive) as zf:
                # 几百 MB 的大包每次 update 都 testzip 会把整包解压读一遍，
                # 时间直接翻倍；只对小于 50 MB 的包做全量测试。
                if archive.stat().st_size < 50 * 1024 * 1024:
                    bad = zf.testzip()
                    if bad is not None:
                        return False, f"ZIP 完整性测试失败：{bad}"
                for name in names:
                    try:
                        info = zf.getinfo(name)
                    except KeyError:
                        return False, f"新条目 {name} 写入后找不到"
                    with zf.open(info) as src:
                        while src.read(1024 * 1024):
                            pass
                try:
                    inner = json.loads(zf.read(ARCHIVE_INNER_INDEX).decode("utf-8"))
                except (KeyError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                    return False, f"包内索引写入后无法读取：{exc}"
                if not isinstance(inner, dict) or not isinstance(inner.get("books"), list):
                    return False, "包内索引结构异常"
        except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
            return False, f"ZIP 校验失败：{exc}"
        return True, ""

    def _mark_archived(self, entries: list[dict]) -> None:
        """写数据库：清待归档标记、记包名、登记归档位置、本地设 3 天保留期。"""
        from ..db.models import Book, FileLocation

        retain_until = _now_naive() + timedelta(days=self.retain_days())
        with self.ctx.db.session() as s:
            for entry in entries:
                book = s.get(Book, entry.get("book_id") or "")
                if book is None:
                    continue
                book.needs_archive = False
                book.archive_name = entry.get("archive") or ""
                for file_entry in entry.get("files") or []:
                    file_id = file_entry.get("file_id")
                    if not file_id:
                        continue
                    local = (
                        s.query(FileLocation)
                        .filter(FileLocation.file_id == file_id, FileLocation.kind == LocationKind.LOCAL)
                        .first()
                    )
                    if local is not None and local.state not in ("cleaned", "archived_deleted"):
                        local.state = "archive_pending_delete"
                        local.retain_until = retain_until
                    archive_path = str((self.root() / (entry.get("archive") or "")).resolve())
                    archived = (
                        s.query(FileLocation)
                        .filter(
                            FileLocation.file_id == file_id,
                            FileLocation.kind == LocationKind.ARCHIVE,
                            FileLocation.path == archive_path,
                            FileLocation.note == (file_entry.get("inner_name") or ""),
                        )
                        .first()
                    )
                    if archived is None:
                        # 同一文件在同一包里换过名字时，旧 inner_name 的归档位置已失效，
                        # 先清掉，避免一个文件留下多条 archive 记录。
                        for old_row in (
                            s.query(FileLocation)
                            .filter(
                                FileLocation.file_id == file_id,
                                FileLocation.kind == LocationKind.ARCHIVE,
                                FileLocation.path == archive_path,
                                FileLocation.note != (file_entry.get("inner_name") or ""),
                            )
                            .all()
                        ):
                            s.delete(old_row)
                        s.add(
                            FileLocation(
                                file_id=file_id,
                                kind=LocationKind.ARCHIVE,
                                path=archive_path,
                                state="verified",
                                size=int(file_entry.get("size") or 0),
                                sha256=file_entry.get("sha256") or "",
                                note=file_entry.get("inner_name") or "",
                                verified_at=_now_naive(),
                            )
                        )
                    else:
                        archived.state = "verified"
                        archived.size = int(file_entry.get("size") or 0)
                        archived.sha256 = file_entry.get("sha256") or ""
                        archived.verified_at = _now_naive()

    # ---------- 延迟删除本地 ----------
    def prune_stale_versions(self, book_ids: list[str] | None = None,
                             progress: Callable[[int, str], None] | None = None) -> dict:
        """清掉包内同一本书叠着的旧版，只留与「当前版大小」一致的那一条。

        老的追加式归档每更一次就往包里多塞一份，同一本能叠十几份。这里按当前版
        大小认条目，多余的从包内和索引里一起剔除；认不出来（大小都不匹配）的不动，
        交给重新归档处理。
        """
        from ..db.models import BookContent, BookFile

        result = {"books": 0, "removed": 0, "packages": [], "skipped": []}
        wanted = {str(x) for x in book_ids or [] if x}
        with self.ctx.db.session() as s:
            current = {
                str(book_id): int(size or 0)
                for book_id, size in (
                    s.query(BookContent.book_id, BookFile.size)
                    .join(BookFile, BookFile.content_id == BookContent.content_id)
                    .filter(BookFile.is_current.is_(True))
                    .all()
                )
            }

        with _INDEX_LOCK:
            index = self.read_index()
            entries = {str(b.get("book_id")): b for b in index.get("books") or [] if b.get("book_id")}
            per_package: dict[str, dict[str, set[str]]] = {}
            trimmed: list[tuple[str, list[dict]]] = []
            for book_id, entry in entries.items():
                if wanted and book_id not in wanted:
                    continue
                files = entry.get("files") or []
                if len(files) < 2:
                    continue
                size = current.get(book_id)
                if size is None:
                    continue
                keep = [f for f in files if int(f.get("size") or 0) == size]
                if not keep:
                    result["skipped"].append(f"{entry.get('title')}：包内没有当前版大小，跳过")
                    continue
                keep.sort(key=lambda f: 0 if f.get("is_current") else 1)
                keep_one = keep[0]
                base = _base_inner_name(str(keep_one.get("inner_name") or ""))
                drop = {
                    str(f.get("inner_name")) for f in files
                    if f is not keep_one and f.get("inner_name")
                    and _base_inner_name(str(f.get("inner_name"))) == base
                }
                if not drop:
                    # 改名过的旧版（作者多打一个字母、「（番外）」后缀、标题少了空格）
                    # 基名对不上，再用相似度认一次；分卷（上/中/下）名字差得多，不会被误删。
                    import difflib

                    for f in files:
                        name = str(f.get("inner_name") or "")
                        if f is keep_one or not name:
                            continue
                        ratio = difflib.SequenceMatcher(
                            None, base, _base_inner_name(name)).ratio()
                        if ratio >= 0.82:
                            drop.add(name)
                if not drop:
                    # 「（1v2 更137）」这类连载标注会把相似度拉低到 0.8 以下，
                    # 但条目名里还带着书名：同书多条且没有分卷标记，就算重复版本。
                    import re as _re

                    title = str(entry.get("title") or "").strip()
                    others = [f for f in files if f is not keep_one]
                    volume = _re.compile(r"[（(](上|中|下|卷[一二三四五六七八九十百\d]*)[）)]")
                    if title and others and not any(
                        volume.search(str(f.get("inner_name") or "")) for f in files
                    ) and all(
                        title.replace(" ", "") in str(f.get("inner_name") or "").replace(" ", "")
                        for f in others
                    ):
                        drop = {str(f.get("inner_name")) for f in others if f.get("inner_name")}
                if not drop:
                    continue
                per_package.setdefault(str(entry.get("archive")), {})[book_id] = drop
                trimmed.append((book_id, [keep_one]))

            total = max(len(per_package), 1)
            for step, (package_rel, trim) in enumerate(sorted(per_package.items()), start=1):
                if progress:
                    progress(int((step - 1) / total * 90) + 5,
                             f"清理包内旧版 {package_rel}（{len(trim)} 本）")
                try:
                    self._rewrite_package(package_rel, [], trim_entries=trim)
                except Exception as exc:  # noqa: BLE001 - 单个包失败不影响其他包
                    result["skipped"].append(f"{package_rel}：{exc}")
                    continue
                result["packages"].append(package_rel)
                result["books"] += len(trim)
                result["removed"] += sum(len(v) for v in trim.values())

            for book_id, files in trimmed:
                entry = entries.get(book_id)
                if entry is not None and entry.get("archive") in result["packages"]:
                    entry["files"] = files
            if result["packages"]:
                index["books"] = list(entries.values())
                self.write_index(index)
        if progress:
            progress(100, f"清理完成：{result['books']} 本，删除 {result['removed']} 个旧条目")
        return result

    def cleanup_archived_local(self, *, force: bool = False) -> dict:
        """删除已归档且过了保留期的本地副本；书库记录、归档包、云端都不动。"""
        result = {"files": 0, "failed": [], "checked_at": _now_text()}
        root = Path(self.ctx.library_root).resolve()
        from ..db.models import FileLocation

        now = _now_naive()
        with self.ctx.db.session() as s:
            candidates = (
                s.query(FileLocation)
                .filter(
                    FileLocation.kind == LocationKind.LOCAL,
                    FileLocation.state == "archive_pending_delete",
                )
                .all()
            )
            for loc in candidates:
                retain = loc.retain_until
                if retain is not None and retain.tzinfo is not None:
                    retain = retain.replace(tzinfo=None)
                if not force:
                    if retain is None or retain > now:
                        continue
                archive = (
                    s.query(FileLocation)
                    .filter(
                        FileLocation.file_id == loc.file_id,
                        FileLocation.kind == LocationKind.ARCHIVE,
                        FileLocation.state == "verified",
                    )
                    .first()
                )
                if archive is None:
                    result["failed"].append(f"{loc.path}：没有可验证的归档条目，保留本地文件")
                    continue
                package = Path(archive.path)
                inner = archive.note or ""
                if not package.is_file() or not inner:
                    result["failed"].append(f"{loc.path}：归档包或条目不存在，保留本地文件")
                    continue
                try:
                    with zipfile.ZipFile(package) as zf:
                        info = zf.getinfo(inner)
                        if loc.size and int(info.file_size) != int(loc.size):
                            result["failed"].append(
                                f"{loc.path}：归档条目大小 {info.file_size} 与本地 {loc.size} 不一致，保留"
                            )
                            continue
                        with zf.open(info) as src:
                            while src.read(1024 * 1024):
                                pass
                except (KeyError, zipfile.BadZipFile, OSError, RuntimeError) as exc:
                    result["failed"].append(f"{loc.path}：归档条目校验失败（{exc}），保留")
                    continue

                path = Path(loc.path)
                try:
                    if path.exists():
                        resolved = path.resolve()
                        if root not in resolved.parents:
                            result["failed"].append(f"{path}：不在书库目录内，拒绝删除")
                            continue
                        force_unlink(path)
                        result["files"] += 1
                    loc.state = "archived_deleted"
                    loc.retain_until = None
                except Exception as exc:  # noqa: BLE001
                    result["failed"].append(f"{path}：{exc}")
        if result["files"]:
            audit(
                self.ctx.db,
                "archive",
                "cleanup_archived_local",
                f"归档保留期到，删除本地副本 {result['files']} 个（书库与云端保留）",
                level="WARNING",
            )
        return result

    # ---------- 校验 ----------
    def verify(self, progress: Callable[[int, str], None] | None = None) -> dict:
        """校验 ZIP 包本身、包内索引、全局索引三者是否对得上；只检测不修复。"""
        root = self.root()
        if not root.exists():
            return {"archives": [], "issues": [], "checked_at": _now_text(), "empty": True}

        index = self.read_index()
        index_by_id = {e.get("book_id"): e for e in index.get("books") or []}
        archives = sorted(p for p in root.rglob("*.zip") if p.is_file())
        report = {"archives": [], "issues": [], "checked_at": _now_text()}
        if index.get("_broken"):
            report["issues"].append(f"全局索引损坏：{index['_broken']}")

        for step, path in enumerate(archives, start=1):
            if progress:
                progress(int(step / max(len(archives), 1) * 90), f"校验 {path.name}")
            item = {"name": path.relative_to(root).as_posix(), "ok": True, "entries": 0, "error": ""}
            try:
                with zipfile.ZipFile(path) as zf:
                    bad = zf.testzip()
                    if bad is not None:
                        item["ok"] = False
                        item["error"] = f"ZIP 完整性测试失败：{bad}"
                        report["issues"].append(f"{item['name']}：{item['error']}")
                        report["archives"].append(item)
                        continue
                    names = {i.filename for i in zf.infolist() if not i.is_dir()}
                inner = self._read_inner_index(path)
                inner_books = inner.get("books") or []
                is_epub_package = path == root / ARCHIVE_EPUB_PACKAGE
                item["entries"] = len(inner_books) if inner_books else len(names)
                if not inner_books and not is_epub_package:
                    item["error"] = "包内缺少 _包内索引.json 或为空"
                    report["issues"].append(f"{item['name']}：{item['error']}")
                for entry in inner_books:
                    for file_entry in entry.get("files") or []:
                        name = file_entry.get("inner_name") or ""
                        if name and name not in names:
                            report["issues"].append(f"{item['name']}：{name} 在包里找不到")
                    global_entry = index_by_id.get(entry.get("book_id"))
                    if global_entry is None:
                        report["issues"].append(f"{item['name']}：{entry.get('title')} 未登记进全局索引")
                    elif global_entry.get("archive") != item["name"]:
                        report["issues"].append(
                            f"{item['name']}：{entry.get('title')} 在全局索引里指向 {global_entry.get('archive')}"
                        )
            except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
                item["ok"] = False
                item["error"] = str(exc)
                report["issues"].append(f"{item['name']}：{exc}")
            report["archives"].append(item)

        for entry in index.get("books") or []:
            archive = entry.get("archive") or ""
            if archive and not (root / archive).exists():
                report["issues"].append(f"全局索引：{entry.get('title')} 指向的 {archive} 不存在")
        if progress:
            progress(100, "校验完成")
        return report

    # ---------- 统计 ----------
    def stats(self) -> dict:
        root = self.root()
        index = self.read_index()
        files = sorted(p for p in root.rglob("*.zip") if p.is_file()) if root.exists() else []
        return {
            "available": True,
            "root": str(root),
            "archives": [
                {
                    "name": p.relative_to(root).as_posix(),
                    "size": p.stat().st_size,
                    "mtime": datetime.fromtimestamp(p.stat().st_mtime),
                    "entries": len((self._read_inner_index(p).get("books") or [])),
                }
                for p in files
            ],
            "books": len(index.get("books") or []),
            "pending": len(self.pending_books()),
            "updated_at": index.get("updated_at") or "",
        }

    # ---------- 旧界面兼容 ----------
    def split_group(self, group: str, progress: Callable[[int, str], None] | None = None) -> dict:
        if progress:
            progress(100, "ZIP 方案不需要拆包")
        return {
            "made": [],
            "failed": [],
            "skipped": [],
            "note": "现在是 3 类 × A-Z/# 的独立 ZIP 包，不需要再拆分旧的分组包。",
        }

    # ---------- 归档内容读取 ----------
    def read_entry_bytes(self, archive: Path, inner_name: str, limit: int | None = None) -> bytes:
        """从归档 ZIP 流式读取一个条目；limit 只读取前 N 字节。"""
        with zipfile.ZipFile(archive) as zf:
            info = zf.getinfo(inner_name)
            with zf.open(info) as src:
                if limit is None:
                    return src.read()
                return src.read(limit)

    def materialize(self, archive: Path, inner_name: str, cache_dir: Path) -> Path:
        """把归档里的一个条目临时解到缓存；调用方负责 LRU/清理。"""
        cache_dir.mkdir(parents=True, exist_ok=True)
        safe = _safe_name(inner_name, "归档文件.bin")
        token = hashlib.sha1(f"{archive.resolve()}:{inner_name}".encode("utf-8")).hexdigest()[:10]
        target = cache_dir / f"{token}_{safe}"
        if target.exists():
            try:
                if target.stat().st_mtime >= archive.stat().st_mtime:
                    return target
            except OSError:
                return target
        data = self.read_entry_bytes(archive, inner_name)
        part = target.with_suffix(target.suffix + ".part")
        part.write_bytes(data)
        os.replace(part, target)
        return target
