"""嵌套 ZIP 递归解压与密码继承（S3-R1 B-3，服务层）。

口径（对齐已审核裁决与 NCM1 v0.4.207 递归行为）：

- 递归展开归档直到最终小说文件；嵌套深度上限由 ``limits.max_nesting_depth`` 给定，
  超限 fail-closed，不继续向下展开。
- 候选密码顺序：上层成功密码（继承）优先，其次上层传入的用户选定候选。本组件不持有
  密码库、不读取凭据表，**不会未经用户选择自动遍历整个密码库**。
- 每层允许使用不同密码：下一层继承口令 = 本层成功密码；本层未成功时沿用上一层口令，
  不假设整条嵌套链共用一个密码。
- 一层解压复用既有 ``extract_zip``（非加密）与 B-1 ``SevenZipAdapter``（加密）；
  路径穿越 / 软链 / 条目数 / 大小 / 压缩比复核仍由既有 ``safety`` / ``limits`` 在一层
  解压内完成。
- 只读输入归档，只写任务级隔离暂存根目录；失败、不完整、递归中断都**不删除原始压缩包**。
- 本批只实现递归编排与密码传递，不接导入 service、不弹 UI；真实 7z 行为留 Windows 实机。
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence

from ..ignore import is_ignored_file_name
from .limits import DEFAULT_LIMITS, ExtractLimits, NESTED_ARCHIVE_SUFFIXES
from .sevenzip import SevenZipAdapter, SevenZipResult, archive_is_encrypted
from .zip_extractor import ArchiveError, extract_zip

# ---- 递归层状态（透传 B-1 加密分类 + 递归专属分类）----

#: 全部层解压成功。
NESTED_OK = "ok"
#: 口令不正确（区别于损坏 / 缺工具）。
NESTED_WRONG_PASSWORD = "wrong_password"
#: 定位不到 7-Zip 可执行文件。
NESTED_TOOL_MISSING = "tool_missing"
#: 归档损坏 / 不可读。
NESTED_CORRUPT = "corrupt"
#: 归档格式 / 算法暂不支持。
NESTED_UNSUPPORTED = "unsupported"
#: 外部进程超时。
NESTED_TIMEOUT = "timeout"
#: 嵌套深度超过上限。
NESTED_DEPTH_EXCEEDED = "depth_exceeded"
#: 一层解压触发限额中止。
NESTED_TRUNCATED = "truncated"
#: 其余未分类失败。
NESTED_ERROR = "error"

#: 失败状态聚合优先级（越靠前越优先代表整体结果）。
_FAIL_PRIORITY = (
    NESTED_WRONG_PASSWORD,
    NESTED_TOOL_MISSING,
    NESTED_CORRUPT,
    NESTED_UNSUPPORTED,
    NESTED_TIMEOUT,
    NESTED_TRUNCATED,
    NESTED_DEPTH_EXCEEDED,
    NESTED_ERROR,
)

#: B-3 默认嵌套深度上限（对齐 NCM1 ``extract_max_depth=5``）。
DEFAULT_NESTED_DEPTH = 5

#: 本批可递归解压的归档后缀；其余归档格式只留痕、不向下展开。
_SUPPORTED_ARCHIVE_SUFFIX = ".zip"

#: 最终小说文件后缀（本批接受 txt；其他非归档产物计入 others）。
_DEFAULT_NOVEL_EXTS = (".txt",)


@dataclass(frozen=True)
class LayerAttempt:
    """一层解压结果（由一层解压回调返回；不含密码明文文本）。"""

    ok: bool
    status: str
    reason: str = ""
    truncated: bool = False
    #: 本层成功所用口令，仅内存回传供下一层继承；不进 repr / 日志 / 落库。
    used_password: Optional[str] = field(default=None, repr=False)


@dataclass(frozen=True)
class LayerReport:
    """单层级解压留痕（不含密码明文）。"""

    level: int
    archive: str
    status: str
    note: str = ""
    used_password: Optional[str] = field(default=None, repr=False)


@dataclass(frozen=True)
class NestedExtractResult:
    """递归解压聚合结果。"""

    #: 整体状态（``NESTED_OK`` 表示各层均成功；否则为首个高优先级失败分类）。
    status: str
    #: 最终小说文件（隔离暂存根内绝对路径）。
    novels: tuple[Path, ...] = field(default_factory=tuple)
    #: 非归档、非小说的中间产物。
    others: tuple[Path, ...] = field(default_factory=tuple)
    #: 跳过 / 拒绝条目：(相对路径, 原因)。
    skipped: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    #: 各层级留痕。
    levels: tuple[LayerReport, ...] = field(default_factory=tuple)
    #: 到达的最深层级（0 起）。
    max_level: int = 0
    reason: str = ""
    #: 最后一层成功口令，仅内存回传供保存询问；不进 repr / 对外文本。
    used_password: Optional[str] = field(default=None, repr=False)


#: 一层解压回调签名：(归档路径, 本层暂存目录, 层级序号, 上层继承口令, 本层候选口令)
#: -> :class:`LayerAttempt`。回调负责本层口令归集 / 重试策略；编排器只透传层级上下文。
LayerExtractor = Callable[
    [Path, Path, int, Optional[str], list[str]], LayerAttempt,
]


class _Collect:
    """递归过程中的可变累积容器，结束后折算为不可变 :class:`NestedExtractResult`。"""

    def __init__(self) -> None:
        self.novels: list[Path] = []
        self.others: list[Path] = []
        self.skipped: list[tuple[str, str]] = []
        self.levels: list[LayerReport] = []
        self.max_level = 0
        self.status: str = NESTED_OK
        self.reason = ""
        self.used_password: Optional[str] = None

    def mark_fail(self, status: str, reason: str) -> None:
        if self.status == NESTED_OK:
            self.status, self.reason = status, reason
            return
        if _FAIL_PRIORITY.index(status) < _FAIL_PRIORITY.index(self.status):
            self.status, self.reason = status, reason

    def to_result(self) -> NestedExtractResult:
        return NestedExtractResult(
            status=self.status,
            novels=tuple(self.novels),
            others=tuple(self.others),
            skipped=tuple(self.skipped),
            levels=tuple(self.levels),
            max_level=self.max_level,
            reason=self.reason,
            used_password=self.used_password,
        )


class NestedExtractor:
    """嵌套归档递归编排器；一层解压回调可注入以便隔离测试。"""

    def __init__(
        self,
        adapter: SevenZipAdapter | None = None,
        limits: ExtractLimits | None = None,
        novel_exts: Sequence[str] = _DEFAULT_NOVEL_EXTS,
        layer_extractor: LayerExtractor | None = None,
    ) -> None:
        self._adapter = adapter if adapter is not None else SevenZipAdapter()
        self._limits = limits or dataclasses.replace(
            DEFAULT_LIMITS, max_nesting_depth=DEFAULT_NESTED_DEPTH,
        )
        self._novel_exts = tuple(ext.lower() for ext in novel_exts)
        self._layer_extractor: LayerExtractor = layer_extractor or self._default_layer_extractor

    # ------------------------------------------------------------ 对外入口

    def extract(
        self,
        archive: Path | str,
        dest_root: Path | str,
        chosen_passwords: Sequence[str] = (),
        inherited: Optional[str] = None,
    ) -> NestedExtractResult:
        """递归解压 ``archive`` 到 ``dest_root`` 下的层级目录。

        - ``chosen_passwords``：上层用户明确选定的候选口令（顺序即尝试顺序）；
        - ``inherited``：来自更上一层的成功口令，作为本层第一候选。
        """
        out = _Collect()
        self._walk(Path(archive), Path(dest_root), list(chosen_passwords), inherited, 0, out)
        return out.to_result()

    # ------------------------------------------------------------ 递归

    def _walk(
        self,
        archive: Path,
        dest_root: Path,
        chosen: list[str],
        inherited: Optional[str],
        level: int,
        out: _Collect,
    ) -> None:
        if level > self._limits.max_nesting_depth:
            out.skipped.append((archive.name, f"嵌套层级超过上限 {self._limits.max_nesting_depth}"))
            out.mark_fail(NESTED_DEPTH_EXCEEDED, f"嵌套层级超过上限 {self._limits.max_nesting_depth}")
            return

        out.max_level = max(out.max_level, level)
        level_dir = self._unique_dir(dest_root / f"L{level}", archive.stem)
        level_dir.mkdir(parents=True, exist_ok=True)

        # 候选：继承口令优先，其次用户选定；原样保留，不去除首尾空格，不枚举密码库。
        candidates = self._merge_candidates([inherited], chosen)
        attempt = self._layer_extractor(archive, level_dir, level, inherited, candidates)
        out.levels.append(LayerReport(
            level=level, archive=archive.name, status=attempt.status,
            used_password=attempt.used_password,
        ))
        if attempt.used_password:
            out.used_password = attempt.used_password

        if not attempt.ok:
            out.mark_fail(attempt.status, attempt.reason)
            return

        next_inherited = attempt.used_password or inherited
        for child in sorted(level_dir.rglob("*")):
            if not child.is_file():
                continue
            if is_ignored_file_name(child.name):
                continue
            suffix = child.suffix.lower()
            if suffix in NESTED_ARCHIVE_SUFFIXES:
                self._handle_archive(child, dest_root, level, chosen, next_inherited, out)
            elif suffix in self._novel_exts:
                out.novels.append(child)
            else:
                out.others.append(child)

    def _handle_archive(
        self,
        archive: Path,
        dest_root: Path,
        level: int,
        chosen: list[str],
        inherited: Optional[str],
        out: _Collect,
    ) -> None:
        suffix = archive.suffix.lower()
        rel = str(archive.relative_to(dest_root))
        if suffix != _SUPPORTED_ARCHIVE_SUFFIX:
            out.skipped.append((rel, f"暂不支持的归档格式 {suffix}"))
            return
        if level + 1 > self._limits.max_nesting_depth:
            out.skipped.append((rel, f"嵌套层级超过上限 {self._limits.max_nesting_depth}"))
            out.mark_fail(NESTED_DEPTH_EXCEEDED, f"嵌套层级超过上限 {self._limits.max_nesting_depth}")
            return
        self._walk(archive, dest_root, chosen, inherited, level + 1, out)

    # ------------------------------------------------------------ 默认一层解压

    def _default_layer_extractor(
        self, archive: Path, dest: Path, level: int, inherited: Optional[str],
        candidates: list[str],
    ) -> LayerAttempt:
        """一层解压：加密走 B-1 适配器；非加密走既有安全 stdlib 解压。"""
        if archive_is_encrypted(archive):
            res: SevenZipResult = self._adapter.extract_with_candidates(archive, dest, candidates)
            return LayerAttempt(
                ok=res.ok, status=res.status, reason=res.reason,
                used_password=res.used_password,
            )
        try:
            archived = extract_zip(archive, dest, self._limits)
        except ArchiveError as exc:
            return LayerAttempt(ok=False, status=NESTED_CORRUPT, reason=str(exc))
        if archived.truncated:
            return LayerAttempt(ok=False, status=NESTED_TRUNCATED, reason=archived.truncate_reason)
        return LayerAttempt(ok=True, status=NESTED_OK)

    # ------------------------------------------------------------ 工具

    @staticmethod
    def _merge_candidates(*groups: Sequence[str] | None) -> list[str]:
        """合并多组候选口令：保序、去重；原样保留（不 strip 首尾空格）。"""
        merged: list[str] = []
        seen: set[str] = set()
        for group in groups:
            if not group:
                continue
            for value in group:
                if value is None:
                    continue
                if value in seen:
                    continue
                seen.add(value)
                merged.append(value)
        return merged

    @staticmethod
    def _unique_dir(parent: Path, stem: str) -> Path:
        parent.mkdir(parents=True, exist_ok=True)
        base = (stem or "archive")[:80] or "archive"
        name = base
        index = 1
        while (parent / name).exists():
            name = f"{base} ({index})"
            index += 1
        return parent / name
