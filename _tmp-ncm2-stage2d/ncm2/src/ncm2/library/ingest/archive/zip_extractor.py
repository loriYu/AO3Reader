"""ZIP 安全解压（D7-IN-2 / R1 补修）。

安全口径：
- 不使用 ``ZipFile.extractall`` / ``extract``（其默认行为不承担本批的条目名 / 限额 /
  软链 / 加密复核）；逐条手工解析、逐条写目标目录；
- 分块流式读取与写入，不一次性把整条解压条目载入内存；实际解压字节逐块累计，
  单文件 / 整包实际输出受硬限额约束；元数据声明值预检保留，但不替代实际计数；
- 条目级失败（CRC 不符、流截断、不支持算法、解压流错误）跳过该条目、不阻断其余合规
  条目；整包级损坏（中央目录不可读）抛 :class:`ArchiveError`；限额中止置 ``truncated``；
- 归档内规范化目标路径去重：完全重复、``./`` 规范化相同、大小写折叠冲突一律拒绝，
  不静默覆盖已有产物；
- 解压目标目录（``dest``）由调用方在任务级唯一临时目录内创建，extractor 不选择路径。
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import safety
from .limits import DEFAULT_LIMITS, ExtractLimits, NESTED_ARCHIVE_SUFFIXES
from ..ignore import is_ignored_member

# 分块读取 / 写入缓冲区（64 KiB），限制单次内存峰值。
CHUNK_SIZE = 64 * 1024


class ArchiveError(RuntimeError):
    """整包级损坏：归档中央目录不可读、非 ZIP 格式或无法打开。"""


class _EntryLimit(Exception):
    """条目实际输出触发硬限额（内部信号，交由调用方判为整包中止）。"""


# 条目级解压异常：CRC 不符 / 流截断 / 不支持算法 / 解压流错误 / IO 错误。
_ENTRY_READ_ERRORS = (
    zipfile.BadZipFile,
    EOFError,
    RuntimeError,
    NotImplementedError,
    OSError,
    zipfile.LargeZipFile,
)


def _classify_entry_error(exc: Exception) -> str:
    if isinstance(exc, zipfile.BadZipFile):
        return f"条目 CRC 校验失败或损坏: {exc}"
    if isinstance(exc, EOFError):
        return f"条目压缩数据意外截断: {exc}"
    if isinstance(exc, NotImplementedError):
        return f"不支持的压缩算法: {exc}"
    if isinstance(exc, RuntimeError):
        return f"解压流错误: {exc}"
    return f"条目读取失败: {exc}"


@dataclass(frozen=True)
class ExtractedArchive:
    """单次解压结果。"""

    # 已写出的合规产物：(临时目录内绝对路径, 归档内 Posix 相对路径)。
    extracted: tuple[tuple[Path, str], ...] = field(default_factory=tuple)
    # 安全 / 策略拒绝条目：(条目名, 原因)。
    skipped: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    # 条目级损坏失败：(条目名, 原因)，区别于安全拒绝。
    failed: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    # 忽略的系统垃圾条目：(条目名, 原因)，不进入产物 / 拒绝 / 失败任一分类。
    ignored: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    # 实际处理的文件条目数（不含目录）。
    entries: int = 0
    # 实际解压后累计字节数（逐块累计，非元数据声明值）。
    uncompressed_total: int = 0
    # 压缩后累计字节数（元数据统计值）。
    compressed_total: int = 0
    # 是否因限额中止（条目数 / 单文件实际超限 / 整包实际总量超限）。
    truncated: bool = False
    truncate_reason: str = ""


def _suffix(name: str) -> str:
    return Path(name).suffix.lower()


def _remove_partial(target: Path) -> None:
    """删除半成品目标（调用方须确保句柄已关闭）。

    删除失败（如 Windows 文件仍被占用抛 ``PermissionError``）静默忽略：半成品随临时
    目录最终 ``rmtree`` 兜底清理；删除异常不得覆盖上层的限额 / 失败归类语义。
    """
    try:
        target.unlink(missing_ok=True)
    except OSError:
        pass


def _stream_extract(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    target: Path,
    limits: ExtractLimits,
    running_total: int,
) -> int:
    """分块流式解压单条目，返回实际写出字节数。

    逐块累计实际输出；单文件 / 整包实际超限抛 :class:`_EntryLimit`。
    条目级解压异常向上抛，由调用方归类。
    """
    actual = 0
    target.parent.mkdir(parents=True, exist_ok=True)
    with zf.open(info) as stream:
        with open(target, "wb") as out:
            while True:
                chunk = stream.read(CHUNK_SIZE)
                if not chunk:
                    break
                actual += len(chunk)
                if actual > limits.max_entry_bytes:
                    # 只抛限额异常；文件句柄仍打开，不在此处删除（Windows 占用会抛
                    # PermissionError）。句柄由下方 with 退出关闭后，交由调用方删半成品。
                    raise _EntryLimit(
                        f"单文件实际输出 {actual} 字节超过上限 {limits.max_entry_bytes}"
                    )
                if running_total + actual > limits.max_total_bytes:
                    raise _EntryLimit(
                        f"整包实际输出 {running_total + actual} 字节超过上限 "
                        f"{limits.max_total_bytes}"
                    )
                out.write(chunk)
    return actual


def extract_zip(
    archive_path: Path,
    dest: Path,
    limits: ExtractLimits = DEFAULT_LIMITS,
) -> ExtractedArchive:
    """把 ``archive_path`` 安全解压到 ``dest``。

    整包不可读抛 :class:`ArchiveError`；条目级拒绝记入 ``skipped``，条目损坏记入
    ``failed``；限额中止置 ``truncated=True``，已落临时目录产物不进入入库流水线。
    """
    extracted: list[tuple[Path, str]] = []
    skipped: list[tuple[str, str]] = []
    failed: list[tuple[str, str]] = []
    ignored: list[tuple[str, str]] = []
    seen_targets: set[str] = set()
    entries = 0
    uncompressed = 0
    compressed = 0
    truncated = False
    truncate_reason = ""

    try:
        zf = zipfile.ZipFile(archive_path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ArchiveError(f"ZIP 归档损坏或不可读: {exc}") from exc

    with zf:
        for info in zf.infolist():
            # 安全校验基于归档原始名（``orig_filename``）：stdlib 读取侧在 Windows 会
            # 把条目名中的反斜杠规范化为正斜杠（``_sanitize_filename``），若使用清洗
            # 后的 ``filename``，反斜杠拒绝规则会在 Windows 被绕过。``orig_filename``
            # 保留中央目录解码后的原始名；``filename`` 仅作兜底。
            name = (getattr(info, "orig_filename", None)
                    or getattr(info, "filename", "") or "")

            if safety.is_dir_member(info):
                continue

            # 类型 / 标记复核。
            if safety.is_symlink_member(info):
                skipped.append((name, "符号链接条目：不落地为软链、不跟随目标"))
                continue
            if safety.is_encrypted_member(info):
                skipped.append((name, "加密条目：本批不解密解压"))
                continue
            if _suffix(name) in NESTED_ARCHIVE_SUFFIXES:
                skipped.append((name, "嵌套归档：本批只解一层，不二次解压"))
                continue

            target, reason = safety.resolve_member_target(name, dest)
            if target is None:
                skipped.append((name, reason or "条目名不安全"))
                continue
            rel, _ = safety.validate_member_name(name)

            # 忽略系统垃圾条目：在路径穿越 / 软链 / 加密等安全校验之后判定，
            # 恶意名称仍由上方安全拒绝逻辑拦截，不因命中忽略规则被放行。
            if rel and is_ignored_member(rel):
                ignored.append((name, "忽略条目：系统垃圾目录 / 文件名"))
                continue

            # 归档内目标路径唯一性：折叠大小写 + 规范化后冲突拒绝，不静默覆盖。
            dedup_key = rel.lower()
            if dedup_key in seen_targets:
                skipped.append((name, f"归档内重复目标路径: {rel}（大小写折叠后冲突）"))
                continue

            # 条目数限额。
            entries += 1
            if entries > limits.max_entries:
                truncated = True
                truncate_reason = f"条目数超过上限 {limits.max_entries}"
                break

            file_size = int(getattr(info, "file_size", 0) or 0)
            compress_size = int(getattr(info, "compress_size", 0) or 0)

            # 元数据声明值预检（快速拦截明显超限）；不替代下面的实际字节计数。
            if file_size > limits.max_entry_bytes:
                skipped.append((name, f"声明大小 {file_size} 字节超过单文件上限 "
                                     f"{limits.max_entry_bytes} 字节"))
                continue
            if uncompressed + file_size > limits.max_total_bytes:
                truncated = True
                truncate_reason = f"声明总量超过上限 {limits.max_total_bytes} 字节"
                break
            if compress_size > 0 and limits.max_ratio > 0:
                ratio = file_size / compress_size
                if ratio > limits.max_ratio:
                    skipped.append((name, f"压缩比 {ratio:.1f} 超过上限 {limits.max_ratio}"))
                    continue

            try:
                actual = _stream_extract(zf, info, target, limits, uncompressed)
            except _EntryLimit as exc:
                # _stream_extract 的 with 已退出、句柄关闭后再删半成品；删除失败不把
                # 限额异常降级为普通条目失败，整包仍按 truncated 中止。
                _remove_partial(target)
                truncated = True
                truncate_reason = str(exc)
                break
            except _ENTRY_READ_ERRORS as exc:
                _remove_partial(target)
                failed.append((name, _classify_entry_error(exc)))
                continue

            seen_targets.add(dedup_key)
            extracted.append((target, rel))
            uncompressed += actual
            compressed += compress_size

    return ExtractedArchive(
        extracted=tuple(extracted),
        skipped=tuple(skipped),
        failed=tuple(failed),
        ignored=tuple(ignored),
        entries=entries,
        uncompressed_total=uncompressed,
        compressed_total=compressed,
        truncated=truncated,
        truncate_reason=truncate_reason,
    )
