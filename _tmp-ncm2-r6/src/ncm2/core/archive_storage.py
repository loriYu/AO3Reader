"""ArchiveStorage：归档暂存、回读、校验与安全替换基础。

口径（r5b 01·本地文件适配层）：
- 归档写入 / 校验 / 安全替换；具体校验粒度（条目级 CRC / 哈希）归 07 专题 / B6；
- 归档安全替换属受保护副作用，必须持有有效许可；替换前回读校验暂存内容，
  校验失败保留旧副本，不留半截归档；
- ZIP 分组、分片、全局索引等旧版归档业务归后续专题，本批不复制。
"""

from __future__ import annotations

import os
from pathlib import Path

from ..security.errors import (
    AdapterNotAssembledError,
    NoPermitError,
    OperationMismatchError,
)
from ..security.permit import OperationKind, Permit
from .hash_service import HashService
from .path_guard import PathGuard


class ArchiveError(RuntimeError):
    """归档暂存 / 校验 / 替换失败。"""


class ArchiveStorage:
    """归档暂存与安全替换基础件。"""

    def __init__(
        self,
        guard: PathGuard,
        hash_service: HashService,
        stage_dir: str | Path,
        assembled: bool = False,
    ) -> None:
        self._guard = guard
        self._hash = hash_service
        self._assembled = assembled
        self.stage_dir = guard.resolve(stage_dir)
        self.stage_dir.mkdir(parents=True, exist_ok=True)

    def stage_bytes(self, name: str, data: bytes) -> Path:
        """暂存字节到暂存目录，并回读校验哈希一致。"""
        target = self.stage_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        digest = self.verify(target)
        if digest != self._hash.hash_bytes(data):
            self._unlink_quiet(target)
            raise ArchiveError(f"暂存回读校验不一致: {target}")
        return target

    def read_back(self, path: str | Path) -> bytes:
        p = self._guard.resolve(path)
        if not p.exists():
            raise ArchiveError(f"归档文件不存在: {p}")
        return p.read_bytes()

    def verify(self, path: str | Path) -> str:
        """回读计算原始字节 SHA256。"""
        return self._hash.hash_file(self._guard.resolve(path))

    def safe_replace(self, target: str | Path, staged: str | Path,
                     permit: Permit | None) -> None:
        """归档安全替换：必须由入口装配且持有有效许可；失败保留旧副本。"""
        if not self._assembled:
            raise AdapterNotAssembledError(
                "归档适配器未经执行入口合法装配，拒绝执行受保护操作"
            )
        # 适配器侧二次验证：装配合法 + 许可可信 + 操作类型一致；要素与消费状态
        # 由统一入口复核，适配器不重复 check，避免与已消费许可状态冲突。
        if permit is None:
            raise NoPermitError("归档安全替换未持有许可")
        if not permit.is_trusted():
            raise NoPermitError("许可未经可信签发，拒绝执行受保护操作")
        if permit.operation is not OperationKind.DESTRUCTIVE:
            raise OperationMismatchError(
                f"操作不符: 许可={permit.operation.value} 调用=destructive"
            )
        t = self._guard.resolve(target)
        s = self._guard.resolve(staged)
        if not s.exists():
            raise ArchiveError(f"暂存归档不存在: {s}")
        # 替换前再次回读校验暂存内容。
        if self.verify(s) != self._hash.hash_bytes(s.read_bytes()):
            raise ArchiveError(f"暂存归档校验失败，保留旧副本: {t}")
        backup: Path | None = None
        try:
            if t.exists():
                backup = t.with_name(t.name + ".bak")
                os.replace(t, backup)
            os.replace(s, t)
            self._unlink_quiet(backup)
        except OSError as exc:
            if backup is not None and backup.exists() and not t.exists():
                os.replace(backup, t)
            self._unlink_quiet(s)
            raise ArchiveError(f"归档安全替换失败: {t}") from exc

    @staticmethod
    def _unlink_quiet(path: Path | None) -> None:
        if path is None:
            return
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
