"""多卷正文 / 番外合并（任务类型 merge）。

对应需求 12 章（多卷合并、番外合并）：
* 只合并「当前版本」里能提取出正文的文件：TXT / EPUB；PDF / MOBI / AZW 明确告诉用户不支持。
* 排序：正文按卷号（第 1 卷、第 2 卷、中/下…）→ 无卷号按文件名自然序；番外按编号。
* 输出统一 TXT：UTF-8 无 BOM + CRLF，只拼接不改写正文。
* 绝不覆盖已有文件（同名自动加 (1)(2)），写完必须回读校验，校验不过就删掉输出、不登记。
* 登记为该书独立的「合集」内容（seq 999 / 番外 998），历史单卷记录保持不动，可继续单独上传。
"""
from __future__ import annotations

import re
from pathlib import Path

from ..constants import ContentKind, LocationKind, TaskType
from ..core.logs import audit
from ..core.safety import Safety, SafetyError
from ..core.util import cn_to_int, natural_key, sha256_file
from ..db.models import Book, BookContent
from .identify import Identity
from .merger import merge_extra_files, merge_parts, verify_merged, write_txt
from .parsers.epub import parse_epub
from .parsers.txt import parse_txt, read_text

SUPPORTED_FORMATS = {"txt", "epub"}
COLLECTION_SEQ = {ContentKind.MAIN: 999, ContentKind.EXTRA: 998}
COLLECTION_TITLE = {ContentKind.MAIN: "合集", ContentKind.EXTRA: "番外合集"}
KIND_LABEL = {ContentKind.MAIN: "正文", ContentKind.EXTRA: "番外"}

VOLUME_NO_RE = re.compile(r"第\s*([0-9０-９零一二三四五六七八九十百两]{1,6})\s*[卷部册集篇]")
BARE_NO_RE = re.compile(r"([0-9０-９零一二三四五六七八九十百两]{1,6})")


def volume_number(label: str) -> int:
    """从“第 3 卷 / 第三部 / 卷 12”里取卷号，取不到返回 0。"""
    text = (label or "").strip()
    for pattern in (VOLUME_NO_RE, BARE_NO_RE):
        match = pattern.search(text)
        if match:
            number = cn_to_int(match.group(1))
            if number:
                return number
    return 0


class MergeService:
    """合并请求的收集与提交（真正干活的是任务中心里的 MergePipeline）。"""

    def __init__(self, ctx):
        self.ctx = ctx

    # ---------- 可合并清单 ----------
    def candidates(self, book_id: str) -> list[dict]:
        rows: list[dict] = []
        with self.ctx.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                return []
            for content in book.contents:
                current = next((f for f in content.files if f.is_current), None)
                fmt, local_path, chars, name = "", "", 0, ""
                if current is not None:
                    fmt = (current.format or "").lower()
                    chars = current.chars or 0
                    name = current.current_name or current.original_name or ""
                    loc = next((l for l in current.locations if l.kind == LocationKind.LOCAL), None)
                    local_path = loc.path if loc is not None else ""
                label = ((current.volume_info if current else "") or content.title or Path(name).stem).strip()
                available = bool(
                    current is not None
                    and local_path
                    and Path(local_path).is_file()
                    and fmt in SUPPORTED_FORMATS
                )
                if current is None:
                    reason = "没有当前版本文件"
                elif not local_path or not Path(local_path).is_file():
                    reason = "本地文件不存在（可能已被清理，需重新导入）"
                elif fmt not in SUPPORTED_FORMATS:
                    reason = f"{fmt.upper() or '未知格式'} 无法提取正文，暂不支持合并"
                else:
                    reason = "可合并"
                rows.append(
                    {
                        "content_id": content.content_id,
                        "kind": content.kind,
                        "content_title": content.title,
                        "seq": content.seq,
                        "label": label or "（未命名）",
                        "name": name,
                        "format": fmt,
                        "chars": chars,
                        "file_id": current.file_id if current else "",
                        "path": local_path,
                        "available": available,
                        "reason": reason,
                        "volume_no": volume_number(label),
                    }
                )
        rows.sort(key=lambda r: (0 if r["kind"] == ContentKind.MAIN else 1, r["seq"], r["volume_no"],
                                 natural_key(r["label"])))
        return rows

    # ---------- 默认输出 ----------
    def default_output(self, book_id: str, mode: str = ContentKind.MAIN) -> Path:
        detail = self.ctx.library.book_detail(book_id) or {}
        title = (detail.get("title") or "未命名").strip()
        author = (detail.get("author") or "").strip()
        suffix = "（番外合集）" if mode == ContentKind.EXTRA else "（合集）"
        stem = f"{title} - {author}{suffix}" if author else f"{title}{suffix}"
        return self.ctx.config.dir("library") / f"{stem}.txt"

    # ---------- 提交 ----------
    def enqueue(self, book_id: str, content_ids: list[str], out_path: str | Path,
                mode: str = ContentKind.MAIN, include_headings: bool = True,
                auto_upload: bool = False) -> str:
        if not content_ids:
            raise ValueError("请至少选择一卷内容")
        payload = {
            "book_id": book_id,
            "content_ids": [str(cid) for cid in content_ids],
            "out_path": str(out_path),
            "mode": mode,
            "include_headings": bool(include_headings),
            "auto_upload": bool(auto_upload),
        }
        return self.ctx.task_center.submit(TaskType.MERGE, payload, priority=200)


