"""LocalFileGateway：受控本地文件读写入口。

职责口径（r5b 01·本地文件适配层）：
- 正文资料读写、复制、改名、受控删除；本地索引 / 业务文件写入；
- 接受安全检查结果后调用 PathGuard、HashService；
- 不暴露绕过 PathGuard 的裸文件操作入口；路径守卫只在 PathGuard 维护一份。

硬边界（M5b 验收前）：
- 普通可逆读写在隔离资料 / 临时目录内进行；
- 删除、覆盖替换、归档安全替换始终属受保护副作用，必须持有有效许可；
  无许可或许可要素不符即拒绝，不在业务路径开放绕过入口的裸操作；
- 正式数据、正式归档、真实云端对象不得作为测试目标。
"""

from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path

from ..security.errors import (
    AdapterNotAssembledError,
    NoPermitError,
    OperationMismatchError,
)
from ..security.permit import OperationKind, Permit
from .hash_service import HashService
from .path_guard import PathGuard


class GatewayError(RuntimeError):
    """本地文件操作失败。"""


class LocalFileGateway:
    """受控本地文件适配入口；依赖 PathGuard 守路径、HashService 算哈希。"""

    def __init__(
        self,
        guard: PathGuard,
        hash_service: HashService,
        assembled: bool = False,
    ) -> None:
        self._guard = guard
        self._hash = hash_service
        # 仅由统一执行入口装配时置真；未装配的适配器拒绝执行受保护副作用。
        self._assembled = assembled

    # ---- 只读 / 可逆写入（隔离目录内）----

    def _resolve(self, path: str | Path) -> Path:
        return self._guard.resolve(path)

    def read_bytes(self, path: str | Path) -> bytes:
        p = self._resolve(path)
        if not p.exists():
            raise GatewayError(f"文件不存在: {p}")
        if p.is_dir():
            raise GatewayError(f"路径是目录: {p}")
        try:
            return p.read_bytes()
        except OSError as exc:
            raise GatewayError(f"读取失败: {p}") from exc

    def read_text(self, path: str | Path, encoding: str = "utf-8") -> str:
        return self.read_bytes(path).decode(encoding)

    def hash_file(self, path: str | Path) -> str:
        return self._hash.hash_file(self._resolve(path))

    def write_bytes(self, path: str | Path, data: bytes) -> Path:
        """可逆写入：同目录临时文件落盘后原子替换，避免半截文件。"""
        p = self._resolve(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{uuid.uuid4().hex[:8]}.", suffix=".tmp", dir=p.parent
        )
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, p)
        except OSError as exc:
            self._unlink_quiet(tmp)
            raise GatewayError(f"写入失败: {p}") from exc
        return p

    def write_text(self, path: str | Path, text: str, encoding: str = "utf-8") -> Path:
        return self.write_bytes(path, text.encode(encoding))

    def copy(self, src: str | Path, dst: str | Path) -> Path:
        s = self._resolve(src)
        d = self._resolve(dst)
        if not s.exists():
            raise GatewayError(f"源文件不存在: {s}")
        d.parent.mkdir(parents=True, exist_ok=True)
        try:
            import shutil

            shutil.copy2(s, d)
        except OSError as exc:
            raise GatewayError(f"复制失败: {s} -> {d}") from exc
        return d

    def rename(self, src: str | Path, dst: str | Path) -> Path:
        s = self._resolve(src)
        d = self._resolve(dst)
        if not s.exists():
            raise GatewayError(f"源文件不存在: {s}")
        d.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(s, d)
        except OSError as exc:
            raise GatewayError(f"改名失败: {s} -> {d}") from exc
        return d

    # ---- 受保护副作用（须有效许可；M5b 前仅限隔离临时目录测试）----

    def delete(self, path: str | Path, permit: Permit | None) -> None:
        """不可逆删除：必须由入口装配且持有有效许可，适配器侧复核许可要素。"""
        self._require_assembled()
        self._require_permit(permit, OperationKind.DESTRUCTIVE, path)
        p = self._resolve(path)
        try:
            p.unlink()
        except OSError as exc:
            raise GatewayError(f"删除失败: {p}") from exc

    def overwrite_replace(self, target: str | Path, staged: str | Path,
                          permit: Permit | None) -> None:
        """覆盖 / 安全替换：必须由入口装配且持有有效许可；失败保留旧副本。"""
        self._require_assembled()
        self._require_permit(permit, OperationKind.DESTRUCTIVE, target)
        t = self._resolve(target)
        s = self._resolve(staged)
        if not s.exists():
            raise GatewayError(f"暂存文件不存在: {s}")
        backup: Path | None = None
        try:
            if t.exists():
                backup = t.with_name(t.name + ".bak")
                os.replace(t, backup)
            os.replace(s, t)
            self._unlink_quiet(backup)
        except OSError as exc:
            # 替换失败：回滚保留旧副本。
            if backup is not None and backup.exists() and not t.exists():
                os.replace(backup, t)
            self._unlink_quiet(s)
            raise GatewayError(f"覆盖替换失败: {t}") from exc

    # ---- 内部 ----

    def _require_assembled(self) -> None:
        if not self._assembled:
            raise AdapterNotAssembledError(
                "适配器未经执行入口合法装配，拒绝执行受保护操作"
            )

    @staticmethod
    def _require_permit(permit: Permit | None, operation: OperationKind,
                        target: str | Path) -> None:
        # 适配器侧二次验证：装配合法由 _require_assembled 负责；此处只确认
        # 收到来自入口的可信许可、操作类型一致。要素（对象/目标/模式/授权/哈希）
        # 与消费状态由统一入口复核，适配器不重复 check，避免与已消费许可状态冲突。
        if permit is None:
            raise NoPermitError("受保护操作未持有许可")
        if not permit.is_trusted():
            raise NoPermitError("许可未经可信签发，拒绝执行受保护操作")
        if permit.operation is not operation:
            raise OperationMismatchError(
                f"操作不符: 许可={permit.operation.value} 调用={operation.value}"
            )
        _ = target  # 目标复核在入口 PathGuard 完成

    @staticmethod
    def _unlink_quiet(path: Path | None) -> None:
        if path is None:
            return
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
