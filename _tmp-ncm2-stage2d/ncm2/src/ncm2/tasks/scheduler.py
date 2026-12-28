"""任务调度器（M6-2）。

统一排队、启动、并发上限、同类互斥、重复防护、取消请求与异常捕获。本批为
进程内线程池实现，不做分布式调度；跨进程并发写库与分布式编排归后续专题。

边界：
- 调度器只负责任务编排与状态流转，不绕过 M5b 安全入口；受保护操作由业务 handler
  经入口发起，入口实例由装配容器注入（M6-5 验证接线）；
- 调度器不持有底层适配器，不自行构造装配凭证；
- 重复任务按“任务类型 + 参数指纹”在未完成任务范围内去重；已落定任务不拦截新提交。
"""

from __future__ import annotations

import hashlib
import json
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Iterator

from ..security.entry_point import ProtectedOperationEntry
from .errors import InvalidTransitionError, TaskNotFoundError
from .recovery import TaskRecovery
from .repository import TaskRepository
from .status import TaskStatus
from .models import TaskRecord

# handler 签名：接收任务记录与入口，返回结果字典；取消判断由 handler 轮询仓储状态。
Handler = Callable[[TaskRecord, Any], dict[str, Any]]


def _fingerprint(task_type: str, params: dict[str, Any]) -> str:
    payload = json.dumps(
        {"t": task_type, "p": params},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class TaskScheduler:
    """进程内任务调度器。"""

    def __init__(
        self,
        repo: TaskRepository,
        *,
        max_concurrent: int = 2,
        entry: ProtectedOperationEntry | None = None,
        poll_interval: float = 0.01,
        shutdown_timeout: float = 5.0,
    ) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent 至少为 1")
        self._repo = repo
        self._entry = entry
        self._max_concurrent = max_concurrent
        self._poll_interval = poll_interval
        self._shutdown_timeout = shutdown_timeout
        self._registry: dict[str, Handler] = {}
        self._pending: queue.Queue[str] = queue.Queue()
        self._queued: set[str] = set()       # 已在内存队列中的 task_id（去重）
        self._running: dict[str, str] = {}   # task_id -> task_type
        self._running_types: set[str] = set()
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._pool: ThreadPoolExecutor | None = None
        self._pump: threading.Thread | None = None

    # ---- 注册 ----

    def register(self, task_type: str, handler: Handler) -> None:
        """登记某类任务的执行处理器。"""
        self._registry[task_type] = handler

    # ---- 提交 ----

    def submit(
        self,
        *,
        task_type: str,
        name: str,
        description: str = "",
        priority: int = 0,
        source: str = "manual",
        params: dict[str, Any] | None = None,
        context: dict[str, Any] | None = None,
    ) -> TaskRecord:
        """登记并入队；同类型同参数指纹的未完成任务直接复用，不重复入队。"""
        params = params or {}
        fp = _fingerprint(task_type, params)
        existing = self._repo.find_active_by_fingerprint(fp)
        if existing is not None:
            return existing

        record = self._repo.create(
            task_type=task_type,
            name=name,
            description=description,
            priority=priority,
            source=source,
            params=params,
            context=context,
            fingerprint=fp,
        )
        self._repo.transition(record.task_id, TaskStatus.QUEUED, message="进入执行队列")
        self.enqueue(record.task_id)
        return record

    def enqueue(self, task_id: str) -> bool:
        """把已处于 QUEUED 的任务放入内存队列；已在队列 / 在跑则跳过。

        供重启恢复回填与显式核验后重排使用：任务状态已由仓储 / 恢复流程落为
        QUEUED，这里只负责把它交给调度线程，不改变任务状态。
        """
        with self._lock:
            if task_id in self._running or task_id in self._queued:
                return False
            self._queued.add(task_id)
        self._pending.put(task_id)
        return True

    def requeue_and_schedule(self, task_id: str, recovery: TaskRecovery) -> TaskRecord:
        """显式核验后统一重排：核验 + 状态转换 + 实际入队一步完成。

        服务层调用契约：只有经 ``TaskRecovery`` 显式核验通过的任务才允许重排；
        本方法先由 ``recovery`` 完成合法性核验与状态转换（INTERRUPTED / FAILED /
        RECOVERING → QUEUED），转换成功后随即把任务装入内存队列，避免「只改了
        数据库状态、却漏调 ``enqueue``」导致任务留在仓储队列而未进入调度。
        不自动重放；不改变 handler 与原始 ``params_json``。
        """
        record = recovery.requeue_for_review(task_id)
        self.enqueue(task_id)
        return record

    def restore_pending(self) -> int:
        """把数据库中已有的 QUEUED 任务重新装入内存队列，返回装入条数。

        重启恢复链路：``TaskRecovery.reconcile_on_start`` 先把 PENDING 归位为
        QUEUED、RUNNING/CANCEL_REQUESTED 转 INTERRUPTED（不自动重放）；随后本方法
        只把状态为 QUEUED 的任务重新入队。INTERRUPTED / FAILED / RECOVERING 等
        待核验任务不自动入队。
        """
        loaded = 0
        for record in self._repo.list_active():
            if record.status == TaskStatus.QUEUED.value:
                if self.enqueue(record.task_id):
                    loaded += 1
        return loaded

    # ---- 生命周期 ----

    def start(self) -> None:
        """启动调度线程与执行线程池；重复启动拒绝。"""
        if self._pump is not None:
            raise RuntimeError("调度器已启动")
        self._pool = ThreadPoolExecutor(
            max_workers=self._max_concurrent, thread_name_prefix="ncm2-task"
        )
        self._pump = threading.Thread(
            target=self._pump_loop, name="ncm2-task-pump", daemon=True
        )
        self._pump.start()

    def stop(self, wait: bool = True) -> None:
        """停止调度：不再取新任务，等待在跑任务收尾后释放线程池。"""
        self._stop.set()
        if self._pool is not None:
            self._pool.shutdown(wait=wait)
        if self._pump is not None:
            self._pump.join(timeout=self._shutdown_timeout)
        self._pool = None
        self._pump = None

    # ---- 取消 ----

    def request_cancel(self, task_id: str) -> TaskRecord:
        """请求取消；先置 CANCEL_REQUESTED，不等于已取消。"""
        return self._repo.transition(task_id, TaskStatus.CANCEL_REQUESTED, message="请求取消")

    # ---- 调度循环 ----

    def _pump_loop(self) -> None:
        while not self._stop.is_set():
            try:
                task_id = self._pending.get(timeout=self._poll_interval)
            except queue.Empty:
                continue
            with self._lock:
                self._queued.discard(task_id)
            if self._stop.is_set():
                self._pending.put(task_id)
                with self._lock:
                    self._queued.add(task_id)
                return

            record = self._repo.get(task_id)
            if record.status == TaskStatus.CANCEL_REQUESTED.value:
                # 开始前已请求取消：落定 CANCELLED，不提交执行池。
                self._repo.finalize(task_id, TaskStatus.CANCELLED, "cancelled", "任务取消")
                continue
            if not self._can_start(task_id):
                # 暂不满足并发 / 互斥条件，放回队尾等待下一轮。
                self._pending.put(task_id)
                with self._lock:
                    self._queued.add(task_id)
                continue

            if self._stop.is_set():
                self._pending.put(task_id)
                with self._lock:
                    self._queued.add(task_id)
                return
            with self._lock:
                self._running[task_id] = record.task_type
                self._running_types.add(record.task_type)
            assert self._pool is not None
            self._pool.submit(self._execute, task_id)

    def _can_start(self, task_id: str) -> bool:
        try:
            record = self._repo.get(task_id)
        except TaskNotFoundError:
            return False
        if record.status != TaskStatus.QUEUED.value:
            return False
        with self._lock:
            if len(self._running) >= self._max_concurrent:
                return False
            if record.task_type in self._running_types:
                return False  # 同类任务互斥
            return True

    def _execute(self, task_id: str) -> None:
        try:
            record = self._repo.get(task_id)
            # 开始前已请求取消：直接落定 CANCELLED，不执行 handler。
            if record.status == TaskStatus.CANCEL_REQUESTED.value:
                self._repo.finalize(task_id, TaskStatus.CANCELLED, "cancelled", "任务取消")
                return

            self._repo.transition(task_id, TaskStatus.RUNNING, message="开始执行")
            # 进入执行前累计尝试次数（对齐 NCM1 口径），仅计数，不改变状态与副作用。
            self._repo.bump_attempts(task_id)
            handler = self._registry.get(record.task_type)
            if handler is None:
                raise KeyError(f"未登记任务类型处理器: {record.task_type}")

            result = handler(record, self._entry) or {}

            # 执行收尾：若执行期间收到取消请求，落定 CANCELLED；否则按结果落定。
            current = self._repo.get(task_id)
            if current.status == TaskStatus.CANCEL_REQUESTED.value:
                self._repo.finalize(task_id, TaskStatus.CANCELLED, "cancelled", "任务取消")
            else:
                summary = result.get("summary", "") if isinstance(result, dict) else ""
                self._repo.finalize(
                    task_id, TaskStatus.SUCCEEDED, "success", summary, result
                )
        except Exception as exc:  # noqa: BLE001 - 执行异常落 FAILED，不崩调度器
            self._fail(task_id, exc)
        finally:
            with self._lock:
                self._running.pop(task_id, None)
                self._running_types.discard(
                    self._repo.get(task_id).task_type if self._exists(task_id) else ""
                )

    def _fail(self, task_id: str, exc: Exception) -> None:
        try:
            self._repo.record_failure(
                task_id, code=type(exc).__name__, message=str(exc)
            )
        except (TaskNotFoundError, InvalidTransitionError):
            pass

    def _exists(self, task_id: str) -> bool:
        try:
            self._repo.get(task_id)
            return True
        except TaskNotFoundError:
            return False

    # ---- 查询辅助 ----

    def active(self) -> list[TaskRecord]:
        return self._repo.list_active()

    def running_types(self) -> set[str]:
        with self._lock:
            return set(self._running_types)

    def session(self) -> Iterator[Any]:
        yield from self._repo.session()
