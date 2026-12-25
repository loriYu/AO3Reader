# -*- coding: utf-8 -*-
"""扫正文结尾判断完结状态。

只读文件的最后一段（本地直接 seek，归档包解出条目），按「收束语 / 作者收尾语 /
末章标题」三类信号判定，再顺手把站点广告和文末文案块剥掉，避免把「整理者署名」
当成正文结尾。判定结果只给建议，写库由用户勾选后统一执行。
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

from sqlalchemy import text

from .adlexicon import hit_extra_ad
from .parsers.txt import CHAPTER_RE

# ---- 结尾收束语 ----
WRAP = " \t\u3000【】[]［］「」『』()（）《》〈〉<>*·.。-—=~～!！?？,，:：;；'\"“”‘’"
END_CORE = {
    "完", "终", "完结", "完本", "已完结", "全本完", "全文完", "全书完", "正文完", "本书完",
    "全文终", "全书终", "完结章", "大结局", "结局", "尾声", "终章", "THE END", "END",
}
WEAK_END_CORE = {"结局"}
END_LINE_RE = re.compile(r"^(?:正文|全文|本书|全书)?(?:完结|完本)(?:啦|了|撒花|啦～|啦~)?[。.!！~～…]*$")
END_AUTHOR_RE = re.compile(
    r"完本感言|完结感言|完结撒花|全文完结|正文完结|本书完结|全书完结"
    r"|后会有期|江湖路远|下本书见|下本见|我们下本|感谢一路|感谢陪伴|谢谢一路"
)
END_INLINE_RE = re.compile(r"(?:全文完|全书完|正文完|本书完|全文终|全书终|大结局|连载完结)[。！!～~…]*$")
# 目录/末章标题共用的硬完结词；不收裸「完结」，防剧情章（「终于完结了」）和
# 感言章（「完结感言/完结纪念」）被误当全书收尾。
END_TITLE_WORDS = (
    r"大结局|完结章|正文完|全文完|全书完|全书终|全文终|终章|尾声|最终章|完本"
)
END_TITLE_RE = re.compile(END_TITLE_WORDS)
# 目录正文收尾章标题里的完结词（与末章标题共用硬词表）。
END_DIRECTORY_RE = re.compile(END_TITLE_WORDS)
# 番外/外传/感言类标题：目录收尾判定时跳过，不算正文收尾章。
EXTRA_DIR_RE = re.compile(
    r"番外|外传|后传|前传|特别篇|特典|小剧场|后日谈|番外篇|合集|外篇|续篇"
    r"|完结感言|完本感言|完结纪念|完结撒花|完结祝福|感言|后记"
)
EXTRA_WORD_RE = re.compile(
    r"番外|特典|福利|彩蛋|加更|随笔|后记|作者的话"
    r"|完结感言|完本感言|完结纪念|完结撒花|完结祝福|感言"
)

# ---- 站点脏尾巴 ----
JUNK_STRONG = re.compile(
    r"轻舞飞扬|版权归作者|请购买正版|本书来自|小说网|笔趣阁|顶点小说|69书吧|一秒记住"
    r"|www\.|https?://|\.com|\.net|\.cn|\.org|\.cc|\.info|\.xyz|\.top|\.me"
    r"|追更|QQ群|qq群|qq_群|公众号|举报|txt下载|免费阅读"
    r"|更多精彩|更多好看|资源分享|小说资源|影视尽在|种草|微博|新浪微博"
    r"|加\s*[vV微]\s*信|v信|微信|进群|加群|群号|资源群|书友群|交流群"
    r"|优惠券|淘宝|天猫|京东|拼多多|小伙伴|进来一看|欢迎各位|小二等着"
    r"|本作品来自互联网|不做任何负责|不负任何责任|内容版权归作者|免责声明"
    r"|作者有话说|作者的话|有话说|作者留言|作者闲话|作者碎碎念"
    r"|明天写番外|番外预告|下章预告|后续预告|番外见|追更到这里|谢谢大家追更|感谢大家追更|每天更新|喜欢的去看看|去看看"
    r"|更多精彩|仅供试读|请于24小时|阅读网|首发|最新章节|手机版|整理【|来自.{0,6}整理"
    r"|内容版权|如有侵权|本站|书友群|下载后请|扣扣|资源群|群号|加入群|同步追更|☆·|★·",
    re.I,
)
JUNK_WEAK = re.compile(r"整理|校对|排版|录入|转载|无删减|全本", re.I)
DECOR = re.compile(r"^[\s　\-—=*·.。☆★※~～+_﹀╮╲╱⌒∨↓]+$")
COPY_LABEL = re.compile(
    r"^\s*(?:高潮|转折|萌点|虐点|看点|爽点|排雷|雷点|食用指南|阅读指南|内容标签|标签"
    r"|主角|配角|其它|其它角色|一句话简介|立意|文案|简介|作品简评|搜索关键字|关键字"
    r"|收藏|推荐|作者专栏|公告)"
    r"(?:\s*[/、和与]\s*\S{1,8})?\s*[:：]\s*$"
)

TRUNC_RE = re.compile(
    r"本章未完|未完待续|点击下一页|请收藏本站|最新章节.{0,8}请|手机版阅读网址|最新网址"
    r"|章节内容不完整|内容加载失败|防盗章节|订阅本章|天才一秒记住|加入书签|求月票|求推荐票"
    r"|https?://|www\.|\.com|\.net|笔趣阁"
)
TERMINAL = "。！？…”』」）~～!?.\"'」』】)〉》"

SUGGEST_DONE = "已完结"
SUGGEST_MAYBE_DONE = "疑似已完结"
SUGGEST_EXTRA = "疑似正文已完（末章是番外）"
SUGGEST_BROKEN = "疑似残缺"
SUGGEST_CUT = "疑似截断"
SUGGEST_SHORT = "疑似短篇完本"
SUGGEST_UNKNOWN = "仍未知"
SUGGEST_UNREADABLE = "读不到结尾"

# 勾选后可人工确认写入「已完结」的建议（完结类；残缺/截断/未知/读不到结尾不在内）
WRITABLE = {SUGGEST_DONE, SUGGEST_MAYBE_DONE, SUGGEST_SHORT, SUGGEST_EXTRA}
# 疑似完结组：结尾有收尾线索但不够硬，既可以直接写入已完结，也可以退回待处理再人工判。
MAYBE_DONE = {SUGGEST_MAYBE_DONE, SUGGEST_SHORT, SUGGEST_EXTRA}
# 勾选后送回待处理（待确认中心）的问题书：文件残缺/截断，需要补全或重传
BROKEN = {SUGGEST_BROKEN, SUGGEST_CUT}
# 可退回待处理的全部档位：残缺/截断 + 疑似完结（在待确认中心再人工判完结）
PENDING = BROKEN | MAYBE_DONE

# 连载更号标记：文件名/末章标题里的「更13」「【更20】」「第11更」，带更号基本就是连载中。
ONGOING_TAG_RE = re.compile(r"更\s*[0-9０-９]+")


def is_ongoing_book(row: dict) -> bool:
    """疑似完结入表前的过滤：状态已标未完结，或书名/末章带连载更号，都不值得当完结疑似判。"""
    if (row.get("completion") or "") == "未完结":
        return True
    blob = f"{row.get('title') or ''} {row.get('last_chapter') or ''}"
    return bool(ONGOING_TAG_RE.search(blob))


def strip_wrap(line: str) -> str:
    return line.strip(WRAP)


def end_core(line: str) -> str:
    core = strip_wrap(line).upper().replace("　", "").replace(" ", "")
    if not core or len(core) > 12:
        return ""
    if core in END_CORE:
        return core
    if END_LINE_RE.match(core):
        return core
    return ""


def is_junk_line(line: str) -> bool:
    value = line.strip()
    if not value or DECOR.match(value):
        return True
    if JUNK_STRONG.search(value):
        return True
    if hit_extra_ad(value):
        return True
    # 谐音/拆字群号（球球/秋秋/群⑥⑧…）、圈号串、行内网址/群号片段，与 adclean 口径对齐。
    # 延迟导入：adclean 反向依赖本模块，顶层 import 会成环。
    from .adclean import CODE_SPAN, HOMOPHONE_AD, INLINE_AD, normalize_digits
    if HOMOPHONE_AD.search(normalize_digits(value)):
        return True
    if CODE_SPAN.search(value) or INLINE_AD.search(value):
        return True
    return len(value) <= 40 and bool(JUNK_WEAK.search(value))


def strip_tail_junk(tail: str, max_lines: int = 15) -> tuple[str, list[str]]:
    """剥掉文末的站点广告/整理署名/文案块，返回 (清洗后的文本, 被剥掉的行)。"""
    lines = tail.split("\n")
    removed: list[str] = []
    while lines and len(removed) < max_lines:
        idx = len(lines) - 1
        while idx >= 0 and not lines[idx].strip():
            idx -= 1
        if idx < 0:
            break
        if not is_junk_line(lines[idx]):
            break
        removed.append(lines[idx].strip())
        del lines[idx]
    for idx in range(len(lines) - 1, max(-1, len(lines) - 61), -1):
        if COPY_LABEL.match(lines[idx]):
            removed.extend(x.strip() for x in lines[idx:] if x.strip())
            del lines[idx:]
            break
    return "\n".join(lines), removed


def classify(tail: str, last_chapter: str, chapters: int, chars: int,
             chapter_titles: list[str] | None = None) -> tuple[str, float, str]:
    """返回 (建议状态, 置信度, 命中信号)。"""
    if not tail:
        return SUGGEST_UNREADABLE, 0.0, "文件读不到"
    cleaned, junk = strip_tail_junk(tail)
    junk_note = f"（末尾剥掉 {len(junk)} 行站点尾巴）" if junk else ""
    lines = [ln.strip() for ln in cleaned.split("\n") if ln.strip()]

    for line in reversed(lines[-4:]):
        core = end_core(line)
        if not core:
            continue
        if core in WEAK_END_CORE:
            return SUGGEST_MAYBE_DONE, 0.6, f"结尾整行只有「{core}」{junk_note}"
        return SUGGEST_DONE, 0.95, f"结尾整行写着「{core[:14]}」{junk_note}"
    match = END_INLINE_RE.search(cleaned[-600:])
    if match:
        return SUGGEST_DONE, 0.9, f"结尾一句以「{match.group(0)[:14]}」收住{junk_note}"
    match = END_AUTHOR_RE.search(cleaned[-1500:])
    if match:
        return SUGGEST_DONE, 0.85, f"末尾有作者收尾语「{match.group(0)}」{junk_note}"
    if last_chapter and END_TITLE_RE.search(last_chapter) and not EXTRA_WORD_RE.search(last_chapter):
        return SUGGEST_DONE, 0.85, f"末章标题「{last_chapter[:20]}」{junk_note}"

    # 目录收尾章：跳过番外/外传后，正文最后一章标题带完结词（大结局/完结章/正文完/最终章…）也算完结佐证。
    core_titles = [t for t in (chapter_titles or []) if not EXTRA_DIR_RE.search(t)]
    core_chapter = core_titles[-1] if core_titles else ""
    if core_chapter and END_DIRECTORY_RE.search(core_chapter) and not EXTRA_WORD_RE.search(core_chapter):
        return SUGGEST_DONE, 0.8, f"目录正文收尾章「{core_chapter[:20]}」{junk_note}"
    # 放宽：收尾章没命中，看正文倒数第二章；命中只作疑似佐证，置信度 0.7，交人工确认。
    if len(core_titles) >= 2:
        prev_chapter = core_titles[-2]
        if END_DIRECTORY_RE.search(prev_chapter) and not EXTRA_WORD_RE.search(prev_chapter):
            return SUGGEST_MAYBE_DONE, 0.7, f"目录前一章「{prev_chapter[:20]}」疑似完结{junk_note}"

    match = TRUNC_RE.search(cleaned[-800:])
    if match:
        return SUGGEST_BROKEN, 0.8, f"结尾有站点尾巴「{match.group(0)[:12]}」"
    if junk and not lines:
        return SUGGEST_BROKEN, 0.75, f"正文后面只剩 {len(junk)} 行站点广告，结尾被吃掉"
    if last_chapter and EXTRA_WORD_RE.search(last_chapter):
        return SUGGEST_EXTRA, 0.6, f"末章是「{last_chapter[:18]}」{junk_note}"

    stripped = cleaned.rstrip()
    if stripped and stripped[-1] not in TERMINAL:
        if chars and chars < 60000:
            return SUGGEST_CUT, 0.65, f"结尾停在「{stripped[-1]}」，且只有 {chars // 10000} 万字{junk_note}"
        return SUGGEST_UNKNOWN, 0.3, f"结尾停在「{stripped[-1]}」{junk_note}"
    if 0 < chapters <= 3 and 10000 <= chars <= 150000:
        return SUGGEST_SHORT, 0.5, f"{chapters} 章 {chars // 10000} 万字，像单篇"
    return SUGGEST_UNKNOWN, 0.0, f"结尾是正常句号，但没有任何完结标志{junk_note}"


def decode(raw: bytes, encoding: str) -> str:
    for enc in (encoding, "utf-8", "gb18030", "utf-16"):
        if not enc:
            continue
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def read_tail(locations: list[dict], encoding: str, mount_root: Path | None,
              want: int = 6000) -> tuple[str, str]:
    """按 本地 → 归档 → 云端挂载盘 的顺序取结尾文本，返回 (文本, 来源)。"""
    order = {"local": 0, "archive": 1, "cloud": 2}
    skipped: list[str] = []
    for loc in sorted(locations, key=lambda x: order.get(x.get("kind"), 9)):
        if loc.get("state") in ("archived_deleted", "cleaned", "archive_pending_delete"):
            continue
        kind, path = loc.get("kind"), loc.get("path") or ""
        if kind == "local":
            file_path = Path(path)
            if not file_path.exists():
                skipped.append("本地文件已不在")
                continue
            size = file_path.stat().st_size
            with file_path.open("rb") as fh:
                if size > 2_000_000:
                    fh.seek(max(0, size - 400_000))
                raw = fh.read()
            return decode(raw, encoding)[-want:], "本地"
        if kind == "archive":
            archive = Path(path)
            if not archive.exists():
                skipped.append("归档包不在")
                continue
            try:
                with zipfile.ZipFile(archive) as zf:
                    info = zf.getinfo(loc.get("note") or "")
                    with zf.open(info) as src:
                        raw = src.read()
            except (KeyError, zipfile.BadZipFile, OSError, RuntimeError):
                skipped.append("归档读取失败")
                continue
            return decode(raw, encoding)[-want:], "归档"
        if kind == "cloud":
            if mount_root is None:
                skipped.append("云端未挂载")
                continue
            file_path = Path(mount_root) / path
            if not file_path.exists():
                skipped.append("云端未挂载")
                continue
            return decode(file_path.read_bytes()[-400_000:], encoding)[-want:], "云端"
    return "", "；".join(skipped) or "没有可用位置"


def _read_full_text(book: dict, mount_root: Path | None) -> str:
    """按 本地 → 归档 → 云端 顺序取文件全文文本；读不到返回空串。"""
    order = {"local": 0, "archive": 1, "cloud": 2}
    for loc in sorted(book.get("locations") or [], key=lambda x: order.get(x.get("kind"), 9)):
        if loc.get("state") in ("archived_deleted", "cleaned", "archive_pending_delete"):
            continue
        kind, path, note = loc.get("kind"), loc.get("path") or "", loc.get("note") or ""
        try:
            if kind == "local":
                p = Path(path)
                if not p.exists():
                    continue
                raw = p.read_bytes()
            elif kind == "archive":
                if not Path(path).exists():
                    continue
                with zipfile.ZipFile(path) as zf:
                    raw = zf.read(note)
            elif kind == "cloud":
                if mount_root is None:
                    continue
                p = Path(mount_root) / path
                if not p.exists():
                    continue
                raw = p.read_bytes()[-400_000:]
            else:
                continue
        except (KeyError, zipfile.BadZipFile, OSError, RuntimeError, FileNotFoundError):
            continue
        text = decode(raw, book.get("encoding") or "")
        if text:
            return text
    return ""


def read_chapter_titles(book: dict, mount_root: Path | None = None) -> list[str]:
    """重新解析文件拿到章节标题列表；读不到或没切出章节返回 []。"""
    text = _read_full_text(book, mount_root)
    if not text:
        return []
    return [m.group(0).strip() for m in CHAPTER_RE.finditer(text)]


def directory_core_chapter(titles: list[str]) -> str:
    """从目录末尾跳过番外/外传类，返回正文最后一章标题；没有正文章返回空串。"""
    for title in reversed(titles or []):
        if not EXTRA_DIR_RE.search(title):
            return title.strip()
    return ""


def target_books(db, completions: tuple[str, ...] = ("未完结", "未知"),
                 book_ids: list[str] | None = None) -> list[dict]:
    """取出待判定的书：只拿当前版，一本一行。"""
    wanted = set(book_ids or [])
    allowed = ",".join(f"'{c}'" for c in completions) if completions else "''"
    with db.session() as session:
        rows = list(session.execute(text(f"""
            SELECT b.book_id, b.title, b.author, b.completion,
                   f.file_id, f.chars, f.chapter_count, f.last_chapter, f.encoding
              FROM books b
              JOIN book_contents c ON c.book_id = b.book_id
              JOIN book_files f ON f.content_id = c.content_id AND f.is_current = 1
             WHERE b.deleted_at IS NULL AND b.completion IN ({allowed})
             ORDER BY b.book_id, f.chars DESC
        """)))
        books: list[dict] = []
        seen: set[str] = set()
        for row in rows:
            book_id = row[0]
            if book_id in seen or (wanted and book_id not in wanted):
                continue
            seen.add(book_id)
            books.append({
                "book_id": book_id, "title": row[1], "author": row[2],
                "completion": row[3], "file_id": row[4], "chars": row[5] or 0,
                "chapter_count": row[6] or 0, "last_chapter": row[7] or "",
                "encoding": row[8] or "", "locations": [],
            })
        if not books:
            return []
        ids = [b["file_id"] for b in books]
        loc_map: dict[str, list[dict]] = {}
        for start in range(0, len(ids), 800):
            chunk = ids[start:start + 800]
            marks = ",".join(f"'{fid}'" for fid in chunk)
            for loc in session.execute(text(
                "SELECT file_id, kind, path, note, state FROM file_locations "
                f"WHERE file_id IN ({marks})"
            )):
                loc_map.setdefault(loc[0], []).append(
                    {"kind": loc[1], "path": loc[2], "note": loc[3], "state": loc[4]})
    for book in books:
        book["locations"] = loc_map.get(book["file_id"], [])
    return books


def scan(db, progress=None, should_stop=None, book_ids: list[str] | None = None,
         mount_root: Path | None = None) -> list[dict]:
    """跑一遍判定，返回每本的 {建议, 置信度, 信号, 结尾来源, 结尾}。"""
    books = target_books(db, book_ids=book_ids)
    total = len(books)
    results: list[dict] = []
    for index, book in enumerate(books, 1):
        if should_stop and should_stop():
            break
        tail, source = read_tail(book["locations"], book["encoding"], mount_root)
        titles = read_chapter_titles(book, mount_root)
        suggestion, confidence, why = classify(
            tail, book["last_chapter"], book["chapter_count"], book["chars"],
            chapter_titles=titles)
        cleaned, _junk = strip_tail_junk(tail) if tail else ("", [])
        results.append({
            **book,
            "suggest": suggestion,
            "confidence": confidence,
            "signal": why,
            "tail_source": source,
            "tail": re.sub(r"\s+", " ", cleaned[-120:]).strip(),
        })
        if progress and (index % 10 == 0 or index == total):
            progress(index, total)
    return results


def apply_results(library, results: list[dict], progress=None) -> dict:
    """把勾选的行写成「已完结」；只动 completion，别的字段不碰。"""
    from ..core.logs import audit

    changed, failed = 0, 0
    changed_ids: list[str] = []
    total = len(results)
    for index, row in enumerate(results, 1):
        try:
            if library.set_completion(row["book_id"], SUGGEST_DONE):
                changed += 1
                changed_ids.append(row["book_id"])
            else:
                failed += 1
        except Exception:  # noqa: BLE001 - 单本失败不影响其余
            failed += 1
        if progress and (index % 50 == 0 or index == total):
            progress(index, total)
    if changed:
        audit(library.db, "library", "completion_scan",
              f"扫结尾判完结：{changed} 本由「未完结/未知」改为「已完结」",
              detail=f"依据正文结尾收束语/作者收尾语/末章标题；失败 {failed} 本")
    return {"changed": changed, "failed": failed, "total": total,
            "changed_ids": changed_ids}


PENDING_REASON = {
    SUGGEST_BROKEN: "结尾残缺，待补全或重传",
    SUGGEST_CUT: "结尾截断，待补全或重传",
    SUGGEST_MAYBE_DONE: "完结状态待定：疑似已完结，待人工确认",
    SUGGEST_SHORT: "完结状态待定：疑似短篇完本，待人工确认",
    SUGGEST_EXTRA: "完结状态待定：末章是番外，正文是否完结待人工确认",
}
# 兼容旧名：残缺/截断原因表
BROKEN_REASON = {k: v for k, v in PENDING_REASON.items() if k in BROKEN}


def send_to_pending(library, results: list[dict], progress=None) -> dict:
    """把勾选的书退回待处理（待确认中心），文件不动。

    覆盖两类：残缺/截断（待补全或重传）、疑似完结（在待确认中心再人工判完结）。
    """
    from ..core.logs import audit

    sent, failed = 0, 0
    sent_ids: list[str] = []
    total = len(results)
    for index, row in enumerate(results, 1):
        try:
            reason = PENDING_REASON.get(row["suggest"], "结尾有问题，待人工确认")
            added = library.send_to_pending([row["book_id"]], reason, signal=row.get("signal", ""))
            if added:
                sent += added
                sent_ids.append(row["book_id"])
        except Exception:  # noqa: BLE001 - 单本失败不影响其余
            failed += 1
        if progress and (index % 50 == 0 or index == total):
            progress(index, total)
    if sent:
        audit(library.db, "library", "completion_scan_pending",
              f"扫结尾判完结：{sent} 本退回待处理",
              detail=f"残缺/截断待补全或重传、疑似完结待人工确认；失败 {failed} 本")
    return {"sent": sent, "failed": failed, "total": total, "sent_ids": sent_ids}


# 兼容旧调用名（历史测试与界面曾按「残缺/截断送待处理」命名）。
send_broken_to_pending = send_to_pending
