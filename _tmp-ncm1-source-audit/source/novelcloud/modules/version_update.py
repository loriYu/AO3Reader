"""完结/连载版本更新链路。

用户确认“保留新版”后，按下面顺序执行，任何一步失败都尽量不先删旧数据：

1. 新版本地文件归位到书名目录；
2. 上传新版到当前完结状态对应目录并回读校验；
3. 替换 ZIP 归档条目（同包原子重写，跨包先写新包再删旧包）；
4. 数据库把新版设为当前版、更新完结状态；
5. 最后删旧版云端文件、本地文件和数据库记录。

没有主网盘账户或云端上传失败时，只跳过云端更新，本地书库和 ZIP 仍按新版处理；
旧云端记录会以 ``stale`` 形式挂在新版文件上，等下次清理。
"""
from __future__ import annotations

import time
from pathlib import Path

from ..constants import Completion, LocationKind, TaskType
from ..core.logs import audit
from ..core.util import force_unlink, human_size, sha256_file
from ..db.models import Book, BookContent, BookFile, FileLocation
from .adclean import is_ad_line
from .archiver import ARCHIVE_EPUB_PACKAGE, ArchiveError, category_for_completion, letter_for_title
from .dup_scan import containment
from .naming import build_name, sanitize, strip_version_tags
from .parsers.txt import CHAPTER_RE
from .preview import read_head
from .reasons import CATEGORY_VERSION, drop_category, split_reasons
from .upload import ROOT_DIR, UploadPipeline, UploadRouter, mark_local_verified

# 临时安全闸门：完整任务代次 fencing（generation/epoch + 条件删除 + 身份快照比对）落地前，
# 版本更新链路不自动删除正式路径上的旧云对象，远端对象一律保留待人工核对。
# 后端现状（待隔离环境核查）：WebDAV/S3 的 stat 可取 size / ETag / Last-Modified，
# 但 delete 均未携带 If-Match / versionId 条件头；台账 FileLocation 也未存 ETag/修改时间快照，
# 无法证明当前远端对象仍是原任务认定的旧对象。fencing 完成并补齐身份快照后再置 True。
GUARDRAIL_CLOUD_DELETE_ENABLED = False

PHASE_TEXT = "版本更新"

# 首章正文重合 ≥0.97、书末正文 ≥0.95、字节差 ≤15%、完结状态没变，就是同一版被加了
# 广告/插图/站点尾巴，不是真的更新；这种不归位、不上传，直接判「不用更新」。
SAME_EDITION_BODY = 0.97
SAME_EDITION_TAIL = 0.95
SAME_EDITION_SIZE_DIFF = 0.15


class SameEditionSkip(ValueError):
    """新版和当前版正文一致，只是广告/排版差异，不当作版本更新。"""


class VersionUpdateService:
    """给界面用的提交入口。"""

    def __init__(self, ctx):
        self.ctx = ctx
        self._active_cache: tuple[float, set[str]] = (0.0, set())

    def active_book_ids(self) -> set[str]:
        """已经提交、但还没跑完版本更新的书；待整理页要先把它们藏起来。"""
        now = time.monotonic()
        stamp, cached = self._active_cache
        if now - stamp < 2.0:
            return set(cached)
        ids = self.ctx.task_center.active_target_ids(TaskType.VERSION_UPDATE, "book_id")
        self._active_cache = (now, set(ids))
        return ids

    def enqueue(self, book_id: str, keep_file_id: str, drop_file_id: str,
                completion: str = "", account_id: int | None = None,
                drop_file_ids: list[str] | None = None,
                skip_cloud: bool = False) -> str:
        ids = [str(x) for x in (drop_file_ids or [drop_file_id]) if str(x)]
        if not ids:
            raise ValueError("版本更新任务缺少要删除的旧版本")
        account = account_id or 0
        with self.ctx.db.session() as s:
            book = s.get(Book, book_id)
            title = book.title if book else ""
        task_id = self.ctx.task_center.submit(
            TaskType.VERSION_UPDATE,
            {
                "book_id": book_id,
                "title": title,
                "keep_file_id": keep_file_id,
                "drop_file_id": ids[0],
                "drop_file_ids": ids,
                "completion": completion or "",
                "account_id": account or 0,
                "skip_cloud": bool(skip_cloud),
            },
            priority=300,
        )
        self._active_cache = (0.0, set())
        return task_id

    def enqueue_keep(self, book_id: str, keep_file_id: str,
                     completion: str = "", account_id: int | None = None,
                     skip_cloud: bool = False) -> str:
        """待整理版本对比用：保留这版，同一章节里的其余版全部交给更新任务删。"""
        with self.ctx.db.session() as s:
            keep = s.get(BookFile, keep_file_id)
            if keep is None:
                raise ValueError("要保留的版本不存在")
            drops = [f.file_id for f in keep.content.files if f.file_id != keep_file_id]
        if not drops:
            raise ValueError("这本书只有一版，没有可清理的旧版本")
        return self.enqueue(book_id, keep_file_id, drops[0], completion=completion,
                            account_id=account_id, drop_file_ids=drops,
                            skip_cloud=skip_cloud)

    def enqueue_keep_bulk(self, picks: list[dict], *, skip_cloud: bool = False,
                          account_id: int | None = None) -> dict:
        """批量定版：一次提交几十/几百本，归档按包合并重写（同包只写一次）。

        picks 每项：{"book_id":..., "keep_file_id":..., "completion": optional}
        """
        items: list[dict] = []
        skipped: list[str] = []
        for pick in picks:
            book_id = str(pick.get("book_id") or "")
            keep_id = str(pick.get("keep_file_id") or "")
            if not book_id or not keep_id:
                skipped.append(book_id or "（缺保留版）")
                continue
            with self.ctx.db.session() as s:
                keep = s.get(BookFile, keep_id)
                if keep is None:
                    skipped.append(f"{book_id}（保留版不存在）")
                    continue
                drops = [f.file_id for f in keep.content.files if f.file_id != keep_id]
                if not drops:
                    skipped.append(f"{book_id}（只有一版）")
                    continue
                items.append({
                    "book_id": book_id,
                    "title": keep.content.book.title if keep.content and keep.content.book else "",
                    "keep_file_id": keep_id,
                    "drop_file_id": drops[0],
                    "drop_file_ids": drops,
                    "completion": str(pick.get("completion") or ""),
                })
        if not items:
            raise ValueError("这批书都没有可清理的旧版本")
        account = account_id or 0
        task_id = self.ctx.task_center.submit(
            TaskType.VERSION_UPDATE,
            {
                "items": items,
                "account_id": account or 0,
                "skip_cloud": bool(skip_cloud),
            },
            priority=300,
        )
        self._active_cache = (0.0, set())
        return {"task_id": task_id, "accepted": len(items), "skipped": skipped}

    def discard_candidate(self, file_id: str, *, task_id: str = "") -> dict:
        """保留旧版时，彻底删掉这次导入的新候选文件（不碰当前版和云端）。"""
        safety = getattr(self.ctx, "safety", None)
        local_paths: list[Path] = []
        with self.ctx.db.session() as s:
            file_row = s.get(BookFile, file_id)
            if file_row is None:
                return {"deleted": False, "reason": "文件记录不存在"}
            if file_row.is_current:
                return {"deleted": False, "reason": "该文件是当前版，不能当候选删除"}
            for loc in file_row.locations:
                if loc.kind == LocationKind.LOCAL and Path(loc.path).is_file():
                    local_paths.append(Path(loc.path))
            content = file_row.content
            book = content.book if content else None
            title = book.title if book else ""
            s.delete(file_row)
            if content is not None and not content.files:
                book_id = content.book_id
                s.delete(content)
                if book is not None and not book.contents:
                    s.delete(book)
            s.flush()
        removed = 0
        failed = []
        for path in local_paths:
            if safety is None:
                try:
                    force_unlink(path)
                    removed += 1
                except OSError as exc:
                    failed.append(f"{path.name}：{exc}")
                continue
            try:
                moved = safety.to_pending_delete(path, f"{PHASE_TEXT}：舍弃新候选", task_id=task_id)
                safety.delete_pending(moved, f"{PHASE_TEXT}：舍弃新候选", task_id=task_id)
                removed += 1
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{path.name}：{exc}")
        audit(self.ctx.db, "version_update", "discard_candidate",
              f"舍弃新候选《{title}》：删文件 {removed} 个", level="WARNING",
              detail="；".join(failed) or "")
        return {"deleted": True, "removed": removed, "failed": failed, "title": title}


