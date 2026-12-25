"""残次待删队列（方案 A：扫描落队列，删除环节批量消费，扫描与删除解耦）。

口径（2026-12-17 用户拍板）：
- 扫描判定命中自动删类（乱码不可救 / 填零损坏 / 解析失败 / 过短残篇 / 重复副本）
  先落 ``purge_queue`` 待删，不在扫描循环里当场删。
- 删除环节逐条走正规 ``library.purge_book``：归档 ZIP 条目剔除 → primary/backup
  云端对象清除 → DB 记录清除；成功置 done，失败置 failed 留 message，可重跑。
- 存疑批（书名对不上/空名等）只挂人工批，不进待删队列。
- 队列可重跑、可中断；snapshot 为删除前留证的台账快照 JSON。
"""
from __future__ import annotations

import json
from datetime import datetime

from ..constants import LocationKind
from ..core.logs import audit, get_logger
from ..db.models import PurgeQueue

# 队列状态
Q_PENDING = "pending"
Q_DONE = "done"
Q_FAILED = "failed"


class PurgeQueueService:
    def __init__(self, ctx):
        self.ctx = ctx

    # ---------------------------------------------------------------- 入队

    @staticmethod
    def _snapshot(row: dict) -> str:
        snap = {
            "title": row.get("title", ""),
            "author": row.get("author", ""),
            "completion": row.get("completion", ""),
            "chars": row.get("chars", 0),
            "chapter_count": row.get("chapter_count", 0),
            "encoding": row.get("encoding", ""),
            "sha256": row.get("sha256", ""),
            "platform": row.get("platform", ""),
            "reasons": row.get("reasons", []),
        }
        return json.dumps(snap, ensure_ascii=False)

    def enqueue(self, results: list[dict]) -> dict:
        """把扫描结果里的 auto_delete 写入待删队列；去重，已 pending 的不重复入队。

        results 元素需含 book_id 与 assess 产出的 disposition/reasons 等字段。
        只写队列，不删书；返回 {enqueued, skipped, suspect, normal} 计数。
        """
        enqueued = skipped = suspect = normal = 0
        with self.ctx.db.session() as s:
            for row in results:
                disp = row.get("disposition", "normal")
                bid = row.get("book_id")
                if not bid:
                    continue
                if disp == "suspect":
                    suspect += 1
                    continue
                if disp != "auto_delete":
                    normal += 1
                    continue
                existing = (
                    s.query(PurgeQueue).filter(PurgeQueue.book_id == bid).one_or_none()
                )
                reason = "；".join(row.get("reasons") or [])[:255]
                if existing is not None:
                    if existing.status == Q_PENDING:
                        skipped += 1
                        continue
                    # 失败/历史完成记录：刷新理由与快照，重新入队待删
                    existing.reason = reason
                    existing.snapshot = self._snapshot(row)
                    existing.status = Q_PENDING
                    existing.message = ""
                    existing.processed_at = None
                    enqueued += 1
                    continue
                entry = PurgeQueue(
                    book_id=bid, reason=reason, snapshot=self._snapshot(row),
                    status=Q_PENDING,
                )
                s.add(entry)
                enqueued += 1
        return {"enqueued": enqueued, "skipped": skipped,
                "suspect": suspect, "normal": normal}

    # ---------------------------------------------------------------- 编排

    def run_rating_scan(self, book_ids: list[str] | None = None,
                        completions: tuple[str, ...] | None = None,
                        apply: bool = True, progress=None, should_stop=None) -> dict:
        """定级扫描编排：scan 判定 → 回填台账 → auto_delete 入待删队列。

        方案 A：扫描与删除解耦。本方法只落库定级与待删队列，真正删书由
        ``process_purge`` 消费；存疑批只回填标记、不入队。
        返回 {scan, apply, enqueue, summary}。
        """
        from . import rating_scan

        mount_root = self.ctx.config.cloudreve_mount_root
        results = rating_scan.scan(
            self.ctx.db, mount_root=mount_root, progress=progress,
            should_stop=should_stop, book_ids=book_ids, completions=completions)
        if apply:
            applied = rating_scan.apply(self.ctx.db, results)
        else:
            applied = {"updated": 0, "skipped": 0, "total": len(results)}
        enq = self.enqueue(results)
        return {"scan": len(results), "apply": applied,
                "enqueue": enq, "summary": rating_scan.summarize(results)}

    # ---------------------------------------------------------------- 查询

    def pending_entries(self, limit: int | None = None) -> list[dict]:
        return self.entries(status=Q_PENDING, limit=limit)

    def entries(self, status: str | None = None, limit: int | None = None) -> list[dict]:
        with self.ctx.db.session() as s:
            q = s.query(PurgeQueue)
            if status:
                q = q.filter(PurgeQueue.status == status)
            if limit:
                q = q.limit(limit)
            rows = q.order_by(PurgeQueue.created_at).all()
            return [
                {"entry_id": r.entry_id, "book_id": r.book_id, "reason": r.reason,
                 "snapshot": json.loads(r.snapshot or "{}"), "status": r.status,
                 "message": r.message, "created_at": r.created_at,
                 "processed_at": r.processed_at,
                 "remote_identity": json.loads(r.remote_identity or "[]"),
                 "cloud_status": r.cloud_status,
                 "failure_detail": json.loads(r.failure_detail or "{}")}
                for r in rows
            ]

    def stats(self) -> dict:
        with self.ctx.db.session() as s:
            out = {Q_PENDING: 0, Q_DONE: 0, Q_FAILED: 0}
            for r in s.query(PurgeQueue.status).all():
                out[r[0]] = out.get(r[0], 0) + 1
        return out

    # ---------------------------------------------------------------- 消费删除

    def _collect_identity(self, book_id: str) -> list[dict]:
        """删除前从台账收集远端对象身份：账户、后端类型、完整路径、remote_id。

        旧条目若缺账户信息，backend/path 留空，不得据此猜测远端对象。
        """
        from ..db.models import Book

        out: list[dict] = []
        with self.ctx.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                return out
            for content in book.contents:
                for file_row in content.files:
                    for loc in file_row.locations:
                        if loc.kind != LocationKind.CLOUD:
                            continue
                        backend = ""
                        if loc.account_id is not None:
                            try:
                                acct = self.ctx.accounts.get(loc.account_id)
                                backend = acct.get("kind", "") if acct else ""
                            except Exception:  # noqa: BLE001
                                backend = ""
                        out.append({
                            "account_id": loc.account_id,
                            "backend": backend,
                            "path": loc.path,
                            "remote_id": loc.remote_id or "",
                        })
        return out

    def _cloud_purger(self):
        """primary 云端删除回调，复用界面口径：exists 再 delete，返回 (ok, bad)。"""
        def _purge(paths: list[str]):
            ok, bad = [], []
            try:
                account = self.ctx.accounts.primary()
            except Exception as exc:  # noqa: BLE001
                return ok, [f"取云端账户失败：{exc}"]
            if not account:
                return ok, ["没有可用 primary 账户"]
            try:
                client = self.ctx.accounts.client(account["id"])
            except Exception as exc:  # noqa: BLE001
                return ok, [f"连不上云端：{exc}"]
            for p in paths:
                try:
                    if client.exists(p):
                        client.delete(p)
                    ok.append(p)
                except Exception as exc:  # noqa: BLE001
                    bad.append(f"云端 {p.rsplit('/', 1)[-1]}：{exc}")
            return ok, bad

        return _purge

    def process_purge(self, limit: int | None = None, progress=None,
                      should_stop=None) -> dict:
        """消费待删队列：逐本归档剔条目 → 备份盘跟随删 → purge_book 连云端清 DB。

        单本失败不中断整批，置 failed 留 message；返回 {done, failed, details}。
        """
        entries = self.pending_entries(limit=limit)
        done = failed = 0
        details: list[dict] = []
        purger = self._cloud_purger()

        for index, entry in enumerate(entries, 1):
            if should_stop and should_stop():
                break
            bid = entry["book_id"]
            # 删除前先快照远端身份，供残留重排/人工核对重新定位。
            identity = self._collect_identity(bid)
            try:
                # 1) 归档 ZIP 包内整本剔除（先于 purge，依赖外部索引包名）
                arch = self.ctx.archive.remove_book_entries([bid])
                # 2) 备份盘（缤纷云）跟随删除兜底
                self.ctx.backup_mirror.delete_backup_for_books([bid])
                # 3) 本地残留 + primary 云端 + DB 记录
                result = self.ctx.library.purge_book(
                    bid, self.ctx.safety, self.ctx.library_root,
                    delete_cloud=purger)
                kept = list(result.get("cloud_kept") or [])
                failed_items = list(result.get("failed") or [])
                deleted = list(result.get("cloud_deleted") or [])
                if kept:
                    # 云端仍有残留对象：不得标完成，置 failed 并保留身份与残留路径。
                    self._mark(
                        bid, Q_FAILED,
                        f"云端删除残留 {len(kept)} 个对象，未标记完成；本地 "
                        f"{len(result['deleted_files'])} 个",
                        cloud_status="kept", remote_identity=identity,
                        failure_detail={"kept": kept, "failed": failed_items},
                    )
                    failed += 1
                    details.append({"book_id": bid, "status": Q_FAILED,
                                    "message": f"云端残留 {len(kept)}",
                                    "title": entry["snapshot"].get("title", "")})
                elif failed_items:
                    # 本地/其他步骤失败：同样不标完成。
                    self._mark(
                        bid, Q_FAILED,
                        "；".join(str(x) for x in failed_items)[:500],
                        cloud_status="unknown", remote_identity=identity,
                        failure_detail={"kept": kept, "failed": failed_items},
                    )
                    failed += 1
                    details.append({"book_id": bid, "status": Q_FAILED,
                                    "message": "；".join(map(str, failed_items))[:200],
                                    "title": entry["snapshot"].get("title", "")})
                else:
                    cloud_status = "deleted" if deleted else "none"
                    self._mark(
                        bid, Q_DONE,
                        f"归档剔 {len(arch.get('removed', []))}；云端 "
                        f"{len(deleted)}；本地 {len(result['deleted_files'])}",
                        cloud_status=cloud_status, remote_identity=identity,
                        failure_detail={},
                    )
                    done += 1
                    details.append({"book_id": bid, "status": Q_DONE,
                                    "title": entry["snapshot"].get("title", "")})
            except Exception as exc:  # noqa: BLE001 - 单本失败留痕，继续下一本
                self._mark(
                    bid, Q_FAILED, str(exc)[:500],
                    cloud_status="unknown", remote_identity=identity,
                    failure_detail={"exception": str(exc)[:500]},
                )
                failed += 1
                details.append({"book_id": bid, "status": Q_FAILED, "message": str(exc)[:200]})
                get_logger().warning("待删队列清理失败 %s", bid, exc_info=True)
            if progress:
                progress(index, len(entries))

        audit(self.ctx.db, "purge_queue", "process",
              f"待删队列批量清理：成功 {done}，失败 {failed}")
        return {"done": done, "failed": failed, "details": details}

    def _mark(self, book_id: str, status: str, message: str, *,
              cloud_status: str = "", remote_identity=None, failure_detail=None) -> None:
        with self.ctx.db.session() as s:
            row = s.query(PurgeQueue).filter(PurgeQueue.book_id == book_id).one_or_none()
            if row is None:
                return
            row.status = status
            row.message = message
            row.processed_at = datetime.utcnow()
            if cloud_status:
                row.cloud_status = cloud_status
            if remote_identity is not None:
                row.remote_identity = json.dumps(remote_identity, ensure_ascii=False)
            if failure_detail is not None:
                row.failure_detail = json.dumps(failure_detail, ensure_ascii=False)

    def requeue_failed(self) -> int:
        """失败条目重新置回 pending，供下一轮重试。返回重入队数量。

        只重排 failed；保留 remote_identity 供重试时重新定位远端对象，
        不清空身份快照。done 条目不自动转回，避免在身份不明时扩大删除范围。
        """
        with self.ctx.db.session() as s:
            rows = s.query(PurgeQueue).filter(PurgeQueue.status == Q_FAILED).all()
            for r in rows:
                r.status = Q_PENDING
                r.message = ""
                r.cloud_status = ""
                r.processed_at = None
            return len(rows)
