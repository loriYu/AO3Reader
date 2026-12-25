"""把旧版本更新链路留下的 `` (1)`` 文件名迁回规范名。

范围：云端路径、本地文件名、书库 DB 当前名、归档 ZIP 内条目。
默认只预览；加 ``--apply`` 才真正执行，并先备份 DB/索引/受影响 ZIP。

用法：
    & 'F:\\NCM\\rt\\venv\\Scripts\\python.exe' 'F:\\NCM\\app\\scripts\\migrate_paren_names.py'
    & 'F:\\NCM\\rt\\venv\\Scripts\\python.exe' 'F:\\NCM\\app\\scripts\\migrate_paren_names.py' --apply
"""
from __future__ import annotations

import argparse
import base64
import json
import shutil
import sqlite3
import sys
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

APP_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP_ROOT))

from novelcloud.config import Config
from novelcloud.db.session import Database
from novelcloud.modules.archiver import ArchiveService, category_for_completion, letter_for_title
from novelcloud.modules.naming import build_name
from novelcloud.modules.webdav import WebDAVClient

DB_PATH = Path(r"F:\NCM\data\Database\library.db")
ARCHIVE_ROOT = Path(r"F:\NCM\data\Archive")
TARGET_IDS = [
    "9c422ca936e4449f89d9d5c4e41a3906",
    "8506f78b1ca64bb0b7b75e4da4a27539",
    "deea5f932d0e401193269aab32204b49",
]


def load_targets(con: sqlite3.Connection) -> list[dict]:
    con.row_factory = sqlite3.Row
    targets = []
    for fid in TARGET_IDS:
        row = con.execute(
            """
            select b.book_id, b.title, b.author, b.completion, b.archive_name,
                   bf.file_id, bf.format, bf.version_tag, bf.size, bf.sha256,
                   bf.current_name,
                   (select path from file_locations where file_id=bf.file_id and kind='cloud') as cloud_path,
                   (select path from file_locations where file_id=bf.file_id and kind='local') as local_path,
                   (select note from file_locations where file_id=bf.file_id and kind='archive' and state='verified' limit 1) as archive_inner
            from book_files bf
            join book_contents bc on bc.content_id = bf.content_id
            join books b on b.book_id = bc.book_id
            where bf.file_id = ?
            """,
            (fid,),
        ).fetchone()
        if row is None:
            raise RuntimeError(f"找不到记录：{fid}")
        item = dict(row)
        item["canonical_name"] = build_name(
            item["title"], item["author"], None, "main", item["format"]
        )
        targets.append(item)
    return targets


def make_client(con: sqlite3.Connection) -> WebDAVClient:
    acct = con.execute(
        "select base_url, username, cipher from accounts "
        "where enabled=1 and role='primary' order by id limit 1"
    ).fetchone()
    if acct is None:
        raise RuntimeError("没有可用的主网盘账户")
    cipher = acct["cipher"] or ""
    if not cipher.startswith("plain:"):
        raise RuntimeError("主网盘账户不是免密 plain 凭据，无法在脚本里自动解密")
    password = base64.b64decode(cipher[6:]).decode("utf-8")
    return WebDAVClient(acct["base_url"], acct["username"], password, max_bytes=0)