class MergePipeline:
    """任务类型 merge 的处理体。"""

    def __init__(self, ctx):
        self.ctx = ctx

    # ---------- 入口 ----------
    def __call__(self, task) -> None:  # noqa: ANN001 - TaskContext
        payload = dict(task.payload)
        book_id = payload.get("book_id") or ""
        content_ids = [str(cid) for cid in (payload.get("content_ids") or [])]
        mode = payload.get("mode") or ContentKind.MAIN
        include_headings = bool(payload.get("include_headings", True))
        if not book_id or not content_ids:
            raise ValueError("合并任务缺少书目或卷目")

        task.progress(4, "核对各卷的本地文件")
        metas, skipped = self._metadata(task, content_ids)
        if not metas:
            raise ValueError("所选内容都没有可读取的本地 TXT / EPUB 文件，未做任何改动" +
                             (f"（{skipped[0]}）" if skipped else ""))

        task.progress(20, f"读取 {len(metas)} 段正文")
        items, read_skipped = self._read_all(task, metas)
        skipped.extend(read_skipped)
        if not items:
            raise ValueError("正文读取结果为空，已放弃合并" + (f"（{skipped[0]}）" if skipped else ""))
        if skipped:
            task.log("已跳过：" + "；".join(skipped), action="merge_skip", level="WARNING")

        task.progress(45, "拼接正文")
        if mode == ContentKind.EXTRA:
            text, warnings = merge_extra_files(
                [
                    {
                        "name": item["name"],
                        "title": item["label"] if include_headings else "",
                        "text": item["text"],
                    }
                    for item in items
                ]
            )
            for warning in warnings:
                task.log(warning, action="merge_order", level="WARNING")
        else:
            ordered = sorted(items, key=lambda it: (it["volume_no"], it["seq"], natural_key(it["label"])))
            text = merge_parts(
                [
                    {"title": it["label"] if include_headings else "", "text": it["text"], "order": index}
                    for index, it in enumerate(ordered)
                ],
                include_headings=include_headings,
            )

        if not text.strip():
            raise ValueError("合并结果为空，已放弃（所选文件正文都为空）")

        out = Path(payload.get("out_path") or self.ctx.merge.default_output(book_id, mode))
        if out.exists():
            out = Safety.unique_path(out)
            task.patch(out_path=str(out))
        out.parent.mkdir(parents=True, exist_ok=True)
        ok, message = self.ctx.safety.ensure_free_space(out.parent, len(text.encode("utf-8")) * 2 + 4096)
        if not ok:
            raise ValueError(message)

        task.progress(70, "写入合并文件")
        write_txt(out, text)

        longest = max(len(item["text"].strip()) for item in items)
        verified, verify_message = verify_merged(out, max(1, int(longest * 0.95)))
        if not verified:
            out.unlink(missing_ok=True)
            raise ValueError(f"合并结果校验未通过（{verify_message}），已删除输出文件，书库未登记")

        task.progress(86, "登记到书库")
        file_id = self._register(book_id, out, mode, len(items))
        payload["merged_chars"] = len(text)
        payload["merged_parts"] = len(items)
        payload["skipped"] = skipped
        task.patch(**{key: payload[key] for key in ("merged_chars", "merged_parts", "skipped")})
        audit(self.ctx.db, "merge", "done", f"合并 {len(items)} 段 → {out.name}（{len(text):,} 字）",
              task_id=task.task_id)

        if payload.get("auto_upload"):
            account_id = self.ctx.upload._primary_id()
            if account_id:
                self.ctx.task_center.submit(
                    TaskType.UPLOAD, {"file_id": file_id, "account_id": account_id}, priority=300
                )
                task.log(f"已把 {out.name} 加入上传队列", action="auto_upload")
            else:
                task.log("没有可用的主网盘账户，合并结果只登记到书库", action="auto_upload_skip", level="WARNING")

        task.progress(100, f"已生成 {out.name}（{len(text):,} 字）")

    # ---------- 内部 ----------
    def _metadata(self, task, content_ids: list[str]) -> tuple[list[dict], list[str]]:
        metas: list[dict] = []
        skipped: list[str] = []
        with self.ctx.db.session() as s:
            for cid in content_ids:
                task.checkpoint()
                content = s.get(BookContent, cid)
                if content is None:
                    skipped.append("卷目已不存在")
                    continue
                label_hint = content.title or cid
                current = next((f for f in content.files if f.is_current), None)
                if current is None:
                    skipped.append(f"{label_hint}：没有当前版本")
                    continue
                fmt = (current.format or "").lower()
                if fmt not in SUPPORTED_FORMATS:
                    skipped.append(f"{label_hint}：{fmt.upper() or '未知格式'} 暂不支持正文提取")
                    continue
                loc = next((l for l in current.locations if l.kind == LocationKind.LOCAL), None)
                if loc is None or not Path(loc.path).is_file():
                    skipped.append(f"{label_hint}：本地文件不存在")
                    continue
                label = ((current.volume_info or "") or content.title or Path(loc.path).stem).strip()
                metas.append(
                    {
                        "content_id": cid,
                        "format": fmt,
                        "path": loc.path,
                        "label": label or Path(loc.path).stem,
                        "name": current.current_name or current.original_name or Path(loc.path).name,
                        "seq": content.seq or 0,
                        "volume_no": volume_number(label),
                    }
                )
        return metas, skipped

    def _read_all(self, task, metas: list[dict]) -> tuple[list[dict], list[str]]:
        items: list[dict] = []
        skipped: list[str] = []
        total = max(1, len(metas))
        for index, meta in enumerate(metas):
            task.checkpoint()
            path = Path(meta["path"])
            if meta["format"] == "epub":
                parsed = parse_epub(path)
                text = parsed.text or ""
            else:
                text, _encoding = read_text(path)
            if not text.strip():
                skipped.append(f"{meta['label']}：正文为空或解析失败")
                task.log(f"{meta['label']}：正文为空或解析失败，已跳过", action="merge_skip", level="WARNING")
                continue
            items.append({**meta, "text": text})
            task.progress(20 + int(24 * (index + 1) / total), f"读取 {meta['label']}")
        return items, skipped

    def _register(self, book_id: str, out: Path, mode: str, parts: int) -> str:
        seq = COLLECTION_SEQ.get(mode, COLLECTION_SEQ[ContentKind.MAIN])
        title = COLLECTION_TITLE.get(mode, COLLECTION_TITLE[ContentKind.MAIN])
        with self.ctx.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                raise ValueError("书库中找不到这本书，合并文件已保留在磁盘但未登记")
            book_title, book_author = book.title, book.author
            content = (
                s.query(BookContent)
                .filter(
                    BookContent.book_id == book_id,
                    BookContent.kind == ContentKind.MAIN,
                    BookContent.seq == seq,
                )
                .first()
            )
            if content is None:
                content = BookContent(book_id=book_id, kind=ContentKind.MAIN, seq=seq, title=title)
                s.add(content)
                s.flush()
            else:
                content.title = title
                for row in content.files:
                    row.is_current = False
                    for loc in list(row.locations):
                        if loc.kind == LocationKind.LOCAL and loc.path == str(out):
                            s.delete(loc)
                s.flush()
            content_id = content.content_id

        parsed = parse_txt(out)
        ident = Identity(
            title=book_title,
            author=book_author,
            kind=ContentKind.MAIN,
            version_tags=["合并"],
            volume_label=title,
        )
        file_id = self.ctx.library.add_file(
            content_id,
            parsed,
            ident,
            out,
            current_name=out.name,
            original_name=out.name,
            source_ref=f"merge:{mode}:{parts}",
            is_current=True,
        )
        size = out.stat().st_size
        digest = sha256_file(out)
        self.ctx.library.set_file_sha(file_id, digest, size)
        self.ctx.library.add_location(
            file_id, LocationKind.LOCAL, str(out), state="verified", size=size, sha256=digest, note="合并产物"
        )
        return file_id