class VersionUpdatePipeline:
    """任务类型 version_update 的处理体。"""

    def __init__(self, ctx):
        self.ctx = ctx

    def __call__(self, task) -> None:  # noqa: ANN001 - TaskContext
        payload = task.payload
        items = [item for item in (payload.get("items") or []) if isinstance(item, dict)]
        if not items:
            ctx = self._prepare(task, payload)
            try:
                entry = self.ctx.archive.replace_book_entry(
                    ctx["book_id"], ctx["archive_row"], progress=ctx["archive_progress"])
            except ArchiveError as exc:
                raise ValueError(f"ZIP 归档更新失败，旧版暂不删除：{exc}") from exc
            task.progress(70, "归档条目已替换")
            ctx["entry"] = entry
            self._finalize(task, ctx)
            return
        self._run_batch(task, payload, items)

    def _already_finalized(self, item: dict) -> bool:
        """这本书是不是在上一次运行里已经定版完了（新版是当前版、旧版记录已删）。"""
        keep_id = str(item.get("keep_file_id") or "")
        drop_ids = [str(x) for x in (item.get("drop_file_ids") or []) if str(x)]
        if not drop_ids:
            first = str(item.get("drop_file_id") or "")
            drop_ids = [first] if first else []
        if not keep_id or not drop_ids:
            return False
        try:
            with self.ctx.db.session() as s:
                keep = s.get(BookFile, keep_id)
                if keep is None or not keep.is_current:
                    return False
                return all(s.get(BookFile, fid) is None for fid in drop_ids)
        except Exception:  # noqa: BLE001 - 查询失败就当没完成，正常流程再判一次
            return False

    def _run_batch(self, task, payload: dict, items: list[dict]) -> None:  # noqa: ANN001
        """批量定版：先逐本准备，归档按包合并成一次重写，再逐本收尾。

        以前 20 本落在同一个包里就要把几百 MB 的包复制 20 遍，F 盘就是这么被写满的。
        """
        total = len(items)
        prepared: list[dict] = []
        failed: list[str] = []
        skipped: list[str] = []
        resumed = 0
        for index, item in enumerate(items, 1):
            merged = dict(payload)
            merged.pop("items", None)
            merged.update(item)
            view = _TaskView(task, index, total, str(item.get("title") or ""), 0, 50)
            # 程序重启后任务会从第 1 本重跑；已经定版过的（新版是当前版、旧版记录已删）
            # 直接跳过，不然会把上传好的书再传一遍、白等几十分钟。
            if self._already_finalized(item):
                resumed += 1
                task.progress(int(index / max(1, total) * 50), f"已准备 {index}/{total} 本（续跑）")
                continue
            try:
                prepared.append(self._prepare(view, merged))
            except SameEditionSkip as exc:
                name = item.get("title") or item.get("book_id") or "?"
                skipped.append(f"{name}：{exc}")
                view.log(f"同版跳过《{name}》：{exc}", action="version_same_edition_skip")
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{item.get('title') or item.get('book_id') or '?'}：{exc}")
                view.log(f"准备失败，跳过：{exc}", action="version_batch_skip", level="WARNING")
            task.progress(int(index / max(1, total) * 50), f"已准备 {index}/{total} 本")

        if not prepared:
            if resumed and not skipped and not failed:
                task.progress(100, f"上次已全部定版：{resumed} 本，本次无需重做")
                task.log(f"续跑：{resumed} 本在上次运行里已完成，本次全部跳过",
                         action="version_batch_resume_all")
                return
            if skipped:
                task.progress(100, f"全部是同一版：{len(skipped)} 本，未上传、未改文件")
                task.log(f"同版跳过 {len(skipped)} 本，没有需要更新的版本",
                         action="version_batch_same_edition")
                return
            raise ValueError("这批书一本都没准备好：" + "；".join(failed[:5]))

        task.progress(55, f"按包合并重写归档（{len(prepared)} 本）")

        def archive_progress(pct: int, msg: str) -> None:
            task.progress(55 + int(max(0, min(100, pct)) * 0.25), msg)

        try:
            entries = self.ctx.archive.replace_book_entries(
                [ctx["archive_row"] for ctx in prepared], progress=archive_progress)
        except (ArchiveError, Exception) as exc:  # noqa: BLE001
            raise ValueError(f"ZIP 归档批量更新失败，这批书的旧版都还没删：{exc}") from exc

        for index, ctx in enumerate(prepared, 1):
            view = _TaskView(task, index, len(prepared), ctx["title"], 80, 100)
            ctx["entry"] = entries.get(str(ctx["book_id"])) or {"archive": ctx["archive_rel"]}
            try:
                self._finalize(view, ctx)
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{ctx['title']}：{exc}")
                view.log(f"收尾失败：{exc}", action="version_batch_finalize_failed", level="ERROR")
            task.progress(80 + int(index / max(1, len(prepared)) * 20),
                          f"已收尾 {index}/{len(prepared)} 本")

        # 收尾体检：版本更新自己的回读会被挂载盘缓存骗过（0 字节也判过），
        # 这里再逐本直连 WebDAV stat 核对；不一致就当场重传一次。
        try:
            from .sync_audit import audit
            report = audit(self.ctx, book_ids=[str(c["book_id"]) for c in prepared],
                           remote=True)
            bad = [a for a in report.get("anomalies", [])
                   if a.get("kind") in ("cloud_size", "zero_byte", "cloud_missing",
                                        "cloud_stat_failed")]
            fixed = 0
            if bad:
                by_book = {str(c["book_id"]): c for c in prepared}
                explicit = int(payload.get("account_id") or 0)
                for item in bad:
                    ctx = by_book.get(str(item.get("book_id") or ""))
                    if not ctx:
                        continue
                    account_id = explicit or self.ctx.upload._account_for(
                        ctx.get("new_completion"))
                    router = UploadRouter(self.ctx, account_id) if account_id else None
                    if router is None:
                        continue
                    keep_path = Path(ctx["keep_path"])
                    if not keep_path.is_file():
                        continue
                    try:
                        router.upload(keep_path, ctx["remote_path"], size=ctx["keep_size"],
                                      batch_count=1, task=task, overwrite=True,
                                      force_mount=True)
                        st = router.webdav.stat(ctx["remote_path"])
                        if st is not None and int(st.size or 0) == int(ctx["keep_size"]):
                            fixed += 1
                    except Exception as exc:  # noqa: BLE001
                        task.log(f"同步体检重传失败《{ctx['title']}》：{exc}",
                                 action="sync_audit_repair_failed", level="WARNING")
            left = len(bad) - fixed
            if left > 0:
                task.log(f"同步体检：{report.get('checked', 0)} 本，异常 {left} 个未修复"
                         f"（报告 {report.get('report_path', '')}）",
                         action="sync_audit_anomaly", level="WARNING")
            else:
                task.log(f"同步体检：{report.get('checked', 0)} 本本地/云端一致"
                         + (f"，重传修复 {fixed} 个" if fixed else ""),
                         action="sync_audit_ok")
        except Exception as exc:  # noqa: BLE001 - 体检失败不影响已完成的定版
            task.log(f"同步体检没跑完：{exc}", action="sync_audit_failed", level="WARNING")

        packed = len({str(e.get("archive") or "") for e in entries.values() if e.get("archive")})
        task.patch(batch_total=total, batch_done=len(prepared) - len(failed),
                   batch_failed=failed[:50], batch_skipped=skipped[:50],
                   batch_resumed=resumed)
        tail = f"，同版跳过 {len(skipped)} 本" if skipped else ""
        if resumed:
            tail += f"，续跑跳过 {resumed} 本已完成"
        task.progress(100, f"批量定版完成：成功 {len(prepared) - len(failed)} 本，失败 {len(failed)} 本{tail}")
        task.log(f"批量定版：{len(prepared)} 本，归档按 {packed} 个包一次写完，失败 {len(failed)} 本{tail}",
                 action="version_batch_done",
                 level=("WARNING" if failed else "INFO"))

    # ---------- 同版判定：正文一致、只是广告/排版差异 ----------
    @staticmethod
    def _head_body(path, fmt: str, inner: str = "") -> str:
        """首章正文：跳掉开头的文案/简介，从「第 1 章」之后取 1500 字。"""
        try:
            result = read_head(path, fmt or "txt", archive_inner=inner)
        except Exception:  # noqa: BLE001 - 读不到就当判不了，不影响正常更新
            return ""
        if not result.get("ok"):
            return ""
        text = (result.get("text") or "").replace("\r", "")
        match = CHAPTER_RE.search(text)
        if match:
            text = text[match.end():]
        lines = [line.strip() for line in text.split("\n")
                 if line.strip() and not is_ad_line(line)]
        return "".join(lines)[:1500]

    @staticmethod
    def _tail_bytes(path: Path, size: int = 40000) -> bytes:
        try:
            with Path(path).open("rb") as handle:
                handle.seek(0, 2)
                length = handle.tell()
                handle.seek(max(0, length - size))
                return handle.read()
        except OSError:
            return b""

    @classmethod
    def _tail_body(cls, path: Path) -> str:
        """书末正文：读最后 4 万字节，去广告行，取末尾 1500 字。"""
        raw = cls._tail_bytes(path)
        if not raw:
            return ""
        text = ""
        for encoding in ("utf-8", "gb18030"):
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if not text:
            text = raw.decode("utf-8", errors="ignore")
        lines = [line.strip() for line in text.replace("\r", "").split("\n")
                 if line.strip() and not is_ad_line(line)]
        return "".join(lines)[-1500:]

    def _drop_path(self, drop) -> Path | None:
        for loc in drop.locations:
            if loc.kind == LocationKind.LOCAL and loc.path and Path(loc.path).is_file():
                return Path(loc.path)
        for loc in drop.locations:
            if loc.kind == LocationKind.ARCHIVE and loc.path and loc.note:
                try:
                    cache = Path(self.ctx.config.dir("temp")) / "归档阅读缓存"
                    return self.ctx.archive.materialize(Path(loc.path), loc.note, cache)
                except Exception:  # noqa: BLE001
                    return None
        return None

    def _same_edition_note(self, keep, drops, keep_path: Path, keep_chapters: int,
                           keep_size: int, drop_size: int,
                           old_completion: str, new_completion: str) -> str:
        """同一版的判定；返回说明文字，不是同一版返回空串。

        判定条件（全部满足才算）：
        * 完结状态没变（完结/未完切换是真变化，不能跳）；
        * 新旧字节数相差不超过 15%（只多了广告/插图/站点尾巴）；
        * 首章正文 1500 字的 4 字片段重合 ≥ 0.97；
        * 书末正文 1500 字的重合 ≥ 0.95（保证不是「前面一样、后面换成别的番外」）。

        不再要求章节数完全相等：并章/拆章/广告里夹「第 X 章」都会让章数对不上，
        但首章和末尾正文一致就说明是同一版。
        """
        if old_completion != new_completion:
            return ""
        if not drops:
            return ""
        if not keep_size or not drop_size:
            return ""
        if abs(keep_size - drop_size) / max(keep_size, drop_size) > SAME_EDITION_SIZE_DIFF:
            return ""
        keep_head = self._head_body(keep_path, keep.format or "txt")
        keep_tail = self._tail_body(keep_path)
        if not keep_head or not keep_tail:
            return ""
        head_scores: list[float] = []
        tail_scores: list[float] = []
        for drop in drops:
            if int(drop.chars or 0) <= 0:
                return ""
            drop_path = self._drop_path(drop)
            if drop_path is None:
                return ""
            drop_head = self._head_body(drop_path, drop.format or "txt")
            drop_tail = self._tail_body(drop_path)
            if not drop_head or not drop_tail:
                return ""
            head_scores.append(containment(keep_head, drop_head))
            tail_scores.append(containment(keep_tail, drop_tail))
        if not head_scores or min(head_scores) < SAME_EDITION_BODY:
            return ""
        if min(tail_scores) < SAME_EDITION_TAIL:
            return ""
        diff = abs(keep_size - drop_size) / max(keep_size, drop_size) * 100
        return (f"同一版：首章正文重合 {min(head_scores):.2f}、书末重合 {min(tail_scores):.2f}，"
                f"字节差 {diff:.1f}%（只是广告/排版差异），不用更新")

    def _skip_same_edition(self, book_id: str, keep_id: str, note: str) -> None:
        """判为同一版：当前版不动，多余副本移进回收站，不上传、不改 ZIP。

        删除只发生在正常版本定版（_finalize）里；这里既然判定「不用更新」，
        就不该再删任何东西，副本挪 `_回收站/_连载旧版/<书名>/` 留个后路。
        """
        try:
            with self.ctx.db.session() as s:
                book = s.get(Book, book_id)
                files = [f for content in book.contents for f in content.files]
                current_id = next((f.file_id for f in files if f.is_current), "")
                extras = [f.file_id for f in files if f.file_id != current_id]
        except Exception:  # noqa: BLE001
            return
        for extra in extras:
            try:
                self.ctx.library.apply_serial_choice(
                    book_id, current_id, extra,
                    safety=self.ctx.safety,
                    library_root=self.ctx.library.library_root,
                )
            except Exception:  # noqa: BLE001 - 单个副本挪不动也不能影响「不上传」这个结论
                continue
        try:
            self.ctx.library.clear_version_reasons(book_id)
        except Exception:  # noqa: BLE001
            pass
        try:
            with self.ctx.db.session() as s:
                keep = s.get(BookFile, keep_id)
                if keep is not None:
                    keep.compare_note = note[:255]
        except Exception:  # noqa: BLE001
            pass

    def _prepare(self, task, payload: dict) -> dict:  # noqa: ANN001 - TaskContext
        book_id = str(payload.get("book_id") or "")
        keep_id = str(payload.get("keep_file_id") or "")
        skip_cloud = bool(payload.get("skip_cloud"))
        drop_ids = [str(x) for x in (payload.get("drop_file_ids") or []) if str(x)]
        if not drop_ids:
            first = str(payload.get("drop_file_id") or "")
            drop_ids = [first] if first else []
        if not book_id or not keep_id or not drop_ids:
            raise ValueError("版本更新任务缺少 book_id / keep_file_id / drop_file_id")
        task.progress(5, "读取新旧版本信息")

        with self.ctx.db.session() as s:
            book = s.get(Book, book_id)
            keep = s.get(BookFile, keep_id)
            drops = [s.get(BookFile, fid) for fid in drop_ids]
            if book is None or book.deleted_at is not None:
                raise ValueError("书籍不存在或已在回收站")
            if keep is None or any(drop is None for drop in drops):
                raise ValueError("新旧版本记录不存在")
            if keep.file_id in drop_ids:
                raise ValueError("要保留的版本不能同时当旧版删除")
            if keep.content.book_id != book_id or any(
                    drop.content.book_id != book_id for drop in drops):
                raise ValueError("新旧版本不属于同一本书")
            keep_loc = next(
                (loc for loc in keep.locations
                 if loc.kind == LocationKind.LOCAL and Path(loc.path).is_file()),
                None,
            )
            keep_from_archive = False
            if keep_loc is not None:
                keep_path = Path(keep_loc.path)
            else:
                archive_loc = next(
                    (loc for loc in keep.locations
                     if loc.kind == LocationKind.ARCHIVE and loc.state == "verified"
                     and loc.path and loc.note),
                    None,
                )
                if archive_loc is None:
                    raise ValueError("新版本地文件不存在，也没有可用的 ZIP 归档副本")
                try:
                    cache = Path(self.ctx.config.dir("temp")) / "归档阅读缓存"
                    keep_path = self.ctx.archive.materialize(
                        Path(archive_loc.path), archive_loc.note, cache)
                except Exception as exc:  # noqa: BLE001
                    raise ValueError(f"新版只存在 ZIP 归档，临时解出失败：{exc}") from exc
                keep_from_archive = True
            keep_name = keep.current_name or keep.original_name or keep_path.name
            keep_size = int((keep_loc.size if keep_loc is not None else 0)
                            or keep.size or keep_path.stat().st_size)
            keep_sha = keep.sha256 or ((keep_loc.sha256 if keep_loc is not None else "")
                                       or sha256_file(keep_path))
            keep_format = (keep.format or keep_path.suffix.lstrip(".") or "txt").lower()
            keep_kind = keep.content.kind or "main"
            keep_seq = int(keep.update_seq or 0)
            title = book.title
            # 最终文件名按书名/作者/版本标签重建，绝不把 Safety 防重名的“(1)”带进云端或 ZIP
            final_name = build_name(
                title, book.author or "",
                [t for t in (keep.version_tag or "").split("、") if t],
                keep_kind, keep_format,
            )
            old_completion = book.completion or Completion.UNKNOWN
            new_completion = str(payload.get("completion") or old_completion)
            drop_cloud_map: dict[str, tuple] = {}
            drop_local_map: dict[str, Path] = {}
            drop_size = 0
            for drop in drops:
                drop_size += int(drop.size or 0)
                for loc in drop.locations:
                    if loc.kind == LocationKind.CLOUD and loc.path:
                        drop_cloud_map.setdefault(
                            loc.path, (loc.path, int(loc.size or 0), loc.account_id, loc.note or ""))
                    elif loc.kind == LocationKind.LOCAL and Path(loc.path).is_file():
                        drop_local_map.setdefault(str(Path(loc.path)), Path(loc.path))
            drop_cloud = list(drop_cloud_map.values())
            drop_local = list(drop_local_map.values())

            # 先判「是不是同一版」：章节数一样、完结状态没变、字节差 15% 以内，
            # 再读两边开头比正文。正文一致就是同一版加了广告/插图，不必更新。
            same_note = ""
            if not bool(payload.get("force_same_edition")):
                same_note = self._same_edition_note(
                    keep=keep, drops=drops, keep_path=keep_path,
                    keep_chapters=int(keep.chapter_count or 0),
                    keep_size=int(keep_size or 0), drop_size=int(drop_size or 0),
                    old_completion=str(old_completion or ""), new_completion=new_completion,
                )

        if same_note:
            self._skip_same_edition(book_id, keep_id, same_note)
            raise SameEditionSkip(same_note)

        task.log(
            f"版本更新《{title}》：{old_completion} → {new_completion}，"
            f"新版 {human_size(keep_size)}，旧版 {human_size(drop_size)}",
            action="version_begin",
        )
        if keep_from_archive:
            task.log("新版本地副本已归档，已先从 ZIP 临时解出再继续", action="version_archive_source")

        # 1) 新版归位到书名目录，云端和归档都用最终文件名
        home = Path(getattr(self.ctx.library, "library_root", self.ctx.library_root)) / (sanitize(title) or "未命名")
        if keep_path.parent.resolve() != home.resolve():
            target = home / final_name
            if target.exists():
                target = self.ctx.safety.unique_path(target)
            moved = self.ctx.safety.move(
                keep_path, target, reason=f"{PHASE_TEXT}：新版归位", task_id=task.task_id)
            keep_path = moved
            keep_name = moved.name
            with self.ctx.db.session() as s:
                keep = s.get(BookFile, keep_id)
                keep.current_name = keep_name
                local = next(
                    (loc for loc in keep.locations if loc.kind == LocationKind.LOCAL), None)
                if local is None:
                    s.add(FileLocation(
                        file_id=keep_id, kind=LocationKind.LOCAL, path=str(moved),
                        state=("cloud_pending" if skip_cloud else "pending"),
                        size=keep_size, sha256=keep_sha,
                    ))
                else:
                    local.path = str(moved)
                    local.size = keep_size
                    local.sha256 = keep_sha
                    local.retain_until = None
                    if skip_cloud:
                        local.state = "cloud_pending"
                    elif keep_from_archive:
                        local.state = "pending"
        task.progress(15, "新版已归位，准备上传云端")

        # 2) 上传新版并回读校验（版本更新明确允许覆盖同路径旧文件）
        account_id = 0
        if not skip_cloud:
            account_id = int(payload.get("account_id") or 0) or self.ctx.upload._account_for(new_completion)
        client = None
        remote_path = ""
        cloud_ok = False
        if skip_cloud:
            task.progress(20, "仅本地模式：跳过云端上传")
            task.log("仅本地模式：先替换本地文件与 ZIP，云端留到连 Wi-Fi 后批量传",
                     action="version_cloud_deferred", level="WARNING")
        if account_id:
            router = UploadRouter(self.ctx, account_id)
            client = router.webdav
            remote_dir = UploadPipeline._remote_dir(new_completion, title)
            # 云端名去掉「更N/完结」纯版本标记：连载更新走同一个路径覆盖，
            # 一本书在云端永远只留一份；本地/ZIP 仍用带版本号的 final_name。
            remote_path = f"{remote_dir}/{strip_version_tags(final_name)}"
            task.progress(20, f"上传新版到 {remote_path}")
            client.mkdirs(remote_dir)
            # 断点续跑：上次运行可能已经把这本传上去了（大小一致），再传一遍纯浪费时间。
            existing = None
            try:
                existing = client.stat(remote_path)
            except Exception:  # noqa: BLE001 - stat 失败就走正常上传
                existing = None
            if existing is not None and int(existing.size or 0) == keep_size:
                cloud_ok = True
                task.log(f"云端已有同大小文件，跳过重传：{remote_path}",
                         action="version_upload_skip", level="INFO")
                task.progress(45, f"云端已存在（{human_size(keep_size)}），跳过重传")
            else:
                # 小文件先走 WebDAV 直传：客户端队列经常「复制进挂载盘后几分钟不动」，
                # 1MB 左右直传几秒就完；直传失败再退回客户端，别让一本书卡 10 分钟。
                uploaded = False
                if keep_size <= int(getattr(router, "webdav_limit", 0) or 0):
                    try:
                        router.webdav.upload(keep_path, remote_path, overwrite=True)
                        uploaded = True
                        task.log("新版走 WebDAV 直传", action="version_upload_webdav", level="INFO")
                    except Exception as exc:  # noqa: BLE001 - 直传失败不影响后面的客户端通道
                        task.log(f"WebDAV 直传失败，改走客户端：{exc}",
                                 action="version_upload_fallback", level="WARNING")
                if not uploaded:
                    router.upload(
                        keep_path, remote_path, size=keep_size, batch_count=1,
                        task=task, overwrite=True, force_mount=True,
                    )
                remote = client.stat(remote_path)
                if remote is None or int(remote.size or 0) != keep_size:
                    actual = int(remote.size or 0) if remote is not None else -1
                    raise ValueError(
                        f"云端回读大小不一致（远端 {actual}B / 本地 {keep_size}B），旧版暂不删除"
                    )
                cloud_ok = True
                task.progress(45, f"云端校验通过（{human_size(keep_size)}）")
                task.log(f"新版已上传：{remote_path}", action="version_upload", level="INFO")
            with self.ctx.db.session() as s:
                keep = s.get(BookFile, keep_id)
                current = next(
                    (loc for loc in keep.locations
                     if loc.kind == LocationKind.CLOUD and loc.path == remote_path),
                    None,
                )
                if current is None:
                    s.add(FileLocation(
                        file_id=keep_id, kind=LocationKind.CLOUD, path=remote_path,
                        state="verified", size=keep_size, sha256=keep_sha,
                        account_id=account_id, note=f"{PHASE_TEXT}：新版上传校验通过",
                    ))
                else:
                    current.state = "verified"
                    current.size = keep_size
                    current.sha256 = keep_sha
                for loc in keep.locations:
                    if loc.kind == LocationKind.CLOUD and loc.path != remote_path:
                        loc.state = "stale"
                # 云端已校验：本地那条「待上传」记账转正，别让底栏数字虚高
                mark_local_verified(s, keep_id)
        else:
            if not skip_cloud:
                task.log("没有主网盘账户，跳过云端更新；本地和 ZIP 仍按新版处理",
                         action="version_no_cloud", level="WARNING")

        # 3) 替换 ZIP 归档条目：新版先写进去，旧包条目随后删除
        category = category_for_completion(new_completion)
        letter = letter_for_title(title)
        archive_rel = (
            ARCHIVE_EPUB_PACKAGE if keep_format == "epub"
            else self.ctx.archive.package_for_cached(
                category, letter, book_id=book_id, size=keep_size)
        )
        package_path = self.ctx.archive.root() / archive_rel
        try:
            package_mb = package_path.stat().st_size / (1024 * 1024)
        except OSError:
            package_mb = 0
        note = f"更新 ZIP 归档：{archive_rel}"
        if package_mb >= 50:
            note += f"（要整包重写 {package_mb:.0f} MB，可能要几分钟，进度会慢慢走）"
        task.progress(55, note)

        def archive_progress(pct: int, msg: str) -> None:
            # 归档内部 0–100 映射到整条任务的 55–70，别让进度条倒退
            task.progress(55 + int(max(0, min(100, pct)) * 0.15), msg)

        archive_row = {
            "book_id": book_id,
            "title": title,
            "author": "",
            "completion": new_completion,
            "category": category,
            "letter": letter,
            "archive": archive_rel,
            "files": [{
                "file_id": keep_id,
                "name": final_name,
                "path": str(keep_path),
                "exists": True,
                "size": keep_size,
                "sha256": keep_sha,
                "format": keep_format,
                "is_current": True,
                "content_kind": keep_kind,
            }],
            "size": keep_size,
        }
        with self.ctx.db.session() as s:
            book = s.get(Book, book_id)
            archive_row["author"] = book.author if book else ""
        return {
            "book_id": book_id,
            "title": title,
            "keep_id": keep_id,
            "drop_ids": drop_ids,
            "drop_cloud": drop_cloud,
            "drop_local": drop_local,
            "keep_path": keep_path,
            "keep_name": keep_name,
            "final_name": final_name,
            "home": home,
            "keep_seq": keep_seq,
            "new_completion": new_completion,
            "remote_path": remote_path,
            "cloud_ok": cloud_ok,
            "skip_cloud": skip_cloud,
            "account_id": account_id,
            "archive_rel": archive_rel,
            "archive_row": archive_row,
            "archive_progress": archive_progress,
            "entry": {"archive": archive_rel},
        }

    def _finalize(self, task, ctx: dict) -> None:  # noqa: ANN001 - TaskContext
        """归档写完之后才落库定版：新版设为当前、旧版转待删台账、删旧版并改回规范名。"""
        book_id = ctx["book_id"]
        title = ctx["title"]
        keep_id = ctx["keep_id"]
        drop_ids = ctx["drop_ids"]
        drop_cloud = ctx["drop_cloud"]
        drop_local = ctx["drop_local"]
        keep_path = ctx["keep_path"]
        keep_name = ctx["keep_name"]
        final_name = ctx["final_name"]
        home = ctx["home"]
        keep_seq = ctx["keep_seq"]
        new_completion = ctx["new_completion"]
        remote_path = ctx["remote_path"]
        cloud_ok = ctx["cloud_ok"]
        skip_cloud = ctx["skip_cloud"]
        account_id = ctx["account_id"]
        entry = ctx["entry"]

        # 4) 数据库定版：新版设为当前、更新完结状态；旧版云端路径转成待删台账
        with self.ctx.db.session() as s:
            book = s.get(Book, book_id)
            keep = s.get(BookFile, keep_id)
            drops = [s.get(BookFile, fid) for fid in drop_ids]
            drops = [d for d in drops if d is not None]  # 同一批里被别的条目先删掉的旧版，跳过即可
            if book is None or keep is None:
                raise ValueError("数据库状态在更新过程中发生变化，未删旧版")
            for content in book.contents:
                for file_row in content.files:
                    file_row.is_current = file_row.file_id == keep_id
            keep.is_current = True
            keep.current_name = keep_name
            if skip_cloud:
                # 新版还没上传：保留版自己的旧云端记录也标成 stale，
                # 这样「待上传」能看到它，周末上传后再清旧云端。
                for loc in keep.locations:
                    if loc.kind == LocationKind.CLOUD:
                        loc.state = "stale"
                        loc.note = (f"{PHASE_TEXT}：云端延后，待批量上传｜{loc.note or ''}")[:255]
                # 归档步骤会把本地位置标成 archive_pending_delete；仅本地模式要改回待上传
                local = next(
                    (loc for loc in keep.locations if loc.kind == LocationKind.LOCAL), None)
                if local is not None:
                    local.state = "cloud_pending"
                    local.retain_until = None
            book.completion = new_completion
            book.update_seq = keep_seq
            book.update_source = "版本更新"
            book.needs_archive = False
            book.archive_name = str(entry.get("archive") or "")
            # 旧版云端路径先挂到新版文件上，删失败也不会丢台账
            for path, size, acc_id, note in drop_cloud:
                if not path or (cloud_ok and path == remote_path):
                    continue
                s.add(FileLocation(
                    file_id=keep_id, kind=LocationKind.CLOUD, path=path, state="stale",
                    size=size, account_id=acc_id or account_id or None,
                    note=(f"{PHASE_TEXT}：旧版云端待删｜{note}")[:255],
                ))
            # 待整理里“版本差异/版本比较”的原因整类清掉；其他疑问保留，别误放行。
            # 必须按分类删：对比结论那半句（「新文件更完整（章节或字数更多）」）
            # 本身不带“版本差异”，只删关键字会把它留下，书删掉旧版后只剩一版
            # 却仍挂着版本原因，就成了每次定版都多出来的“失效版本差异”。
            reasons = split_reasons(drop_category(book.confirm_reason or "", CATEGORY_VERSION))
            book.confirm_reason = "；".join(reasons)[:255]
            book.needs_confirm = bool(reasons)
            for drop in drops:
                s.delete(drop)
            s.flush()
        task.progress(80, "数据库已定版，开始清理旧版")

        # 5) 删旧版云端文件：只删旧版自己的路径，且没有别的有效记录共用
        cloud_deleted = 0
        cloud_skipped = []
        # client 是 _prepare 里的局部变量，这里要重新拿一份才能删旧云端
        client = None
        if cloud_ok and account_id:
            try:
                client = UploadRouter(self.ctx, int(account_id)).webdav
            except Exception as exc:  # noqa: BLE001
                task.log(f"拿不到云端连接，旧版云端先留着：{exc}",
                         action="version_cloud_skip", level="WARNING")
        if cloud_ok and client is not None:
            for old_path, old_size, _acc, _note in drop_cloud:
                if not old_path or old_path == remote_path:
                    continue
                with self.ctx.db.session() as s:
                    shared = (
                        s.query(FileLocation)
                        .filter(
                            FileLocation.kind == LocationKind.CLOUD,
                            FileLocation.path == old_path,
                            FileLocation.state == "verified",
                            FileLocation.file_id != keep_id,
                        )
                        .count()
                    )
                if shared:
                    cloud_skipped.append(old_path)
                    task.log(f"旧云端路径仍被其他文件使用，跳过：{old_path}", action="version_cloud_shared",
                             level="WARNING")
                    continue
                # 删除前重新核对远端对象身份：无法确认归属/大小不符则保留，不冒险删除。
                try:
                    remote = client.stat(old_path)
                except Exception as exc:  # noqa: BLE001
                    cloud_skipped.append(old_path)
                    task.log(f"无法核对旧云端对象身份，保留：{old_path}：{exc}",
                             action="version_cloud_verify_failed", level="WARNING")
                    continue
                if remote is None:
                    # 未能核对对象是否存在（探测不到或后端不支持）：保留台账，不冒险删除/清理。
                    cloud_skipped.append(old_path)
                    task.log(f"未能核对旧云端对象是否存在，保留台账：{old_path}",
                             action="version_cloud_unknown", level="WARNING")
                    continue
                if old_size and int(remote.size or 0) != int(old_size):
                    cloud_skipped.append(old_path)
                    task.log(
                        f"旧云端对象大小与台账不符（台账 {old_size} / 远端 {remote.size}），"
                        f"可能已被替换，保留：{old_path}",
                        action="version_cloud_size_mismatch", level="WARNING")
                    continue
                # 第二身份：远端 ETag / 修改时间至少一项可用；两者皆空则身份不足，保留。
                if not (getattr(remote, "etag", "") or getattr(remote, "modified", "")):
                    cloud_skipped.append(old_path)
                    task.log(f"旧云端对象缺少可用第二身份（ETag/修改时间），保留：{old_path}",
                             action="version_cloud_no_identity", level="WARNING")
                    continue
                # 临时闸门：fencing 完成前，不凭路径+大小+弱身份自动删除正式路径对象。
                if not GUARDRAIL_CLOUD_DELETE_ENABLED:
                    cloud_skipped.append(old_path)
                    task.log(
                        f"任务代次保护未完成，旧云对象暂不自动删除，保留待人工核对：{old_path}",
                        action="version_cloud_guardrail_hold", level="WARNING")
                    continue
                try:
                    client.delete(old_path)
                    cloud_deleted += 1
                    with self.ctx.db.session() as s:
                        s.query(FileLocation).filter(
                            FileLocation.file_id == keep_id,
                            FileLocation.kind == LocationKind.CLOUD,
                            FileLocation.path == old_path,
                            FileLocation.state == "stale",
                        ).delete()
                    task.log(f"已删旧版云端文件：{old_path}", action="version_cloud_delete")
                except Exception as exc:  # noqa: BLE001
                    task.log(f"旧版云端文件删除失败，保留待删台账：{old_path}：{exc}",
                             action="version_cloud_delete_failed", level="WARNING")

        # 6) 删旧版本地文件
        local_deleted = 0
        local_failed = []
        for old_path in drop_local:
            if old_path == keep_path or not old_path.exists():
                continue
            try:
                moved = self.ctx.safety.to_pending_delete(
                    old_path, f"{PHASE_TEXT}：删除旧版", task_id=task.task_id)
                self.ctx.safety.delete_pending(
                    moved, f"{PHASE_TEXT}：删除旧版", task_id=task.task_id)
                local_deleted += 1
            except Exception as exc:  # noqa: BLE001
                local_failed.append(f"{old_path.name}：{exc}")
                task.log(f"旧版本地文件删除失败：{old_path}：{exc}",
                         action="version_local_delete_failed", level="WARNING")

        # 7) 旧版文件名腾出来后再把新版改成规范名；云端/ZIP 一开始就用规范名
        if keep_path.name != final_name:
            final_path = home / final_name
            if final_path.exists():
                final_path = self.ctx.safety.unique_path(final_path)
            try:
                moved = self.ctx.safety.move(
                    keep_path, final_path,
                    reason=f"{PHASE_TEXT}：新版改回规范名", task_id=task.task_id)
                old_local = str(keep_path)
                keep_path = moved
                keep_name = moved.name
                with self.ctx.db.session() as s:
                    keep = s.get(BookFile, keep_id)
                    keep.current_name = keep_name
                    for loc in keep.locations:
                        if loc.kind == LocationKind.LOCAL and loc.path == old_local:
                            loc.path = str(moved)
                            break
                task.log(f"新版本地文件已改回规范名：{keep_name}", action="version_rename")
            except Exception as exc:  # noqa: BLE001
                local_failed.append(f"{keep_path.name} → {final_name}：{exc}")
                task.log(f"新版改回规范名失败：{exc}", action="version_rename_failed", level="WARNING")

        task.progress(100, "版本更新完成")
        task.patch(
            phase="done",
            cloud_ok=cloud_ok,
            cloud_deferred=skip_cloud,
            remote_path=remote_path,
            cloud_deleted=cloud_deleted,
            cloud_skipped=cloud_skipped,
            local_deleted=local_deleted,
            local_failed=local_failed,
            archive=entry.get("archive"),
        )
        task.log(
            f"版本更新完成《{title}》：云端 {('已更新' if cloud_ok else '跳过')}，"
            f"旧云端删 {cloud_deleted} 个，旧本地删 {local_deleted} 个，归档 {entry.get('archive')}",
            action="version_done",
        )


