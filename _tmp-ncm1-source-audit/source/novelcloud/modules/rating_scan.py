"""分级打星扫描（清洗前置，方案 A 口径 2026-12-17）。

口径：
  - 处置与评级分开。待删是程序判定的处置标记，不占人工星级；留存书才评星级。
  - 3 三星重点：人工标重点/阅读记录抬，程序不给；精洗 + 人工复核。
  - 2 两星普通：程序铺底默认；自动洗 + 抽检。
  - 1 待删候选：程序判出的硬损坏/过短/乱码/填零/重复副本，落 purge_queue 待删；
    人工不改这个档。
  - 0 未评/存疑：书名对不上、缺名单独挂批，暂不定级。
  - 元数据不全（作者空、简介缺）不压档；乱码换编码救回不压档；来源平台只作画像标签。

本模块第一版只依赖台账已有统计字段 + 少量乱码重解；正文广告密度 / 排版破碎等
需要通读正文的判据留作后续钩子，不在这一版硬压档。
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

from sqlalchemy import text

from . import source_platform

# 档位
RATING_PENDING = 0   # 未评 / 暂不定级（存疑批）
RATING_BAD = 1       # 待删候选（程序判，走待删队列；人工不改这个档）
RATING_NORMAL = 2    # 两星普通（程序铺底默认）
RATING_KEY = 3       # 三星重点（人工抬，程序不给）

# 残篇过短阈值：正文字数低于此值按残篇候选挂待删。1500–5000 字多为真短篇，不压。
SHORT_CHARS = 1500
# 重解救回判据：最佳编码下中文字占比下限、替换符比例上限
RECOVER_ZH_RATIO = 0.30
RECOVER_REPL_RATIO = 0.02

_CN_RE = re.compile(r"[一-鿿]")

# 两星内部风险分层（不改档位，只标清洗排队优先级）。
# 复核批：头尾样本命中搬运残留，或结构/元数据可疑，清洗前人工瞄一眼。
_RE_URL = re.compile(r"https?://|www\.|\.cc/|\.com/|\.net/|\.cn/|\.org/", re.I)
_RE_WORKSNO = re.compile(r"作品编号[:：]?\s*\d{3,}")
_RE_SHAREUP = re.compile(
    r"共享平台|书友上传|此文件由|本书由.{0,10}上传|小说下载尽在|书包CC|书包", re.I)
# 无章节结构且字数偏低：解析没切出目录，又偏短，疑似残篇/排版破碎。
_NO_CHAPTER_SHORT = 10_000

# 处置去向（方案 A：扫描落待删队列，删除环节批量消费）。
DISP_AUTO_DELETE = "auto_delete"   # 命中自动删类，进待删队列
DISP_SUSPECT = "suspect"           # 存疑挂人工批，不自动删
DISP_NORMAL = "normal"             # 两星普通，进自动洗/抽检

# 自动删判据前缀（2026-12-17 口径：硬损坏 + 过短 + 重复副本，判出即入队）。
_AUTO_DELETE_PREFIXES = (
    "解析失败", "过短残篇", "乱码不可救", "正文填零损坏", "重复副本",
)


# ---------------------------------------------------------------- 取数

def select_targets(db, completions: tuple[str, ...] | None = None,
                   book_ids: list[str] | None = None) -> list[dict]:
    """取出在册、排除待确认的当前正本，一本一行。"""
    wanted = set(book_ids or [])
    where = ""
    if completions:
        marks = ",".join(f"'{c}'" for c in completions)
        where = f" AND b.completion IN ({marks})"
    with db.session() as session:
        rows = list(session.execute(text(f"""
            SELECT b.book_id, b.title, b.author, b.completion, b.tags,
                   f.file_id, f.size, f.chars, f.chapter_count, f.encoding,
                   f.sha256, f.parse_state, f.head_sample, f.tail_sample,
                   f.original_name, f.current_name, b.archive_name
              FROM books b
              JOIN book_contents c ON c.book_id = b.book_id
              JOIN book_files f ON f.content_id = c.content_id AND f.is_current = 1
             WHERE b.deleted_at IS NULL AND b.needs_confirm = 0
            {where}
        """)))

    books: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        book_id = row[0]
        if book_id in seen or (wanted and book_id not in wanted):
            continue
        seen.add(book_id)
        books.append({
            "book_id": book_id, "title": row[1] or "", "author": row[2] or "",
            "completion": row[3] or "", "tags": row[4] or "",
            "file_id": row[5], "size": row[6] or 0, "chars": row[7] or 0,
            "chapter_count": row[8] or 0, "encoding": row[9] or "",
            "sha256": row[10] or "", "parse_state": row[11] or "ok",
            "head_sample": row[12] or "", "tail_sample": row[13] or "",
            "original_name": row[14] or "", "current_name": row[15] or "",
            "archive_name": row[16] or "", "locations": [],
        })
    if not books:
        return []

    # 位置兜底（本地 → 归档 → 云端），供乱码重解读原始字节。
    ids = [b["file_id"] for b in books]
    loc_map: dict[str, list[dict]] = {}
    with db.session() as session:
        for start in range(0, len(ids), 800):
            chunk = ids[start:start + 800]
            marks = ",".join(f"'{fid}'" for fid in chunk)
            for loc in session.execute(
                text(f"SELECT file_id, kind, path, note, state FROM file_locations "
                     f"WHERE file_id IN ({marks})")):
                loc_map.setdefault(loc[0], []).append(
                    {"kind": loc[1], "path": loc[2], "note": loc[3], "state": loc[4]})
    for b in books:
        b["locations"] = loc_map.get(b["file_id"], [])
    return books


# ---------------------------------------------------------------- 损坏判据

def _encoding_bad(encoding: str) -> bool:
    """台账编码串是否标记了真实乱码（排除 replace 0% 这种仅带标记、无替换符的）。"""
    if "replace" not in (encoding or ""):
        return False
    if re.search(r"replace\s*0%", encoding):
        return False
    return True


def _head_zh_ratio(text: str) -> float:
    """开头样本中文占比；空样本按正常处理，不据此判乱码。"""
    text = text or ""
    if not text.strip():
        return 1.0
    return len(_CN_RE.findall(text)) / max(1, len(text))


def _looks_mojibake_head(row: dict) -> bool:
    """开头样本中文占比过低，疑似乱码（编码标注可能没标 replace，不能只靠 encoding 触发）。"""
    return _head_zh_ratio(row.get("head_sample") or "") < 0.15


def _strip_leading_zeros(raw: bytes) -> bytes:
    """剥掉文件开头整段 0x00 填零；定位到首个非零字节。"""
    if not raw:
        return raw
    i = next((k for k, x in enumerate(raw) if x != 0), len(raw))
    return raw[i:]


def _decode_probe(raw: bytes) -> tuple[str, float, float]:
    """逐候选编码重解，返回 (最佳编码, 中文占比, 替换符占比)。

    选优先剔掉替换符超标的候选（乱码汉字会虚高中文占比，不能只比中文比例）；
    合格候选里再取中文占比最高者。
    """
    cands: list[tuple[str, float, float]] = []
    for enc in ("utf-8-sig", "utf-8", "gb18030", "big5", "utf-16"):
        try:
            text = raw[:200_000].decode(enc, errors="replace")
        except LookupError:
            continue
        if not text:
            continue
        zh = len(_CN_RE.findall(text)) / max(1, len(text))
        repl = text.count("\ufffd") / max(1, len(text))
        cands.append((enc, zh, repl))
    if not cands:
        return ("", 0.0, 1.0)
    clean = [c for c in cands if c[2] <= RECOVER_REPL_RATIO]
    pool = clean or cands
    pool.sort(key=lambda c: c[1], reverse=True)
    return pool[0]


def read_raw_bytes(book: dict, mount_root: Path | None) -> tuple[bytes, str]:
    """按 本地 → 归档 → 云端 顺序读原始字节；读不到返回 (b"", 来源说明)。"""
    order = {"local": 0, "archive": 1, "cloud": 2}
    for loc in sorted(book.get("locations") or [], key=lambda x: order.get(x["kind"], 9)):
        if loc.get("state") in ("archived_deleted", "cleaned", "archive_pending_delete"):
            continue
        kind, path, note = loc.get("kind"), loc.get("path") or "", loc.get("note") or ""
        try:
            if kind == "local":
                p = Path(path)
                if p.exists():
                    return p.read_bytes(), "本地"
            elif kind == "archive":
                if Path(path).exists():
                    with zipfile.ZipFile(path) as zf:
                        return zf.read(note), "归档"
            elif kind == "cloud":
                if mount_root is not None:
                    p = Path(mount_root) / path
                    if p.exists():
                        return p.read_bytes()[:400_000], "云端"
        except (KeyError, zipfile.BadZipFile, OSError, RuntimeError, FileNotFoundError):
            continue
    return b"", "无可用源"


def _risk_signals(row: dict) -> list[str]:
    """两星内部风险信号（不改档位，只标清洗排队优先级）。

    命中任一即进「优先人工复核」批；都不命中进「自动洗抽检」批。
    元数据缺失（作者空、无标签）按口径不压档，这里只作复核提醒。
    """
    signals: list[str] = []
    sample = (row.get("head_sample") or "") + "\n" + (row.get("tail_sample") or "")
    if _RE_URL.search(sample):
        signals.append("头尾含水印网址")
    if _RE_WORKSNO.search(sample):
        signals.append("头尾含作品编号")
    if _RE_SHAREUP.search(sample):
        signals.append("头尾含共享上传标识")
    if (row.get("chapter_count") or 0) == 0 and (row.get("chars") or 0) < _NO_CHAPTER_SHORT:
        signals.append("无章节且偏短")
    if (row.get("chapter_count") or 0) == 0 and _head_zh_ratio(row.get("head_sample") or "") >= 0.15:
        signals.append("目录未切出(正文正常)")
    if not (row.get("author") or "").strip() and not (row.get("tags") or "").strip("[] "):
        signals.append("作者标签双缺")
    return signals


def assess(row: dict, raw: bytes | None = None) -> dict:
    """对单本做铺底定级。返回定级结果 dict（不写库）。

    raw 为原始字节（可选）；乱码候选需要时由 scan 阶段读入传入。
    """
    reasons: list[str] = []
    author_pending = not (row["author"] or "").strip()
    # 书名存疑：空名 / 纯空白。单字书名是合法书名，不算存疑；
    # 「台账书名与正文 meta_title 对不上」需重抽正文比对，留后续钩子。
    title_flagged = not (row["title"] or "").strip()

    # 书名存疑：空名 / 长度不足，单独挂批，暂不定级。
    if title_flagged:
        rating = RATING_PENDING
        reasons.append("书名存疑待核")
        return {
            "rating": rating, "reasons": reasons, "author_pending": author_pending,
            "title_flagged": True, "platform": "", "recovered_encoding": "",
            "disposition": DISP_SUSPECT,
        }

    # 解析坏：解析状态失败。
    if row["parse_state"] == "failed":
        reasons.append("解析失败")

    # 过短残篇。
    if row["chars"] < SHORT_CHARS:
        reasons.append(f"过短残篇({row['chars']}字)")

    # 乱码：台账标 replace，或开头样本中文占比过低，都读正文换编码重试。
    recovered_encoding = ""
    if raw is not None:
        body = _strip_leading_zeros(raw)
        if len(body) == 0 or not any(body):
            reasons.append("正文填零损坏")
        elif _encoding_bad(row["encoding"]) or _looks_mojibake_head(row):
            enc, zh, repl = _decode_probe(body)
            if zh >= RECOVER_ZH_RATIO and repl <= RECOVER_REPL_RATIO:
                recovered_encoding = enc
                reasons.append(f"编码可重探({enc})，不压档")
            else:
                reasons.append("乱码不可救")

    # 重复正本由 scan 阶段按 sha256 聚合后选留（见 _pick_duplicate_keeps）：
    # 副本标 copy 进自动删，正本标 keep 不压档。
    if row.get("dup_sha") == "copy":
        reasons.append("重复副本(同哈希)")

    bad = any(r.startswith(_AUTO_DELETE_PREFIXES) for r in reasons)
    rating = RATING_BAD if bad else RATING_NORMAL
    if not reasons:
        reasons.append("普通铺底")

    # 处置去向：书名存疑挂人工批；命中自动删判据进待删队列；其余两星普通。
    if title_flagged:
        disposition = DISP_SUSPECT
    elif bad:
        disposition = DISP_AUTO_DELETE
    else:
        disposition = DISP_NORMAL

    platform = source_platform.detect_source(
        filename=row["current_name"] or row["original_name"],
        archive_name=row["archive_name"],
        head=row["head_sample"], tail=row["tail_sample"])

    # 两星内部风险分层：复核批（人工瞄一眼）/ 自动洗批（自动洗+抽检）。
    # 仅作清洗排队优先级，不改变三档定级。
    risk = _risk_signals(row) if rating == RATING_NORMAL else []
    tier = "review" if risk else "auto"

    return {
        "rating": rating, "reasons": reasons, "author_pending": author_pending,
        "title_flagged": False, "platform": platform,
        "recovered_encoding": recovered_encoding,
        "risk_signals": risk, "tier": tier, "disposition": disposition,
    }


def _pick_duplicate_keeps(books: list[dict]) -> None:
    """同 sha256 分组：组内留一本正本，其余标副本（dup_sha="copy"）。

    保留优先级：有本地正本位置的优先，其次 book_id 字典序稳定取一。副本进自动删，
    正本不压档。空哈希不计。
    """
    groups: dict[str, list[dict]] = {}
    for b in books:
        if not b["sha256"]:
            continue
        groups.setdefault(b["sha256"], []).append(b)

    def _has_local(b: dict) -> bool:
        return any(
            loc.get("kind") == "local" and loc.get("state") in ("verified", "ready", "pending")
            for loc in b.get("locations", []))

    for members in groups.values():
        if len(members) <= 1:
            continue
        members.sort(key=lambda b: (0 if _has_local(b) else 1, b["book_id"]))
        members[0]["dup_sha"] = "keep"
        for b in members[1:]:
            b["dup_sha"] = "copy"


def scan(db, mount_root: Path | None = None, progress=None, should_stop=None,
         book_ids: list[str] | None = None, completions: tuple[str, ...] | None = None,
         retry_mojibake: bool = True) -> list[dict]:
    """跑一遍铺底定级；返回每本的结果（含 assess 结论 + 台账字段）。dry-run 不写库。"""
    books = select_targets(db, completions=completions, book_ids=book_ids)
    _pick_duplicate_keeps(books)
    total = len(books)
    results: list[dict] = []
    for index, book in enumerate(books, 1):
        if should_stop and should_stop():
            break
        raw: bytes | None = None
        if retry_mojibake and (_encoding_bad(book["encoding"]) or _looks_mojibake_head(book)):
            raw, _src = read_raw_bytes(book, mount_root)
        verdict = assess(book, raw=raw)
        results.append({**book, **verdict})
        if progress and (index % 50 == 0 or index == total):
            progress(index, total)
    return results


def summarize(results: list[dict]) -> dict:
    """汇总各档 / 各原因 / 待补存疑批计数，供复核清单与报表使用。"""
    by_rating = {RATING_PENDING: 0, RATING_BAD: 0, RATING_NORMAL: 0, RATING_KEY: 0}
    reason_count: dict[str, int] = {}
    tier_count = {"review": 0, "auto": 0}
    author_pending = title_flagged = 0
    for r in results:
        by_rating[r["rating"]] = by_rating.get(r["rating"], 0) + 1
        author_pending += int(r["author_pending"])
        title_flagged += int(r["title_flagged"])
        if r["rating"] == RATING_NORMAL:
            tier_count[r.get("tier", "auto")] += 1
        for why in r["reasons"]:
            key = why.split("(")[0]
            reason_count[key] = reason_count.get(key, 0) + 1
    return {
        "total": len(results),
        "by_rating": by_rating,
        "reason_count": reason_count,
        "tier_count": tier_count,
        "author_pending": author_pending,
        "title_flagged": title_flagged,
    }


def apply(db, results: list[dict], progress=None) -> dict:
    """复核通过后把铺底结论回填台账。

    只写分级相关字段：rating / rating_reason / source_platform /
    author_pending / title_flagged。三星重点不由程序回填，留给人工抬。
    results 元素需含 book_id 与 assess 产出的 verdict 字段。
    """
    from ..core.logs import audit
    from ..db.models import Book

    updated = skipped = 0
    total = len(results)
    with db.session() as session:
        for index, row in enumerate(results, 1):
            book_id = row.get("book_id")
            if not book_id:
                skipped += 1
                continue
            book = session.get(Book, book_id)
            if book is None or book.deleted_at is not None:
                skipped += 1
                continue
            book.rating = row["rating"]
            book.rating_reason = "；".join(row["reasons"])[:255]
            book.source_platform = row.get("platform") or ""
            book.author_pending = bool(row["author_pending"])
            book.title_flagged = bool(row["title_flagged"])
            updated += 1
            if progress and (index % 50 == 0 or index == total):
                progress(index, total)
    if updated:
        audit(db, "library", "rating_scan",
              f"分级打星铺底：回填 {updated} 本（普通/待删候选）",
              detail="三星重点由人工抬；乱码救回不压档，元数据不全不压档")
    return {"updated": updated, "skipped": skipped, "total": total}
