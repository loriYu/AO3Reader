"""同步「设备共享」：把手机传上网盘的 txt 收进电脑端书库。

手机端 Scriptable 的约定：
    txt        → 网盘 `小说书库/设备共享/`
    元数据 json → 网盘 `sync_queue/`

电脑端点「同步设备共享」后：
    1. 读 json，拿到书名/作者/完结状态/更号（手机端已经识别好的一份）
    2. 下载 txt 到临时目录，按电脑端规则再解析一遍（字数/章节/编码/哈希）
    3. 登记进书库：新书建书，老书挂到同一本下
    4. 源文件原地不动 —— 网盘「设备共享」里那份就是正本，等后续安排再决定要不要归位
    5. 用过的 json 移到 `sync_queue/已同步/`，下次不会再重复同步

书库里只记云端位置（kind=cloud），不往本地书库复制副本 —— 手机传的那份就是正本。
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

from ..constants import Completion, ContentKind, LocationKind, NOVEL_EXTS, TaskType
from ..core.util import sha256_file
from ..db.models import Book, BookContent, BookFile, FileLocation
from .dedupe import compare_files
from .identify import identify, parse_filename
from .naming import build_name
from .parsers import parse_novel
from .parsers.base import ParseResult
from .upload import ROOT_DIR, cloud_letter
from .webdav import WebDAVError
from .s3 import S3Error

DEVICE_DIR = "小说书库/设备共享"
DEVICE_CATEGORY = "设备共享"
QUARANTINE_DIR = f"{DEVICE_DIR}/_已判重"
CATEGORY_UNKNOWN = "完结未知"
VALID_CATEGORIES = {Completion.FINISHED, Completion.UNFINISHED, CATEGORY_UNKNOWN, DEVICE_CATEGORY, "auto"}
QUEUE_DIR = "sync_queue"
QUEUE_DONE_DIR = "sync_queue/已同步"

_EXTRA_RE = re.compile(r"番外|外传|后传|前传|特别篇|小剧场")


class DeviceSyncService:
    """按钮/界面用的一层包装：扫描、提交任务、导出清单。"""

    def __init__(self, ctx):
        self.ctx = ctx

    def account(self) -> dict:
        account = self.ctx.accounts.backup_account()
        if not account:
            raise ValueError("没有可用的备份网盘账户：先去「设置 → 网盘账户」配好并启用缤纷云备份盘")
        return account

    def scan(self) -> dict:
        """只读预览：设备共享里有多少 txt、排队里有多少 json。"""
        account = self.account()
        client = self.ctx.accounts.client(account["id"])
        books: list[dict] = []
        metas: list[dict] = []
        device_exists = True
        try:
            for item in client.list_dir(DEVICE_DIR):
                if item.is_dir:
                    continue
                if Path(item.name).suffix.lower() in NOVEL_EXTS:
                    books.append({"name": item.name, "size": item.size, "modified": item.modified})
        except (WebDAVError, S3Error) as exc:
            device_exists = False
            if "404" not in str(exc):
                raise
        try:
            for item in client.list_dir(QUEUE_DIR):
                if not item.is_dir and item.name.lower().endswith(".json"):
                    metas.append({"name": item.name, "size": item.size})
        except (WebDAVError, S3Error):
            pass
        return {
            "account": account,
            "books": books,
            "metas": metas,
            "device_dir": DEVICE_DIR,
            "device_exists": device_exists,
        }

    def existing_items(self, include_kept: bool = False) -> list[dict]:
        """已在书库里、云端仍停在「设备共享」的文件，供逐本归位弹窗使用。

        默认过滤掉用户已经确认「保留在设备共享」的路径；点「全部重新归类」时
        传 include_kept=True 才把它们重新列出来。
        """
        prefix = f"{DEVICE_DIR}/"
        with self.ctx.db.session() as s:
            rows = (
                s.query(
                    FileLocation.path,
                    Book.book_id,
                    Book.title,
                    Book.completion,
                    BookFile.file_id,
                    BookFile.size,
                )
                .join(BookFile, BookFile.file_id == FileLocation.file_id)
                .join(BookContent, BookContent.content_id == BookFile.content_id)
                .join(Book, Book.book_id == BookContent.book_id)
                .filter(
                    FileLocation.kind == LocationKind.CLOUD,
                    FileLocation.path.like(f"{prefix}%"),
                )
                .group_by(FileLocation.path)
                .order_by(Book.title)
                .all()
            )
        kept = self.kept_paths()
        items = [
            {
                "path": row[0],
                "book_id": row[1],
                "title": row[2],
                "completion": row[3],
                "file_id": row[4],
                "size": row[5] or 0,
            }
            for row in rows
        ]
        if include_kept:
            return items
        return [item for item in items if item["path"] not in kept]

    def _kept_registry_path(self) -> Path:
        return Path(self.ctx.config.data_root) / "device_share_kept.json"

    def kept_paths(self) -> set[str]:
        """用户确认过「保留在设备共享」的路径集合，跨重启保存。"""
        path = self._kept_registry_path()
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return set()
        if not isinstance(data, dict):
            return set()
        return {str(key) for key in data if key}

    def _save_kept_paths(self, paths: set[str]) -> None:
        path = self._kept_registry_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {str(p): True for p in sorted(paths) if p}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(path)

    def mark_kept(self, paths: list[str]) -> None:
        merged = self.kept_paths()
        merged.update(str(p) for p in paths if p)
        self._save_kept_paths(merged)

    def unmark_kept(self, paths: list[str]) -> None:
        remain = self.kept_paths() - {str(p) for p in paths if p}
        self._save_kept_paths(remain)

    def kept_count(self) -> int:
        return len(self.kept_paths())


    def relocate(self, choices: list[dict]) -> str:
        account = self.account()
        return self.ctx.task_center.submit(
            TaskType.DEVICE_SYNC,
            {"account_id": account["id"], "relocate": choices},
            priority=150,
        )

    def sync_and_relocate(self, category: str, choices: list[dict], skip_paths: list[str]) -> str:
        """一次任务同时处理：新文件按 category 同步 + 已入库文件按 choices 逐本归位。"""
        account = self.account()
        return self.ctx.task_center.submit(
            TaskType.DEVICE_SYNC,
            {
                "account_id": account["id"],
                "category": category or "auto",
                "relocate": choices or [],
                "skip_paths": skip_paths or [],
            },
            priority=150,
        )

    def submit(self, category: str = DEVICE_CATEGORY) -> str:
        account = self.account()
        return self.ctx.task_center.submit(
            TaskType.DEVICE_SYNC,
            {"account_id": account["id"], "category": category or "auto"},
            priority=150,
        )

    # ---------- 已判重留档区 ----------
    def quarantine_items(self) -> list[dict]:
        """`设备共享/_已判重` 里的留档文件；目录不存在就当空。"""
        account = self.account()
        client = self.ctx.accounts.client(account["id"], max_bytes=3_000_000)
        try:
            items = client.list_dir(QUARANTINE_DIR)
        except (WebDAVError, S3Error):
            return []
        return [
            {"name": item.name, "size": int(item.size or 0),
             "path": f"{QUARANTINE_DIR}/{item.name}"}
            for item in items if not item.is_dir
        ]

    def quarantine_referenced_paths(self) -> set[str]:
        """书库里仍指向留档区的云端路径 —— 这些不能删。"""
        with self.ctx.db.session() as session:
            rows = (
                session.query(FileLocation.path)
                .filter(
                    FileLocation.kind == LocationKind.CLOUD,
                    FileLocation.path.like(f"{QUARANTINE_DIR}/%"),
                )
                .all()
            )
        return {str(row[0]) for row in rows}

    def clear_quarantine(self) -> dict:
        """清空留档区；仍被书库引用的跳过，避免留下坏链接。"""
        account = self.account()
        client = self.ctx.accounts.client(account["id"], max_bytes=3_000_000)
        items = self.quarantine_items()
        referenced = self.quarantine_referenced_paths()
        deleted = 0
        freed = 0
        skipped: list[str] = []
        failed: list[str] = []
        for item in items:
            if item["path"] in referenced:
                skipped.append(item["name"])
                continue
            try:
                client.delete(item["path"])
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{item['name']}：{exc}")
                continue
            deleted += 1
            freed += item["size"]
        return {
            "total": len(items),
            "deleted": deleted,
            "freed": freed,
            "skipped": skipped,
            "failed": failed,
        }


class DeviceSyncPipeline:
    """任务处理体：TaskCenter 里跑，payload 只有 account_id。"""

    def __init__(self, ctx):
        self.ctx = ctx

    def __call__(self, task) -> None:  # noqa: ANN001 - TaskContext
        account_id = task.payload.get("account_id") or (self.ctx.accounts.backup_account() or {}).get("id")
        if not account_id:
            raise ValueError("没有可用的备份网盘账户")
        client = self.ctx.accounts.client(account_id)
        relocate = task.payload.get("relocate")
        relocated = None
        if relocate:
            relocated = self._relocate_existing(task, client, relocate)
        skip_paths = {str(p) for p in (task.payload.get("skip_paths") or []) if p}
        if relocated:
            skip_paths.update(str(p) for p in (relocated.get("destinations") or []) if p)
            service = self.ctx.device_sync
            service.mark_kept(relocated.get("kept_paths") or [])
            service.unmark_kept(relocated.get("moved_paths") or [])
        work_dir = self.ctx.config.dir("temp") / task.task_id
        work_dir.mkdir(parents=True, exist_ok=True)

        try:
            self._run(task, client, account_id, work_dir, skip_paths)
        finally:
            try:
                self.ctx.safety.cleanup_temp_task_dir(work_dir, task.task_id)
            except Exception:  # noqa: BLE001
                shutil.rmtree(work_dir, ignore_errors=True)

    # ---------- 主流程 ----------
    def _relocate_existing(self, task, client, items: list[dict]) -> dict:
        """逐本处理“已经入库、但云端仍停在设备共享”的文件。"""
        total = len(items)
        moved = 0
        kept = 0
        failed: list[str] = []
        destinations: list[str] = []
        kept_paths: list[str] = []
        moved_paths: list[str] = []
        for index, item in enumerate(items):
            task.checkpoint()
            path = str(item.get("path") or "")
            category = str(item.get("category") or DEVICE_CATEGORY)
            title = str(item.get("title") or Path(path).stem)
            task.progress(5 + int(90 * index / max(1, total)), f"归位 {Path(path).name}")
            if category == DEVICE_CATEGORY:
                kept += 1
                kept_paths.append(path)
                continue
            if category == "auto":
                category = self._target_category("auto", str(item.get("completion") or ""))
            if category not in (Completion.FINISHED, Completion.UNFINISHED, CATEGORY_UNKNOWN):
                failed.append(f"{path}：未知归位分类 {category}")
                continue
            folder = f"{ROOT_DIR}/{category}/{cloud_letter(title)}"
            final_remote = f"{folder}/{Path(path).name}"
            try:
                if final_remote == path:
                    kept += 1
                    kept_paths.append(path)
                    continue
                if client.exists(final_remote):
                    stem, suffix = Path(final_remote).stem, Path(final_remote).suffix
                    final_remote = f"{folder}/{stem}_{task.task_id[:6]}{suffix}"
                client.mkdirs(folder)
                if not client.move(path, final_remote, overwrite=False):
                    raise ValueError("云端移动返回失败")
                try:
                    self._relocate_locations_by_path(path, final_remote)
                except Exception:
                    # 云端已经移走、本地路径没改成功：先尝试移回去，避免库和网盘对不上。
                    try:
                        client.move(final_remote, path, overwrite=False)
                    except Exception:  # noqa: BLE001
                        pass
                    raise
                destinations.append(final_remote)
                moved_paths.append(path)
                completion = self._completion_for_category(category)
                book_id = str(item.get("book_id") or "")
                if book_id and completion:
                    self.ctx.library.set_completion(book_id, completion)
                moved += 1
                task.log(f"归位：{path} → {final_remote}", action="device_relocate")
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{path}：{exc}")
                task.log(f"归位失败：{path} —— {exc}", action="device_relocate_failed", level="ERROR")
            task.patch(summary={"moved": moved, "kept": kept, "failed": len(failed)})
        summary = {
            "moved": moved,
            "kept": kept,
            "failed": len(failed),
            "destinations": destinations,
            "kept_paths": kept_paths,
            "moved_paths": moved_paths,
        }
        task.patch(summary=summary, phase="done", relocate_summary=summary)
        task.log(json.dumps(summary, ensure_ascii=False), action="device_relocate_summary")
        message = f"归位完成：移动 {moved} 个，保留 {kept} 个"
        if failed:
            message += f"，失败 {len(failed)} 个"
        task.progress(10, message)
        return summary

    def _run(self, task, client, account_id: int, work_dir: Path, skip_paths: set[str] | None = None) -> None:
        category = str(task.payload.get("category") or DEVICE_CATEGORY)
        if category not in VALID_CATEGORIES:
            category = "auto"
        skip_paths = skip_paths or set()
        task.progress(5, f"读取云端目录 {DEVICE_DIR}")
        try:
            items = client.list_dir(DEVICE_DIR)
        except (WebDAVError, S3Error) as exc:
            raise ValueError(f"读不到云端目录 {DEVICE_DIR}：{exc}") from exc

        novels = []
        for item in items:
            if item.is_dir:
                continue
            if Path(item.name).suffix.lower() not in NOVEL_EXTS:
                continue
            if f"{DEVICE_DIR}/{item.name}" in skip_paths:
                continue
            novels.append(item)
        if not novels:
            summary = {"books": 0, "files": 0, "duplicates": 0, "failed": 0, "metas": 0}
            reloc = task.payload.get("relocate_summary")
            if reloc:
                summary["relocated"] = reloc
            task.patch(summary=summary)
            task.progress(100, f"{DEVICE_DIR} 里没有待同步的新文件")
            task.log("设备共享没有待同步的新文件", action="device_sync_empty")
            return

        metas = self._load_metas(task, client, work_dir)
        task.progress(12, f"发现 {len(novels)} 个文件，{len(metas)} 条手机元数据")

        processed: list[dict] = []
        duplicates: list[str] = []
        failed: list[str] = []
        used_metas: set[str] = set()

        for index, item in enumerate(novels):
            task.checkpoint()
            task.progress(12 + int(76 * index / max(1, len(novels))), f"同步 {item.name}")
            meta_name = self._match_meta(item.name, metas)
            meta = metas.get(meta_name) if meta_name else None
            # 省流量：先只凭文件名 + 库里记录判断是否同一版。命中就不下载整本，
            # 把设备共享这份挪到子目录留档，主目录保持空。
            pre = self._precheck_duplicate(item, client)
            if pre is not None:
                try:
                    dest = self._quarantine_duplicate(client, item)
                    duplicates.append(item.name)
                    if meta_name:
                        used_metas.add(str((meta or {}).get("_json_name") or meta_name))
                    task.log(
                        f"未下载，按书名/作者/大小判为同一版：{item.name}"
                        f"（{item.size}B，库内已有 {pre['path']}）→ {dest}",
                        action="device_precheck_duplicate",
                    )
                    task.patch(duplicates=duplicates, device_metas_used=sorted(used_metas))
                    continue
                except Exception as exc:  # noqa: BLE001
                    task.log(f"判重挪动失败，转为正常同步：{item.name} —— {exc}",
                             action="device_precheck_failed", level="WARNING")
            try:
                entry = self._sync_one(task, client, account_id, item, meta, work_dir, category)
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{item.name}：{exc}")
                task.log(f"同步失败：{item.name} —— {exc}", action="device_sync_failed", level="ERROR")
                continue
            if entry["duplicate"]:
                duplicates.append(entry["name"])
            else:
                processed.append(entry)
            if meta_name:
                used_metas.add(str((meta or {}).get("_json_name") or meta_name))
            task.patch(processed=processed, duplicates=duplicates, failed=failed,
                       device_metas_used=sorted(used_metas))

        moved_metas = self._retire_metas(task, client, work_dir, used_metas)

        summary = {
            "books": len({item["book_id"] for item in processed}),
            "files": len(processed),
            "duplicates": len(duplicates),
            "failed": len(failed),
            "metas": moved_metas,
        }
        reloc = task.payload.get("relocate_summary")
        if reloc:
            summary["relocated"] = reloc
        task.patch(summary=summary, phase="done")
        task.log(json.dumps(summary, ensure_ascii=False), action="device_sync_summary")
        message = f"同步完成：{summary['files']} 个文件 / {summary['books']} 本书"
        if duplicates:
            message += f"，{summary['duplicates']} 个重复已跳过"
        if failed:
            message += f"，{len(failed)} 个失败"
        if reloc:
            message += f"；原有文件归位 {reloc.get('moved', 0)} 个、保留 {reloc.get('kept', 0)} 个"
        task.progress(100, message)

    # ---------- 下载前判重（省流量） ----------
    def _precheck_duplicate(self, item, client) -> dict | None:
        """只读文件名 + 数据库，判断设备共享这份是否与库里已有版本同一版。

        命中条件：文件名能解析出书名；库里有同书；该书另有一个「不在设备共享、
        大小与云端这份完全相同」的 verified 云端副本。命中就不下载整本。
        大小以云端 HEAD 为准（DB 里的 size 可能是旧版本，不能直接信）。
        """
        try:
            ident = parse_filename(item.name, self.ctx.rules)
        except Exception:  # noqa: BLE001
            return None
        if not ident or not ident.title:
            return None
        book = self.ctx.library.find_existing_book(ident.title, ident.author)
        if book is None:
            return None
        source = f"{DEVICE_DIR}/{item.name}"
        for path in self._cloud_paths(book.book_id, exclude=source):
            remote_size = self._remote_size(client, path)
            if remote_size and remote_size == int(item.size or 0):
                return {"path": path, "size": remote_size}
        return None

    def _cloud_paths(self, book_id: str, exclude: str = "") -> list[str]:
        if not book_id:
            return []
        with self.db_session() as s:
            query = (
                s.query(FileLocation.path)
                .join(BookFile, BookFile.file_id == FileLocation.file_id)
                .join(BookContent, BookContent.content_id == BookFile.content_id)
                .filter(
                    BookContent.book_id == book_id,
                    FileLocation.kind == LocationKind.CLOUD,
                    FileLocation.state == "verified",
                )
            )
            if exclude:
                query = query.filter(FileLocation.path != exclude)
            return [row[0] for row in query.all()]

    @staticmethod
    def _remote_size(client, path: str) -> int:
        try:
            info = client.stat(path)
        except Exception:  # noqa: BLE001
            return 0
        if info is None:
            return 0
        if isinstance(info, dict):
            return int(info.get("size") or 0)
        return int(getattr(info, "size", 0) or 0)

    def _quarantine_duplicate(self, client, item, src: str | None = None) -> str:
        """把重复文件挪到 `设备共享/_已判重/`：不删除、不下载，主目录保持空。"""
        folder = QUARANTINE_DIR
        client.mkdirs(folder)
        source = src or f"{DEVICE_DIR}/{item.name}"
        target = f"{folder}/{item.name}"
        if client.exists(target):
            stem, suffix = Path(item.name).stem, Path(item.name).suffix
            target = f"{folder}/{stem}_{int(time.time())}{suffix}"
        if not client.move(source, target, overwrite=False):
            raise ValueError("移动重复文件失败")
        try:
            self._relocate_locations_by_path(source, target)
        except Exception:
            try:
                client.move(target, source, overwrite=False)
            except Exception:  # noqa: BLE001
                pass
            raise
        return target

    # ---------- 单本 ----------
    def _sync_one(self, task, client, account_id: int, item, meta: dict | None,
                  work_dir: Path, category: str = "auto") -> dict:
        remote_src = f"{DEVICE_DIR}/{item.name}"
        # 占位路径：add_file 仅在文件存在时 stat，否则 size=0，随后由 set_file_sha 补齐
        local = work_dir / item.name
        size = int(meta.get("size") or 0) if meta else 0
        meta_chars = int(meta.get("chars") or 0) if meta else 0
        empty_sha = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        # 空体/0 字符/空串哈希的 meta 不可信：回退下载正文，避免把读坏的空本入库
        meta_parsed = bool(
            meta and meta.get("parsed_on_device") and meta.get("sha256")
            and size > 0 and meta_chars > 0 and meta.get("sha256") != empty_sha
        )
        if meta_parsed:
            # 手机端已在本地解析好章节/字数/哈希/开头样本：直接用 JSON，不再下载正文
            parse = self._parse_from_meta(meta)
            sha = str(meta.get("sha256") or "")
            size = int(meta.get("size") or 0)
            task.log("使用手机端元数据解析产物，未下载正文", action="device_meta_parse")
        else:
            task.log(f"下载 {item.name}（{item.size} 字节）", action="device_download")
            client.download(remote_src, local)
            parse = parse_novel(local, self.ctx.rules.chapter_title_patterns())
            if not parse.ok and not (parse.chars or parse.chapter_count):
                raise ValueError(parse.error or "解析失败：读不出正文")
            sha = sha256_file(local)
            size = local.stat().st_size

        ident = identify(item.name, parse, self.ctx.rules, parse.fmt or "txt")
        self._apply_meta(ident, meta)

        if not ident.title:
            ident.title = f"未识别_{Path(item.name).stem[:40]}"
            ident.needs_confirm = True
            ident.reasons.append("书名没解析出来，请手动改")

        fmt = (parse.fmt or "txt").lower()
        final_name = build_name(
            ident.title, ident.author, ident.version_tags, ContentKind.MAIN, fmt,
            extra_suffix="番外" if getattr(ident, "pure_extra", False) else "",
        )
        completion = ident.completion
        target_category = self._target_category(category, completion)
        final_completion = self._completion_for_category(target_category) or completion

        book = self.ctx.library.find_existing_book(ident.title, ident.author)
        duplicate = False
        duplicate_file_id = ""
        compare_note = ""
        is_current = True
        if book is not None:
            content_id = self.ctx.library.ensure_content(book.book_id, ContentKind.MAIN, "", 0)
            existing = self.ctx.library.find_file(content_id, fmt, sha)
            if existing and (existing.get("sha256") or "") == sha:
                duplicate = True
                duplicate_file_id = existing.get("file_id", "")
            elif existing:
                report = compare_files(
                    {"format": fmt, "size": size, "sha256": sha, "chars": parse.chars,
                     "chapter_count": parse.chapter_count, "first_chapter": parse.first_chapter,
                     "last_chapter": parse.last_chapter},
                    existing,
                )
                compare_note = report.as_text()
                is_current = False
                ident.needs_confirm = True
                self.ctx.library.flag_confirm(
                    book.book_id, f"手机端又传了一份同书文件，待你定留哪版：{report.summary}"
                )
        else:
            content_id = ""

        # 源文件按用户选择归位：auto=按完结状态，其余=指定分类，设备共享=原地不动
        final_remote = remote_src
        if target_category != DEVICE_CATEGORY:
            folder = f"{ROOT_DIR}/{target_category}/{cloud_letter(ident.title)}"
            final_remote = f"{folder}/{final_name}"
            if client.exists(final_remote):
                stem, suffix = Path(final_name).stem, Path(final_name).suffix
                final_remote = f"{folder}/{stem}_{sha[:6]}{suffix}"
            client.mkdirs(folder)
            if not client.move(remote_src, final_remote, overwrite=False):
                raise ValueError(f"云端移动失败：{remote_src} → {final_remote}")
        elif completion != Completion.FINISHED:
            ident.needs_confirm = True
            ident.reasons.append("完结状态不是「已完结」，按你的选择留在设备共享")

        if duplicate:
            other = self._cloud_paths(book.book_id, exclude=remote_src) if book is not None else []
            if other:
                # 库里已有完全相同的一份，且那份不在设备共享 —— 这份是冗余，
                # 挪到 _已判重 留档，不删除、不再占主目录。
                # 源文件此前可能已按分类移动过，重复判定用的是移动后的位置。
                dest = self._quarantine_duplicate(
                    client, item, src=None if final_remote == remote_src else final_remote
                )
                task.log(
                    f"重复文件未下载/未入库，挪到待清理区：{item.name} → {dest}",
                    action="device_duplicate_quarantined",
                )
            elif target_category != DEVICE_CATEGORY and book is not None:
                if book.completion != final_completion:
                    self.ctx.library.set_completion(book.book_id, final_completion)
                self._relocate_locations(duplicate_file_id, remote_src, final_remote)
                task.log(
                    f"重复文件已按选择归位：{item.name} → {final_remote}",
                    action="device_duplicate_relocated",
                )
            else:
                task.log(f"重复文件已跳过（源文件留在原处）：{item.name}", action="device_duplicate")
            return {"book_id": book.book_id, "name": final_remote, "duplicate": True}

        if book is None:
            book_id = self.ctx.library.create_book(
                ident.title, ident.author, ident.summary, final_completion,
                ident.title_source or "手机元数据", ident.author_source or "手机元数据",
                ident.needs_confirm, "；".join(ident.reasons), ident.candidates,
                update_seq=ident.update_seq, update_source=ident.completion_source or "手机元数据",
            )
            content_id = self.ctx.library.ensure_content(book_id, ContentKind.MAIN, ident.volume_label, 0)
        else:
            book_id = book.book_id
            self.ctx.library.add_candidates(book_id, ident.candidates)
            if target_category != DEVICE_CATEGORY and book.completion != final_completion:
                self.ctx.library.set_completion(book_id, final_completion)

        file_id = self.ctx.library.add_file(
            content_id, parse, ident, local, Path(final_remote).name,
            original_name=item.name, source_ref=meta.get("uuid", "") if meta else "",
            is_current=is_current, compare_note=compare_note,
        )
        self.ctx.library.set_file_sha(file_id, sha, size)
        self.ctx.library.add_location(
            file_id, LocationKind.CLOUD, final_remote, state="verified",
            size=size, sha256=sha, account_id=account_id,
            note="手机上传·设备共享同步",
        )
        # 与主入库对齐：从正文开头 + 文件名兜底抽标签；简介仅在手机元数据没给时后补。
        try:
            self.ctx.library.apply_tags(book_id, parse.head_sample, item.name)
        except Exception as exc:  # noqa: BLE001
            task.log(f"标签识别跳过：{exc}", action="tag_skip", level="WARNING")
        task.log(f"入库：{ident.title} - {ident.author or '未知'} → {final_remote}", action="device_store")
        return {"book_id": book_id, "name": final_remote, "duplicate": False}

    # ---------- 归位分类 ----------
    @staticmethod
    def _target_category(category: str, completion: str) -> str:
        if category == DEVICE_CATEGORY:
            return DEVICE_CATEGORY
        if category == "auto":
            if completion == Completion.FINISHED:
                return Completion.FINISHED
            if completion == Completion.UNFINISHED:
                return Completion.UNFINISHED
            return CATEGORY_UNKNOWN
        return category

    @staticmethod
    def _completion_for_category(category: str) -> str:
        if category == Completion.FINISHED:
            return Completion.FINISHED
        if category == Completion.UNFINISHED:
            return Completion.UNFINISHED
        if category == CATEGORY_UNKNOWN:
            return Completion.UNKNOWN
        return ""

    def _relocate_locations(self, file_id: str, old_path: str, new_path: str) -> None:
        """重复文件被归位后，把书库里指向旧路径的云端位置改到新路径。"""
        if not file_id:
            return
        with self.db_session() as s:
            s.query(FileLocation).filter(
                FileLocation.file_id == file_id,
                FileLocation.kind == LocationKind.CLOUD,
                FileLocation.path == old_path,
            ).update({"path": new_path, "state": "verified"}, synchronize_session=False)

    def _relocate_locations_by_path(self, old_path: str, new_path: str) -> None:
        """按路径更新所有引用（同一路径可能被重复登记过多次）。"""
        with self.ctx.db.session() as s:
            s.query(FileLocation).filter(
                FileLocation.kind == LocationKind.CLOUD,
                FileLocation.path == old_path,
            ).update({"path": new_path, "state": "verified"}, synchronize_session=False)

    def db_session(self):
        return self.ctx.db.session()

    # ---------- 元数据 ----------
    def _load_metas(self, task, client, work_dir: Path) -> dict[str, dict]:
        metas: dict[str, dict] = {}
        try:
            items = client.list_dir(QUEUE_DIR)
        except (WebDAVError, S3Error):
            return metas
        meta_dir = work_dir / "_meta"
        meta_dir.mkdir(parents=True, exist_ok=True)
        for item in items:
            if item.is_dir or not item.name.lower().endswith(".json"):
                continue
            local = meta_dir / item.name
            try:
                client.download(f"{QUEUE_DIR}/{item.name}", local)
                data = json.loads(local.read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001
                task.log(f"元数据读不了，忽略：{item.name}（{exc}）", action="device_meta_bad", level="WARNING")
                continue
            key = self._meta_key(data, item.name)
            if key:
                data["_json_name"] = item.name
                metas[key] = data
        return metas

    @staticmethod
    def _meta_key(data: dict, fallback: str) -> str:
        for field in ("webdav_path", "origin_name"):
            value = str(data.get(field) or "")
            if not value:
                continue
            name = unquote(PurePosixPath(value).name)
            if name:
                return name
        return f"__json__{fallback}"

    def _match_meta(self, name: str, metas: dict[str, dict]) -> str:
        if name in metas:
            return name
        stem = Path(name).stem
        for key, data in metas.items():
            if Path(key).stem == stem:
                return key
            if str(data.get("origin_name") or "") == name:
                return key
        return ""

    def _apply_meta(self, ident, meta: dict | None) -> None:
        if not meta:
            return
        if meta.get("title"):
            ident.title = str(meta["title"])[:120]
            ident.title_source = "手机元数据"
        if meta.get("author"):
            ident.author = str(meta["author"])[:60]
            ident.author_source = "手机元数据"
        summary = str(meta.get("summary") or "").strip()
        if summary:
            ident.summary = summary[:2000]
            ident.candidates.append(
                {"field": "summary", "value": ident.summary,
                 "source_kind": "手机元数据", "confidence": 0.9}
            )
        tags = [str(t) for t in (meta.get("version_tags") or []) if str(t).strip()]
        if tags:
            ident.version_tags = tags[:5]
        completion = str(meta.get("completion") or "")
        if completion == Completion.FINISHED:
            ident.status_tags = ["已完结"]
        elif completion == Completion.UNFINISHED:
            ident.status_tags = ["连载中"]
        ident.completion_source = "手机元数据"
        seq = meta.get("update_seq")
        try:
            seq = int(seq or 0)
        except (TypeError, ValueError):
            seq = 0
        if seq:
            ident.update_seq = seq
        if meta.get("needs_confirm"):
            ident.needs_confirm = True
            ident.reasons.append("手机端标记为待确认")

    @staticmethod
    def _parse_from_meta(meta: dict) -> ParseResult:
        """手机端已在本地解析好的产物 → 桌面 ParseResult（不下载正文）。"""
        p = ParseResult(fmt="txt")
        p.ok = True
        p.encoding = "utf-8"
        p.chars = int(meta.get("chars") or 0)
        p.chars_no_space = int(meta.get("chars_no_space") or 0)
        p.chinese_chars = int(meta.get("chinese_chars") or 0)
        p.chapter_count = int(meta.get("chapter_count") or 0)
        p.first_chapter = str(meta.get("first_chapter") or "")[:120]
        p.last_chapter = str(meta.get("last_chapter") or "")[:120]
        p.head_sample = str(meta.get("head_sample") or "")
        p.chapter_titles = [t for t in (p.first_chapter, p.last_chapter) if t]
        p.has_extra = bool(_EXTRA_RE.search(p.first_chapter) or _EXTRA_RE.search(p.last_chapter))
        return p

    # ---------- 元数据收尾 ----------
    def _retire_metas(self, task, client, work_dir: Path, used: set[str]) -> int:
        if not used:
            return 0
        try:
            client.mkdirs(QUEUE_DONE_DIR)
        except (WebDAVError, S3Error) as exc:
            task.log(f"建目录失败：{QUEUE_DONE_DIR}（{exc}）", action="device_meta_dir_failed", level="WARNING")
            return 0
        moved = 0
        try:
            items = client.list_dir(QUEUE_DIR)
        except (WebDAVError, S3Error):
            return 0
        for item in items:
            if item.is_dir or not item.name.lower().endswith(".json"):
                continue
            if item.name not in used and f"__json__{item.name}" not in used:
                continue
            try:
                src = f"{QUEUE_DIR}/{item.name}"
                dst = f"{QUEUE_DONE_DIR}/{item.name}"
                if client.exists(dst):
                    dst = f"{QUEUE_DONE_DIR}/{Path(item.name).stem}_{task.task_id[:6]}{Path(item.name).suffix}"
                client.move(src, dst, overwrite=False)
                moved += 1
            except (WebDAVError, S3Error) as exc:
                task.log(f"元数据收尾失败：{item.name}（{exc}）", action="device_meta_retire_failed", level="WARNING")
        if moved:
            task.log(f"{moved} 条元数据移到 {QUEUE_DONE_DIR}", action="device_meta_retired")
        return moved
