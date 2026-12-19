"""LocalFileGateway：受控本地文件读写入口。

职责口径（r5b 01·本地文件适配层）：
- 正文资料读写、复制、改名、受控删除；本地索引 / 业务文件写入；
- 接受安全检查结果后调用 PathGuard、HashService；
- 不暴露绕过 PathGuard 的裸文件操作入口；路径守卫只在 PathGuard 维护一份。

硬边界（M5b 复审加固，P0-2）：
- 普通可逆读写在隔离资料 / 临时目录内进行；
- 删除、覆盖替换始终属受保护副作用，必须经统一执行入口装配、并出示入口签发的
  单次执行凭证；适配器侧复核凭证归属本入口、未被重复使用、操作类型一致；
- 构造函数不提供装配开关，业务直接实例化的适配器处于未装配状态，受保护
  副作用一律拒绝；不接收裸许可做可信判断；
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
    TargetExistsError,
    TicketInvalidError,
)
from ..security.permit import OperationKind
from ..security.ticket import AssemblyCredential, ExecutionTicket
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
    ) -> None:
        self._guard = guard
        self._hash = hash_service
        # 入口私有装配锚点：不由适配器构造参数接收，仅由统一执行入口在内部闭环
        # 绑定；外部直接实例化的适配器锚点为 None，任何自造凭证都无法与其配对。
        self._anchor: object | None = None
        # 受控装配凭证仅由统一执行入口经内部装配闭环下发；未装配时为 None。
        # 入口秘密不下发到适配器字段，验签经凭证的受保护方法完成。
        self._assembly: AssemblyCredential | None = None

    # ---- 内部装配（仅统一执行入口调用）----

    def _assemble(self, credential: AssemblyCredential) -> None:
        """由入口在内部装配；校验凭证锚点与本适配器绑定的入口锚点为同一引用。"""
        if self._anchor is None:
            raise AdapterNotAssembledError(
                "适配器未经执行入口绑定，拒绝装配"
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

    def write_bytes_new(self, path: str | Path, data: bytes) -> Path:
        """创建式写入：目标必须不存在；已存在即拒绝，不修改原文件。

        存在性检查与 ``O_CREAT|O_EXCL`` 原子创建在同一适配器调用内完成；
        进程内同一目标串行由入口目标锁保证（检查与创建同处锁范围），跨进程
        并发仍属后续专题。父目录由本适配器在守卫目录内创建。
        """
        p = self._resolve(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists():
            raise TargetExistsError(f"归档目标已存在，拒绝覆盖: {p}")
        try:
            fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError as exc:
            raise TargetExistsError(f"归档目标已存在，拒绝覆盖: {p}") from exc
        except OSError as exc:
            raise GatewayError(f"创建式写入失败: {p}") from exc
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
        except OSError as exc:
            self._unlink_quiet(p)
            raise GatewayError(f"创建式写入失败: {p}") from exc
        return p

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

    # ---- 受保护副作用（须入口装配 + 单次执行凭证）----

    def delete(self, path: str | Path, ticket: ExecutionTicket | None) -> None:
        """不可逆删除：必须由入口装配且持有合法单次执行凭证。"""
        self._require_assembled()
        self._require_ticket(ticket, OperationKind.DESTRUCTIVE, path)
        p = self._resolve(path)
        try:
            p.unlink()
        except OSError as exc:
            raise GatewayError(f"删除失败: {p}") from exc

    def overwrite_replace(self, target: str | Path, staged: str | Path,
                          ticket: ExecutionTicket | None) -> None:
        """覆盖 / 安全替换：必须由入口装配且持有合法单次执行凭证；失败保留旧副本。"""
        self._require_assembled()
        self._require_ticket(ticket, OperationKind.DESTRUCTIVE, target)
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
        if self._assembly is None:
            raise AdapterNotAssembledError(
                "适配器未经执行入口合法装配，拒绝执行受保护操作"
            )

    def _require_ticket(self, ticket: ExecutionTicket | None,
                        operation: OperationKind, target: str | Path) -> None:
        # 适配器侧二次验证：受控装配凭证存在 + 执行凭证归属本入口 + 完整未篡改 +
        # 单次未用 + 操作类型一致。要素（对象/目标/模式/授权/哈希）与许可消费
        # 状态由统一入口闭环，适配器不接收裸许可、不重复要素 check。
        if ticket is None:
            raise NoPermitError("受保护操作未持有执行凭证")
        assert self._assembly is not None
        if not self._assembly.verify_ticket(ticket):
            raise TicketInvalidError("执行凭证不来自合法入口或已被篡改")
        if ticket.operation is not operation:
            raise OperationMismatchError(
                f"操作不符: 凭证={ticket.operation.value} 调用={operation.value}"
            )
        if ticket.target != str(target):
            raise TicketInvalidError("执行凭证目标与本次操作目标不一致")
        ticket.consume()

    @staticmethod
    def _unlink_quiet(path: Path | None) -> None:
        if path is None:
            return
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
