# -*- coding: utf-8 -*-
"""云端一致性核对：拿数据库记录逐条问云端，找幽灵、内容不一致、目录错位、记录重复。

设计要点：
* 只核对 ``kind='cloud' && state='verified'`` 的当前版本记录，不碰 stale 旧名副本；
* 支持并发（网关单条 stat 约 0.3s，串行跑 3.2 万条要两个多小时，8 路并发约 20 分钟）；
* 分批（limit/offset），允许断点续跑；
* 网络异常单独归 unreachable，不当成数据错误，避免一次 522 就把一条记录判死。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from .archiver import letter_for_title

ROW_SQL = """
SELECT b.book_id, b.title, b.author, l.location_id, l.path, l.size, f.size AS fsize
FROM books b
JOIN book_contents c ON c.book_id = b.book_id
JOIN book_files f ON f.content_id = c.content_id AND f.is_current = 1
JOIN file_locations l ON l.file_id = f.file_id AND l.kind = 'cloud'
WHERE b.deleted_at IS NULL AND l.state = 'verified'
"""


def _probe(client, path):
    try:
        return "ok", client.stat(path)
    except Exception as exc:  # noqa: BLE001 - 网络/限流一律记 unreachable
        return "err", str(exc)


def scan_cloud(
    conn,
    client,
    limit: int | None = None,
    offset: int = 0,
    workers: int = 1,
    should_stop: Callable[[], bool] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> dict:
    """核对一批云端记录。返回各类问题清单与统计。"""
    sql = ROW_SQL
    if limit:
        sql += f" LIMIT {int(limit)} OFFSET {int(offset)}"
    rows = conn.execute(sql).fetchall()

    if workers > 1 and rows:
        with ThreadPoolExecutor(max_workers=int(workers)) as pool:
            probes = list(pool.map(lambda r: _probe(client, r[4]), rows))
    else:
        probes = []
        for n, r in enumerate(rows, 1):
            probes.append(_probe(client, r[4]))
            if progress and n % 100 == 0:
                progress(n, len(rows))

    result = {
        "checked": 0, "ok": 0, "missing": [], "size_mismatch": [],
        "letter_mismatch": [], "dup_path": [], "unreachable": [], "failed": [],
    }
    seen: dict[str, str] = {}

    for n, ((bid, title, author, lid, path, lsize, fsize), (state, payload)) in enumerate(
            zip(rows, probes), 1):
        if should_stop and should_stop():
            break
        result["checked"] += 1
        if path in seen:
            result["dup_path"].append({"path": path, "book_id": bid, "title": title,
                                       "other_book": seen[path], "location_id": lid})
        else:
            seen[path] = bid
        parts = (path or "").split("/")
        if len(parts) >= 4:
            expect = letter_for_title(title)
            if parts[2] != expect:
                result["letter_mismatch"].append({"book_id": bid, "title": title,
                                                  "old": parts[2], "new": expect, "path": path,
                                                  "location_id": lid})
        if state == "err":
            result["unreachable"].append({"path": path, "book_id": bid, "error": payload})
            continue
        item = payload
        if item is None:
            result["missing"].append({"book_id": bid, "title": title, "author": author,
                                      "path": path, "location_id": lid, "size": fsize})
            continue
        want = int(fsize or lsize or 0)
        got = int(getattr(item, "size", 0) or 0)
        if want and got != want:
            result["size_mismatch"].append({"book_id": bid, "title": title, "path": path,
                                            "db_size": want, "cloud_size": got, "location_id": lid})
            continue
        result["ok"] += 1
        if progress and workers <= 1 and (n % 100 == 0 or n == len(rows)):
            progress(n, len(rows))
    if workers > 1 and progress:
        progress(len(rows), len(rows))
    return result


def total_rows(conn) -> int:
    return conn.execute(
        "SELECT count(*) FROM books b JOIN book_contents c ON c.book_id=b.book_id "
        "JOIN book_files f ON f.content_id=c.content_id AND f.is_current=1 "
        "JOIN file_locations l ON l.file_id=f.file_id AND l.kind='cloud' "
        "WHERE b.deleted_at IS NULL AND l.state='verified'"
    ).fetchone()[0]


def summarize(result: dict) -> str:
    return (f"核对 {result['checked']} 条：正常 {result['ok']}，云端缺失 {len(result['missing'])}，"
            f"大小不符 {len(result['size_mismatch'])}，目录错位 {len(result['letter_mismatch'])}，"
            f"路径重复 {len(result['dup_path'])}，连不上 {len(result['unreachable'])}，失败 {len(result['failed'])}")
