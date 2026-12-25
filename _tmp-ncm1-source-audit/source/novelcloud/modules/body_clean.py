"""正文广告批量清洗：遍历本地当前文件，剔除章节夹缝里的广告/导航/署名行。

设计原则（保守优先，避免误杀正文）：
* 只处理本地有当前文件的书；纯云端副本、已归档进 ZIP 的不在这一步动（归档书走归档刷新）。
* 规则判定复用 ``adclean.clean_body``：长句剧情正文不整行删，只抠行内引流片段。
* 写回前原件备份到 ``Backup/body_clean-<时间戳>/``；清洗后正文若短于原文 60%，
  判定疑似误杀，跳过不写，留人工核对。
* 默认 ``dry_run=True``：只扫描出命中样本与统计，不动文件；确认不误杀后再实写。
"""
from __future__ import annotations

import os
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path

from ..constants import LocationKind
from ..core.logs import audit, get_logger
from ..core.util import sha256_file
from .adclean import clean_body, diagnose_body
from .parsers.txt import CHAPTER_RE, detect_encoding, decode_lenient


# 清洗后正文低于原文这个比例，视为疑似误杀（广告行占比通常个位数）。
MIN_REMAIN_RATIO = 0.6
# 原文超过这个字数才启用比例护栏，短文件本来就没多少可删。
SHORT_TEXT_LIMIT = 2000


