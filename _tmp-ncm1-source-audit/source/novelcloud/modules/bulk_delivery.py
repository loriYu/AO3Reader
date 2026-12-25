"""整库大批量投递：把书库整理成 A-Z 目录树，交给 Cloudreve 客户端自己排队上传。

为什么需要它（上次 2 万本就是这么传的）：
    应用逐本上传时，每个文件都要建目录、PROPFIND 查同名、回读校验，2 万本光网络往返
    就要十几个小时，而且任务队列只有几条线程。换成「整棵目录树一次性扔给客户端」后，
    应用只做两件事：①本地用硬链接拼出 小说书库/已完结|未完结|完结未知/A-Z 目录树；
    ②robocopy 多线程复制进 Cloudreve 挂载盘。上传速度完全交给客户端自己的队列
    （实测 24–50 本/分钟），应用不参与、不占任务线程。

传完之后再调 `reconcile()`：用 WebDAV 只读 PROPFIND 扫 3×27 个目录的元数据，
把对得上大小的文件登记为「云端已校验」，避免应用以为没传过又重传一遍。
（不要用挂载盘遍历做核对：那会触发客户端按需下载，抢占上传带宽。）
"""
from __future__ import annotations

import csv
import os
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import and_, text

from ..constants import Completion, LocationKind
from ..db.models import BookFile, FileLocation
from ..core.util import force_unlink
from .naming import strip_version_tags
from .upload import ROOT_DIR, UNKNOWN_DIR, UploadPipeline, archive_cloud_copy, cloud_letter

