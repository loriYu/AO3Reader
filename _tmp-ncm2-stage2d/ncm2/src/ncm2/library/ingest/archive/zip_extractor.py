"""ZIP 安全解压（D7-IN-2）。

安全口径：
- 不使用 ``ZipFile.extractall`` / ``extract``（其默认行为不承担本批的条目名 / 限额 /
  软链 / 加密复核）；逐条手工解析、逐条写目标目录；
- 每条目先过 :mod:`.safety` 名称与边界校验，再复核条目类型、加密、嵌套归档与限额；
- 限额中止（条目数 / 总大小超限）即停止解压，已落临时目录产物不进入入库流水线，
  由调用方统一清理；
- 解压目标目录（``dest``）由调用方在任务级唯一临时目录内创建，extractor 不选择路径。
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import safety
from .limits import DEFAULT_LIMITS, ExtractLimits, NESTED_ARCHIVE_SUFFIXES


class ArchiveError(RuntimeError):
    """归档损坏、非 ZIP 格式或读取失败。"""


@dataclass(frozen=True)
class ExtractedArchive:
    """单次解压结果。"""

    # 已写出的合规产物：(临时目录内绝对路径, 归档内 Posix 相对路径)。
    extracted: tuple[tuple[Path, str], ...] = field(default_factory=tuple)
    # 被拒 / 跳过条目：(条目名, 原因)。
    skipped: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    # 实际处理的文件条目数（不含目录）。
    entries: int = 0
    # 解压后累计字节数。
    uncompressed_total: int = 0
    # 压缩后累计字节数。
    compressed_total: int = 0
    # 是否因限额中止（条目数 / 总大小超限）。
    truncated: bool = False
    truncate_reason: str = ""


def _suffix(name: str) -> str:
    return Path(name).suffix.lower()


def extract_zip(
    archive_path: Path,
    dest: Path,
    limits: ExtractLimits = DEFAULT_LIMITS,
) -> ExtractedArchive:
    """把 ``archive_path`` 安全解压到 ``dest``。

    抛 :class:`ArchiveError` 表示归档本身损坏 / 不可读；条目级拒绝记入 ``skipped``，
    不抛异常。限额中止置 ``truncated=True``。
    """
    extracted: list[tuple[Path, str]] = []
    skipped: list[tuple[str, str]] = []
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
            name = getattr(info, "filename", "") or ""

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

            # 条目数限额。
            entries += 1
            if entries > limits.max_entries:
                truncated = True
                truncate_reason = f"条目数超过上限 {limits.max_entries}"
                break

            file_size = int(getattr(info, "file_size", 0) or 0)
            compress_size = int(getattr(info, "compress_size", 0) or 0)

            if file_size > limits.max_entry_bytes:
                skipped.append((name, f"单文件大小超过上限 {limits.max_entry_bytes} 字节"))
                continue
            if uncompressed + file_size > limits.max_total_bytes:
                truncated = True
                truncate_reason = f"解压总大小超过上限 {limits.max_total_bytes} 字节"
                break
            if compress_size > 0 and limits.max_ratio > 0:
                ratio = file_size / compress_size
                if ratio > limits.max_ratio:
                    skipped.append((name, f"压缩比 {ratio:.1f} 超过上限 {limits.max_ratio}"))
                    continue

            try:
                data = zf.read(info)
            except (OSError, zipfile.LargeZipFile, RuntimeError) as exc:
                skipped.append((name, f"条目读取失败: {exc}"))
                continue

            # 写前二次边界复核：归一化目标必须仍在 dest 内。
            target2, reason = safety.resolve_member_target(name, dest)
            if target2 is None:
                skipped.append((name, reason or "条目写出前边界复核未通过"))
                continue

            target2.parent.mkdir(parents=True, exist_ok=True)
            target2.write_bytes(data)
            extracted.append((target2, rel))
            uncompressed += file_size
            compressed += compress_size

    return ExtractedArchive(
        extracted=tuple(extracted),
        skipped=tuple(skipped),
        entries=entries,
        uncompressed_total=uncompressed,
        compressed_total=compressed,
        truncated=truncated,
        truncate_reason=truncate_reason,
    )
