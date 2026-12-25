"""导入流水线：解压 → 解析识别 → 命名入库 → 收尾（原包待删除 / 原件已处理）。

任务 payload 里保存阶段与进度，任何一步都能在程序重启后继续：
    {"phase": "extract"|"parse"|"finish", ...}
"""
from __future__ import annotations

import json
from pathlib import Path

from ..constants import Completion, LocationKind, NOVEL_EXTS, TaskStatus
from ..core.safety import SafetyError, check_archive_delete_conditions
from ..core.tasks import TaskContext, TaskWait
from ..core.util import sha256_file
from .archive import ArchiveExtractor, ExtractAbort, PasswordRequired, is_archive_file
from .dedupe import compare_files
from .identify import identify
from .mojibake import decode_mojibake, fix_path
from .naming import build_name, sanitize
from .parsers import parse_novel

MIN_NOVEL_CHARS = 500  # 少于这个字数且没有章节结构的 txt 视为非小说


class PipelineError(Exception):
    """整个任务没有任何成功产物时抛出，任务记为失败。"""


class ImportPipeline:
    def __init__(self, ctx):
        self.ctx = ctx

    # ---------- 入口 ----------
    def __call__(self, task: TaskContext) -> None:
        phase = task.payload.get("phase", "extract")
        if phase == "extract":
            self._phase_extract(task)
        if task.payload.get("phase") == "parse":
            self._phase_parse(task)
        if task.payload.get("phase") == "finish":
            self._phase_finish(task)

    # ---------- 阶段 1：解压 ----------
    def _phase_extract(self, task: TaskContext) -> None:
        payload = task.payload
        source = Path(payload.get("source", ""))
        if not source.exists():
            raise PipelineError(f"源文件不存在：{source}")

        temp_dir = Path(payload.get("temp_dir") or (self.ctx.config.dir("temp") / task.task_id))
        temp_dir.mkdir(parents=True, exist_ok=True)

        retry_dest = payload.pop("retry_dest", "")
        if retry_dest:
            try:
                self.ctx.safety.cleanup_temp_task_dir(Path(retry_dest), task.task_id)
            except Exception:  # noqa: BLE001
                pass

        queue: list[dict] = payload.get("queue") or [{"path": str(source), "inherited": ""}]
        novels: list[str] = payload.get("novels") or []
        errors: list[str] = payload.get("extract_errors") or []
        archive_passwords: dict[str, str] = payload.get("archive_passwords") or {}
        contexts: dict[str, dict] = payload.get("contexts") or {}

        passwords: list[str] = []
        for pw in list(payload.get("temp_passwords") or []) + self.ctx.passwords.candidates():
            if pw and pw not in passwords:
                passwords.append(pw)

        extractor = ArchiveExtractor(
            self.ctx.config,
            on_password_attempt=self._make_password_recorder(),
            on_progress=lambda level, msg: task.progress(min(30, 5 + level * 5), msg),
        )

        while queue:
            task.checkpoint()
            item = queue[0]
            path = Path(item["path"])
            inherited = item.get("inherited") or None
            if is_archive_file(path):
                task.log(f"解压 {path.name}")
                try:
                    outcome = extractor.extract(path, temp_dir, passwords, inherited)
                except PasswordRequired as req:
                    task.patch(
                        queue=queue, novels=novels, temp_dir=str(temp_dir),
                        extract_errors=errors, retry_dest=str(req.dest),
                        archive_passwords=archive_passwords, contexts=contexts,
                    )
                    task.wait(
                        TaskStatus.WAITING_PASSWORD,
                        f"需要密码：{req.archive.name}（已尝试 {len(req.tried)} 个候选密码）",
                    )
                except ExtractAbort as abort:
                    errors.append(str(abort))
                    task.log(str(abort), action="extract_abort", level="ERROR")
                    queue.pop(0)
                    continue
                # 压缩包里老编码（GBK）文件名解出来是乱码：能还原就顺手改名
                fixed = [fix_path(p) for p in outcome.novels]
                novels.extend(str(p) for p in fixed)
                for novel_path in fixed:
                    contexts.setdefault(str(novel_path), {"archives": [path.name], "folders": []})
                errors.extend(outcome.errors)
                archive_passwords.update(outcome.used_passwords)
                for message in outcome.errors:
                    task.log(message, action="extract_error", level="WARNING")
            elif path.suffix.lower() in NOVEL_EXTS:
                novels.append(str(path))
            else:
                errors.append(f"不支持的文件：{path.name}")
            queue.pop(0)
            task.patch(queue=queue, novels=novels, extract_errors=errors,
                       archive_passwords=archive_passwords, contexts=contexts)

        if not novels:
            task.patch(phase="finish", queue=[], novels=[], contexts=contexts)
            task.log("压缩包内没有可处理的小说文件", action="extract_empty", level="WARNING")
            task.progress(50, "没有可处理的小说文件")
            return

        task.patch(phase="parse", queue=[], novels=novels, contexts=contexts)
        task.progress(35, f"开始解析 {len(novels)} 个文件")

    # ---------- 阶段 2：解析入库 ----------
    def _phase_parse(self, task: TaskContext) -> None:
        payload = task.payload
        novels = [Path(p) for p in payload.get("novels") or []]
        contexts: dict = payload.get("contexts") or {}
        processed: list[dict] = []
        confirm_ids: list[str] = []
        review: list[dict] = []
        duplicates: list[str] = []
        failed: list[str] = []
        others: list[str] = []
        serial_updates: list[dict] = []

        for index, path in enumerate(novels):
            task.checkpoint()
            task.progress(35 + int(50 * (index + 1) / max(1, len(novels))), f"解析 {path.name}")
            if not path.exists():
                failed.append(f"{path.name}：文件已不存在")
                continue

            parse = parse_novel(path, self.ctx.rules.chapter_title_patterns())
            # 明显不是小说的文本（说明、目录、广告）不建书，移入“其他”
            if parse.ok and parse.chapter_count == 0 and parse.chars < MIN_NOVEL_CHARS:
                others.append(path.name)
                self._move_other(path, task)
                task.patch(others=others)
                continue

            ident = identify(
                path.name, parse, self.ctx.rules, parse.fmt,
                contexts.get(str(path)), name_rule=payload.get("name_rule"),
            )
            fmt = (parse.fmt or path.suffix.lstrip(".")).lower()
            sha = sha256_file(path)

            if not ident.title:
                ident.title = f"未识别_{path.stem[:40]}"
                ident.needs_confirm = True
                ident.reasons.append("文件名与正文均无法解析出书名")

            name_out = build_name(
                ident.title, ident.author, ident.version_tags, ident.kind, fmt,
                extra_suffix="番外" if getattr(ident, "pure_extra", False) else "",
            )
            book = self.ctx.library.find_existing_book(ident.title, ident.author)
            is_new = book is None

            content_id = ""
            existing = None
            if book is not None:
                content_id = self.ctx.library.ensure_content(book.book_id, ident.kind, ident.volume_label, 0)
                existing = self.ctx.library.find_file(content_id, fmt, sha)

            # 完全相同 → 不重复入库
            if existing and existing.get("sha256") and existing["sha256"] == sha:
                duplicates.append(f"{path.name}（与已入库文件完全相同）")
                if self._is_in_temp(path):
                    target = self.ctx.config.dir("processed") / "_重复"
                    target.mkdir(parents=True, exist_ok=True)
                    try:
                        self.ctx.safety.move(path, target / path.name, reason="哈希重复，留存副本", task_id=task.task_id)
                    except SafetyError as exc:
                        task.log(f"重复文件移动失败：{exc}", action="duplicate_move_failed", level="WARNING")
                task.log(f"重复文件：{path.name}", action="duplicate")
                task.patch(processed=processed, confirm_book_ids=confirm_ids,
                           duplicates=duplicates, failed=failed, others=others)
                continue

            # 同名、库里那本作者还是空的、新文件的作者却是明确的，且两边体量差两倍以上：
            # 更像撞名的另一本书，不是「同一本的另一个版本」。直接并进去，后面在版本对比里
            # 一键定版就会把另一本移进回收站，所以先按新书放待整理，让用户自己判断。
            if book is not None and ident.author and not (book.author or "").strip() and parse.chars:
                old_chars = int((existing or {}).get("chars") or 0)
                if old_chars:
                    ratio = max(parse.chars, old_chars) / max(1, min(parse.chars, old_chars))
                    if ratio >= 2.0:
                        book, existing, content_id, is_new = None, None, "", True
                        ident.needs_confirm = True
                        ident.reasons.append(
                            f"疑似同一本书（同名不同作者）：库里的《{ident.title}》没有作者，"
                            f"这份作者是「{ident.author}」、字数差 {ratio:.1f} 倍，"
                            "先按新书放进待整理核对"
                        )

            # 与现有同格式文件比较
            is_current = True
            compare_note = ""
            serial_entry = None
            # 识别质量：书名和作者都拿到、正文解析没失败，才算「看一眼就能签收」
            auto_ok = bool(
                ident.title and ident.author and not ident.needs_confirm
                and parse.state != "failed"
            )
            needs_confirm = ident.needs_confirm
            if is_new and self.ctx.config.get("confirm_before_library", True) and not auto_ok:
                needs_confirm = True
                if not ident.reasons:
                    ident.reasons.append("识别有疑问：核对书名/作者/完结状态后再确认")
            if existing:
                report = compare_files(
                    {"format": fmt, "size": path.stat().st_size, "sha256": sha,
                     "chars": parse.chars, "chapter_count": parse.chapter_count,
                     "first_chapter": parse.first_chapter, "last_chapter": parse.last_chapter},
                    existing,
                )
                compare_note = report.as_text()
                task.log(f"版本比较：{path.name} → {report.verdict}", action="compare")
                is_current = False
                completion_update = bool(
                    book is not None
                    and ident.completion == Completion.FINISHED
                    and book.completion != Completion.FINISHED
                )
                if (ident.update_seq or completion_update) and book is not None:
                    # 连载更新 / 未完结→已完结：先登记成待定更新，导入完成后统一弹窗逐本定。
                    reason = (
                        f"连载更新 更{book.update_seq or 0} → 更{ident.update_seq}"
                        if ident.update_seq
                        else f"完结更新 {book.completion or '未知'} → {ident.completion}"
                    )
                    serial_entry = {
                        "book_id": book.book_id,
                        "title": ident.title,
                        "author": ident.author,
                        "cur_file_id": existing.get("file_id", ""),
                        "cur_seq": int(existing.get("update_seq") or 0),
                        "cur_chars": int(existing.get("chars") or 0),
                        "cur_chapter": int(existing.get("chapter_count") or 0),
                        "cur_name": existing.get("current_name", ""),
                        "cur_completion": book.completion or Completion.UNKNOWN,
                        "new_seq": ident.update_seq,
                        "new_chars": parse.chars,
                        "new_chapter": parse.chapter_count,
                        "new_name": "",
                        "new_completion": ident.completion,
                        "is_completion_update": completion_update,
                        "verdict": report.verdict,
                        "summary": report.summary,
                        "new_file_id": "",
                    }
                    task.log(f"待定更新：{ident.title} ← {reason}", action="serial_pending")
                else:
                    needs_confirm = True
                    if book is not None:
                        self.ctx.library.flag_confirm(book.book_id, f"版本差异待确认：{report.summary}")

            # 目标目录
            title_dir = sanitize(ident.title) or "未命名"
            if parse.state == "failed":
                dest_dir = self.ctx.config.dir("library") / "_未解析"
            elif is_new and needs_confirm:
                dest_dir = self.ctx.config.dir("library") / "_待确认" / title_dir
            elif not is_current:
                dest_dir = self.ctx.config.dir("library") / title_dir / "待确认版本"
            else:
                dest_dir = self.ctx.config.dir("library") / title_dir
            dest_dir.mkdir(parents=True, exist_ok=True)
            # 目标裸名如果被同一本书的旧版本占着，先让旧文件按版本号改名，避免落盘成 (1)
            try:
                self.ctx.library.vacate_local_path(dest_dir / name_out, self.ctx.safety)
            except Exception as exc:  # noqa: BLE001
                task.log(f"旧版本让位失败：{exc}", action="vacate_failed", level="WARNING")

            try:
                if self._is_in_temp(path):
                    final_path = self.ctx.safety.move(
                        path, dest_dir / name_out, reason="入库（来自解压临时目录）", task_id=task.task_id)
                else:
                    final_path = self.ctx.safety.copy_verified(
                        path, dest_dir / name_out, reason="入库副本（原件稍后移入已处理）", task_id=task.task_id)
            except SafetyError as exc:
                failed.append(f"{path.name}：{exc}")
                task.log(f"入库失败：{exc}", action="store_failed", level="ERROR")
                task.patch(failed=failed)
                continue

            # 文件落盘成功后才建书，避免空书残留
            if book is None:
                book_id = self.ctx.library.create_book(
                    ident.title, ident.author, ident.summary, ident.completion,
                    ident.title_source, ident.author_source,
                    needs_confirm, "；".join(ident.reasons), ident.candidates,
                    update_seq=ident.update_seq, update_source=ident.completion_source,
                )
                content_id = self.ctx.library.ensure_content(book_id, ident.kind, ident.volume_label, 0)
            else:
                book_id = book.book_id
                self.ctx.library.add_candidates(book_id, ident.candidates)

            file_id = self.ctx.library.add_file(
                content_id, parse, ident, final_path, final_path.name,
                original_name=decode_mojibake(path.name), source_ref=str(payload.get("source", "")),
                is_current=is_current, compare_note=compare_note,
            )
            self.ctx.library.set_file_sha(file_id, sha, final_path.stat().st_size)
            self.ctx.library.add_location(
                file_id, LocationKind.LOCAL, str(final_path), state="pending",
                size=final_path.stat().st_size, sha256=sha,
                note="本地临时工作区，上传校验通过后按保留天数清理",
            )
            # 标签与简介：正文「内容标签」行优先，文件名括号补齐；简介抽「文案」段
            try:
                self.ctx.library.apply_tags(book_id, parse.head_sample, decode_mojibake(path.name))
            except Exception as exc:  # noqa: BLE001
                task.log(f"标签识别跳过：{exc}", action="tag_skip", level="WARNING")
            if serial_entry is not None:
                serial_entry["new_file_id"] = file_id
                serial_entry["new_name"] = final_path.name
                serial_updates.append(serial_entry)

            if parse.state == "failed":
                failed.append(f"{path.name}：{parse.error or '解析失败'}")
            else:
                processed.append(
                    {"book_id": book_id, "file_id": file_id, "name": final_path.name,
                     "path": str(final_path), "is_new": is_new, "needs_confirm": needs_confirm}
                )
            if needs_confirm:
                confirm_ids.append(book_id)
            if is_new:
                clean = auto_ok and not needs_confirm
                review.append({
                    "book_id": book_id,
                    "title": ident.title,
                    "author": ident.author,
                    "completion": ident.completion,
                    "file": final_path.name,
                    "origin": path.name,
                    "ok": clean,
                    "reason": "" if clean else ("；".join(ident.reasons) or "识别有疑问"),
                })

            task.patch(processed=processed, confirm_book_ids=confirm_ids,
                       duplicates=duplicates, failed=failed, others=others,
                       serial_updates=serial_updates)
            task.log(f"入库：{final_path.name}", action="store")

        task.patch(phase="finish", processed=processed, confirm_book_ids=confirm_ids,
                   duplicates=duplicates, failed=failed, others=others,
                   review_books=review, serial_updates=serial_updates)
        task.progress(88, "文件已入库，准备收尾")

    # ---------- 阶段 3：收尾 ----------
    def _phase_finish(self, task: TaskContext) -> None:
        payload = task.payload
        source = Path(payload.get("source", ""))
        archive_moved = ""
        payload_processed = payload.get("processed") or []
        payload_novels = payload.get("novels") or []
        payload_duplicates = payload.get("duplicates") or []

        if source.exists():
            if is_archive_file(source):
                all_duplicate = (
                    not payload_processed
                    and not payload.get("failed")
                    and bool(payload_duplicates)
                    and not payload.get("extract_errors")
                )
                if all_duplicate:
                    # 整包的书库里全都有：这包没有新内容，但也不能直接删，
                    # 挪进「已处理\_重复」留个底，监控目录才能腾干净。
                    try:
                        dest = self.ctx.config.dir("processed") / "_重复" / source.name
                        moved = self.ctx.safety.move(
                            source, dest, reason="整包内容全部已在书库，原包移入已处理\\_重复",
                            task_id=task.task_id,
                        )
                        archive_moved = str(moved)
                        task.log(
                            f"整包 {len(payload_duplicates)} 个文件全是重复，原包已移到已处理\\_重复",
                            action="archive_all_duplicates",
                        )
                    except SafetyError as exc:
                        task.log(f"原包移动失败：{exc}", action="archive_move_failed", level="WARNING")
                else:
                    ok, message = check_archive_delete_conditions(
                        extract_ok=not payload.get("extract_errors"),
                        files_valid=bool(payload_processed) or not payload_novels,
                        post_done=bool(payload_processed) or not payload_novels,
                    )
                    if ok:
                        try:
                            moved = self.ctx.safety.to_pending_delete(
                                source, reason="解压完成且已入库，等待手动确认删除",
                                task_id=task.task_id,
                                extra={"task_id": task.task_id, "novels": len(payload_novels)},
                            )
                            archive_moved = str(moved)
                            task.log("原始压缩包已移入待删除区", action="archive_pending_delete")
                        except SafetyError as exc:
                            task.log(f"原包进入待删除区失败：{exc}", action="archive_pending_failed", level="ERROR")
                    else:
                        task.log(f"原包保留：{message}", action="archive_keep", level="WARNING")
            else:
                try:
                    dest = self.ctx.config.dir("processed") / source.name
                    moved = self.ctx.safety.move(source, dest, reason="导入处理完成", task_id=task.task_id)
                    task.log(f"原始文件已移入已处理目录：{moved.name}", action="source_processed")
                except SafetyError as exc:
                    task.log(f"原始文件移动失败：{exc}", action="source_move_failed", level="WARNING")

        temp_dir = Path(payload.get("temp_dir") or "")
        if temp_dir.exists() and self.ctx.safety.is_inside(temp_dir, self.ctx.config.dir("temp")):
            try:
                self.ctx.safety.cleanup_temp_task_dir(temp_dir, task.task_id)
            except Exception:  # noqa: BLE001
                pass

        processed = payload.get("processed") or []
        failed = payload.get("failed") or []
        summary = {
            "books": len({item["book_id"] for item in processed}),
            "files": len(processed),
            "duplicates": len(payload.get("duplicates") or []),
            "others": len(payload.get("others") or []),
            "failed": len(failed),
            "archive_pending_delete": archive_moved,
        }
        task.patch(summary=summary, phase="done")
        task.log(json.dumps(summary, ensure_ascii=False), action="summary")

        if not processed and failed:
            raise PipelineError("全部文件处理失败：" + "；".join(failed[:5]))

        try:
            self.ctx.importer.mark_done(task.task_id)
        except Exception:  # noqa: BLE001
            pass

        message = f"完成：{summary['books']} 本 / {summary['files']} 个文件"
        if failed:
            message += f"（{len(failed)} 个失败）"
        if summary["duplicates"] and not summary["books"]:
            message = f"整包都是重复：{summary['duplicates']} 个文件都已在书库，原包已移到已处理\\_重复"
        task.progress(100, message)

    # ---------- 辅助 ----------
    def _is_in_temp(self, path: Path) -> bool:
        return self.ctx.safety.is_inside(path, self.ctx.config.dir("temp"))

    def _move_other(self, path: Path, task: TaskContext) -> None:
        if not self._is_in_temp(path):
            return
        try:
            target = self.ctx.config.dir("processed") / "_其他"
            target.mkdir(parents=True, exist_ok=True)
            self.ctx.safety.move(path, target / path.name, reason="非小说文本，移入其他", task_id=task.task_id)
            task.log(f"非小说文本：{path.name}", action="other")
        except SafetyError as exc:
            task.log(f"其他文件移动失败：{exc}", action="other_failed", level="WARNING")

    def _make_password_recorder(self):
        def record(password: str, ok: bool, archive: Path) -> None:
            try:
                self.ctx.passwords.record_attempt(password, ok, archive)
            except Exception:
                pass
        return record
