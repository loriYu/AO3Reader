"""ArchiveStorage：归档暂存、回读、校验与安全替换基础。

口径（r5b 01·本地文件适配层）：
- 归档写入 / 校验 / 安全替换；具体校验粒度（条目级 CRC / 哈希）归 07 专题 / B6；
- 归档安全替换属受保护副作用，必须经统一执行入口装配、出示入口签发的单次执行
  凭证；替换前回读校验暂存内容，校验失败保留旧副本，不留半截归档；
- ZIP 分组、分片、全局索引等旧版归档业务归后续专题，本批不复制。

M5b 复审加固（P0-2）：构造函数不提供装配开关；业务直接实例化的适配器未装配，
受保护替换一律拒绝；不接收裸许可做可信判断。
"""

from __future__ import annotations

import os
from pathlib import Path

from ..security.errors import (
    AdapterNotAssembledError,
    NoPermitError,
    OperationMismatchError,
    TicketInvalidError,
)
from ..security.permit import OperationKind
from ..security.ticket import AssemblyCredential, ExecutionTicket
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
        anchor: object | None = None,
    ) -> None:
        self._guard = guard
        self._hash = hash_service
        # 入口私有装配锚点：仅由统一执行入口在构造适配器时绑定；外部直接实例化的
        # 适配器锚点为 None，任何自造凭证都无法与其配对。
        self._anchor = anchor
        self._assembly: AssemblyCredential | None = None
        self.stage_dir = guard.resolve(stage_dir)
        self.stage_dir.mkdir(parents=True, exist_ok=True)

    # ---- 内部装配（仅统一执行入口调用）----

    def _assemble(self, credential: AssemblyCredential) -> None:
        """校验凭证锚点与本适配器绑定的入口锚点为同一引用，拒绝外部自造凭证。"""
        if self._anchor is None:
            raise AdapterNotAssembledError(
                "归档适配器未经执行入口绑定，拒绝装配"
            )
        if not isinstance(credential, AssemblyCredential):
            raise AdapterNotAssembledError(
                "装配凭证类型非法：普通调用方不得自行装配适配器"
            )
        if credential.anchor is not self._anchor:
            raise AdapterNotAssembledError(
                "装配凭证锚点与本执行入口不一致，拒绝装配"
            )
        self._assembly = credential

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
                     ticket: ExecutionTicket | None) -> None:
        """归档安全替换：必须入口装配 + 合法单次执行凭证；失败保留旧副本。"""
        if self._assembly is None:
            raise AdapterNotAssembledError(
                "归档适配器未经执行入口合法装配，拒绝执行受保护操作"
            )
        if ticket is None:
            raise NoPermitError("归档安全替换未持有执行凭证")
        if not self._assembly.verify_ticket(ticket):
            raise TicketInvalidError("执行凭证不来自合法入口或已被篡改")
        if ticket.operation is not OperationKind.DESTRUCTIVE:
            raise OperationMismatchError(
                f"操作不符: 凭证={ticket.operation.value} 调用=destructive"
            )
        if ticket.target != str(target):
            raise TicketInvalidError("执行凭证目标与本次操作目标不一致")
        ticket.consume()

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
