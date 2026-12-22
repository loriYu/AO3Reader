"""压缩包解压限额（D7-IN-2）。

口径：
- 限额为本批隔离内测保守默认值，集中在一处定义，便于后续按长期数据规模复核调整；
- 不把解压库自身的默认行为当作完整安全保护：条目数 / 单文件大小 / 总解压大小 /
  压缩比 / 嵌套深度均在应用层逐条复核；
- 本批只解一层：归档内再次出现的归档不做二次递归解压。
"""

from __future__ import annotations

from dataclasses import dataclass

# 归档内再次出现的归档后缀：本批不二次解压，作为普通条目留痕拒绝。
NESTED_ARCHIVE_SUFFIXES = (".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz")


@dataclass(frozen=True)
class ExtractLimits:
    """单归档解压限额。"""

    # 条目数上限（含目录条目之外的文件条目）。
    max_entries: int = 2000
    # 单个条目解压后字节数上限。
    max_entry_bytes: int = 20 * 1024 * 1024
    # 整包解压后总字节数上限（累计，含已写出条目）。
    max_total_bytes: int = 100 * 1024 * 1024
    # 压缩比上限：解压后大小 / 压缩后大小，超过视为高压缩比炸弹。
    max_ratio: float = 50.0
    # 嵌套解压深度：固定 1，不递归解压归档内归档。
    max_nesting_depth: int = 1


# 隔离内测默认限额。
DEFAULT_LIMITS = ExtractLimits()
