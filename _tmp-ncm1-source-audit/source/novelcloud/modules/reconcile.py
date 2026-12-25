# -*- coding: utf-8 -*-
"""三方对账：书库（数据库+本地）↔ 云端网盘 ↔ ZIP 归档（包内条目+索引）。

为什么要有这个：历史上一致性只做了「加法」——导入、更新会把文件写进云端和 ZIP，
但「回收站 / 彻底删除 / 定版舍弃」这些减法只动本地和数据库，于是云端留着幽灵文件、
ZIP 里留着已删书的条目、索引条数永远比书库多。这里把两个方向的差异都扫出来，
并能一键收敛：云端幽灵删掉/挪走、索引孤儿剔掉、包内孤儿随包重写丢弃。

扫描是只读的；修复按 plan 里的类型逐项执行，任何一项失败不影响其它项。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Callable

from ..constants import ARCHIVE_INNER_INDEX, LocationKind
from ..db.models import Book, BookContent, BookFile, FileLocation
from ..core.logs import get_logger

CATEGORY_ROOTS = ("已完结", "未完结", "完结未知", "精排版")
CLOUD_BOOK_ROOT = "小说书库"
ORPHAN_DIR = "小说书库/_孤儿文件"


def _now_text() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _norm(path: str) -> str:
    return (path or "").replace("\\", "/").strip("/")


class ReconcileService:
    def __init__(self, ctx):
        self.ctx = ctx

    # ---------- 扫描 ----------
    def scan(self, *, include_cloud: bool = True, include_archive: bool = True,
             progress: Callable[[str], None] | None = None,
             should_stop: Callable[[], bool] | None = None) -> dict:
        """扫出所有不一致，只读。"""
        report = {
            "checked_at": _now_text(),
            "cloud": {"orphan": [], "missing": [], "trashed": [], "error": ""},
            "index": {"orphan": [], "missing": [], "package_orphan": []},
            "meta": {"size_mismatch": [], "dup_path": []},
            "counts": {},
        }
        db_cloud_paths, alive_verified = self._db_cloud_paths()
        alive_names = self._db_alive_names()
        # 回收站书的云端文件是纯数据库查询，不连网也要报出来
        report["cloud"]["trashed"] = [r["path"] for r in self._trashed_cloud_rows()]
        if include_cloud:
            try:
                cloud_paths = self._cloud_paths(progress, should_stop)
                orphan = sorted(p for p in cloud_paths if p not in db_cloud_paths
                                and Path(p).name not in alive_names
                                and not _is_system_path(p))
                missing = sorted(p for p in alive_verified if p not in cloud_paths)
                report["cloud"]["orphan"] = orphan
                report["cloud"]["missing"] = missing
                report["cloud"]["source"] = getattr(self, "_cloud_source", "unknown")
                report["cloud"]["listed"] = len(cloud_paths)
                alive_n = len(alive_verified)
                if alive_n >= 100 and (len(cloud_paths) < alive_n * 0.5
                                       or len(missing) > alive_n * 0.3):
                    report["cloud"]["suspicious"] = (
                        f"清单只列到 {len(cloud_paths)} 个文件，书库在架 {alive_n} 本，"
                        "差异过大，可能是列目录被截断"
                    )
                elif len(orphan) > max(100, alive_n // 50):
                    report["cloud"]["suspicious"] = (
                        f"云端多出 {len(orphan)} 个文件，远超正常噪声，"
                        "先确认清单来源是否完整再动手"
                    )
            except Exception as exc:  # noqa: BLE001 - 网盘连不上不影响索引对账
                report["cloud"]["error"] = str(exc)
        if include_archive:
            report["index"] = self._scan_archive(progress)
        if include_cloud and report["cloud"].get("source") == "meta":
            self._scan_meta_details(report)
        report["counts"] = {
            "cloud_orphan": len(report["cloud"]["orphan"]),
            "cloud_missing": len(report["cloud"]["missing"]),
            "cloud_trashed": len(report["cloud"]["trashed"]),
            "cloud_error": bool(report["cloud"]["error"]),
            "cloud_source": report["cloud"].get("source", ""),
            "cloud_listed": int(report["cloud"].get("listed") or 0),
            "cloud_suspicious": str(report["cloud"].get("suspicious") or ""),
            "index_orphan": len(report["index"]["orphan"]),
            "index_missing": len(report["index"]["missing"]),
            "package_orphan": len(report["index"]["package_orphan"]),
            "index_not_in_index": int((report["index"].get("index_stale") or {}).get("not_in_index") or 0),
            "index_not_in_package": int((report["index"].get("index_stale") or {}).get("not_in_package") or 0),
            "meta_size_mismatch": len(report["meta"].get("size_mismatch") or []),
            "meta_dup_path": len(report["meta"].get("dup_path") or []),
        }
        return report

    def _db_cloud_paths(self) -> tuple[set[str], set[str]]:
        """所有云端记录（含回收站里的书），以及「在架且已验证」的记录。"""
        all_paths: set[str] = set()
        alive_verified: set[str] = set()
        with self.ctx.db.session() as s:
            rows = (
                s.query(FileLocation.path, FileLocation.state, Book.deleted_at)
                .join(BookFile, BookFile.file_id == FileLocation.file_id)
                .join(BookContent, BookContent.content_id == BookFile.content_id)
                .join(Book, Book.book_id == BookContent.book_id)
                .filter(FileLocation.kind == LocationKind.CLOUD)
                .all()
            )
            for path, state, deleted_at in rows:
                p = _norm(path)
                if not p:
                    continue
                all_paths.add(p)
                if deleted_at is None and state in ("verified", "cloud_pending", "pending"):
                    alive_verified.add(p)
        return all_paths, alive_verified

    def _db_alive_names(self) -> set[str]:
        """在架当前版的文件名集合（云端 + 本地记录）。

        待补传书在云端的文件，台账云端路径可能还是旧名/缺失，不能因路径对不上就
        判成孤儿；文件名命中即视为在架保留。
        """
        names: set[str] = set()
        with self.ctx.db.session() as s:
            rows = (
                s.query(FileLocation.path, Book.deleted_at, FileLocation.kind)
                .join(BookFile, BookFile.file_id == FileLocation.file_id)
                .join(BookContent, BookContent.content_id == BookFile.content_id)
                .join(Book, Book.book_id == BookContent.book_id)
                .all()
            )
        for path, deleted_at, kind in rows:
            if deleted_at is not None or not path:
                continue
            names.add(Path(path).name)
        return names

    def _cloud_paths(self, progress, should_stop) -> set[str]:
        """云端文件清单：优先读 Cloudreve 客户端本地索引（零流量、不触发下载）。"""
        for getter in (self._meta_paths, self._mount_paths):
            try:
                got = getter(progress, should_stop)
            except Exception:  # noqa: BLE001
                got = None
            if got:
                return got
        return self._webdav_paths(progress, should_stop)

    def _meta_paths(self, progress, should_stop) -> set[str] | None:
        """直读云盘客户端索引库 ~/.cloudreve/meta.db，不联网、不读文件内容。"""
        try:
            import sqlite3
            db = Path.home() / ".cloudreve" / "meta.db"
            bucket = Path(self.ctx.config.cloudreve_mount_root) / CLOUD_BOOK_ROOT
        except Exception:  # noqa: BLE001
            return None
        if not db.is_file():
            return None
        prefix = str(bucket).replace("\\", "/").rstrip("/").lower() + "/"
        found: set[str] = set()
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                rows = con.execute("select local_path from file_metadata where is_folder=0").fetchall()
            finally:
                con.close()
        except Exception:  # noqa: BLE001
            return None
        for (raw,) in rows:
            p = str(raw or "").replace("\\", "/")
            if not p.lower().startswith(prefix):
                continue
            parts = p[len(prefix):].split("/")
            if len(parts) < 3:
                continue
            category, letter, name = parts[0], parts[1], "/".join(parts[2:])
            if category not in CATEGORY_ROOTS or letter.startswith("_") or name.startswith("."):
                continue
            found.add(_norm(f"{CLOUD_BOOK_ROOT}/{category}/{letter}/{name}"))
        if progress:
            progress(f"云端清单已从客户端索引读取（{len(found)} 个文件）")
        self._cloud_source = "meta"
        return found

    def _scan_meta_details(self, report: dict) -> None:
        """用客户端索引核对大小与重复路径（原「云端一致性检查」的离线版）。"""
        details = {"size_mismatch": [], "dup_path": []}
        report["meta"] = details
        try:
            import sqlite3
            db = Path.home() / ".cloudreve" / "meta.db"
            bucket = Path(self.ctx.config.cloudreve_mount_root) / CLOUD_BOOK_ROOT
        except Exception:  # noqa: BLE001
            return
        prefix = str(bucket).replace("\\", "/").rstrip("/").lower() + "/"
        sizes: dict[str, int] = {}
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                for lp, size in con.execute(
                    "select local_path, size from file_metadata where is_folder=0"
                ):
                    p = str(lp or "").replace("\\", "/")
                    if p.lower().startswith(prefix):
                        sizes[_norm(p[len(prefix):])] = int(size or 0)
            finally:
                con.close()
        except Exception:  # noqa: BLE001
            return
        with self.ctx.db.session() as s:
            rows = (
                s.query(FileLocation.path, FileLocation.size)
                .filter(FileLocation.kind == LocationKind.CLOUD)
                .all()
            )
        seen: dict[str, int] = {}
        for path, size in rows:
            p = _norm(path)
            if not p:
                continue
            seen[p] = seen.get(p, 0) + 1
            rel = p.split("/", 1)[-1] if p.startswith(CLOUD_BOOK_ROOT + "/") else p
            got = sizes.get(_norm(rel))
            if got and size and int(size) != got:
                details["size_mismatch"].append(
                    {"path": p, "db": int(size), "cloud": got})
        details["dup_path"] = [p for p, n in seen.items() if n > 1]
        if len(details["size_mismatch"]) > 200:
            details["size_mismatch"] = details["size_mismatch"][:200] + ["…截断，见报告文件"]

    def _mount_paths(self, progress, should_stop) -> set[str] | None:
        try:
            bucket = Path(self.ctx.config.cloudreve_mount_root) / CLOUD_BOOK_ROOT
        except Exception:  # noqa: BLE001
            return None
        if not bucket.is_dir():
            return None
        found: set[str] = set()
        for category in CATEGORY_ROOTS:
            base = bucket / category
            if not base.is_dir():
                continue
            try:
                letters = [d for d in base.iterdir() if d.is_dir() and not d.name.startswith("_")]
            except Exception:  # noqa: BLE001
                continue
            for letter in letters:
                if should_stop and should_stop():
                    self._cloud_source = "mount"
                    return found
                try:
                    for f in letter.iterdir():
                        name = f.name
                        if name.startswith("."):
                            continue
                        found.add(_norm(f"{CLOUD_BOOK_ROOT}/{category}/{letter.name}/{name}"))
                except Exception:  # noqa: BLE001
                    continue
            if progress:
                progress(f"云端已扫 {category}（挂载盘）")
        self._cloud_source = "mount"
        return found

    def _webdav_paths(self, progress, should_stop) -> set[str]:
        account = self.ctx.accounts.primary()
        if not account:
            raise RuntimeError("没有可用的云端账户")
        client = self.ctx.accounts.client(account["id"])
        self._cloud_source = "webdav"
        found: set[str] = set()
        for category in CATEGORY_ROOTS:
            root = f"{CLOUD_BOOK_ROOT}/{category}"
            try:
                letters = client.list_dir(root)
            except Exception:  # noqa: BLE001 - 目录不存在是正常情况
                continue
            for item in letters:
                name = getattr(item, "name", "") or str(getattr(item, "path", "")).rsplit("/", 1)[-1]
                if name.startswith("_"):
                    continue
                if getattr(item, "isdir", True):
                    if should_stop and should_stop():
                        return found
                    try:
                        files = client.list_dir(f"{root}/{name}")
                    except Exception:  # noqa: BLE001
                        continue
                    for f in files:
                        fname = getattr(f, "name", "") or str(getattr(f, "path", "")).rsplit("/", 1)[-1]
                        if not fname or getattr(f, "isdir", False):
                            continue
                        # WebDAV 的 item.path 只有裸文件名，必须自己补目录前缀
                        found.add(_norm(f"{root}/{name}/{fname}"))
                else:
                    found.add(_norm(f"{root}/{name}"))
            if progress:
                progress(f"云端已扫 {category}")
        return found

    def _scan_archive(self, progress) -> dict:
        """以包内索引为唯一真源：包 → _包内索引.json → 包内实体文件。

        外部 archive_index.json 只当作快查缓存，两边对不上时单独提示，不算数据差异。
        """
        result = {"orphan": [], "missing": [], "package_orphan": [], "index_stale": {}}
        archive = getattr(self.ctx, "archive", None)
        if archive is None:
            return result
        root = archive.root()
        pkg_books: dict[str, dict] = {}
        for package in sorted(root.rglob("*.zip")):
            rel = str(package.relative_to(root)).replace("\\", "/")
            try:
                inner = archive._read_inner_index(package)
            except Exception:  # noqa: BLE001
                continue
            books = inner.get("books") or []
            refs: set[str] = {ARCHIVE_INNER_INDEX}
            for b in books:
                bid = str(b.get("book_id") or "")
                if not bid:
                    continue
                pkg_books[bid] = {"book_id": bid, "title": b.get("title"), "archive": rel}
                for f in (b.get("files") or []):
                    if f.get("inner_name"):
                        refs.add(str(f.get("inner_name")))
            try:
                names = archive._list_names(package)
            except Exception:  # noqa: BLE001
                names = []
            for n in names:
                if n == ARCHIVE_INNER_INDEX or n.endswith("/"):
                    continue
                if n not in refs:
                    result["package_orphan"].append({"package": rel, "name": n})
            if progress:
                progress(f"归档包已扫 {rel}")
        with self.ctx.db.session() as s:
            db_ids = {r[0] for r in s.query(Book.book_id).all()}
            alive_ids = {r[0] for r in s.query(Book.book_id).filter(Book.deleted_at.is_(None)).all()}
            result["orphan"] = [v for k, v in pkg_books.items() if k not in db_ids]
            for bid in sorted(alive_ids - set(pkg_books)):
                book = s.get(Book, bid)
                result["missing"].append({"book_id": bid, "title": book.title if book else ""})
        try:
            alt_ids = {str(e.get("book_id")) for e in (archive.read_index().get("books") or [])
                       if e.get("book_id")}
        except Exception:  # noqa: BLE001
            alt_ids = set()
        result["index_stale"] = {
            "not_in_index": len(set(pkg_books) - alt_ids),
            "not_in_package": len(alt_ids - set(pkg_books)),
            "index_count": len(alt_ids),
            "package_count": len(pkg_books),
        }
        return result

    # ---------- 修复 ----------
    def fix(self, report: dict, *, cloud_mode: str = "delete",
            progress: Callable[[str], None] | None = None) -> dict:
        """按扫描结果收敛。cloud_mode: delete / move（默认删）。"""
        result = {"cloud": {"done": [], "failed": []},
                  "trashed": {"moved": 0, "failed": []},
                  "index": {"removed": 0, "archived": 0, "rebuilt": 0, "backup": "", "failed": []},
                  "package": {"rewritten": [], "failed": []}}
        trash_rows = report.get("cloud", {}).get("trashed") or []
        if trash_rows:
            got = self.sync_trashed()
            result["trashed"]["moved"] = len(got.get("moved") or [])
            result["trashed"]["failed"] = got.get("failed") or []
        if report.get("cloud", {}).get("orphan"):
            suspicious = str(report.get("cloud", {}).get("suspicious") or "")
            if suspicious:
                result["cloud"]["failed"].append(
                    f"云端差异一项都没动：{suspicious}，先修好列目录再对账"
                )
            else:
                total_orphan = len(report["cloud"]["orphan"])
                for i, path in enumerate(report["cloud"]["orphan"]):
                    try:
                        if cloud_mode == "move":
                            self._move_orphan(path)
                        else:
                            self._delete_cloud(path)
                        result["cloud"]["done"].append(path)
                    except Exception as exc:  # noqa: BLE001
                        result["cloud"]["failed"].append(f"{path}：{exc}")
                    if progress and (i + 1) % 5 == 0:
                        progress(f"云端多出文件：{i + 1}/{total_orphan}")
        archive = getattr(self.ctx, "archive", None)
        index_orphan = report.get("index", {}).get("orphan") or []
        stale = report.get("index", {}).get("index_stale") or {}
        if archive is not None and (index_orphan or stale.get("not_in_index")
                                    or stale.get("not_in_package")) and progress:
            progress("按包内索引重建外部账本…")
        if archive is not None and (index_orphan or stale.get("not_in_index")
                                    or stale.get("not_in_package")):
            try:
                rebuilt = archive.rebuild_index(progress=progress)
                result["index"]["rebuilt"] = int(rebuilt.get("books") or 0)
                result["index"]["backup"] = rebuilt.get("backup") or ""
                result["index"]["failed"].extend(rebuilt.get("failed") or [])
            except Exception as exc:  # noqa: BLE001
                result["index"]["failed"].append(f"重建索引：{exc}")
        if index_orphan and archive is not None:
            try:
                got = archive.remove_book_entries(
                    [str(e.get("book_id")) for e in index_orphan if e.get("book_id")],
                    progress=progress)
                result["index"]["removed"] = got.get("removed", 0)
                result["package"]["rewritten"] = got.get("packages", [])
                result["index"]["failed"].extend(got.get("failed", []))
            except Exception as exc:  # noqa: BLE001
                result["index"]["failed"].append(str(exc))
        package_orphan = report.get("index", {}).get("package_orphan") or []
        if package_orphan and archive is not None:
            for pkg in sorted({p.get("package") for p in package_orphan if p.get("package")}):
                if pkg in result["package"]["rewritten"]:
                    continue
                try:
                    archive._rewrite_package(pkg, [])
                    result["package"]["rewritten"].append(pkg)
                except Exception as exc:  # noqa: BLE001
                    result["package"]["failed"].append(f"{pkg}：{exc}")
        missing = report.get("index", {}).get("missing") or []
        if missing and archive is not None:
            ids = [str(e.get("book_id")) for e in missing if e.get("book_id")]
            try:
                got = archive.archive_books(ids)
                result["index"]["archived"] = int(len(got.get("archived") or []))
                for item in (got.get("failed") or [])[:10]:
                    result["index"]["failed"].append(f"补归档：{item}")
            except Exception as exc:  # noqa: BLE001
                result["index"]["failed"].append(f"补归档失败：{exc}")
        return result

    def _delete_cloud(self, path: str) -> None:
        client = self.ctx.accounts.client(self.ctx.accounts.primary()["id"])
        if client.exists(path):
            client.delete(path)

    def _move_orphan(self, path: str) -> None:
        client = self.ctx.accounts.client(self.ctx.accounts.primary()["id"])
        rel = path.split("/", 1)[-1] if path.startswith(CLOUD_BOOK_ROOT + "/") else path
        dest = f"{ORPHAN_DIR}/{_now_text()}/{rel}"
        parent = dest.rsplit("/", 1)[0]
        client.mkdirs(parent)
        client.move(path, dest)

    # ---------- 回收站：云端同步收走 ----------
    TRASH_CLOUD_ROOT = "小说书库/_回收站"
    TRASH_NOTE_PREFIX = "cloud_trash:"

    def _trashed_cloud_rows(self, book_ids: list[str] | None = None) -> list[dict]:
        """回收站里的书，但云端记录仍是 verified/pending（还没收走的）。"""
        wanted = {str(x) for x in (book_ids or []) if x}
        rows: list[dict] = []
        with self.ctx.db.session() as s:
            mapped = (
                s.query(Book.book_id, Book.title, Book.author, FileLocation)
                .join(BookContent, BookContent.book_id == Book.book_id)
                .join(BookFile, BookFile.content_id == BookContent.content_id)
                .join(FileLocation, FileLocation.file_id == BookFile.file_id)
                .filter(Book.deleted_at.isnot(None),
                        FileLocation.kind == LocationKind.CLOUD,
                        FileLocation.state.in_(["verified", "cloud_pending", "pending"]))
                .all()
            )
            for book_id, title, author, loc in mapped:
                if wanted and str(book_id) not in wanted:
                    continue
                rows.append({"book_id": str(book_id), "title": title or "",
                             "author": author or "", "location_id": loc.location_id,
                             "path": _norm(loc.path)})
        return [r for r in rows if r["path"]]

    def sync_trashed(self, book_ids: list[str] | None = None,
                     progress: Callable[[str], None] | None = None) -> dict:
        """把回收站书籍的云端文件收进 ``小说书库/_回收站``，手机端立刻看不到。

        不物理删除，恢复时能原样挪回；同时把归档索引里的条目剔掉。
        """
        result = {"moved": [], "failed": [], "index_removed": 0}
        rows = self._trashed_cloud_rows(book_ids)
        if not rows:
            return result
        account = self.ctx.accounts.primary()
        if not account:
            result["failed"].append("没有可用的云端账户，云端没动")
            return result
        client = self.ctx.accounts.client(account["id"])
        updates: list[tuple[str, str, str]] = []
        for row in rows:
            src = row["path"]
            dest = self._trash_dest(src)
            try:
                if not client.exists(src):
                    updates.append((row["location_id"], src, src))
                    continue
                client.mkdirs(dest.rsplit("/", 1)[0])
                if client.exists(dest):
                    dest = self._unique_remote(client, dest)
                client.move(src, dest)
                updates.append((row["location_id"], dest, src))
                result["moved"].append(f"{src} → {dest}")
            except Exception as exc:  # noqa: BLE001
                result["failed"].append(f"{src}：{exc}")
            if progress:
                progress(f"回收站云端 {len(result['moved'])}/{len(rows)}")
        with self.ctx.db.session() as s:
            for location_id, new_path, orig in updates:
                loc = s.get(FileLocation, location_id)
                if loc is None:
                    continue
                loc.path = new_path
                if new_path != orig:
                    loc.state = "trashed"
                    loc.note = (loc.note or "") + f"{self.TRASH_NOTE_PREFIX}{orig}"
        archive = getattr(self.ctx, "archive", None)
        if archive is not None and updates:
            ids = sorted({r["book_id"] for r in rows})
            try:
                result["index_removed"] = archive.drop_index_entries(ids)
            except Exception as exc:  # noqa: BLE001
                result["failed"].append(f"归档索引剔除失败：{exc}")
        return result

    def restore_cloud_trashed(self, book_id: str) -> dict:
        """从回收站恢复时把云端文件挪回原来位置。"""
        result = {"moved": [], "failed": []}
        with self.ctx.db.session() as s:
            locs = []
            book = s.get(Book, book_id)
            if book is None:
                return result
            for content in book.contents:
                for file_row in content.files:
                    for loc in file_row.locations:
                        if loc.kind == LocationKind.CLOUD and loc.state == "trashed":
                            locs.append(loc)
            jobs = []
            for loc in locs:
                note = loc.note or ""
                idx = note.rfind(self.TRASH_NOTE_PREFIX)
                orig = note[idx + len(self.TRASH_NOTE_PREFIX):].strip() if idx >= 0 else ""
                jobs.append((loc.location_id, loc.path, orig))
        if not jobs:
            return result
        account = self.ctx.accounts.primary()
        if not account:
            result["failed"].append("没有可用的云端账户，云端未恢复")
            return result
        client = self.ctx.accounts.client(account["id"])
        done = []
        for location_id, src, orig in jobs:
            if not orig:
                result["failed"].append(f"{src}：没有记录原路径，未恢复")
                continue
            try:
                if client.exists(src):
                    client.mkdirs(orig.rsplit("/", 1)[0])
                    client.move(src, orig)
                done.append((location_id, orig))
                result["moved"].append(f"{src} → {orig}")
            except Exception as exc:  # noqa: BLE001
                result["failed"].append(f"{src}：{exc}")
        with self.ctx.db.session() as s:
            for location_id, orig in done:
                loc = s.get(FileLocation, location_id)
                if loc is None:
                    continue
                loc.path = orig
                loc.state = "verified"
                loc.note = (loc.note or "").replace(f"{self.TRASH_NOTE_PREFIX}{orig}", "")
        return result

    def _trash_dest(self, src: str) -> str:
        rel = src
        if rel.startswith(CLOUD_BOOK_ROOT + "/"):
            rel = rel[len(CLOUD_BOOK_ROOT) + 1:]
        return f"{self.TRASH_CLOUD_ROOT}/{rel}"

    @staticmethod
    def _unique_remote(client, path: str) -> str:
        stem, dot, ext = path.rpartition(".")
        base, suffix = (stem, "." + ext) if dot else (path, "")
        for n in range(2, 20):
            cand = f"{base} ({n}){suffix}"
            if not client.exists(cand):
                return cand
        return f"{base} ({_now_text()}){suffix}"

    # ---------- 报告 ----------
    def write_report(self, report: dict) -> str:
        target = self.ctx.config.dir("backup") / f"reconcile-{_now_text()}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        get_logger().info("三方对账报告：%s", target)
        return str(target)


def _is_system_path(path: str) -> bool:
    """系统/临时目录（_ 开头）里的文件不算孤儿。"""
    parts = path.split("/")
    for p in parts:
        if p.startswith("_") and p != "_孤儿文件":
            return True
    return False


def summarize(report: dict) -> str:
    c = report.get("counts") or {}
    text = (
        f"云端多出 {c.get('cloud_orphan', 0)} 个文件，云端缺失 {c.get('cloud_missing', 0)} 个，"
        f"回收站书的云端文件还留在正式目录 {c.get('cloud_trashed', 0)} 个；"
        f"ZIP 包里多出 {c.get('index_orphan', 0)} 本（书库已删、包里还在），"
        f"在架但包里没有 {c.get('index_missing', 0)} 本；包内孤儿文件 {c.get('package_orphan', 0)} 个"
    )
    stale_in = int(c.get("index_not_in_index", 0) or 0)
    stale_out = int(c.get("index_not_in_package", 0) or 0)
    if stale_in or stale_out:
        text += (f"\n外部账本只是快查缓存，和包内索引对不上："
                 f"包内有、账本没记 {stale_in} 条，账本有、包内没有 {stale_out} 条"
                 f"（修复时会按包内索引整体重建，旧账本自动备份）")
    if (report.get("cloud") or {}).get("error"):
        text += f"\n云端扫描失败：{report['cloud']['error']}"
    return text
