"""A26-R8 外部历史来源 · 内存只读读取器。

边界（对齐任务书与 R7 核验结论）：

- **只读、不落库**：解析归档包内索引、历史版本台账 CSV、备份 SQLite 的
  ``original_name``、改名 JSON；结果统一转换为内存中的 :class:`LegacySourceRecord`，
  交给现有 :class:`TagRecoveryService` 处理。**不新增 ORM 表 / 中间层持久化库，
  不写入任何外部来源，不修改资料库结构**。
- **流式按需读取**：归档 ZIP 只打开目录并读取包内索引 JSON 条目，不解压正文、不把
  整包加载进内存；备份 SQLite 以 ``mode=ro`` 只读打开；CSV / JSON 只读解析。
- **证据不足不伪装可靠候选**：损坏归档、缺失 / 重复条目、指纹冲突、无法关联都在记录
  上明确标记；解析错误收集到 ``errors``，不静默丢弃、不臆造关联。
- 本模块不依赖 Qt；纯函数 / 读取器可直接隔离单测。
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from . import models


# ---------------------------------------------------------------------------
# L5 可信凭据的信任边界（R8-R2-R1-R1）
# ---------------------------------------------------------------------------
#
# 单进程 Python 架构下，**不存在能防御已拥有本机代码执行权限调用方的
# 不可伪造边界**：调用方可以读到任意模块常量、调用任意函数、改任意对象字段。
# 因此本轮**不再使用硬编码密钥 / 私有函数 / SHA 混淆制造“不可伪造”假象**。
#
# 采用的是朴素的 fail-closed 进程内调用边界：
#
# - 外部调用方直接 ``ArchiveL5Proof(...)`` 构造的对象，内部签发标记 ``_issued``
#   为假，服务层一律不采信为可信 L5；
# - 唯一把 ``_issued`` 置真的路径是受控核验器 :class:`ArchiveL5Verifier` 在同一
#   受控调用链中，实际打开 ZIP 条目、流式读正文、实时回算 SHA 并与索引 SHA 比对
#   通过后，在本模块内部生成凭据；
# - 本边界只区分“核验器同一调用链产物”与“外部手工声明对象”，**不宣称能防御
#   已经可以修改本机代码 / 反射改哨兵的恶意进程**；后者属本机安全域，超出本模块
#   能力，如实标注、不夸大。


def _hash_file_stream(path: Path, chunk: int = 65536) -> str:
    """流式计算文件 SHA256（分块读取，不把整包载入内存）；不可读返回空串。"""
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                block = f.read(chunk)
                if not block:
                    break
                digest.update(block)
        return digest.hexdigest()
    except OSError:
        return ""


def hash_archive_file(path: Path) -> str:
    """公开接口：流式计算归档文件当前磁盘内容 SHA256；不可读 / 失败返回空串。

    服务层在 L5 最终准入闸门用它复核归档**当前磁盘身份**，不能只比对内存中
    缓存的旧 SHA 字符串；路径缺失 / 计算失败时调用方必须按 fail-closed 处理。
    """
    return _hash_file_stream(Path(path))


# ---------------------------------------------------------------------------
# 统一内存证据记录
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ArchiveL5Proof:
    """归档条目 L5 正文流读核验凭据（R8-R2-R1-R1）。

    **公开构造不构成可信凭据**：调用方可直接实例化并填入 ``verified=True``，
    手工构造的对象内部签发标记 ``_issued`` 为假，服务层不予采信。可信凭据只能
    由 :class:`ArchiveL5Verifier` 在同一受控调用链中实际打开 ZIP 条目、流式读取
    正文、实时回算 SHA256 并与索引 SHA 比对通过后，在模块内部置签发标记生成。
    R7 已流读核验的 674 条结果若尚未形成稳定身份映射接入，对应记录不构造本凭据，
    保持 ``unverified``，不伪造可信 L5。

    信任边界为进程内调用边界，不防御已拥有本机代码执行权限的恶意进程（详见模块
    顶部说明）。

    属性:
        archive_id: 归档包内容身份（整包流式 SHA256），非文件名。
        entry_ref: 归档条目稳定身份（``record_id`` / ``book_ref`` 等效键）。
        index_sha256: 包内索引记录的 SHA256。
        body_sha256: 流读正文后回算的 SHA256。
        verified: 核验结果是否有效（正文 SHA == 索引 SHA 且身份对应）。
        _issued: 核验器内部签发标记；外部构造默认假，不可由外部流程置真。
    """

    archive_id: str
    entry_ref: str
    index_sha256: str
    body_sha256: str
    verified: bool
    _issued: bool = False


@dataclass(frozen=True)
class LegacySourceRecord:
    """一条来自外部历史来源的证据记录（内存对象，不落库、不回填）。

    属性:
        source_type: 来源类型（``models.SRC_*``）。
        record_id: 来源侧记录 ID（file_id / CSV 行标识 / JSON 键等）。
        raw_name: 原始字符串（原始文件名 / 归档条目名 / 旧标题）。
        sha256: 来源文件指纹，缺失为空串。
        path: 来源路径，缺失为空串。
        level: 归档核验层级（``models.LEVEL_L1..L5``），非归档来源为空。
        is_current: 归档条目是否标记为当前版；改名旧名置 False。
        old_title / new_title: 改名记录的旧 → 新标题映射。
        title / author: 来源侧题名 / 作者，仅作辅助线索。
        locator: 来源定位（归档包名 / 文件名 / 行号等）。
        book_ref: 来源侧书籍标识（book_id 或辅助键），不用于跨库可靠归并。
        archive_id: 归档包内容身份（整包流式 SHA256），凭据跨包移植时据此比对。
        l5_proof: L5 正文流读核验凭据；缺省 ``None`` 表示无可信 L5 凭据，
            归档记录不得仅凭 ``level=L5`` 进入当前版预览。
    """

    source_type: str
    record_id: str
    raw_name: str
    sha256: str = ""
    path: str = ""
    level: str = ""
    is_current: bool = True
    old_title: str = ""
    new_title: str = ""
    title: str = ""
    author: str = ""
    locator: str = ""
    book_ref: str = ""
    archive_id: str = ""
    l5_proof: Optional[ArchiveL5Proof] = None


# ---------------------------------------------------------------------------
# 归档 ZIP 包内索引（流式只读，不解压正文）
# ---------------------------------------------------------------------------

_INDEX_ENTRY = "_包内索引.json"


def read_archive_zip(zip_path: Path) -> tuple[list[LegacySourceRecord], list[str]]:
    """读取单个归档 ZIP 的包内索引，输出条目证据记录。

    只读取索引 JSON 条目；损坏包、重复条目、缺字段均记录到返回的 ``errors``，
    不抛断整批。返回 ``(records, errors)``。
    """
    records: list[LegacySourceRecord] = []
    errors: list[str] = []
    locator = Path(zip_path).name
    # 归档包内容身份取整包流式 SHA256（不按文件名区分）；同名不同内容必不同值。
    archive_id = _hash_file_stream(zip_path)

    try:
        zf = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError) as exc:
        return records, [f"归档包不可读 {locator}: {type(exc).__name__}: {exc}"]

    with zf:
        names = zf.namelist()
        # 重复条目显式记录，不静默去重。
        seen: dict[str, int] = {}
        for n in names:
            seen[n] = seen.get(n, 0) + 1
        for n, count in seen.items():
            if count > 1:
                errors.append(f"归档包 {locator} 存在重复条目: {n} ×{count}")

        if _INDEX_ENTRY not in names:
            errors.append(f"归档包 {locator} 缺少包内索引 {_INDEX_ENTRY}")
            return records, errors

        try:
            raw = zf.read(_INDEX_ENTRY)
            index = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            errors.append(f"归档包 {locator} 索引解析失败: {type(exc).__name__}: {exc}")
            return records, errors

    books = index.get("books") or []
    for book in books:
        book_id = str(book.get("book_id") or "")
        title = str(book.get("title") or "")
        author = str(book.get("author") or "")
        files = book.get("files") or []
        if not files:
            errors.append(f"归档包 {locator} 书籍 {book_id or title} 索引无文件条目")
        for f in files:
            file_id = str(f.get("file_id") or "")
            inner = str(f.get("inner_name") or f.get("name") or "")
            sha = str(f.get("sha256") or "")
            size = f.get("size")
            is_current = bool(f.get("is_current", True))
            records.append(LegacySourceRecord(
                source_type=models.SRC_ARCHIVE_ENTRY,
                record_id=file_id,
                raw_name=inner,
                sha256=sha,
                path=str(zip_path),  # 归档文件实际路径，供服务层复核当前磁盘身份
                level=models.LEVEL_L4,  # 条目来自包内索引；正文 SHA 是否一致需 L5 流读核验
                is_current=is_current,
                title=title,
                author=author,
                locator=locator,
                book_ref=book_id,
                archive_id=archive_id,
            ))
            # size 暂不进入记录结构；保留以备后续核验层级升级。
            _ = size
    return records, errors


class ArchiveL5Verifier:
    """受控归档条目 L5 流读核验器（只读、不写入任何归档或资料库）。

    可信 L5 凭据的唯一生成路径：核验器在**同一个二进制文件句柄**上完成整包内容
    身份 SHA 计算与 ZIP 条目解析 / 正文流读——先在该句柄上分块流式读完整包算
    包身份 SHA，再 seek 回首字节交 ``zipfile`` 解析同一份内容。这样用于签发凭据的
    包身份 SHA 与实际被打开读取的是同一份归档，避免“先对文件 A 算 SHA、随后打开
    已被替换的文件 B”的替换窗口。手工构造的凭据对象签发标记为假，服务层不予采信。

    归档包身份取整包流式 SHA256（非文件名）：凭据绑定该包内容身份、条目身份、
    索引 SHA 与正文回算 SHA。以下情形一律返回 ``None``，不产生可信凭据：
    - 归档包不可读 / 包身份无法计算（流式 SHA 失败）；
    - 条目缺失、重复（无法唯一定位）或条目身份不明；
    - 正文读取失败、条目损坏；
    - 正文回算 SHA 与索引 SHA 不一致；
    - 记录归档包身份与本包内容身份不一致（凭据跨包移植）；
    - 索引 SHA / 条目名为空。

    信任边界为进程内调用边界，不防御已拥有本机代码执行权限的恶意进程。
    """

    def __init__(self, zip_path: Path) -> None:
        self._zip_path = Path(zip_path)
        # 最近一次成功核验的包内容身份；构造时不提前打开文件，避免与后续读取之间
        # 留下可被替换的窗口。
        self._archive_id = ""

    @property
    def archive_id(self) -> str:
        """最近一次成功核验所绑定归档包的内容身份（整包流式 SHA256）。"""
        return self._archive_id

    def verify(self, record: LegacySourceRecord) -> Optional[ArchiveL5Proof]:
        entry_name = record.raw_name
        index_sha = record.sha256
        if not entry_name or not index_sha:
            return None
        if not record.record_id and not record.book_ref:
            return None

        raw: Optional[io.BufferedReader] = None
        try:
            try:
                raw = open(self._zip_path, "rb")
            except OSError:
                return None

            # 同一文件句柄：先分块流式读完整包算包身份 SHA，再 seek 回首字节交
            # zipfile 解析。句柄在 open 后绑定当时的底层 inode，句柄内不会因路径
            # 替换跳到新文件；包身份 SHA 与后续条目读取来自同一份内容。
            archive_digest = hashlib.sha256()
            raw.seek(0)
            while True:
                block = raw.read(65536)
                if not block:
                    break
                archive_digest.update(block)
            archive_id = archive_digest.hexdigest()

            # 记录归档包身份若非空，必须与本包内容身份一致，拒绝跨包移植。
            if record.archive_id and record.archive_id != archive_id:
                return None

            raw.seek(0)
            try:
                zf = zipfile.ZipFile(raw)
            except (zipfile.BadZipFile, OSError):
                return None

            with zf:
                names = zf.namelist()
                matches = [n for n in names if n == entry_name]
                # 缺失 / 重复 / 无法唯一定位条目，拒绝出凭据。
                if len(matches) != 1:
                    return None
                name = matches[0]
                body_digest = hashlib.sha256()
                with zf.open(name) as src:
                    while True:
                        chunk = src.read(65536)
                        if not chunk:
                            break
                        body_digest.update(chunk)
                body_digest_hex = body_digest.hexdigest()
        except (OSError, zipfile.BadZipFile, KeyError):
            return None
        finally:
            if raw is not None:
                try:
                    raw.close()
                except OSError:
                    pass

        if body_digest_hex != index_sha:
            return None

        entry_ref = record.record_id or record.book_ref
        proof = ArchiveL5Proof(
            archive_id=archive_id,
            entry_ref=entry_ref,
            index_sha256=index_sha,
            body_sha256=body_digest_hex,
            verified=True,
        )
        # 核验器内部签发标记；外部手工构造的对象该标记恒为假。
        object.__setattr__(proof, "_issued", True)
        self._archive_id = archive_id
        return proof


# ---------------------------------------------------------------------------
# 历史版本台账 CSV（只读）
# ---------------------------------------------------------------------------

def read_ledger_csv(csv_path: Path) -> tuple[list[LegacySourceRecord], list[str]]:
    """只读解析历史版本台账 CSV，输出历史文件名 / 指纹证据记录。"""
    records: list[LegacySourceRecord] = []
    errors: list[str] = []
    locator = Path(csv_path).name

    try:
        text = Path(csv_path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        return records, [f"台账 CSV 不可读 {locator}: {type(exc).__name__}: {exc}"]

    reader = csv.DictReader(io.StringIO(text))
    headers = reader.fieldnames or []

    def col(*names: str) -> Optional[str]:
        for name in names:
            for h in headers:
                if h and h.strip() == name:
                    return h
        return None

    c_book = col("book_id", "书籍ID")
    c_title = col("书名")
    c_author = col("作者")
    c_hist = col("历史文件名")
    c_sha = col("历史SHA256")
    c_zip = col("归档ZIP")
    c_inner = col("归档包内名")

    for row_no, row in enumerate(reader, start=2):
        hist_name = str((row.get(c_hist) or "") if c_hist else "").strip()
        if not hist_name:
            continue
        records.append(LegacySourceRecord(
            source_type=models.SRC_ARCHIVE_LEDGER,
            record_id=str((row.get(c_book) or "") if c_book else ""),
            raw_name=hist_name,
            sha256=str((row.get(c_sha) or "") if c_sha else "").strip(),
            path=str((row.get(c_zip) or "") if c_zip else "").strip(),
            level="",  # 台账仅记录指向，层级以归档包核验为准
            # 历史版本台账记录的是历史文件名 / 历史 SHA / 历史归档信息，属历史来源，
            # 不继承默认当前状态；即使历史 SHA 与当前文件相同，历史文件名标签也不挂当前版。
            is_current=False,
            title=str((row.get(c_title) or "") if c_title else "").strip(),
            author=str((row.get(c_author) or "") if c_author else "").strip(),
            locator=f"{locator}:行{row_no}",
            book_ref=str((row.get(c_book) or "") if c_book else ""),
        ))
    return records, errors


# ---------------------------------------------------------------------------
# 备份 SQLite（mode=ro 只读）
# ---------------------------------------------------------------------------


def read_backup_db(db_path: Path) -> tuple[list[LegacySourceRecord], list[str]]:
    """以只读方式打开备份 SQLite，读取文件原始文件名 / 指纹证据。

    不执行任何写入；库结构缺表 / 缺列时记录错误并返回已得记录。
    """
    records: list[LegacySourceRecord] = []
    errors: list[str] = []
    locator = Path(db_path).name
    uri = f"file:{db_path}?mode=ro"

    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        return records, [f"备份库不可读 {locator}: {type(exc).__name__}: {exc}"]

    try:
        conn.row_factory = sqlite3.Row
        # 关联链：book_files.content_id -> book_contents.content_id -> books.book_id。
        rows = conn.execute(
            """
            SELECT f.file_id, f.original_name, f.sha256, f.source_path,
                   b.title, b.author
            FROM book_files f
            LEFT JOIN book_contents c ON f.content_id = c.content_id
            LEFT JOIN books b ON c.book_id = b.book_id
            """
        ).fetchall()
    except sqlite3.Error as exc:
        errors.append(f"备份库 {locator} 查询失败: {type(exc).__name__}: {exc}")
        conn.close()
        return records, errors

    for r in rows:
        original = str(r["original_name"] or "")
        if not original:
            continue
        records.append(LegacySourceRecord(
            source_type=models.SRC_BACKUP_ORIGINAL,
            record_id=str(r["file_id"] or ""),
            raw_name=original,
            sha256=str(r["sha256"] or ""),
            path=str(r["source_path"] or ""),
            title=str(r["title"] or ""),
            author=str(r["author"] or ""),
            locator=locator,
            book_ref="",
        ))
    conn.close()
    return records, errors


# ---------------------------------------------------------------------------
# 改名记录 JSON（只读；old → new 标题映射）
# ---------------------------------------------------------------------------

_RENAME_KIND_SOURCE = {
    models.SRC_RENAME_USER: "user",
    models.SRC_RENAME_GAP: "gap",
    models.SRC_RENAME_BRACKET: "bracket",
    models.SRC_RENAME_ALIGN: "align",
}


def read_rename_json(json_path: Path, kind: str) -> tuple[list[LegacySourceRecord], list[str]]:
    """解析改名记录 JSON。

    ``kind`` 取 ``models.SRC_RENAME_*``；user 类读取 ``report.renamed[{book_id,old,new}]``，
    其余按容错结构抽取含 ``orig / old / new`` 的条目。返回 ``(records, errors)``。
    """
    records: list[LegacySourceRecord] = []
    errors: list[str] = []
    locator = Path(json_path).name
    source = _RENAME_KIND_SOURCE.get(kind)
    if source is None:
        return records, [f"未知改名记录类型: {kind}"]

    try:
        data = json.loads(Path(json_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return records, [f"改名 JSON 不可读 {locator}: {type(exc).__name__}: {exc}"]

    entries: list[dict[str, Any]] = []
    if source == "user":
        report = (data or {}).get("report") or {}
        entries = report.get("renamed") or []
    else:
        # 容错：data 可能是 dict 包列表，或直接是列表。
        if isinstance(data, list):
            entries = [e for e in data if isinstance(e, dict)]
        elif isinstance(data, dict):
            for key in ("renamed", "items", "records", "detail"):
                if isinstance(data.get(key), list):
                    entries = [e for e in data[key] if isinstance(e, dict)]
                    break

    for row_no, e in enumerate(entries, start=1):
        old = str(e.get("old") or e.get("orig") or e.get("original") or "")
        new = str(e.get("new") or e.get("new_name") or "")
        book_ref = str(e.get("book_id") or e.get("id") or "")
        if not old and not new:
            continue
        records.append(LegacySourceRecord(
            source_type=kind,
            record_id=book_ref,
            raw_name=old,
            old_title=old,
            new_title=new,
            title=new,
            locator=f"{locator}:#{row_no}",
            book_ref=book_ref,
            is_current=False,  # 旧标题属历史信息，不冒充当前版
        ))
    return records, errors


def collect_read_errors(results: list[tuple[list[LegacySourceRecord], list[str]]]) -> list[str]:
    """汇总各读取器错误信息（服务层记录到预览备注，不静默丢弃）。"""
    out: list[str] = []
    for _, errs in results:
        out.extend(errs)
    return out
