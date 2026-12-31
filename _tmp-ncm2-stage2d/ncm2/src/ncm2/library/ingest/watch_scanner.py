"""监控目录单次扫描（UV-6 A1，隔离纯逻辑）。

对齐 NCM1 v0.4.207 ``modules/importer.py`` 的监控扫描规则，但只做**单次**扫描
判定与候选任务记录登记：不创建常驻监控线程、不创建周期定时器、不接入真实监控
目录、不执行真实导入。

职责：
- 枚举给定监控目录内可受理文件；
- 文件大小稳定性判断（大小稳定满 ``stable_seconds`` 才放行）；
- 历史指纹去重（路径 + 大小 + 修改时间）；
- 已有任务记录同路径去重；
- 可读性检查；
- 为放行条目在既有任务仓储登记一条 ``import-books`` 候选记录（PENDING，不入队、
  不 confirm、不调度）。

边界（与既有门禁对齐）：
- 不调用 ``IngestService`` / 入库 handler；不调度、不入队、不执行任何副作用；
- 任务记录登记经既有 :class:`ncm2.tasks.repository.TaskRepository` 受控仓储；
  执行前的许可 / 授权门禁仍在 handler 层（``grant_tasks`` 注入下 fail-closed），
  本服务不绕过该门禁；
- 不连云端、不写正式资料库（``books`` / ``book_files`` 等表不触碰）；
- 受理后缀对齐 N2 当前入库流水线：``.txt`` / ``.zip``；``.json`` sidecar 不单独
  入；其余格式标记 unsupported 跳过。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from ...tasks.repository import TaskRepository
from .ignore import is_ignored_path

#: 本批监控扫描受理的后缀（对齐 ``IngestService._classify`` 当前口径）。
ACCEPTED_SUFFIXES: frozenset[str] = frozenset({".txt", ".zip"})
#: 同名 sidecar 不单独入队，随正文配对。
SIDECAR_SUFFIX: str = ".json"

#: 跳过原因分类。
REASON_DISCOVERED = "discovered"
REASON_IGNORED = "ignored"
REASON_SIDECAR = "sidecar"
REASON_UNSUPPORTED = "unsupported"
REASON_INACCESSIBLE = "inaccessible"
REASON_BUSY = "busy"
REASON_ALREADY = "already"
REASON_ACTIVE = "active"
REASON_STABILIZING = "stabilizing"

#: 候选任务类型（与入库 handler 注册类型一致）。
IMPORT_TASK_TYPE = "import-books"
#: 候选任务来源标识。
WATCH_SOURCE = "watch"


@dataclass(frozen=True)
class WatchItem:
    """单个扫描条目结果。"""

    source_path: str
    original_name: str
    reason: str
    task_id: str = ""


@dataclass(frozen=True)
class WatchScanReport:
    """单次扫描汇总。``ok`` 为 False 表示本轮存在目录枚举 / 扫描失败。"""

    ok: bool
    discovered: tuple[WatchItem, ...] = field(default_factory=tuple)
    skipped: tuple[WatchItem, ...] = field(default_factory=tuple)
    errors: tuple[str, ...] = field(default_factory=tuple)


class WatchScanner:
    """监控目录单次扫描器（无线程、无定时器、无后台循环）。

    :param repo: 既有任务仓储（受控登记 / 查询入口）。
    :param stable_seconds: 文件大小稳定所需秒数；隔离测试可传 0 立即稳定。
    :param time_func: 时钟注入，隔离测试用于模拟时间推进。
    """

    def __init__(
        self,
        repo: TaskRepository,
        *,
        stable_seconds: float = 30.0,
        time_func: Callable[[], float] = time.time,
    ) -> None:
        self._repo = repo
        self._stable_seconds = float(stable_seconds)
        self._time = time_func
        #: 稳定性候选：resolved_path -> (size, first_seen)。
        self._pending: dict[str, tuple[int, float]] = {}
        #: 历史指纹：fingerprint -> task_id（仅内存，不落文件）。
        self._history: dict[str, str] = {}

    # ------------------------------------------------------------------ 扫描

    def scan(self, watch_dirs: Iterable[str]) -> WatchScanReport:
        """扫描给定目录，返回候选 / 跳过 / 错误汇总。

        目录不存在或枚举异常计入 ``errors`` 并使 ``ok=False``；单文件 stat /
        可读失败只跳过该文件，不导致整轮失败。
        """
        discovered: list[WatchItem] = []
        skipped: list[WatchItem] = []
        errors: list[str] = []
        existing_sources = self._existing_source_paths()

        for raw in watch_dirs:
            directory = Path(str(raw or ""))
            if not directory.is_dir():
                errors.append(f"监控目录不存在或不可访问: {directory}")
                continue
            try:
                entries = list(directory.rglob("*"))
            except OSError as exc:
                errors.append(f"目录枚举失败 {directory}: {type(exc).__name__}: {exc}")
                continue

            for path in entries:
                item = self._classify_one(path, existing_sources)
                if item.reason == REASON_DISCOVERED:
                    discovered.append(item)
                elif item.reason:
                    skipped.append(item)

        return WatchScanReport(
            ok=not errors,
            discovered=tuple(discovered),
            skipped=tuple(skipped),
            errors=tuple(errors),
        )

    # ------------------------------------------------------------------ 判定

    def _classify_one(self, path: Path, existing_sources: set[str]) -> WatchItem:
        try:
            resolved = path.resolve()
        except OSError:
            return WatchItem(str(path), path.name, REASON_INACCESSIBLE)

        if not resolved.is_file():
            return WatchItem(str(resolved), resolved.name, REASON_IGNORED)
        if is_ignored_path(resolved):
            return WatchItem(str(resolved), resolved.name, REASON_IGNORED)

        suffix = resolved.suffix.lower()
        if suffix == SIDECAR_SUFFIX:
            return WatchItem(str(resolved), resolved.name, REASON_SIDECAR)
        if suffix not in ACCEPTED_SUFFIXES:
            return WatchItem(str(resolved), resolved.name, REASON_UNSUPPORTED)

        try:
            stat = resolved.stat()
        except OSError:
            return WatchItem(str(resolved), resolved.name, REASON_INACCESSIBLE)

        if not self._is_readable(resolved):
            return WatchItem(str(resolved), resolved.name, REASON_BUSY)

        fingerprint = self._fingerprint(resolved, stat.st_size, stat.st_mtime)
        if fingerprint in self._history:
            return WatchItem(str(resolved), resolved.name, REASON_ALREADY)
        if str(resolved) in existing_sources:
            return WatchItem(str(resolved), resolved.name, REASON_ACTIVE)

        reason = self._stabilization_reason(str(resolved), stat.st_size)
        if reason != REASON_DISCOVERED:
            return WatchItem(str(resolved), resolved.name, reason)

        record = self._repo.create(
            task_type=IMPORT_TASK_TYPE,
            name=resolved.name,
            description="监控目录扫描候选（未授权确认，未入队）",
            source=WATCH_SOURCE,
            params={
                "paths": [str(resolved)],
                "source_kind": WATCH_SOURCE,
                "original_name": resolved.name,
            },
            fingerprint=fingerprint,
        )
        self._history[fingerprint] = record.task_id
        return WatchItem(str(resolved), resolved.name, REASON_DISCOVERED, record.task_id)

    def _stabilization_reason(self, resolved_key: str, size: int) -> str:
        """返回稳定性判定结论；放行返回 ``REASON_DISCOVERED``。

        ``stable_seconds <= 0`` 表示不做稳定性等待，文件出现即放行（隔离测试 /
        立即受理口径）。
        """
        if self._stable_seconds <= 0:
            return REASON_DISCOVERED
        now = self._time()
        prev = self._pending.get(resolved_key)
        if prev is None or prev[0] != size:
            self._pending[resolved_key] = (size, now)
            return REASON_STABILIZING
        if now - prev[1] < self._stable_seconds:
            return REASON_STABILIZING
        self._pending.pop(resolved_key, None)
        return REASON_DISCOVERED

    # ------------------------------------------------------------------ 辅助

    def _existing_source_paths(self) -> set[str]:
        """已有任务记录中登记的源文件路径（活动 / 历史记录一并去重）。"""
        sources: set[str] = set()
        for record in self._repo.list():
            params = TaskRepository.params(record) or {}
            for raw in params.get("paths") or []:
                try:
                    sources.add(str(Path(str(raw)).resolve()))
                except OSError:
                    sources.add(str(raw))
        return sources

    @staticmethod
    def _fingerprint(path: Path, size: int, mtime: float) -> str:
        return f"{path}|{size}|{int(mtime)}"

    @staticmethod
    def _is_readable(path: Path) -> bool:
        try:
            with open(path, "rb") as fh:
                fh.read(1)
            return True
        except OSError:
            return False
