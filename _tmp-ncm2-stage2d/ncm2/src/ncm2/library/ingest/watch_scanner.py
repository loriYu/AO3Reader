"""监控目录单次扫描（UV-6 A1，隔离纯逻辑）。

对齐 NCM1 v0.4.207 ``modules/importer.py`` 的监控扫描规则，但只做**单次**扫描
判定与候选任务记录登记：不创建常驻监控线程、不创建周期定时器、不接入真实监控
目录、不执行真实导入。

职责：
- 枚举给定监控目录内可受理文件；
- 文件大小稳定性判断（大小稳定满 ``stable_seconds`` 才放行）；
- 历史指纹去重（完整 fingerprint：路径 + 大小 + 修改时间，查持久化任务记录）；
- 活动任务路径去重（仅活动状态的 ``import-books`` 任务）；
- 可读性检查；
- 为放行条目在既有任务仓储登记一条 ``import-books`` 候选记录（PENDING，不入队、
  不 confirm、不调度）。

去重口径（R1 / R1.1）：
- 历史重复按**完整 fingerprint** 判断（路径 + 大小 + 纳秒级修改时间）；同路径
  但大小 / 修改时间变化产生新 fingerprint 的新版本文件，不得被旧历史记录永久
  挡住。历史指纹只统计 ``import-books`` 任务，其他任务类型不参与历史去重。
- 活动任务路径去重只统计活动状态的 ``import-books`` 任务；已完成 / 已失败的
  历史任务、其他任务类型都不按路径阻止新文件被发现。
- 监控根目录、子目录与文件符号链接一律不跟随：根目录链接直接拒绝并记错误，
  不扫入监控目录之外的链接目标，也避免循环链接。
- None / 空串 / 纯空白目录项视为无效，不落到当前工作目录，记错误使整轮失败。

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

    # ------------------------------------------------------------------ 扫描

    def scan(self, watch_dirs: Iterable[str]) -> WatchScanReport:
        """扫描给定目录，返回候选 / 跳过 / 错误汇总。

        根目录或任意子目录枚举失败均计入 ``errors`` 并使整轮 ``ok=False``；
        单文件 stat / 可读失败只跳过该文件，不计入目录枚举错误。
        """
        discovered: list[WatchItem] = []
        skipped: list[WatchItem] = []
        errors: list[str] = []
        history_fingerprints = self._history_fingerprints()
        active_sources = self._active_import_paths()

        for raw in watch_dirs:
            # None / 空串 / 纯空白视为无效目录项：不得落到 Path("") 指向当前
            # 工作目录，不进入 _walk，记错误使整轮失败。
            text = "" if raw is None else str(raw)
            if not text.strip():
                errors.append(f"监控目录为空或纯空白，拒绝作为扫描目录: {raw!r}")
                continue
            directory = Path(text)
            # 监控根目录本身为符号链接时不跟随：不进入链接目标，记一条可区分
            # 的错误，整轮按失败处理，不伪装成普通成功扫描。
            if directory.is_symlink():
                errors.append(f"监控目录为符号链接，拒绝跟随链接目标: {directory}")
                continue
            if not directory.is_dir():
                errors.append(f"监控目录不存在或不可访问: {directory}")
                continue
            self._walk(directory, discovered, skipped, errors,
                       history_fingerprints, active_sources)

        return WatchScanReport(
            ok=not errors,
            discovered=tuple(discovered),
            skipped=tuple(skipped),
            errors=tuple(errors),
        )

    def _walk(
        self,
        root: Path,
        discovered: list[WatchItem],
        skipped: list[WatchItem],
        errors: list[str],
        history_fingerprints: set[str],
        active_sources: set[str],
    ) -> None:
        """显式栈式递归枚举；逐目录收集枚举错误，不依赖生成器外层兜底。"""
        stack: list[Path] = [root]
        while stack:
            current = stack.pop()
            try:
                children = sorted(current.iterdir(), key=lambda p: p.name)
            except OSError as exc:
                errors.append(
                    f"目录枚举失败 {current}: {type(exc).__name__}: {exc}"
                )
                continue

            for child in children:
                # 符号链接一律不跟随：目录链接不递归、文件链接不纳入候选，
                # 防止扫入监控目录之外的链接目标，也避免指向祖先目录的循环链接。
                if child.is_symlink():
                    skipped.append(WatchItem(str(child), child.name, REASON_IGNORED))
                    continue
                if child.is_dir():
                    stack.append(child)
                    continue
                item = self._classify_one(child, history_fingerprints, active_sources)
                if item.reason == REASON_DISCOVERED:
                    discovered.append(item)
                elif item.reason:
                    skipped.append(item)

    # ------------------------------------------------------------------ 判定

    def _classify_one(
        self,
        path: Path,
        history_fingerprints: set[str],
        active_sources: set[str],
    ) -> WatchItem:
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

        fingerprint = self._fingerprint(resolved, stat.st_size, stat.st_mtime_ns)
        # 历史重复：完整 fingerprint 命中持久化记录（任意状态）即跳过。
        if fingerprint in history_fingerprints:
            return WatchItem(str(resolved), resolved.name, REASON_ALREADY)
        # 活动任务路径去重：仅活动状态的 import-books 任务。
        if str(resolved) in active_sources:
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

    def _history_fingerprints(self) -> set[str]:
        """持久化 import-books 历史记录中的完整 fingerprint（任意状态）。

        仅统计导入任务；其他任务类型即使带有相同 fingerprint，也不得阻止
        导入扫描。
        """
        return {
            record.fingerprint
            for record in self._repo.list()
            if record.task_type == IMPORT_TASK_TYPE and record.fingerprint
        }

    def _active_import_paths(self) -> set[str]:
        """活动状态 ``import-books`` 任务登记的源文件路径。

        仅活动状态的导入任务；已完成 / 已失败历史任务与其他任务类型不进集合，
        不得按路径阻止新版本文件被发现。
        """
        sources: set[str] = set()
        for record in self._repo.list_active():
            if record.task_type != IMPORT_TASK_TYPE:
                continue
            params = TaskRepository.params(record) or {}
            for raw in params.get("paths") or []:
                try:
                    sources.add(str(Path(str(raw)).resolve()))
                except OSError:
                    sources.add(str(raw))
        return sources

    @staticmethod
    def _fingerprint(path: Path, size: int, mtime_ns: int) -> str:
        """完整指纹：路径 + 大小 + 纳秒级修改时间。

        使用 ``st_mtime_ns`` 高精度值，避免同一秒内改动、大小相同的文件被
        整数秒截断误判为同一版本。
        """
        return f"{path}|{size}|{mtime_ns}"

    @staticmethod
    def _is_readable(path: Path) -> bool:
        try:
            with open(path, "rb") as fh:
                fh.read(1)
            return True
        except OSError:
            return False
