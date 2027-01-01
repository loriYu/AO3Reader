"""E4 凭据 Vault：受控凭据条目存储、生命周期与隔离取用（隔离库）。

职责边界（任务书二 / 裁决 1、2）：

- 凭据不以明文持久化：新条目只存 PBKDF2+Fernet 加密后的 ``encrypted_payload``；
  纯函数加解密归 ``core.crypto``，本服务负责条目生命周期、隔离维度与受控取用。
- 隔离：凭据按后端 + 账户 + 用途隔离；服务层保证同一范围至多一条 ``active`` 条目，
  同名配置不得互相覆盖；轮换 / 终态历史条目经 ``version_no`` 共存。
- 受控取用：适配器只通过 ``read_secret`` 取得短生命周期凭据；业务层不缓存完整密钥，
  服务实例不把解密明文留在字段或日志里。
- fail-closed：未解锁、条目缺失 / 吊销 / 过期 / 轮换替代、解密失败、密钥不可用、
  数据损坏一律拒绝；不自动降级到明文配置或默认凭据，也不把已吊销凭据重新启用。

本服务不连接真实云盘、不读取真实凭据；隔离测试只使用专门生成的假凭据。
"""

from __future__ import annotations

import secrets as _secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select

from ..core import crypto
from ..library.orm import (
    CRED_STATUS_ACTIVE,
    CRED_STATUS_EXPIRED,
    CRED_STATUS_REVOKED,
    CRED_STATUS_ROTATED,
    CRED_TERMINAL_STATUSES,
    CredentialEntryRow,
    VaultMetaRow,
)


class VaultError(RuntimeError):
    """Vault 基类错误；调用方按 fail-closed 处理。"""

    kind: str = "vault_error"


class VaultLockedError(VaultError):
    """Vault 未解锁即取用 / 写入凭据，或尚未初始化。"""

    kind = "locked"


class VaultNotInitializedError(VaultLockedError):
    """Vault 尚未完成初始化即尝试解锁 / 取用。"""

    kind = "not_initialized"


class VaultNotFoundError(VaultError):
    """条目不存在。"""

    kind = "not_found"


class VaultConflictError(VaultError):
    """同一后端 + 账户 + 用途已有活跃条目，禁止覆盖。"""

    kind = "conflict"


class VaultTerminalError(VaultError):
    """对已吊销 / 过期 / 轮换替代的终态条目取用或改写。"""

    kind = "terminal"


class VaultDecryptError(VaultError):
    """解密失败 / 密钥不可用 / 密文损坏。"""

    kind = "decrypt_failed"


@dataclass(frozen=True)
class CredentialView:
    """条目只读视图（对外返回；不含明文密钥）。"""

    credential_id: str
    backend: str
    account: str
    purpose: str
    scheme: str
    username_hint: str
    status: str
    version_no: int
    prev_credential_id: str
    iterations: int
    last_used_at: str
    has_secret: bool


def _now() -> datetime:
    return datetime.now(timezone.utc)