CATEGORY_LABELS = {
    Completion.FINISHED: "已完结",
    Completion.UNFINISHED: "未完结",
    Completion.UNKNOWN: UNKNOWN_DIR,
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def safe_name(name: str, fallback: str = "未命名.txt") -> str:
    text = "".join(ch for ch in (name or "") if ch not in '<>:"/\\|?*').strip()
    return text or fallback


def unique_target(directory: Path, filename: str) -> Path:
    target = directory / safe_name(filename)
    if not target.exists():
        return target
    stem, suffix = target.stem, target.suffix
    index = 1
    while True:
        candidate = directory / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate
        index += 1


class BulkDelivery:
    """整库投递 / 云端回填。"""

    def __init__(self, ctx):
        self.ctx = ctx

    # ---------- 计划 ----------
    def rows(self, categories: list[str] | None = None) -> list[dict]:
        """待传文件清单（只挑还没有 verified 云端副本的当前版）。

        ``cloud_pending`` 不再排除：它只表示「版本更新时选了云端延后」，
        工程里没有任何代码会在投递后写这个状态，真实客户端队列不存在。
        以前把它当队列排除，导致 419 本永远投不出去。
        """
        rows, _stats = self.rows_with_stats(categories)
        return rows

    def rows_with_stats(self, categories: list[str] | None = None):
        """同 rows()，另外回一份「被跳过了多少」的账，给界面解释数字差用。"""
        pending = self.ctx.upload.pending_files()
        undecided = self._undecided_files()
        gone = self._unavailable_files()
        stats = {"pending": len(pending), "undecided": 0, "gone": 0}
        rows = []
        for row in pending:
            fid = row.get("file_id")
            if undecided and fid in undecided:
                stats["undecided"] += 1
                continue
            if gone and fid in gone:
                stats["gone"] += 1
                continue
            rows.append(row)
        if categories:
            wanted = set(categories)
            rows = [r for r in rows if self._category_of(r.get("completion")) in wanted]
        return rows, stats

    def _undecided_files(self) -> set[str]:
        """还在「待整理」里没定版的书（查重疑似同一本、版本差异待确认等）。

        这类书连留哪一本都没定，先传上云只会在云端多出一份以后要手工删的副本，
        所以整库投递跳过它们；等确认完再投一次就行。
        """
        with self.ctx.db.session() as s:
            result = s.execute(text("""
                SELECT f.file_id FROM book_files f
                JOIN book_contents c ON c.content_id = f.content_id
                JOIN books b ON b.book_id = c.book_id
                WHERE b.needs_confirm = 1 AND b.deleted_at IS NULL
            """)).all()
        return {r[0] for r in result}

    def _in_client_queue(self) -> set[str]:
        with self.ctx.db.session() as s:
            result = s.execute(
                text("SELECT file_id FROM file_locations "
                     "WHERE kind='local' AND state='cloud_pending'")
            ).all()
        return {r[0] for r in result}

    def _unavailable_files(self) -> set[str]:
        """本地正文已经不在盘上的文件（归档后删本地 / 回收站 / 清理）。

        本地记录是 archived_deleted，但云端没有同名副本，pending_files() 会把它当
        「还没传」列出来；投递时源文件打不开，只能生成一条 missing，白占清单。
        """
        with self.ctx.db.session() as s:
            result = s.execute(text("""
                SELECT l.file_id FROM file_locations l
                WHERE l.kind='local'
                  AND l.state IN ('archived_deleted','trashed','cleaned')
                  AND NOT EXISTS (
                      SELECT 1 FROM file_locations o
                      WHERE o.file_id = l.file_id AND o.kind='local'
                        AND o.state IN ('pending','verified','cloud_pending')
                  )
            """)).all()
        return {r[0] for r in result}

    def client_queue_files(self, limit: int = 30) -> list[dict]:
        """正躺在客户端队列里的文件（最近进队列的在前），用于投递前核对。"""
        with self.ctx.db.session() as s:
            rows = s.execute(text("""
                SELECT b.title, b.author, l.path
                FROM file_locations l
                JOIN book_files f ON f.file_id = l.file_id
                JOIN book_contents c ON c.content_id = f.content_id
                JOIN books b ON b.book_id = c.book_id
                WHERE l.kind='local' AND l.state='cloud_pending'
                ORDER BY l.location_id DESC LIMIT :limit
            """), {"limit": limit}).all()
        return [{"title": r[0], "author": r[1], "path": r[2]} for r in rows]

    @staticmethod
    def _category_of(completion: str | None) -> str:
        if completion == Completion.FINISHED:
            return Completion.FINISHED
        if completion == Completion.UNFINISHED:
            return Completion.UNFINISHED
        return Completion.UNKNOWN

    def plan(self, categories: list[str] | None = None) -> dict:
        rows, stats = self.rows_with_stats(categories)
        total_bytes = sum(int(r.get("size") or 0) for r in rows)
        per: dict[str, int] = {}
        for row in rows:
            key = self._category_of(row.get("completion"))
            per[key] = per.get(key, 0) + 1
        return {
            "count": len(rows),
            "bytes": total_bytes,
            "per_category": per,
            "rows": rows,
            "skipped_gone": stats["gone"],
            "skipped_undecided": stats["undecided"],
            "pending_total": stats["pending"],
        }

    # ---------- 第一步：硬链接目录树 ----------
    def build_tree(self, root: Path, categories: list[str] | None = None,
                   rows: list[dict] | None = None, progress=None) -> dict:
        """把待传文件按云端目录结构做硬链接；返回清单与统计。"""
        rows = rows if rows is not None else self.rows(categories)
        root = Path(root)
        tree = root / ROOT_DIR
        root.mkdir(parents=True, exist_ok=True)
        manifest = root / "上传清单.csv"
        linked = copied = missing = 0
        linked_bytes = 0
        entries: list[dict] = []
        conflicts: list[tuple[str, str, str]] = []

        # 云端已有的「相对路径 → file_id」：两本书撞同一个路径时，后投的那本改用
        # 「同名」另存。注意：同一个 book_id 的旧版本（换成稳定名后路径相同）
        # 不算冲突——那本来就是同一本书，直接覆盖，旧路径回填时挪 _旧版。
        owners: dict[str, tuple[str, str]] = {}
        cloud_paths: dict[str, list[str]] = {}
        with self.ctx.db.session() as s:
            for path, fid, book_id in s.execute(text("""
                    SELECT l.path, l.file_id, c.book_id FROM file_locations l
                    JOIN book_files f ON f.file_id = l.file_id
                    JOIN book_contents c ON c.content_id = f.content_id
                    WHERE l.kind='cloud'""")):
                if path:
                    key = str(path).replace('\\', '/').strip('/')
                    owners.setdefault(key, (fid or "", str(book_id or "")))
            for book_id, path in s.execute(text("""
                    SELECT c.book_id, l.path FROM file_locations l
                    JOIN book_files f ON f.file_id = l.file_id
                    JOIN book_contents c ON c.content_id = f.content_id
                    WHERE l.kind='cloud' AND l.state IN ('verified','stale')
                      AND l.path IS NOT NULL
                    """)):
                if book_id and path:
                    cloud_paths.setdefault(str(book_id), []).append(str(path))

        # 源文件大批取不到时直接中止：一次产出「全 missing」的清单等于白投一轮，
        # 而且看起来像正常完成（12-05 00:41 那次就是这样，6553 条全 missing）。
        # 阈值放 50%：归档/在途的零散缺失不该拦住整批。
        present = sum(1 for r in rows
                      if Path(str(r.get("local_path") or r.get("path") or "")).is_file())
        if rows and present / len(rows) < 0.5:
            raise RuntimeError(
                f"待传 {len(rows)} 本里只有 {present} 本源文件能打开，"
                f"缺失超过一半，已中止生成目录树。先查本地路径/归档状态再投。"
            )

        # 重新生成前先清掉本次要重建的分类目录：否则第二次生成会因为同名文件存在
        # 而全部变成「书名 (1).txt」，等于把整棵树又复制一份。目录里只有硬链接，
        # 删掉不影响书库原文。
        rebuild_dirs = sorted({
            CATEGORY_LABELS[self._category_of(r.get("completion"))] for r in rows
        })
        for name in rebuild_dirs:
            stale = tree / name
            if stale.is_dir():
                shutil.rmtree(stale, ignore_errors=True)

        with manifest.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["book_id", "file_id", "书名", "作者", "完结状态",
                             "分类目录", "字母", "云端相对路径", "本地源路径",
                             "大小", "格式", "处理结果", "旧版路径"])
            for index, row in enumerate(rows, 1):
                src = Path(str(row.get("local_path") or row.get("path") or ""))
                title = (row.get("title") or "").strip()
                name = (row.get("name") or src.name or "").strip()
                if not name:
                    name = f"{title or '未命名'}.{row.get('format') or 'txt'}"
                # 云端用稳定名：去掉「更N」「完结」这类版本标记，一本书在云端只占一个
                # 路径，更新时同路径覆盖；番外/精校版等标签保留，不会被并掉。
                name = strip_version_tags(name) or name
                book_id = str(row.get("book_id") or "")
                olds: list[str] = []
                category = CATEGORY_LABELS[self._category_of(row.get("completion"))]
                letter = cloud_letter(title or name)
                result = "missing"
                target = None
                size = int(row.get("size") or 0)
                if src.is_file():
                    directory = tree / category / letter
                    directory.mkdir(parents=True, exist_ok=True)
                    target = unique_target(directory, name)
                    rel = f"{ROOT_DIR}/{category}/{letter}/{target.name}"
                    owner = owners.get(rel)
                    if owner and owner[0] != (row.get("file_id") or "") and owner[1] != book_id:
                        # 真冲突（不同 book 撞同一云端路径）：不猜、不自动加后缀。
                        # 加 -2 会往云端塞一份重复；这里跳过并记入待确认，等人工合并。
                        result = "conflict"
                        conflicts.append((book_id, title, rel))
                        if progress is not None:
                            progress(index, len(rows), f"云端路径冲突，跳过待确认：{rel}")
                        target = None
                    else:
                        owners.setdefault(rel, (row.get("file_id") or "", book_id))
                        olds = sorted({
                            p for p in cloud_paths.get(book_id, [])
                            if p != rel and strip_version_tags(Path(p).name) == target.name
                        })
                        try:
                            os.link(src, target)
                            result = "hardlink"
                            linked += 1
                            linked_bytes += target.stat().st_size
                        except OSError:
                            try:
                                shutil.copy2(src, target)
                                result = "copy"
                                copied += 1
                            except OSError as exc:  # noqa: BLE001
                                result = f"copy_failed:{exc}"
                        size = target.stat().st_size if target and target.is_file() else size
                else:
                    missing += 1
                    rel = f"{ROOT_DIR}/{category}/{letter}/{name}"
                writer.writerow([
                    row.get("book_id") or "", row.get("file_id") or "", title,
                    row.get("author") or "", row.get("completion") or "未知",
                    category, letter, rel, str(src), size, row.get("format") or "", result,
                    " | ".join(olds),
                ])
                entries.append({
                    "book_id": row.get("book_id") or "",
                    "file_id": row.get("file_id") or "",
                    "title": title,
                    "category": category,
                    "letter": letter,
                    "cloud_rel": rel,
                    "source": str(src),
                    "size": size,
                    "result": result,
                    "old_paths": olds,
                })
                if progress is not None and (index % 500 == 0 or index == len(rows)):
                    progress(index, len(rows), f"硬链接 {linked}、复制 {copied}、缺失 {missing}")

        (root / "上传说明.txt").write_text(
            "1. 打开小蓝云盘（Cloudreve）客户端并登录。\n"
            "2. 把本目录的「小说书库」整棵目录复制进客户端的挂载目录，或直接让本软件投递。\n"
            "3. 目录已是 小说书库/已完结|未完结|完结未知/A-Z 结构，不需要再改名。\n"
            "4. 上传清单.csv 记录每个文件对应的云端路径，用于上传完成后回填核对。\n"
            "5. 本目录用 NTFS 硬链接，不额外占用一份正文空间；不要删除源书库。\n",
            encoding="utf-8",
        )
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if conflicts:
            # 冲突不投，但要让人看见：挂到「待确认」，写明撞的是哪个云端路径。
            with self.ctx.db.session() as s:
                for book_id, title, rel in conflicts:
                    if not book_id:
                        continue
                    s.execute(text("""
                        UPDATE books SET needs_confirm = 1,
                            confirm_reason = substr(
                                COALESCE(confirm_reason, '') || :reason, 1, 255)
                        WHERE book_id = :book_id
                    """), {"book_id": book_id, "reason": f"云端路径冲突：{rel}；"})
        with (root / "投递日志.txt").open("a", encoding="utf-8") as log:
            log.write(f"[{stamp}] 生成目录树：{len(entries)} 条，硬链接 {linked}，"
                      f"复制 {copied}，缺失 {missing}，路径冲突跳过 {len(conflicts)}\n")
            for book_id, title, rel in conflicts:
                log.write(f"[{stamp}] 路径冲突《{title}》→ {rel}：云端已被另一本书占用，"
                          f"已跳过并记入待确认\n")
        return {
            "count": len(entries), "linked": linked, "copied": copied,
            "missing": missing, "conflict": len(conflicts), "bytes": linked_bytes,
            "tree": str(tree), "manifest": str(manifest), "entries": entries,
        }

    # ---------- 第二步：复制进挂载盘 ----------
    def _prune_existing(self, tree: Path, dest_root: Path) -> int:
        """剔掉「挂载盘里已经有同名同大小文件」的条目，返回剔掉的数量。

        这些文件多半是上一轮已经投过、云端确实有、只是台账没回填（回填只认
        当前这份清单）。再复制一遍，客户端会对同一路径重复建上传会话，
        直接失败：API error (code 40004): Object existed。
        这里只删 UploadReady 里的硬链接/副本，书库原文不动；剔掉的条目
        交给第三步「扫描云端并回填」去认领。
        """
        removed = 0
        for path in list(tree.rglob("*")):
            if not path.is_file():
                continue
            target = dest_root / path.relative_to(tree)
            try:
                if target.is_file() and target.stat().st_size == path.stat().st_size:
                    force_unlink(path)
                    removed += 1
            except OSError:
                continue
        return removed

    def prune_uploaded(self, root: Path, matched: list[dict]) -> int:
        """回填通过后，清掉中转树里已云端校验通过的本地硬链接/副本。

        中转树（``root/小说书库``）只是投递用的暂存副本：优先建 NTFS 硬链接，
        硬链接失败才退化成复制。云端 verified 之后这份本地暂存就没用了；不主动
        清，每轮投递都会在 UploadReady 堆一层残留（硬链接源正本归档删除后，
        退化复制的部分会变成独立占用）。

        只动中转树内的暂存条目：书库正本、归档包、客户端挂载盘一律不碰。
        云端 0 字节空壳和空大小条目跳过，留给补传，不误删待传副本。
        """
        tree = Path(root) / ROOT_DIR
        removed = 0
        for entry in matched:
            rel = str(entry.get("云端相对路径") or "")
            size = int(entry.get("大小") or 0)
            if not rel or size <= 0:
                continue
            # rel 相对暂存根 root（已带 ROOT_DIR 前缀），不要再拼 tree
            target = Path(root) / rel
            try:
                if target.is_file():
                    force_unlink(target)
                    removed += 1
            except OSError:
                continue
        # 删掉文件后顺手回收变空的分类 / 字母目录，避免空壳目录残留
        if tree.is_dir():
            for dirpath in sorted(tree.rglob("*"), reverse=True):
                try:
                    if dirpath.is_dir() and not any(dirpath.iterdir()):
                        dirpath.rmdir()
                except OSError:
                    continue
        return removed

    def deliver(self, root: Path, mount_root: Path, categories: list[str] | None = None,
                progress=None, auto_reconcile: bool = True) -> dict:
        """robocopy 多线程把目录树复制进 Cloudreve 挂载盘，交给客户端排队上传。

        ``auto_reconcile=True`` 时，投递完自动跑回填（带重试）：客户端上传有延迟，
        一次性扫往往命中很少，扫完就走等于把人晾在「云端有文件、库里没台账」的半路上
        （12-05 那 6556 个就是这一步没跑完）。
        """
        root = Path(root)
        tree = root / ROOT_DIR
        if not tree.is_dir():
            raise FileNotFoundError(f"还没有生成目录树：{tree}，请先「生成目录树」")
        mount_root = Path(mount_root)
        if not mount_root.is_dir():
            raise FileNotFoundError(
                f"Cloudreve 挂载目录不存在：{mount_root}。请先在小蓝云盘客户端里登录并挂载。"
            )
        dest_root = mount_root / ROOT_DIR
        dest_root.mkdir(parents=True, exist_ok=True)
        labels = [CATEGORY_LABELS[self._category_of(c)] for c in (categories or [])]
        targets = [d for d in labels if (tree / d).is_dir()] or [d.name for d in tree.iterdir() if d.is_dir()]

        # 复制前先跟挂载盘对一遍：已经在那边（同名同大小）的从目录树里剔掉。
        # 否则客户端会对同一路径重复建上传会话，直接报 40004 Object existed 一片红。
        skipped_existing = self._prune_existing(tree, dest_root)
        if skipped_existing:
            with (root / "投递日志.txt").open("a", encoding="utf-8") as log:
                log.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 复制前跳过 "
                          f"{skipped_existing} 个已在挂载盘的文件（队列里/已上传）\n")

        results = []
        started = datetime.now()
        for name in targets:
            src = tree / name
            dst = dest_root / name
            if progress is not None:
                progress(f"正在投递「{name}」…")
            cmd = [
                "robocopy", str(src), str(dst), "/E", "/MT:8", "/R:1", "/W:1",
                "/NP", "/NFL", "/NDL", "/NJH", "/NJS",
            ]
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  creationflags=creationflags)
            code = proc.returncode
            ok = code <= 7  # robocopy：0-7 都是正常
            results.append({"category": name, "code": code, "ok": ok})
            with (root / "投递日志.txt").open("a", encoding="utf-8") as log:
                log.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] robocopy {name} 返回 {code}"
                          f"{'' if ok else '（失败）'}：{proc.stdout[-2000:]}{proc.stderr[-2000:]}\n")
        elapsed = (datetime.now() - started).total_seconds()
        summary = {"results": results, "elapsed": round(elapsed, 1),
                   "skipped_existing": skipped_existing,
                   "ok": all(r["ok"] for r in results)}
        if auto_reconcile and summary["ok"]:
            summary["reconcile"] = self.reconcile_with_retry(root, progress=progress)
        return summary

    def reconcile_with_retry(self, root: Path, account_id: int | None = None,
                             attempts: int = 3, interval: int = 30,
                             progress=None) -> dict:
        """回填带重试：客户端还在排队上传时，云端目录里暂时看不到文件。

        每轮记一次命中数，连续两轮不再增长就停（通常第 2 轮就补齐）。
        """
        best = None
        history = []
        for index in range(1, attempts + 1):
            if index > 1:
                time.sleep(interval)
            try:
                result = self.reconcile(root, account_id=account_id, progress=progress)
            except Exception as exc:  # noqa: BLE001 - 回填失败要把话说清楚，别静默
                history.append({"round": index, "error": str(exc)})
                with (Path(root) / "投递日志.txt").open("a", encoding="utf-8") as log:
                    log.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 回填第 {index} 轮失败：{exc}\n")
                continue
            history.append({"round": index, "matched": result["matched"],
                            "applied": result["applied"],
                            "skipped_dirs": result.get("skipped_dirs", 0)})
            if best is None or result["matched"] > best["matched"]:
                best = result
            elif index > 1 and result["matched"] == best["matched"]:
                break
        if best is None:
            return {"ok": False, "history": history}
        return {"ok": best["matched"] >= best["manifest"] * 0.95,
                "manifest": best["manifest"], "matched": best["matched"],
                "applied": best["applied"], "pruned": best.get("pruned", 0),
                "history": history}

    # ---------- 第三步：WEBDAV 只读回填 ----------
    def reconcile(self, root: Path, account_id: int | None = None, progress=None) -> dict:
        """扫云端 A-Z 目录元数据，把大小对得上的文件登记成「云端已校验」。"""
        root = Path(root)
        manifest = root / "上传清单.csv"
        if not manifest.is_file():
            raise FileNotFoundError(f"找不到投递清单：{manifest}")
        entries = []
        with manifest.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if (row.get("处理结果") or "") in ("hardlink", "copy"):
                    entries.append(row)
        account_id = account_id or self.ctx.upload._primary_id()
        if not account_id:
            raise RuntimeError("还没有可用的主网盘账户")
        client = self.ctx.accounts.client(account_id)

        # 需要扫的目录：清单里出现过的 (分类/字母)
        dirs = sorted({str(Path(e["云端相对路径"]).parent).replace("\\", "/") for e in entries})
        remote: dict[str, int] = {}
        skipped: list[str] = []
        with (root / "投递日志.txt").open("a", encoding="utf-8") as log:
            log.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 开始回填：清单 {len(entries)} 条，"
                      f"待扫目录 {len(dirs)} 个\n")
        for index, directory in enumerate(dirs, 1):
            if progress is not None:
                progress(index, len(dirs), f"扫描云端目录 {directory}")
            try:
                for item in client.list_dir(directory):
                    if item.name:
                        remote[f"{directory}/{item.name}"] = int(item.size or 0)
            except Exception as exc:  # noqa: BLE001 - 单个目录失败不阻断整批，但要记账
                skipped.append(str(directory))
                with (root / "投递日志.txt").open("a", encoding="utf-8") as log:
                    log.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 目录扫描失败，"
                              f"该目录全部记为未回填：{directory}：{exc}\n")
                continue

        matched = [e for e in entries if remote.get(e["云端相对路径"]) == int(e["大小"] or -1)]
        zero_byte: list[dict] = []
        # Cloudreve 的 PROPFIND 目录列表有时只回一部分（实测 987 条只列出 30 条），
        # 但逐文件 stat 是准的。列表漏掉的再逐个核对，宁慢也不要把已上传的当没传。
        failed: list[str] = []
        if len(matched) < len(entries):
            missing = [e for e in entries if remote.get(e["云端相对路径"]) != int(e["大小"] or -1)]
            concurrency = int(self.ctx.config.get("reconcile_concurrency", 4))
            local = threading.local()

            def _client():
                # 每线程独立 client / Session，避免跨线程共享连接
                if not hasattr(local, "c"):
                    local.c = self.ctx.accounts.client(account_id)
                return local.c

            def _stat(entry):
                path = entry["云端相对路径"]
                c = _client()
                try:
                    item = c.stat(path)
                except Exception as exc:  # noqa: BLE001 - 单个文件查不到就继续
                    failed.append(f"{path}：{type(exc).__name__}")
                    return path, None
                if item is None or item.is_dir:
                    return path, None
                return path, int(item.size or 0)

            done = 0
            lock = threading.Lock()
            with ThreadPoolExecutor(max_workers=max(1, concurrency)) as ex:
                futs = {ex.submit(_stat, e): e for e in missing}
                for f in as_completed(futs):
                    path, size = f.result()
                    if size is not None:
                        # 记真实大小（含 0 字节占位），下面才能把「客户端没传上去」认出来
                        remote[path] = size
                    with lock:
                        done += 1
                        if progress is not None:
                            progress(done, len(missing), f"逐个核对云端文件 {done}/{len(missing)}")
            matched = [e for e in entries if remote.get(e["云端相对路径"]) == int(e["大小"] or -1)]
            # 云端有文件但 0 字节：官方客户端建了占位却没把内容写上去，
            # 这不是「还没传完」，光等回填永远等不到，要单独报出去按归档重传。
            zero_byte = [e for e in entries
                         if remote.get(e["云端相对路径"]) == 0 and int(e["大小"] or 0) > 0]
        applied, removed = self._apply(matched, account_id, client=client)
        archived = self._archive_manifest_old(matched, client) if client is not None else 0
        # 云端已校验通过的中转暂存副本就地清掉，不留每轮堆积的残留
        pruned = self.prune_uploaded(root, matched)
        ratio = (len(matched) / len(entries)) if entries else 1.0
        with (root / "投递日志.txt").open("a", encoding="utf-8") as log:
            log.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 回填：清单 {len(entries)} 条，"
                      f"云端命中 {len(matched)} 条（{ratio:.1%}），登记 {applied} 条，"
                      f"旧版移入 _旧版 {removed + archived} 个，"
                      f"清理中转暂存 {pruned} 个，跳过目录 {len(skipped)} 个\n")
            if entries and ratio < 0.95:
                log.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 警告：回填命中率 {ratio:.1%} "
                          f"不足 95%，说明客户端还没传完，过一会儿要再回填一次\n")
            if zero_byte:
                log.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 警告：{len(zero_byte)} 个文件"
                          f"云端是 0 字节（客户端只建了空文件），等回填不会自己好，"
                          f"要用「同步体检 → 修复」按归档重传\n")
            if failed:
                log.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 核对异常 {len(failed)} 条："
                          + "；".join(failed[:10]) + ("\n" if len(failed) <= 10 else " 等\n"))
        return {"manifest": len(entries), "scanned_dirs": len(dirs),
                "matched": len(matched), "applied": applied, "removed_stale": removed,
                "skipped_dirs": len(skipped), "ratio": round(ratio, 4),
                "zero_byte": len(zero_byte), "pruned": pruned,
                "zero_byte_book_ids": sorted({str(e.get("book_id") or "")
                                              for e in zero_byte if e.get("book_id")})}

    def _archive_stale(self, stale: list[tuple[str, str]], client) -> int:
        """把同一文件改名/换目录后的旧云端副本挪进 ``_旧版``。

        以前直接 delete：书库目录干净了但旧版彻底没了；现在只 MOVE 不删，
        书库目录里一本仍只有一份，旧版留在 ``_旧版/<书名>/`` 可回溯。
        路径若还被别的 verified 记录用着就跳过。
        """
        moved = 0
        for file_id, path in stale:
            with self.ctx.db.session() as s:
                shared = s.query(FileLocation).filter(
                    FileLocation.kind == LocationKind.CLOUD,
                    FileLocation.path == path,
                    FileLocation.state == "verified",
                ).count()
                title = ""
                if file_id:
                    row = s.execute(text("""
                        SELECT b.title FROM book_files f
                        JOIN book_contents c ON c.content_id = f.content_id
                        JOIN books b ON b.book_id = c.book_id
                        WHERE f.file_id = :fid
                    """), {"fid": file_id}).first()
                    title = (row[0] if row else "") or ""
            if shared:
                continue
            new_path = archive_cloud_copy(client, path, title)
            if not new_path:
                continue
            with self.ctx.db.session() as s:
                s.query(FileLocation).filter(
                    FileLocation.file_id == file_id,
                    FileLocation.kind == LocationKind.CLOUD,
                    FileLocation.path == path,
                ).update({"path": new_path, "state": "archived"}, synchronize_session=False)
            moved += 1
        return moved

    def _archive_manifest_old(self, matched: list[dict], client) -> int:
        """把清单里记下的「旧版路径」挪进 ``_旧版``（同书、稳定名相同的旧文件）。

        这些路径是投递前那一刻查到的同书云端副本（换分类目录 / 旧更号名），
        新副本已经在云端校验通过，这时挪走才能保证一本一份。
        """
        moved = 0
        seen: set[str] = set()
        for row in matched:
            keep = str(row.get("云端相对路径") or "")
            title = str(row.get("书名") or "")
            for old in (row.get("旧版路径") or "").split("|"):
                old = old.strip()
                if not old or old == keep or old in seen:
                    continue
                new_path = archive_cloud_copy(client, old, title)
                if not new_path:
                    continue
                seen.add(old)
                with self.ctx.db.session() as s:
                    s.query(FileLocation).filter(
                        FileLocation.kind == LocationKind.CLOUD,
                        FileLocation.path == old,
                    ).update({"path": new_path, "state": "archived"}, synchronize_session=False)
                moved += 1
        return moved

    def _apply(self, matched: list[dict], account_id: int, client=None) -> tuple[int, int]:
        """把命中的文件写成 verified 云端副本（一次事务批量写）；顺带清掉旧版本。"""
        if not matched:
            return 0, 0
        retain_days = int(self.ctx.config.get("retain_local_days", 3))
        retain_until = _now() + timedelta(days=max(0, retain_days))
        verified_at = _now()
        applied = 0
        stale: list[tuple[str, str]] = []
        with self.ctx.db.session() as s:
            for row in matched:
                file_id = row.get("file_id")
                rel = row.get("云端相对路径")
                size = int(row.get("大小") or 0)
                if not file_id or not rel:
                    continue
                # 0 字节空壳不算已校验：留在待上传状态，等补传，避免空壳被记成 verified
                if size <= 0:
                    continue
                file_row = s.get(BookFile, file_id)
                if file_row is not None and not file_row.size:
                    file_row.size = size
                file_sha = (file_row.sha256 if file_row is not None else "") or ""
                existing = (
                    s.query(FileLocation)
                    .filter(and_(
                        FileLocation.file_id == file_id,
                        FileLocation.kind == LocationKind.CLOUD,
                        FileLocation.path == rel,
                    ))
                    .first()
                )
                if existing is None:
                    s.add(FileLocation(
                        file_id=file_id, kind=LocationKind.CLOUD, path=rel,
                        state="verified", size=size, sha256=file_sha, account_id=account_id,
                        verified_at=verified_at, retain_until=retain_until,
                        note="整库投递后云端回填",
                    ))
                else:
                    existing.state = "verified"
                    existing.size = size
                    existing.sha256 = file_sha or existing.sha256
                    existing.verified_at = verified_at
                    existing.retain_until = retain_until
                    existing.note = "整库投递后云端回填"
                for other in s.query(FileLocation).filter(
                    FileLocation.file_id == file_id,
                    FileLocation.kind == LocationKind.CLOUD,
                    FileLocation.path != rel,
                    FileLocation.state == "verified",
                ).all():
                    other.state = "stale"
                    if other.path:
                        stale.append((file_id, other.path))
                # 同一路径被同书新版接管：旧 file_id 的 verified 记录退成 stale，
                # 否则一条物理路径挂两条「已校验」，旧版删掉后另一条就悬空。
                s.query(FileLocation).filter(
                    FileLocation.kind == LocationKind.CLOUD,
                    FileLocation.path == rel,
                    FileLocation.file_id != file_id,
                    FileLocation.state == "verified",
                ).update({"state": "stale", "note": "同书新版接管此路径"},
                         synchronize_session=False)
                # 云端已经校验通过：本地那条「待上传/已进客户端队列」的记账要一起转正，
                # 否则底栏「待上传文件」永远把已经传上去的算在里面（上次虚高 6500 多）。
                # 空壳（size=0）不转正，继续留在待上传等补传。
                for local in s.query(FileLocation).filter(
                    FileLocation.file_id == file_id,
                    FileLocation.kind == LocationKind.LOCAL,
                    FileLocation.state.in_(("pending", "cloud_pending")),
                ).all():
                    if size > 0:
                        local.state = "verified"
                applied += 1
        removed = self._archive_stale(stale, client) if client is not None else 0
        return applied, removed