def backup(paths: list[Path], db_path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = db_path.parent / f"paren_migration_{stamp}"
    backup_dir.mkdir(parents=True, exist_ok=False)
    dest_db = backup_dir / "library.db"
    with sqlite3.connect(db_path) as src, sqlite3.connect(dest_db) as dst:
        src.backup(dst)
    for path in paths:
        dest = backup_dir / path.name
        shutil.copy2(path, dest)
    return backup_dir


def migrate_one(item: dict, con: sqlite3.Connection, client: WebDAVClient,
                archive: ArchiveService, apply: bool) -> list[str]:
    logs: list[str] = []
    fid = item["file_id"]
    old_name = item["current_name"]
    canonical = item["canonical_name"]
    if " (1)." not in old_name:
        return [f"{item['title']}：当前名不是 (1)，跳过"]

    old_cloud = PurePosixPath(item["cloud_path"])
    new_cloud = str(old_cloud.parent / canonical)
    old_local = Path(item["local_path"])
    new_local = old_local.parent / canonical

    old_item = client.stat(str(old_cloud))
    new_item = client.stat(new_cloud)
    if old_item is None and not (new_item and int(new_item.size or 0) == int(item["size"])):
        raise RuntimeError(f"云端旧文件和规范名都不对：{item['title']}")
    if old_item is not None and new_item is not None:
        if int(old_item.size or 0) != int(new_item.size or 0):
            raise RuntimeError(f"云端规范名已被不同大小的文件占用：{new_cloud}")
        logs.append(f"{item['title']}：云端规范名已存在同大小文件，删除旧 (1) 文件")
        if apply:
            client.delete(str(old_cloud))
    elif old_item is not None:
        logs.append(f"{item['title']}：云端 {old_cloud.name} → {canonical}")
        if apply:
            client.move(str(old_cloud), new_cloud, overwrite=False)
    else:
        logs.append(f"{item['title']}：云端已是规范名，跳过改名")

    if apply:
        check = client.stat(new_cloud)
        if check is None or int(check.size or 0) != int(item["size"]):
            raise RuntimeError(f"云端改名后回读大小不一致：{new_cloud}")
        if client.stat(str(old_cloud)) is not None:
            raise RuntimeError(f"云端旧文件仍存在：{old_cloud}")

    if new_local.exists() and not old_local.exists():
        logs.append(f"{item['title']}：本地已是规范名")
    elif old_local.exists() and not new_local.exists():
        logs.append(f"{item['title']}：本地 {old_local.name} → {canonical}")
        if apply:
            old_local.replace(new_local)
    elif old_local.exists() and new_local.exists():
        raise RuntimeError(f"本地规范名已存在：{new_local}")
    else:
        raise RuntimeError(f"本地旧文件不存在：{old_local}")

    index = archive.read_index()
    old_entry = next((e for e in (index.get("books") or []) if e.get("book_id") == item["book_id"]), None)
    if old_entry is None:
        # 历史 merge 可能改过 book_id，全局索引没跟上；包内索引仍按 file_id 能找到。
        package = archive.root() / (item["archive_name"] or "")
        inner = archive._read_inner_index(package)
        old_entry = next(
            (e for e in (inner.get("books") or [])
             if any(f.get("file_id") == fid for f in (e.get("files") or []))),
            None,
        )
        if old_entry is not None:
            old_entry = dict(old_entry)
            old_entry["archive"] = item["archive_name"]
    if old_entry is None:
        raise RuntimeError(f"归档索引里找不到：{item['title']}")
    old_files = old_entry.get("files") or []
    if len(old_files) != 1 or old_files[0].get("file_id") != fid:
        raise RuntimeError(f"归档条目不是单文件/文件不匹配：{item['title']}")
    old_inner = old_files[0].get("inner_name") or ""
    logs.append(f"{item['title']}：ZIP 内 {old_inner or '?'} → {canonical}")

    if apply:
        row = {
            "book_id": item["book_id"],
            "title": item["title"],
            "author": item["author"],
            "completion": item["completion"],
            "category": old_entry.get("category") or category_for_completion(item["completion"]),
            "letter": old_entry.get("letter") or letter_for_title(item["title"]),
            "archive": old_entry.get("archive") or item["archive_name"],
            "files": [{
                "file_id": fid,
                "name": canonical,
                "path": str(new_local),
                "size": int(item["size"]),
                "sha256": item["sha256"] or "",
                "format": (item["format"] or "txt").lower(),
                "is_current": True,
                "content_kind": old_files[0].get("content_kind") or "main",
                "exists": True,
            }],
        }
        new_entry = archive.replace_book_entry(item["book_id"], row)
        new_inner = (new_entry.get("files") or [{}])[0].get("inner_name") or ""
        if new_inner != canonical:
            raise RuntimeError(f"ZIP 写入名不是规范名：{new_inner} != {canonical}")

        with con:
            con.execute("update book_files set current_name=?, updated_at=? where file_id=?",
                        (canonical, datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"), fid))
            con.execute("update file_locations set path=? where file_id=? and kind='cloud'",
                        (new_cloud, fid))
            con.execute("update file_locations set path=? where file_id=? and kind='local'",
                        (str(new_local), fid))
            if old_inner and old_inner != canonical:
                con.execute("delete from file_locations where file_id=? and kind='archive' and note=?",
                            (fid, old_inner))
        logs.append(f"{item['title']}：DB 当前名/云端/本地已改为规范名")
    return logs


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    cfg = Config.load()
    ctx = SimpleNamespace(config=cfg, db=Database(DB_PATH))
    archive = ArchiveService(ctx)

    with sqlite3.connect(DB_PATH) as con:
        con.row_factory = sqlite3.Row
        targets = load_targets(con)
        client = make_client(con)

        for item in targets:
            print(f"\n{item['title']}：{item['current_name']} → {item['canonical_name']}")

        if not args.apply:
            for item in targets:
                for line in migrate_one(item, con, client, archive, apply=False):
                    print("  [预览]", line)
            print("\n未执行。加 --apply 才会改云端/本地/DB/ZIP。")
            return 0

        backups = [ARCHIVE_ROOT / "archive_index.json"]
        for item in targets:
            pkg = ARCHIVE_ROOT / (item["archive_name"] or "")
            if pkg.exists() and pkg not in backups:
                backups.append(pkg)
        backup_dir = backup(backups, DB_PATH)
        print(f"\n已备份：{backup_dir}")

        for item in targets:
            for line in migrate_one(item, con, client, archive, apply=True):
                print("  [执行]", line)

        con.row_factory = sqlite3.Row
        print("\n迁移后核对：")
        for item in targets:
            row = con.execute(
                "select current_name from book_files where file_id=?", (item["file_id"],)
            ).fetchone()
            cloud = con.execute(
                "select path from file_locations where file_id=? and kind='cloud'", (item["file_id"],)
            ).fetchone()
            print(f"  {item['title']}：DB={row['current_name']} 云端={cloud['path']}")

        bad = con.execute(
            "select count(*) from file_locations where kind='cloud' and path like '% (1)%'"
        ).fetchone()[0]
        print(f"  云端路径仍带 (1) 的记录：{bad}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