class VaultService:
    """受控凭据 Vault（隔离库；解锁会话状态只在内存）。"""

    def __init__(self, db: Any, *, iterations: int = crypto.DEFAULT_ITERATIONS) -> None:
        self._db = db
        self._iterations = iterations
        # 解锁主秘密引用；仅存内存，lock 时释放并尽力清理。不持久化派生密钥。
        self._password: Optional[bytes] = None

    # ------------------------------------------------------------ 会话状态

    @property
    def unlocked(self) -> bool:
        return self._password is not None

    @property
    def is_initialized(self) -> bool:
        """Vault 是否已建立可持久化、可验证的口令验证材料。"""
        meta = self._load_meta()
        return bool(meta and meta.verifier_b64 and meta.salt_b64)

    def initialize(self, password: str | bytes) -> crypto.UnlockMeasurement:
        """首次初始化 Vault：建立单向口令验证材料并进入解锁会话。

        - 空口令拒绝；已初始化的 Vault 重复初始化拒绝（避免用错误口令覆盖既有
          验证材料）；
        - 验证材料只存 PBKDF2 派生摘要，不存口令明文、不持久化派生密钥；
        - 初始化与后续解锁区分：未初始化的 Vault 不能靠 ``unlock`` 越过本流程。
        """
        pw = crypto._password_bytes(password)  # noqa: SLF001 - 复用口令归一
        if self.is_initialized:
            crypto.clear_buffer(pw)
            raise VaultConflictError("Vault 已初始化，禁止重复初始化覆盖验证材料")
        verifier = crypto.make_password_verifier(pw, iterations=self._iterations)
        started = _perf_counter()
        crypto._derive(pw, _secrets.token_bytes(16), self._iterations)  # noqa: SLF001
        elapsed = _perf_counter() - started
        with self._db.session() as s:
            s.add(VaultMetaRow(
                meta_id="default",
                salt_b64=verifier["salt"],
                iterations=int(verifier["it"]),
                verifier_b64=verifier["verifier"],
            ))
        self._release_password()
        self._password = pw
        return crypto.UnlockMeasurement(iterations=self._iterations, elapsed_seconds=elapsed)

    def unlock(self, password: str | bytes) -> crypto.UnlockMeasurement:
        """解锁 Vault：校验口令与既有验证材料匹配后才进入解锁会话。

        - 空口令拒绝；未初始化拒绝；验证材料缺失 / 损坏 fail-closed；
        - 错误口令：不登记会话口令、``unlocked`` 保持 ``False``，也不会据此新增
          凭据；不把错误口令写入任何落库字段；
        - 口令正确才登记内存口令会话；不在这里持久化任何派生密钥。
        """
        pw = crypto._password_bytes(password)  # noqa: SLF001 - 复用口令归一
        meta = self._load_meta()
        if meta is None or not meta.verifier_b64:
            crypto.clear_buffer(pw)
            raise VaultNotInitializedError("Vault 尚未初始化，拒绝解锁")
        verifier = {
            "salt": meta.salt_b64,
            "it": meta.iterations,
            "verifier": meta.verifier_b64,
        }
        if not crypto.verify_password(pw, verifier):
            # 错误口令 / 验证材料损坏：释放临时口令引用，保持锁定 fail-closed。
            crypto.clear_buffer(pw)
            self._release_password()
            raise VaultLockedError("解锁口令错误，Vault 保持锁定")

        started = _perf_counter()
        crypto._derive(pw, _secrets.token_bytes(16), meta.iterations)  # noqa: SLF001
        elapsed = _perf_counter() - started
        self._release_password()
        self._password = pw
        return crypto.UnlockMeasurement(iterations=meta.iterations, elapsed_seconds=elapsed)

    def lock(self) -> None:
        """锁定会话：释放口令引用并尽力清理；不承诺内存物理清零。"""
        self._release_password()

    def _release_password(self) -> None:
        crypto.clear_buffer(self._password)
        self._password = None

    def _require_unlocked(self) -> bytes:
        if self._password is None:
            raise VaultLockedError("Vault 未解锁，拒绝取用凭据")
        return self._password

    def encrypt_secret(self, plaintext: str) -> str:
        """用当前解锁会话密钥加密一段受控秘密（凭据 / ZIP 口令等）。

        未解锁 fail-closed；密文每次随机加盐，不用于密文比对（比对须逐条解密明文）。
        """
        pw = self._require_unlocked()
        return crypto.encrypt(plaintext, pw, iterations=self._iterations)

    def decrypt_secret(self, packed: str) -> str:
        """用当前解锁会话密钥解密受控秘密；解密失败 fail-closed。"""
        pw = self._require_unlocked()
        try:
            return crypto.decrypt(packed, pw)
        except crypto.CryptoError as exc:
            raise VaultDecryptError(f"秘密解密失败: {exc.kind}") from exc

    def _load_meta(self) -> Optional[VaultMetaRow]:
        with self._db.session() as s:
            return s.get(VaultMetaRow, "default")

    # ------------------------------------------------------------ 条目写入

    def add_credential(
        self,
        *,
        backend: str,
        account: str,
        purpose: str,
        secret: str,
        scheme: str = "token",
        username_hint: str = "",
    ) -> CredentialView:
        """新增加密凭据条目；同范围已有活跃条目即冲突拒绝，不覆盖。"""
        pw = self._require_unlocked()
        self._require_scope(backend, account, purpose)
        if self._active_in_scope(backend, account, purpose) is not None:
            raise VaultConflictError(
                f"该后端 + 账户 + 用途已有活跃凭据，禁止覆盖: {backend}/{account}/{purpose}"
            )
        encrypted = crypto.encrypt(secret, pw, iterations=self._iterations)
        row = CredentialEntryRow(
            credential_id=uuid.uuid4().hex,
            backend=backend, account=account, purpose=purpose, scheme=scheme,
            username_hint=username_hint, encrypted_payload=encrypted, plain_payload="",
            iterations=self._iterations, status=CRED_STATUS_ACTIVE, version_no=1,
            prev_credential_id="",
        )
        with self._db.session() as s:
            s.add(row)
            s.flush()
            view = _view(row)
        return view

    def update_credential(
        self,
        credential_id: str,
        *,
        secret: Optional[str] = None,
        username_hint: Optional[str] = None,
    ) -> CredentialView:
        """更新活跃条目的密钥或展示名；终态条目拒绝改写。"""
        pw = self._require_unlocked()
        row = self._require_active(credential_id)
        with self._db.session() as s:
            row = s.merge(row)
            if secret is not None:
                row.encrypted_payload = crypto.encrypt(secret, pw, iterations=self._iterations)
                row.plain_payload = ""
                row.iterations = self._iterations
            if username_hint is not None:
                row.username_hint = username_hint
            row.updated_at = _now()
            view = _view(row)
        return view

    def revoke(self, credential_id: str, *, reason: str = "") -> CredentialView:
        """吊销条目（终态）；不得被重试或自动重新启用。"""
        row = self._require(credential_id)
        with self._db.session() as s:
            row = s.merge(row)
            if row.status not in CRED_TERMINAL_STATUSES:
                row.status = CRED_STATUS_REVOKED
            row.updated_at = _now()
            view = _view(row)
        return view

    def expire(self, credential_id: str, *, reason: str = "") -> CredentialView:
        """过期条目（终态）。"""
        row = self._require(credential_id)
        with self._db.session() as s:
            row = s.merge(row)
            if row.status not in CRED_TERMINAL_STATUSES:
                row.status = CRED_STATUS_EXPIRED
            row.updated_at = _now()
            view = _view(row)
        return view

    def rotate(self, credential_id: str, new_secret: str) -> CredentialView:
        """轮换：旧条目置 ``rotated``，新建同范围活跃条目并指向上一版本。

        旧条目不删除、不覆盖；新条目版本号递增，历史链经 ``prev_credential_id`` 追溯。
        """
        pw = self._require_unlocked()
        old = self._require_active(credential_id)
        new_version = old.version_no + 1
        encrypted = crypto.encrypt(new_secret, pw, iterations=self._iterations)
        new_row = CredentialEntryRow(
            credential_id=uuid.uuid4().hex,
            backend=old.backend, account=old.account, purpose=old.purpose,
            scheme=old.scheme, username_hint=old.username_hint,
            encrypted_payload=encrypted, plain_payload="",
            iterations=self._iterations, status=CRED_STATUS_ACTIVE,
            version_no=new_version, prev_credential_id=old.credential_id,
        )
        with self._db.session() as s:
            old_row = s.merge(old)
            old_row.status = CRED_STATUS_ROTATED
            old_row.updated_at = _now()
            s.add(new_row)
            s.flush()
            view = _view(new_row)
        return view

    # ------------------------------------------------------------ 受控取用

    def read_secret(self, credential_id: str) -> str:
        """受控取用短生命周期明文；仅活跃条目可解密取用。

        未解锁 / 缺失 / 终态 / 解密失败一律 fail-closed；取用后更新最近使用时间，
        明文不缓存到实例字段。
        """
        pw = self._require_unlocked()
        row = self._require_active(credential_id)
        if not row.encrypted_payload:
            raise VaultDecryptError("条目无可解密加密载荷")
        try:
            secret = crypto.decrypt(row.encrypted_payload, pw)
        except crypto.CryptoError as exc:
            raise VaultDecryptError(f"凭据解密失败: {exc.kind}") from exc
        with self._db.session() as s:
            row = s.merge(row)
            row.last_used_at = _now()
        return secret

    # ------------------------------------------------------------ 只读查询

    def get_credential(self, credential_id: str) -> CredentialView:
        return _view(self._require(credential_id))

    def list_credentials(
        self,
        *,
        backend: str = "",
        account: str = "",
        purpose: str = "",
        status: str = "",
    ) -> list[CredentialView]:
        with self._db.session() as s:
            stmt = select(CredentialEntryRow)
            if backend:
                stmt = stmt.where(CredentialEntryRow.backend == backend)
            if account:
                stmt = stmt.where(CredentialEntryRow.account == account)
            if purpose:
                stmt = stmt.where(CredentialEntryRow.purpose == purpose)
            if status:
                stmt = stmt.where(CredentialEntryRow.status == status)
            rows = list(s.scalars(stmt.order_by(
                CredentialEntryRow.backend, CredentialEntryRow.account,
                CredentialEntryRow.purpose, CredentialEntryRow.version_no,
            )).all())
        return [_view(row) for row in rows]

    def credential_status(self, credential_id: str) -> dict[str, Any]:
        row = self._require(credential_id)
        return {
            "credential_id": row.credential_id,
            "backend": row.backend,
            "account": row.account,
            "purpose": row.purpose,
            "status": row.status,
            "version_no": row.version_no,
            "prev_credential_id": row.prev_credential_id,
            "terminal": row.status in CRED_TERMINAL_STATUSES,
        }

    # ------------------------------------------------------------ 内部

    @staticmethod
    def _require_scope(backend: str, account: str, purpose: str) -> None:
        if not backend or not account or not purpose:
            raise VaultConflictError("后端 / 账户 / 用途标识不得为空")

    def _active_in_scope(self, backend: str, account: str, purpose: str) -> Optional[CredentialEntryRow]:
        with self._db.session() as s:
            return s.scalars(
                select(CredentialEntryRow).where(
                    CredentialEntryRow.backend == backend,
                    CredentialEntryRow.account == account,
                    CredentialEntryRow.purpose == purpose,
                    CredentialEntryRow.status == CRED_STATUS_ACTIVE,
                )
            ).first()

    def _require(self, credential_id: str) -> CredentialEntryRow:
        with self._db.session() as s:
            row = s.get(CredentialEntryRow, credential_id)
        if row is None:
            raise VaultNotFoundError(f"凭据条目不存在: {credential_id}")
        return row

    def _require_active(self, credential_id: str) -> CredentialEntryRow:
        row = self._require(credential_id)
        if row.status in CRED_TERMINAL_STATUSES:
            raise VaultTerminalError(f"条目处于终态 {row.status}，拒绝取用 / 改写")
        return row


def _perf_counter() -> float:
    import time
    return time.perf_counter()


def _view(row: CredentialEntryRow) -> CredentialView:
    last_used = row.last_used_at.isoformat() if row.last_used_at else ""
    return CredentialView(
        credential_id=row.credential_id,
        backend=row.backend,
        account=row.account,
        purpose=row.purpose,
        scheme=row.scheme,
        username_hint=row.username_hint,
        status=row.status,
        version_no=row.version_no,
        prev_credential_id=row.prev_credential_id,
        iterations=row.iterations,
        last_used_at=last_used,
        has_secret=bool(row.encrypted_payload or row.plain_payload),
    )
