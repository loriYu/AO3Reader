"""HashService：原始字节 SHA256 哈希。

口径基线（r4d D13 / r5b）：
- 按文件原始字节计算，不做编码转换、不做繁简归一；
- 不依据文件名、扩展名或内容推断内容；
- 繁简归一、版本比对等不替代原始字节哈希。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

DIGEST_ALGORITHM = "sha256"
_DEFAULT_CHUNK = 1024 * 1024


class HashError(RuntimeError):
    """哈希计算失败（路径不可读、类型错误等）。"""


class HashService:
    """流式分块计算文件 / 字节的 SHA256 十六进制摘要。"""

    def __init__(self, chunk_size: int = _DEFAULT_CHUNK) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size 必须为正整数")
        self._chunk = chunk_size

    @staticmethod
    def hash_bytes(data: bytes) -> str:
        """计算内存字节的 SHA256 摘要（十六进制）。"""
        return hashlib.sha256(data).hexdigest()

    def hash_file(self, path: str | Path) -> str:
        """流式分块计算文件原始字节的 SHA256 摘要（十六进制）。"""
        p = Path(path)
        if not p.exists():
            raise HashError(f"文件不存在: {p}")
        if p.is_dir():
            raise HashError(f"路径是目录，不是文件: {p}")
        h = hashlib.sha256()
        try:
            with p.open("rb") as fh:
                while True:
                    block = fh.read(self._chunk)
                    if not block:
                        break
                    h.update(block)
        except OSError as exc:
            raise HashError(f"读取文件失败: {p}") from exc
        return h.hexdigest()