class _TaskView:
    """批量任务里给单本书用的视图：进度按整批折算，日志带序号，patch 不覆盖整批结果。"""

    def __init__(self, task, index: int, total: int, title: str,
                 lo: float = 0.0, hi: float = 100.0):  # noqa: ANN001
        self._task = task
        self._index = index
        self._total = total
        self._title = title
        self._lo = lo
        self._hi = hi

    @property
    def task_id(self) -> str:
        return self._task.task_id

    @property
    def payload(self) -> dict:
        return self._task.payload

    def progress(self, pct: int, msg: str = "") -> None:
        span = max(1, self._total)
        width = self._hi - self._lo
        frac = max(0, min(100, int(pct))) / 100.0
        overall = int(self._lo + ((self._index - 1) + frac) * width / span)
        prefix = f"[{self._index}/{self._total}]"
        if self._title:
            prefix += f"《{self._title}》"
        self._task.progress(overall, f"{prefix} {msg}".strip())

    def log(self, msg: str, action: str = "", level: str = "INFO") -> None:
        prefix = f"[{self._index}/{self._total}]"
        self._task.log(f"{prefix} {msg}", action=action, level=level)

    def patch(self, **_kwargs) -> None:
        # 单本书的收尾信息不写进批量任务，避免最后一句把整批的结论盖掉
        return None
