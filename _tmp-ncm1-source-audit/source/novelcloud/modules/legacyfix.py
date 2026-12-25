"""整理旧版遗留的「（番外）」文件名。

旧版本把正文里带番外章节的书也当成番外，命名时给整本文件名加了「（番外）」，
还一路传到了网盘（小说书库/已完结/书名 - 作者（番外）.txt）。
现在的规则是：只有「纯番外」（整份只有番外、没有主线正文）才带这个后缀。
本模块扫库找出口径不符的文件，先给出改动清单，确认后再改：
网盘 MOVE → 本地改名（如果还在）→ 更新数据库里的文件名和路径。
"""
from __future__ import annotations

import posixpath
from pathlib import Path

from .identify import EXTRA_WORD_RE
from .naming import build_name

SUFFIX = "（番外）"


class _Probe:
    """给 identify.pure_extra 用的小壳子，只带它需要的三个字段。"""

    def __init__(self, first: str, last: str, chapters: int):
        self.first_chapter = first or ""
        self.last_chapter = last or ""
        self.chapter_count = chapters or 0


def _is_pure(first: str, last: str, chapters: int) -> bool:
    probe = _Probe(first, last, chapters)
    head = bool(EXTRA_WORD_RE.search(probe.first_chapter))
    tail = bool(EXTRA_WORD_RE.search(probe.last_chapter))
    if probe.chapter_count <= 1:
        return head
    return head and tail


def plan(ctx) -> list[dict]:
    """列出「名字带（番外）但按新规则不该带」的文件，以及该改成的名字。"""
    from sqlalchemy import text as sql_text

    with ctx.db.session() as s:
        rows = list(s.execute(sql_text("""
            SELECT b.book_id, b.title, b.author, c.kind,
                   f.file_id, f.format, f.current_name, f.version_tag,
                   f.first_chapter, f.last_chapter, f.chapter_count
            FROM book_files f
            JOIN book_contents c ON c.content_id = f.content_id
            JOIN books b ON b.book_id = c.book_id
            WHERE b.deleted_at IS NULL AND f.current_name LIKE '%（番外）%'
        """)))
    items: list[dict] = []
    for row in rows:
        book_id, title, author, kind = row[0], row[1] or "", row[2] or "", row[3] or "main"
        file_id, fmt, old_name = row[4], (row[5] or "").lower(), row[6] or ""
        version_tag, first, last, chapters = row[7] or "", row[8] or "", row[9] or "", int(row[10] or 0)
        if not old_name.endswith(SUFFIX + "." + fmt) and SUFFIX not in old_name:
            continue
        if _is_pure(first, last, chapters):
            continue        # 纯番外，按新规则仍应带后缀
        tags = [t for t in version_tag.split("、") if t]
        new_name = build_name(title, author, tags, kind, fmt)
        if new_name == old_name:
            continue
        items.append({
            "book_id": book_id, "file_id": file_id, "title": title, "author": author,
            "kind": kind, "format": fmt, "old_name": old_name, "new_name": new_name,
        })
    return items


def apply(ctx, items: list[dict], progress=None) -> dict:
    """按清单改名：网盘先动，网盘失败就整条跳过，绝不让库里的路径和网盘对不上。"""
    from sqlalchemy import text as sql_text

    stats = {"total": len(items), "done": 0, "failed": 0, "errors": [], "local": 0, "cloud": 0}
    account_id = int(ctx.config.get("primary_account_id", "1") or 1)
    client = None
    try:
        client = ctx.accounts.client(account_id)
    except Exception as exc:  # noqa: BLE001
        stats["errors"].append(f"拿不到网盘客户端：{exc}")

    for index, item in enumerate(items, 1):
        if progress:
            progress(index, len(items), item.get("old_name", ""))
        with ctx.db.session() as s:
            locs = list(s.execute(sql_text(
                "SELECT location_id, kind, path FROM file_locations WHERE file_id = :fid"),
                {"fid": item["file_id"]}))
        cloud_paths = [(lid, path) for lid, kind, path in locs if kind == "cloud"]
        local_paths = [(lid, path) for lid, kind, path in locs if kind == "local"]

        # 1) 网盘改名（失败就跳过这一条，避免库里写新名、网盘还是旧名）
        moved_cloud = []
        cloud_failed = ""
        for _lid, old_path in cloud_paths:
            directory = posixpath.dirname(old_path)
            new_path = posixpath.join(directory, item["new_name"]) if directory else item["new_name"]
            if old_path == new_path:
                continue
            if client is None:
                cloud_failed = "没有可用的网盘账户"
                break
            try:
                client.move(old_path, new_path, overwrite=False)
            except Exception as exc:  # noqa: BLE001
                cloud_failed = f"{old_path} → {new_path}：{exc}"
                break
            moved_cloud.append((_lid, old_path, new_path))
        if cloud_failed:
            stats["failed"] += 1
            stats["errors"].append(f"{item['old_name']}（网盘）：{cloud_failed}")
            continue

        # 2) 本地改名（大多数本地副本早已自动清理，不存在就跳过）
        moved_local = []
        local_failed = ""
        for lid, old_file in local_paths:
            old = Path(old_file)
            if not old.exists():
                continue
            dest = old.with_name(item["new_name"])
            if dest.exists():
                dest = ctx.safety.unique_path(dest)
            try:
                new_file = ctx.safety.move(old, dest, reason="整理遗留的（番外）命名")
            except Exception as exc:  # noqa: BLE001
                local_failed = str(exc)
                break
            moved_local.append((lid, str(new_file)))
        if local_failed:
            stats["failed"] += 1
            stats["errors"].append(f"{item['old_name']}（本地）：{local_failed}")
            continue

        # 3) 写库
        try:
            with ctx.db.session() as s:
                s.execute(sql_text("UPDATE book_files SET current_name = :n WHERE file_id = :fid"),
                          {"n": item["new_name"], "fid": item["file_id"]})
                for lid, _old, new_path in moved_cloud:
                    s.execute(sql_text("UPDATE file_locations SET path = :p WHERE location_id = :lid"),
                              {"p": new_path, "lid": lid})
                for lid, new_file in moved_local:
                    s.execute(sql_text("UPDATE file_locations SET path = :p WHERE location_id = :lid"),
                              {"p": new_file, "lid": lid})
        except Exception as exc:  # noqa: BLE001
            stats["failed"] += 1
            stats["errors"].append(f"{item['new_name']}（写库）：{exc}")
            continue
        stats["done"] += 1
        stats["cloud"] += len(moved_cloud)
        stats["local"] += len(moved_local)
    return stats