class BodyCleanService:
    def __init__(self, ctx):
        self.ctx = ctx
        self.log = get_logger("novelcloud.bodyclean")

    # ---------- 取数 ----------
    def _iter_local_files(self, session):
        from ..db.models import Book

        rows: list[dict] = []
        books = session.query(Book).filter(Book.deleted_at.is_(None)).all()
        for book in books:
            for content in book.contents:
                for file_row in content.files:
                    if not file_row.is_current:
                        continue
                    loc = next(
                        (l for l in file_row.locations if l.kind == LocationKind.LOCAL),
                        None,
                    )
                    if not loc or not loc.path:
                        continue
                    path = Path(loc.path)
                    if not path.is_file():
                        continue
                    rows.append(
                        {
                            "book_id": book.book_id,
                            "title": book.title or "",
                            "author": book.author or "",
                            "file_id": file_row.file_id,
                            "path": path,
                            "format": (file_row.format or "txt").lower(),
                        }
                    )
        return rows

    # ---------- 单文件 ----------
    def _backup_dir(self) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return self.ctx.config.dir("backup") / f"body_clean-{stamp}"

    def _clean_one(self, entry: dict, dry_run: bool, backup_dir: Path,
                   sample_cap: int, decisions: dict | None = None) -> dict:
        path: Path = entry["path"]
        result = {
            "book_id": entry["book_id"],
            "title": entry["title"],
            "author": entry["author"],
            "path": str(path),
            "changed": False,
            "removed": 0,
            "spans": 0,
            "dropped": [],
            "status": "ok",
            "note": "",
        }
        try:
            raw = path.read_bytes()
        except OSError as exc:
            result["status"] = "failed"
            result["note"] = f"读取失败：{exc}"
            return result

        enc = detect_encoding(raw)
        text, enc, ratio = decode_lenient(raw, enc)
        if not text.strip():
            result["status"] = "empty"
            return result

        # 人工裁决优先：先按复核工作台的删/留/改裁决重建，再跑机器打底规则。
        if decisions:
            text = self.apply_review(text, decisions)

        body, removed, spans, dropped = clean_body(text)
        result["removed"] = removed
        result["spans"] = spans
        result["dropped"] = dropped[:sample_cap]

        if removed == 0 and spans == 0:
            result["status"] = "clean"
            return result

        # 护栏：清洗后砍得太多，疑似误杀，不写。
        if len(text) > SHORT_TEXT_LIMIT and len(body) < len(text) * MIN_REMAIN_RATIO:
            result["status"] = "suspicious"
            result["note"] = (
                f"清洗后 {len(body)} 字，不足原文 {len(text)} 字的 "
                f"{MIN_REMAIN_RATIO:.0%}，疑似误杀，已跳过"
            )
            return result

        # UTF-16 写回涉及 BOM 处理，保守跳过，留给人工；其余编码按原编码回写。
        if enc.lower().startswith("utf-16"):
            result["status"] = "skipped"
            result["note"] = "UTF-16 编码，未自动写回"
            return result

        if dry_run:
            result["changed"] = True
            return result

        # 1) 先备份原件，并记录原件哈希/大小供还原与对账；备份写入后必须校验与正本一致。
        try:
            backup_dir.mkdir(parents=True, exist_ok=True)
            rel = path.name
            backup_path = backup_dir / f"{entry['book_id']}_{rel}"
            shutil.copy2(path, backup_path)
            orig_sha = sha256_file(path)
            orig_size = path.stat().st_size
            # 备份可靠性校验：大小与 SHA256 都必须与正本一致，否则备份不可用于还原。
            bak_sha = sha256_file(backup_path)
            bak_size = backup_path.stat().st_size
            if bak_size != orig_size or bak_sha != orig_sha:
                backup_path.unlink(missing_ok=True)
                raise OSError("备份与正本校验不一致，未写回正本")
            out_enc = "utf-8" if enc == "utf-8-sig" else enc
            out_bytes = body.encode(out_enc, errors="replace")
        except OSError as exc:
            result["status"] = "failed"
            result["note"] = f"备份/编码失败：{exc}"
            return result

        # 2) 写同目录临时文件，校验非空后再原子替换正本；临时文件失败不得触碰正本。
        tmp_path = path.with_name(
            f".{path.name}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        )
        try:
            tmp_path.write_bytes(out_bytes)
            new_size = tmp_path.stat().st_size
            if new_size <= 0:
                raise OSError("临时文件为空，拒绝替换正本")
            new_sha = sha256_file(tmp_path)
            os.replace(tmp_path, path)
        except OSError as exc:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            result["status"] = "failed"
            result["note"] = f"写回失败（正本未被替换）：{exc}"
            return result

        # 3) 重算哈希/大小并同步 DB；台账失败时从备份还原正本，避免正本与台账哈希不一致。
        try:
            new_sha = sha256_file(path)
            new_size = path.stat().st_size
            self._refresh_hash(entry["file_id"], new_sha, new_size)
        except OSError as exc:
            restored = False
            restore_trusted = False
            try:
                shutil.copy2(backup_path, path)
                # 还原后必须复核：大小 + SHA256 与原件一致才算可信还原。
                if path.stat().st_size == orig_size and sha256_file(path) == orig_sha:
                    restored, restore_trusted = True, True
                else:
                    restored = True  # 已复制，但校验不符，不可信
            except OSError:
                restored = False
            if restore_trusted:
                restore_text = "正本已从备份还原（校验通过）"
            elif restored:
                restore_text = "已尝试还原但校验不符，需手动核对"
            else:
                restore_text = "未能自动还原，请手动核对"
            result["status"] = "failed"
            result["note"] = (
                f"哈希/台账更新失败：{exc}；{restore_text}，备份：{backup_path}"
            )
            return result

        result["changed"] = True
        result["note"] = f"原件已备份：{backup_path}"
        result["orig_sha256"] = orig_sha
        result["orig_size"] = orig_size
        return result

    def _refresh_hash(self, file_id: str, sha256: str, size: int) -> None:
        from ..db.models import BookFile, FileLocation

        with self.ctx.db.session() as s:
            row = s.get(BookFile, file_id)
            if row is not None:
                row.sha256 = sha256
                row.size = size
            for loc in s.query(FileLocation).filter(
                FileLocation.file_id == file_id,
                FileLocation.kind == LocationKind.LOCAL,
            ).all():
                loc.size = size
                loc.sha256 = sha256

    # ---------- 批量 ----------
    def run(self, progress=None, dry_run: bool = True, limit: int | None = None,
            sample_cap: int = 20, book_ids: list[str] | None = None) -> dict:
        """批量清洗正文。

        ``book_ids`` 给定时只处理这些书（单本/多选）；``None`` 表示全量本地书。
        """
        from ..db.models import Book  # noqa: F401  (保持导入惯例)

        report = {
            "dry_run": dry_run,
            "scanned": 0,
            "books_with_ad": 0,
            "changed": 0,
            "removed_lines": 0,
            "spans": 0,
            "samples": [],
            "skipped_suspicious": [],
            "failed": [],
        }
        backup_dir = self._backup_dir()

        with self.ctx.db.session() as session:
            entries = self._iter_local_files(session)
        if book_ids is not None:
            wanted = set(book_ids)
            entries = [e for e in entries if e["book_id"] in wanted]
        if limit:
            entries = entries[:limit]

        total = len(entries)
        for idx, entry in enumerate(entries, start=1):
            if progress:
                progress(int(idx / max(1, total) * 100),
                         f"扫描 {entry['title'] or entry['path']}")
            item = self._clean_one(entry, dry_run, backup_dir, sample_cap)
            report["scanned"] += 1
            report["removed_lines"] += item["removed"]
            report["spans"] += item["spans"]

            if item["status"] == "clean":
                continue
            if item["status"] == "suspicious":
                report["skipped_suspicious"].append(item)
                continue
            if item["status"] == "failed":
                report["failed"].append(item)
                continue

            if item["changed"]:
                report["books_with_ad"] += 1
                report["changed"] += 1
                report["samples"].append(item)

        if not dry_run and report["changed"]:
            audit(
                self.ctx.db, "body_clean", "clean_body",
                f"批量清洗正文 {report['changed']} 本，删行 {report['removed_lines']}，"
                f"抠片段 {report['spans']}",
                detail=f"备份目录：{backup_dir}",
            )
        return report

    # ---------- 复核工作台：dry-run 对照预览（不备份、不写库、不碰文件） ----------
    def review_preview(self, book_ids: list[str] | None = None,
                        limit: int | None = None) -> dict:
        """出正文清洗对照样本，供复核工作台预览；只读，不改正本。

        选中本按主键直取，不全库遍历；本地缺文件时从归档 ZIP 临时解压到
        临时目录出对照（不登记台账），本地/归档都取不到标 ``missing``。
        每本返回原/清洗后字数、留存比、章节数、删行、抠片段、疑点与被删样例。
        """
        with self.ctx.db.session() as session:
            if book_ids is not None:
                entries = [self._current_entry(bid) for bid in book_ids]
                entries = [e for e in entries if e]
            else:
                entries = self._iter_local_files(session)
                if limit:
                    entries = entries[:limit]

        samples: list[dict] = []
        for entry in entries:
            text, _source = self._read_text_anywhere(entry)
            if text is None:
                samples.append(self._preview_row(entry, "missing", 0, 0, [], "", ""))
                continue
            if not text.strip():
                samples.append(self._preview_row(entry, "empty", 0, 0, [], text, ""))
                continue
            body, removed, spans, dropped = clean_body(text)
            issues = diagnose_body(text)[:20]
            samples.append(self._preview_row(
                entry, "changed" if (removed or spans) else "clean",
                removed, spans, dropped, text, body, issues))
        return {"total": len(samples), "samples": samples}

    def _read_text_anywhere(self, entry: dict) -> tuple[str | None, str]:
        """按 本地正本 → 归档 ZIP 临时提取 的顺序取正文；都取不到返回 (None, "missing")。"""
        path = entry.get("path")
        if path is not None and Path(path).is_file():
            try:
                raw = Path(path).read_bytes()
            except OSError:
                raw = None
            if raw is not None:
                text, _enc, _ratio = decode_lenient(raw, detect_encoding(raw))
                return text, "local"

        try:
            arch = self.ctx.archive.lookup_book(entry["book_id"])
            if arch and arch.get("files"):
                info = arch["files"][0]
                inner = str(info.get("inner_name") or "")
                package = self.ctx.archive.root() / str(arch.get("archive") or "")
                if inner and package.is_file():
                    cache = self.ctx.config.dir("temp") / "清洗复核缓存"
                    opened = self.ctx.archive.materialize(package, inner, cache)
                    raw = Path(opened).read_bytes()
                    text, _enc, _ratio = decode_lenient(raw, detect_encoding(raw))
                    return text, "archive"
        except Exception:  # noqa: BLE001 - 预览取不到不阻断其余本
            return None, "missing"
        return None, "missing"

    @staticmethod
    def _preview_row(entry: dict, status: str, removed: int, spans: int,
                     dropped: list[str], text: str, body: str,
                     issues: list[dict] | None = None) -> dict:
        orig_chars = len(re.sub(r"\s", "", text))
        clean_chars = len(re.sub(r"\s", "", body))
        return {
            "book_id": entry["book_id"],
            "title": entry["title"],
            "author": entry["author"],
            "status": status,
            "orig_chars": orig_chars,
            "clean_chars": clean_chars,
            "keep_ratio": round(clean_chars / max(1, orig_chars), 3),
            "orig_chapters": len(CHAPTER_RE.findall(text)),
            "clean_chapters": len(CHAPTER_RE.findall(body)),
            "removed": removed,
            "spans": spans,
            "dropped": dropped[:20],
            "issues": issues or [],
        }

    @staticmethod
    def apply_review(text: str, decisions: dict) -> str:
        """按人工裁决重建正文。

        ``decisions`` 的键为行号（1-based，int 或字符串均可），取值：
        ``"drop"`` 删该行；``"keep"`` 保留原文；``{"edit": 新文本}`` 替换该行。
        未裁决的行保留原文。返回重建后的正文。
        """
        out: list[str] = []
        for idx, raw in enumerate((text or "").replace("\r", "").split("\n"), start=1):
            dec = decisions.get(idx) or decisions.get(str(idx))
            if dec == "drop":
                continue
            if isinstance(dec, dict) and "edit" in dec:
                out.append(dec["edit"])
                continue
            if dec == "keep":
                out.append(raw)
                continue
            out.append(raw)
        return "\n".join(out).strip()

    # ---------- 单本：清洗并同步云端 + 归档包 ----------
    def _current_entry(self, book_id: str) -> dict | None:
        """取这本书的当前文件；本地路径不存在时 path 留空，交由取回步骤补。"""
        from ..db.models import Book

        with self.ctx.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                return None
            for content in book.contents:
                for file_row in content.files:
                    if not file_row.is_current:
                        continue
                    loc = next(
                        (l for l in file_row.locations if l.kind == LocationKind.LOCAL), None
                    )
                    path = Path(loc.path) if loc and loc.path else None
                    if path is not None and not path.is_file():
                        path = None
                    return {
                        "book_id": book.book_id,
                        "title": book.title or "",
                        "author": book.author or "",
                        "file_id": file_row.file_id,
                        "path": path,
                        "format": (file_row.format or "txt").lower(),
                    }
        return None

    def _existing_cloud(self, book_id: str) -> list[tuple[int | None, str]]:
        """记录清洗前这本书的云端有效路径，写回后只删自己的旧路径。"""
        from ..db.models import Book, FileLocation

        with self.ctx.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                return []
            out: list[tuple[int | None, str]] = []
            for content in book.contents:
                for file_row in content.files:
                    for loc in file_row.locations:
                        if loc.kind == LocationKind.CLOUD and loc.state in ("verified", "stale"):
                            out.append((loc.account_id, loc.path))
            return out

    def clean_and_sync(self, book_id: str, progress=None, status=None,
                        target_account_id: int | None = None,
                        delete_old_cloud: bool = True,
                        decisions: dict | None = None) -> dict:
        """单本闭环：确保本地文件 → 清洗 → 重传覆盖云端 → 替换归档包 → 删旧云端。

        任一步失败都保留旧云端/旧归档，不做半套；无广告或疑似误杀时不上传、不替换。
        ``target_account_id`` 指定上传到哪个账户（None 走主网盘）；``delete_old_cloud``
        为 False 时不自动删旧云端路径，改记入 ``pending_blue_delete`` 交周末手动清。
        ``decisions`` 为复核工作台的人工裁决表 {行号: drop/keep/{edit}}，优先于机器打底。
        ``status(text)`` 回传阶段说明，``progress(pct, text)`` 回传进度。
        """
        def say(text: str) -> None:
            if status:
                status(text)

        entry = self._current_entry(book_id)
        if entry is None:
            return {"ok": False, "reason": "这本书在资料里找不到当前文件"}
        from ..db.models import FileLocation
        file_id = entry["file_id"]
        old_cloud = self._existing_cloud(book_id)
        backup_dir = self._backup_dir()

        # 1) 本地缺文件：先从归档包取回，归档没有再从云端取回
        restored_from = ""
        if entry["path"] is None or not entry["path"].is_file():
            say("本地没有副本，先从归档包取回…")
            try:
                restored = self.ctx.archive.restore_to_local(book_id)
                if restored is not None:
                    entry["path"] = restored
                    restored_from = "归档包"
                else:
                    restored = self.ctx.upload.fetch_from_cloud(file_id)
                    if restored is None:
                        raise ValueError("云端未返回文件")
                    entry["path"] = Path(restored)
                    restored_from = "云端"
            except Exception as exc:  # 取回失败：保留旧云端/旧归档，不做半套
                return {
                    "ok": False, "cleaned": False,
                    "reason": f"本地副本缺失，归档包与云端都取不到：{exc}",
                    "title": entry["title"],
                }

        # 2) 清洗本地副本（写回前备份）
        say("正在清洗正文广告…")
        item = self._clean_one(entry, dry_run=False, backup_dir=backup_dir,
                               sample_cap=20, decisions=decisions)

        if item["status"] == "clean":
            return {"ok": True, "cleaned": False, "reason": "没有命中广告，未改动",
                    "title": entry["title"]}
        if item["status"] in ("suspicious", "skipped", "empty"):
            return {"ok": True, "cleaned": False, "reason": item["note"] or item["status"],
                    "title": entry["title"]}
        if item["status"] == "failed":
            return {"ok": False, "cleaned": False, "reason": item["note"] or "清洗失败",
                    "title": entry["title"]}

        result = {
            "ok": True, "cleaned": True, "title": entry["title"],
            "author": entry["author"], "book_id": book_id,
            "restored_from": restored_from, "removed": item["removed"], "spans": item["spans"],
            "uploaded": [], "archive_replaced": False, "archive_error": "",
            "cloud_deleted": [], "cloud_delete_failed": [], "pending_blue_delete": [],
        }

        # 3) 重传覆盖云端同名文件，回读校验
        say("重新上传覆盖云端旧本…")
        result["upload_state"] = "pending"
        try:
            up = self.ctx.upload.upload_now(file_id, account_id=target_account_id)
        except Exception as exc:  # noqa: BLE001
            # 上传/回读/登记任一环节异常：远端结果未知，中止归档替换与旧云删除，避免误删。
            result["upload_state"] = "unknown"
            result["ok"] = False
            result["reason"] = (
                f"上传异常，远端结果未知，未替换归档/未删旧云："
                f"{type(exc).__name__}：{exc}"
            )
            audit(
                self.ctx.db, "body_clean", "clean_and_sync",
                f"《{entry['title']}》上传阶段异常，远端结果未知，已中止副本同步",
                detail=f"book_id={book_id} err={exc}",
            )
            return result
        result["upload_state"] = "verified"
        result["uploaded"].append(up["remote_path"])
        new_paths = {up["remote_path"]}

        # 4) 用本地清洗后文件替换归档包条目（失败不中断：新云端已上传，记录后继续清旧云端）
        say("替换归档包里的条目…")
        row = self.ctx.archive.book_archive_row(book_id)
        if row and row.get("files"):
            try:
                self.ctx.archive.replace_book_entry(book_id, row)
                result["archive_replaced"] = True
            except Exception as exc:  # noqa: BLE001 - 归档替换是可补偿遗留
                result["archive_error"] = str(exc)

        # 5) 旧云端路径：默认只删这本书自己的旧路径；被别的有效记录共用则跳过。
        #    delete_old_cloud=False 时不自动删，记入 pending_blue_delete 交周末手动清。
        for account_id, path in old_cloud:
            if not path or path in new_paths:
                continue
            if not delete_old_cloud:
                result["pending_blue_delete"].append(
                    {"account_id": account_id, "path": path})
                continue
            with self.ctx.db.session() as s:
                shared = (
                    s.query(FileLocation)
                    .filter(
                        FileLocation.kind == LocationKind.CLOUD,
                        FileLocation.path == path,
                        FileLocation.state == "verified",
                        FileLocation.file_id != file_id,
                    )
                    .count()
                )
            if shared:
                continue
            try:
                client = self.ctx.accounts.client(account_id or self.ctx.upload._primary_id())
                if client.stat(path) is not None:
                    client.delete(path)
                result["cloud_deleted"].append(path)
                with self.ctx.db.session() as s:
                    s.query(FileLocation).filter(
                        FileLocation.file_id == file_id,
                        FileLocation.kind == LocationKind.CLOUD,
                        FileLocation.path == path,
                        FileLocation.state.in_(["stale", "verified"]),
                    ).delete(synchronize_session=False)
            except Exception as exc:  # noqa: BLE001 - 单本删旧失败不影响新本已上传
                result["cloud_delete_failed"].append(f"{path}：{exc}")

        # 正本已洗成功（云端/归档为副本同步，归档失败不回退已洗标记）
        self.ctx.library.mark_body_cleaned(book_id)

        audit(
            self.ctx.db, "body_clean", "clean_and_sync",
            f"单本清洗并同步《{entry['title']}》：删行 {item['removed']}，"
            f"上传 {len(result['uploaded'])}，归档替换 {result['archive_replaced']}，"
            f"删旧云端 {len(result['cloud_deleted'])}",
            detail=f"取回来源：{restored_from or '本地'}；备份：{backup_dir}",
        )
        return result

    # ---------- 多选：逐本闭环 ----------
    def clean_and_sync_many(self, book_ids: list[str], progress=None,
                            status=None, target_account_id: int | None = None,
                            delete_old_cloud: bool = True,
                            decisions_map: dict[str, dict] | None = None) -> dict:
        """对选中的书逐本执行单本闭环；单本失败不中断其余。

        ``decisions_map`` 为 {book_id: {行号: 裁决}}，逐本取人工裁决。
        返回汇总：``total/cleaned/skipped/failed`` 与每本 ``results``。
        """
        results: list[dict] = []
        total = len(book_ids)
        cleaned = skipped = failed = 0
        decisions_map = decisions_map or {}
        for idx, bid in enumerate(book_ids, start=1):
            if progress:
                progress(int(idx / max(1, total) * 100), f"处理第 {idx}/{total} 本")
            try:
                r = self.clean_and_sync(
                    bid, progress=progress, status=status,
                    target_account_id=target_account_id,
                    delete_old_cloud=delete_old_cloud,
                    decisions=decisions_map.get(bid),
                )
            except Exception as exc:  # noqa: BLE001 - 单本异常隔离，不中断整批
                # 上传/登记阶段抛异常时远端结果未知，不假定云端未动；标记 unknown 留待核对。
                r = {
                    "ok": False, "cleaned": False, "book_id": bid,
                    "upload_state": "unknown",
                    "reason": f"{type(exc).__name__}：{exc}",
                }
                self.log.warning("清洗闭环单本异常，已隔离继续下一本 %s", bid, exc_info=True)
            results.append(r)
            if not r.get("ok"):
                failed += 1
            elif r.get("cleaned"):
                cleaned += 1
            else:
                skipped += 1
        return {
            "ok": failed == 0,
            "total": total,
            "cleaned": cleaned,
            "skipped": skipped,
            "failed": failed,
            "results": results,
        }
