"""任务中心：持久化队列、状态机、并发、取消、等待密码/确认、退出安全恢复。

状态说明:
    pending ──▶ running ──▶ success / failed
                  ├──▶ waiting_password / waiting_confirm（释放工作线程，等用户操作）
                  └──▶ cancelled
任务状态全部落库，程序异常退出后 running 会被恢复为 pending。
"""
from __future__ import annotations

import json
import threading
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable

from sqlalchemy import case, func

from ..constants import TaskStatus, TaskType
from ..db.models import Book, TaskRecord
from .logs import audit, get_logger


class TaskCancelled(Exception):
    pass


class TaskWait(Exception):
    def __init__(self, status: str, message: str, payload_patch: dict | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.payload_patch = payload_patch or {}


@dataclass
class TaskContext:
    task_id: str
    task_type: str
    payload: dict
    center: "TaskCenter"
    logger = get_logger("novelcloud.task")

    def progress(self, percent: int, message: str = "") -> None:
        self.center._update(self.task_id, progress=max(0, min(100, int(percent))), message=message)

    def log(self, message: str, action: str = "", level: str = "INFO") -> None:
        audit(self.center.db, f"task:{self.task_type}", action or "info", message, task_id=self.task_id, level=level)

    def checkpoint(self) -> None:
        if self.center._cancel_flags.get(self.task_id) or self.center._stop_event.is_set():
            raise TaskCancelled("任务已请求取消")

    def patch(self, **kwargs) -> None:
        self.payload.update(kwargs)
        self.center._update(self.task_id, payload=json.dumps(self.payload, ensure_ascii=False))

    def wait(self, status: str, message: str, **payload_patch) -> None:
        self.payload.update(payload_patch)
        raise TaskWait(status, message, payload_patch)


class TaskCenter:
    def __init__(self, db, config, handlers: dict[str, Callable[[TaskContext], None]]):
        self.db = db
        self.config = config
        self.handlers = handlers
        self._threads: list[threading.Thread] = []
        self._stop_event = threading.Event()
        self._cancel_flags: dict[str, bool] = {}
        self._claim_lock = threading.Lock()
        self._started = False

    # ---------- 生命周期 ----------
    def start(self, workers: int | None = None) -> None:
        if self._started:
            return
        self._stop_event.clear()
        workers = workers or int(self.config.get("task_concurrency", 0) or 0) or max(
            int(self.config.get("extract_concurrency", 2)),
            int(self.config.get("upload_concurrency", 2)),
        )
        self.ensure_workers(workers)
        self._started = True

    def ensure_workers(self, workers: int) -> int:
        """把工作线程补到 workers 个（只加不减；要减得重启软件）。

        上传是「一个文件一个任务」，线程数就等于同时在传的文件数。
        以前线程数取 max(解压并发, 上传并发)=2，整个书库就两两排队。
        """
        target = max(1, int(workers))
        self._threads = [t for t in self._threads if t.is_alive()]
        before = len(self._threads)
        while len(self._threads) < target:
            index = len(self._threads)
            thread = threading.Thread(target=self._worker_loop, name=f"task-worker-{index}", daemon=True)
            thread.start()
            self._threads.append(thread)
        if len(self._threads) != before:
            get_logger().info("任务线程：%s → %s 个", before, len(self._threads))
        return len(self._threads)

    def stop(self, timeout: float = 15.0) -> None:
        self._stop_event.set()
        for thread in self._threads:
            thread.join(timeout=timeout)
        self._threads.clear()
        self._started = False

    def recover_interrupted(self) -> int:
        """程序启动时把 running 恢复为 pending，waiting_* 保留。"""
        with self.db.session() as s:
            count = (
                s.query(TaskRecord)
                .filter(TaskRecord.status == TaskStatus.RUNNING)
                .update({"status": TaskStatus.PENDING, "message": "程序重启后恢复"})
            )
        if count:
            audit(self.db, "task", "recover", f"恢复 {count} 个中断任务")
        return int(count)

    # ---------- 提交/操作 ----------
    def submit(self, task_type: str, payload: dict, priority: int = 100, parent_id: str = "") -> str:
        with self.db.session() as s:
            record = TaskRecord(
                type=task_type,
                status=TaskStatus.PENDING,
                priority=priority,
                payload=json.dumps(payload, ensure_ascii=False),
                parent_id=parent_id,
                message="排队中",
            )
            s.add(record)
            s.flush()
            task_id = record.task_id
        audit(self.db, "task", "submit", f"提交任务 {task_type}", task_id=task_id)
        return task_id

    def cancel(self, task_id: str) -> str:
        """取消任务，返回结果码，界面据此说一句准话。

        - ``"cancelled"``：已经结束在队列里了（排队中 / 等密码 / 等确认都直接生效）
        - ``"stopping"`` ：运行中的任务只能打标记，等它跑到下一个 checkpoint 自己退出
        - ``"finished"`` ：已经结束（成功 / 失败 / 已取消），没什么可取消的
        - ``"notfound"`` ：任务不存在
        """
        outcome = "finished"
        with self.db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                return "notfound"
            if record.status == TaskStatus.PENDING:
                record.status = TaskStatus.CANCELLED
                record.finished_at = datetime.utcnow()
                record.message = "已取消（排队中被取消）"
                outcome = "cancelled"
            elif record.status in (TaskStatus.WAITING_PASSWORD, TaskStatus.WAITING_CONFIRM):
                record.status = TaskStatus.CANCELLED
                record.finished_at = datetime.utcnow()
                record.message = "已取消（挂起时手动取消）"
                outcome = "cancelled"
            elif record.status == TaskStatus.RUNNING:
                record.cancel_requested = True
                record.message = "取消中…等当前步骤收尾"
                self._cancel_flags[task_id] = True
                outcome = "stopping"
        if outcome != "finished":
            audit(self.db, "task", "cancel", f"任务取消请求（{outcome}）", task_id=task_id, level="WARNING")
        return outcome

    def pending_cloud_unreconciled(self) -> int:
        """已复制进挂载盘、正等客户端上传，但库里还没有云端台账的文件数。

        整库投递和逐本上传是两条路：投递出去的这一批不在任务队列里，
        清空队列看起来「什么都没传」，其实文件已经在云端了。
        """
        from ..db.models import FileLocation

        with self.db.session() as s:
            return int(s.query(FileLocation).filter(
                FileLocation.kind == "local",
                FileLocation.state == "cloud_pending",
            ).count())

    def cancel_pending(self, task_type: str | None = None) -> int:
        """把排队中的任务一次性清掉，返回清掉的数量。

        只动 pending：运行中的任务必须让它跑到 checkpoint 自己退，
        否则可能停在「文件已复制进挂载盘、还没确认」的半路，云端留下半截文件。
        """
        from sqlalchemy import update as sa_update

        risk = self.pending_cloud_unreconciled()
        with self.db.session() as s:
            stmt = sa_update(TaskRecord).where(TaskRecord.status == TaskStatus.PENDING)
            if task_type:
                stmt = stmt.where(TaskRecord.type == task_type)
            stmt = stmt.values(
                status=TaskStatus.CANCELLED,
                finished_at=datetime.utcnow(),
                message="已取消（批量清空队列）",
            )
            result = s.execute(stmt)
            removed = int(result.rowcount or 0)
        if removed:
            note = f"批量清空排队任务 {removed} 条" + (f"（{task_type}）" if task_type else "")
            if risk:
                note += f"；注意：另有 {risk} 个文件已在挂载盘等客户端上传，库里还没有台账，建议先跑「回填云端」"
            audit(self.db, "task", "cancel_many", note, level="WARNING")
        return removed

    def purge_finished(self, task_ids: list[str] | None = None) -> tuple[int, int]:
        """删掉已结束（成功 / 失败 / 已取消）的任务记录，返回 (删掉数, 保留数)。

        只动任务表，书库和磁盘文件一概不碰。
        例外：导入任务成功但「导入完成」窗 / 「连载更新」窗都还没弹过
        （confirm_prompted、serial_prompted 都是 0），删了记录那批书的去处就再也不会告诉用户了，这种保留。
        """
        removed = kept = 0
        if not task_ids:
            return 0, 0
        with self.db.session() as s:
            for task_id in task_ids:
                record = s.get(TaskRecord, task_id)
                if record is None:
                    continue
                if record.status not in (TaskStatus.SUCCESS, TaskStatus.FAILED, TaskStatus.CANCELLED):
                    continue
                if (
                    record.type == "import"
                    and record.status == TaskStatus.SUCCESS
                    and not int(record.confirm_prompted or 0)
                    and not int(record.serial_prompted or 0)
                ):
                    kept += 1
                    continue
                s.delete(record)
                removed += 1
        if removed:
            audit(self.db, "task", "purge", f"清理 {removed} 条已结束任务记录")
        return removed, kept

    def purge_all_finished(self, batch_size: int = 1000) -> tuple[int, int]:
        """清理全部已结束任务，不限任务页当前显示的 200 条。

        保留规则与 purge_finished 一致：导入成功但「导入完成 / 连载更新」窗
        一次都没弹过的记录不动，否则那批书的去处就查不到了。
        """
        keep = (
            (TaskRecord.type == "import")
            & (TaskRecord.status == TaskStatus.SUCCESS)
            & (func.coalesce(TaskRecord.confirm_prompted, 0) == 0)
            & (func.coalesce(TaskRecord.serial_prompted, 0) == 0)
        )
        removed = 0
        while True:
            with self.db.session() as s:
                ids = [
                    row[0] for row in (
                        s.query(TaskRecord.task_id)
                        .filter(TaskRecord.status.in_(
                            (TaskStatus.SUCCESS, TaskStatus.FAILED, TaskStatus.CANCELLED)))
                        .filter(~keep)
                        .limit(batch_size)
                        .all()
                    )
                ]
                if not ids:
                    break
                s.query(TaskRecord).filter(TaskRecord.task_id.in_(ids)).delete(
                    synchronize_session=False)
                removed += len(ids)
        with self.db.session() as s:
            kept = int(
                s.query(func.count(TaskRecord.task_id))
                .filter(TaskRecord.status.in_(
                    (TaskStatus.SUCCESS, TaskStatus.FAILED, TaskStatus.CANCELLED)))
                .filter(keep)
                .scalar() or 0
            )
        if removed:
            audit(self.db, "task", "purge", f"清理 {removed} 条已结束任务记录")
        return removed, kept

    def retry(self, task_id: str, force: bool = False) -> bool:
        with self.db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                return False
            if record.status not in (TaskStatus.FAILED, TaskStatus.CANCELLED):
                return False
            if not force and record.attempts >= record.max_attempts:
                return False
            record.status = TaskStatus.PENDING
            record.error = ""
            record.message = "重新排队"
            record.cancel_requested = False
            record.finished_at = None
        self._cancel_flags.pop(task_id, None)
        return True

    def retry_many(self, task_ids: list[str], force: bool = True) -> dict:
        """批量重试：版本更新类的合并成一个批量定版任务，其它类型逐条重排。

        逐条重排版本更新任务的话，同一个归档包会被整包重写 N 次，
        12-03 把 F 盘写满就是这么来的。
        """
        ids = [str(x) for x in task_ids if str(x)]
        report = {"retried": 0, "merged_tasks": 0, "merged_books": 0, "skipped": 0}
        items: list[dict] = []
        merged_ids: list[str] = []
        account_id = 0
        skip_cloud = False
        with self.db.session() as s:
            for task_id in ids:
                record = s.get(TaskRecord, task_id)
                if record is None or record.status not in (TaskStatus.FAILED, TaskStatus.CANCELLED):
                    report["skipped"] += 1
                    continue
                if record.type == TaskType.VERSION_UPDATE:
                    try:
                        payload = json.loads(record.payload or "{}")
                    except (TypeError, ValueError):
                        payload = {}
                    batch = [i for i in (payload.get("items") or []) if isinstance(i, dict)]
                    if not batch and payload.get("book_id") and payload.get("keep_file_id"):
                        drops = [str(x) for x in (payload.get("drop_file_ids") or []) if str(x)]
                        if not drops and payload.get("drop_file_id"):
                            drops = [str(payload["drop_file_id"])]
                        if drops:
                            batch = [{
                                "book_id": str(payload["book_id"]),
                                "title": str(payload.get("title") or ""),
                                "keep_file_id": str(payload["keep_file_id"]),
                                "drop_file_id": drops[0],
                                "drop_file_ids": drops,
                                "completion": str(payload.get("completion") or ""),
                            }]
                    if batch:
                        items.extend(batch)
                        merged_ids.append(task_id)
                        account_id = account_id or int(payload.get("account_id") or 0)
                        skip_cloud = skip_cloud or bool(payload.get("skip_cloud"))
                        record.status = TaskStatus.CANCELLED
                        record.message = f"已并入批量定版（{len(batch)} 本）"
                        record.error = ""
                        record.finished_at = datetime.utcnow()
                        continue
                if not force and record.attempts >= record.max_attempts:
                    report["skipped"] += 1
                    continue
                record.status = TaskStatus.PENDING
                record.error = ""
                record.message = "重新排队"
                record.cancel_requested = False
                record.finished_at = None
                report["retried"] += 1
            s.flush()
        for task_id in ids:
            self._cancel_flags.pop(task_id, None)
        if items:
            self.submit(
                TaskType.VERSION_UPDATE,
                {"items": items, "account_id": account_id, "skip_cloud": skip_cloud},
                priority=300,
            )
            report["merged_tasks"] = len(merged_ids)
            report["merged_books"] = len(items)
        return report

    def resume(self, task_id: str, payload_patch: dict | None = None) -> bool:
        """把 waiting_password / waiting_confirm 的任务放回队列。"""
        with self.db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None or record.status not in (TaskStatus.WAITING_PASSWORD, TaskStatus.WAITING_CONFIRM):
                return False
            payload = json.loads(record.payload or "{}")
            payload.update(payload_patch or {})
            record.payload = json.dumps(payload, ensure_ascii=False)
            record.status = TaskStatus.PENDING
            record.message = "已恢复，排队中"
            record.cancel_requested = False
        return True

    def mark_payload(self, task_id: str, patch: dict) -> bool:
        """给任务的 payload 打标记（如「本包确认弹窗已弹过」），不改变任务状态。"""
        with self.db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                return False
            payload = json.loads(record.payload or "{}")
            payload.update(patch)
            record.payload = json.dumps(payload, ensure_ascii=False)
        return True

    def status_counts(self) -> dict[str, int]:
        """各状态任务数，供任务中心顶部显示“到底有没有在跑”。"""
        with self.db.session() as s:
            rows = (
                s.query(TaskRecord.status, func.count(TaskRecord.task_id))
                .group_by(TaskRecord.status)
                .all()
            )
        return {str(status): int(count) for status, count in rows}

    def active_target_ids(self, task_type: str, key: str = "book_id") -> set[str]:
        """取某类未完成任务 payload 里的目标 id（如已提交但还没跑完的书）。

        版本更新任务的 payload 很小，不会出现整批 review_books 那种几十 KB 解析；
        待确认页用它在提交后立刻把书从列表隐藏，失败后任务不再是 active，书会回来。
        """
        with self.db.session() as s:
            rows = (
                s.query(TaskRecord.payload)
                .filter(TaskRecord.type == task_type)
                .filter(TaskRecord.status.in_(TaskStatus.ACTIVE))
                .all()
            )
        out: set[str] = set()
        for (raw,) in rows:
            try:
                payload = json.loads(raw or "{}")
            except (TypeError, ValueError):
                continue
            value = payload.get(key)
            if value:
                out.add(str(value))
            for item in (payload.get("items") or []):
                # 批量定版任务把整批书塞在 items 里，也要算成「正在跑」，否则待确认页会重复列出来
                if isinstance(item, dict) and item.get(key):
                    out.add(str(item[key]))
        return out

    def list_tasks(
        self,
        statuses: list[str] | None = None,
        limit: int = 200,
        types: list[str] | None = None,
        exclude_statuses: tuple[str, ...] | list[str] | None = None,
        with_payload: bool = True,
        with_targets: bool = False,
    ) -> list[dict]:
        """按条件取任务列表。

        with_payload=False 时**不解析 payload**：payload 里塞着整批书的 review_books，
        一次 200 条解析下来能吃掉几十毫秒，只是画个表格真不需要。
        with_targets=True 时只解析版本更新任务的小 payload，并一次性补上书名，
        让任务中心能直接显示“正在处理哪本书”。
        类型/状态过滤放在 SQL 里做，别先拉 500 条再在 Python 里筛。
        """
        with self.db.session() as s:
            priority = case(
                (TaskRecord.status == TaskStatus.WAITING_PASSWORD, 0),
                (TaskRecord.status == TaskStatus.WAITING_CONFIRM, 1),
                (TaskRecord.status == TaskStatus.RUNNING, 2),
                (TaskRecord.status == TaskStatus.PENDING, 3),
                else_=4,
            )
            query = s.query(TaskRecord).order_by(priority, TaskRecord.created_at.desc())
            if statuses:
                query = query.filter(TaskRecord.status.in_(statuses))
            if exclude_statuses:
                query = query.filter(~TaskRecord.status.in_(list(exclude_statuses)))
            if types:
                query = query.filter(TaskRecord.type.in_(types))
            rows = query.limit(limit).all()

            targets: dict[str, tuple[str, str]] = {}
            if with_targets:
                for r in rows:
                    if r.type != TaskType.VERSION_UPDATE:
                        continue
                    try:
                        payload = json.loads(r.payload or "{}")
                    except (TypeError, ValueError):
                        continue
                    book_id = str(payload.get("book_id") or "")
                    if book_id:
                        targets[book_id] = (book_id, str(payload.get("title") or ""))
                missing = {book_id for book_id, title in targets.values() if not title}
                if missing:
                    book_titles = dict(
                        s.query(Book.book_id, Book.title)
                        .filter(Book.book_id.in_(missing))
                        .all()
                    )
                    for book_id in missing:
                        targets[book_id] = (book_id, str(book_titles.get(book_id) or ""))

            out: list[dict] = []
            for r in rows:
                payload = json.loads(r.payload or "{}") if with_payload else {}
                target_id = ""
                target_title = ""
                if with_targets and r.type == TaskType.VERSION_UPDATE:
                    try:
                        info = json.loads(r.payload or "{}")
                    except (TypeError, ValueError):
                        info = {}
                    target_id = str(info.get("book_id") or "")
                    target_title = targets.get(target_id, ("", ""))[1]
                out.append({
                    "task_id": r.task_id,
                    "type": r.type,
                    "status": r.status,
                    "status_label": TaskStatus.LABELS.get(r.status, r.status),
                    "priority": r.priority,
                    "progress": r.progress,
                    "message": r.message,
                    "attempts": r.attempts,
                    "error": r.error,
                    "created_at": r.created_at,
                    "target_id": target_id,
                    "target_title": target_title,
                    "payload": payload,
                })
            return out

    def list_prompt_candidates(self, limit: int = 60) -> list[dict]:
        """只取「已经跑完、但还有话没跟用户说完」的导入任务。

        核对窗和连载窗每 2 秒都要看一眼。以前每次都把上百条任务的 payload 全解析一遍
        （payload 里塞着整批书的 review_books，平均五十多 KB），光这一下就 200ms+，
        界面自然一卡一卡的。现在先用 SQL 筛掉已提示过/还在跑的，剩下的通常只有几条。
        """
        from sqlalchemy import or_

        with self.db.session() as s:
            rows = (
                s.query(TaskRecord)
                .filter(TaskRecord.type == "import")
                .filter(
                    ~TaskRecord.status.in_(("pending", "running", "waiting_password", "waiting_confirm"))
                )
                .filter(or_(TaskRecord.confirm_prompted == 0, TaskRecord.serial_prompted == 0))
                .order_by(TaskRecord.created_at.desc())
                .limit(limit)
                .all()
            )
            return [
                {
                    "task_id": r.task_id,
                    "type": r.type,
                    "status": r.status,
                    "status_label": TaskStatus.LABELS.get(r.status, r.status),
                    "created_at": r.created_at,
                    "finished_at": r.finished_at,
                    "confirm_prompted": int(r.confirm_prompted or 0),
                    "serial_prompted": int(r.serial_prompted or 0),
                    "payload": json.loads(r.payload or "{}"),
                }
                for r in rows
            ]

    def mark_prompt(self, task_id: str, kind: str) -> None:
        """记下「这个窗已经问过了」。只改一列，不去重写几十 KB 的 payload。"""
        field = "serial_prompted" if kind == "serial" else "confirm_prompted"
        with self.db.session() as s:
            s.query(TaskRecord).filter(TaskRecord.task_id == task_id).update({field: 1})

    def mark_legacy_import_prompts(self, recent_hours: int = 24) -> int:
        """只把「超过 24 小时」的旧导入结果标成已告知。

        不能把本次启动前所有 success 都标掉：导入刚跑完、程序又重启时，
        confirm/serial 仍为 0，用户还没看到核对窗，标掉就永远不弹了。
        近期结果保留，让重启后仍能补上这一次交代。
        """
        cutoff = datetime.utcnow() - timedelta(hours=max(1, int(recent_hours)))
        with self.db.session() as s:
            rows = (
                s.query(TaskRecord)
                .filter(TaskRecord.type == "import")
                .filter(TaskRecord.status == TaskStatus.SUCCESS)
                .filter((TaskRecord.confirm_prompted == 0) | (TaskRecord.serial_prompted == 0))
                .filter((TaskRecord.finished_at.is_(None)) | (TaskRecord.finished_at < cutoff))
                .all()
            )
            for record in rows:
                record.confirm_prompted = 1
                record.serial_prompted = 1
            return len(rows)

    def get_task(self, task_id: str) -> dict | None:
        with self.db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                return None
            return {
                "task_id": record.task_id,
                "type": record.type,
                "status": record.status,
                "status_label": TaskStatus.LABELS.get(record.status, record.status),
                "payload": json.loads(record.payload or "{}"),
                "message": record.message,
                "error": record.error,
                "progress": record.progress,
                "attempts": record.attempts,
            }

    # ---------- 工作线程 ----------
    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            task = self._claim()
            if task is None:
                time.sleep(0.6)
                continue
            self._run(task)

    def _claim(self) -> TaskRecord | None:
        with self._claim_lock:
            with self.db.session() as s:
                record = (
                    s.query(TaskRecord)
                    .filter(TaskRecord.status == TaskStatus.PENDING)
                    .order_by(TaskRecord.priority.asc(), TaskRecord.created_at.asc())
                    .first()
                )
                if record is None:
                    return None
                record.status = TaskStatus.RUNNING
                record.started_at = datetime.utcnow()
                record.attempts = (record.attempts or 0) + 1
                record.message = "开始处理"
                record.cancel_requested = False
                s.flush()
                payload = record.payload
                s.expunge(record)
                record.payload = payload  # type: ignore[assignment]
                return record

    def _run(self, record: TaskRecord) -> None:
        context = TaskContext(
            task_id=record.task_id,
            task_type=record.type,
            payload=record.payload if isinstance(record.payload, dict) else json.loads(record.payload or "{}"),
            center=self,
        )
        handler = self.handlers.get(record.type)
        if handler is None:
            self._update(record.task_id, status=TaskStatus.FAILED, error=f"未知任务类型：{record.type}", finished_at=datetime.utcnow())
            return
        try:
            handler(context)
        except TaskCancelled:
            self._update(
                record.task_id,
                status=TaskStatus.CANCELLED,
                message="已取消",
                finished_at=datetime.utcnow(),
            )
            audit(self.db, "task", "cancel", "任务已取消", task_id=record.task_id, level="WARNING")
        except TaskWait as wait:
            payload = json.dumps(context.payload, ensure_ascii=False)
            self._update(
                record.task_id,
                status=wait.status,
                message=wait.message,
                payload=payload,
            )
            audit(self.db, "task", "wait", wait.message, task_id=record.task_id)
        except Exception as exc:  # noqa: BLE001
            detail = traceback.format_exc()
            self._update(
                record.task_id,
                status=TaskStatus.FAILED,
                error=f"{exc}\n{detail[-800:]}",
                message=f"失败：{exc}",
                finished_at=datetime.utcnow(),
            )
            audit(self.db, "task", "fail", f"任务失败：{exc}", task_id=record.task_id, level="ERROR", detail=detail[-2000:])
        else:
            self._update(
                record.task_id,
                status=TaskStatus.SUCCESS,
                progress=100,
                message="完成",
                finished_at=datetime.utcnow(),
            )
        finally:
            self._cancel_flags.pop(record.task_id, None)

    # ---------- 内部 ----------
    def _update(self, task_id: str, **fields) -> None:
        with self.db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                return
            for key, value in fields.items():
                setattr(record, key, value)
