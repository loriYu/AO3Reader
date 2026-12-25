"""加密与密码库保护。

两种模式：
* encrypted：主密码只用于派生密钥，任何地方都不会保存主密码本身。
  派生：PBKDF2-HMAC-SHA256(260000 轮) -> 32 字节 -> Fernet。
* plain：免密模式，凭据以 ``plain:`` 前缀的 base64 明文保存。
  只适合“这台电脑只有自己用”的场景；可在启动对话框里选择。

旧库默认仍是 encrypted；用户可以输入一次旧主密码后切换为 plain。
"""
from __future__ import annotations

import base64
import os
from typing import TYPE_CHECKING

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from ..db.models import VaultMeta
from .logs import register_secret

if TYPE_CHECKING:
    from ..db import Database

VERIFIER_PLAIN = b"novelcloud:vault-verifier:v1"
PLAIN_PREFIX = "plain:"
MODE_PLAIN = "plain"
MODE_ENCRYPTED = "encrypted"


class VaultError(Exception):
    pass


class VaultLocked(VaultError):
    pass


class Vault:
    def __init__(self, db: "Database", iterations: int = 260000):
        self.db = db
        self.iterations = iterations
        self._fernet: Fernet | None = None
        self._salt: bytes | None = None
        self._mode = MODE_ENCRYPTED
        self._load_mode()

    # ---------- 状态 ----------
    def _load_mode(self) -> str:
        """从库里读出当前模式；免密模式启动即视为已解锁。"""
        try:
            with self.db.session() as s:
                meta = s.get(VaultMeta, 1)
        except Exception:  # noqa: BLE001 - 建库前构造时按加密模式处理
            meta = None
        if meta is None:
            self._mode = MODE_ENCRYPTED
        else:
            self._mode = (getattr(meta, "mode", "") or MODE_ENCRYPTED).lower()
        if self._mode == MODE_PLAIN:
            self._fernet = None
        return self._mode

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def encrypted(self) -> bool:
        return self._mode == MODE_ENCRYPTED

    def initialized(self) -> bool:
        with self.db.session() as s:
            return s.get(VaultMeta, 1) is not None

    @property
    def unlocked(self) -> bool:
        return self._mode == MODE_PLAIN or self._fernet is not None

    def require_unlocked(self) -> Fernet:
        if self._mode == MODE_PLAIN:
            raise VaultError("当前是免密模式，不需要解锁")
        if self._fernet is None:
            raise VaultLocked("密码库未解锁")
        return self._fernet

    # ---------- 主密码 ----------
    def initialize(self, master_password: str) -> None:
        if not master_password or len(master_password) < 6:
            raise VaultError("主密码至少 6 位")
        if self.initialized():
            raise VaultError("密码库已初始化")
        salt = os.urandom(16)
        key = self._derive(master_password, salt, self.iterations)
        fernet = Fernet(key)
        token = fernet.encrypt(VERIFIER_PLAIN).decode("utf-8")
        with self.db.session() as s:
            s.merge(
                VaultMeta(
                    id=1,
                    salt=base64.b64encode(salt).decode("ascii"),
                    verifier=token,
                    iterations=self.iterations,
                    mode=MODE_ENCRYPTED,
                )
            )
        self._mode = MODE_ENCRYPTED
        self._salt, self._fernet = salt, fernet
        register_secret(master_password)

    def initialize_plain(self) -> None:
        """首次启动选择“不加密”：建一条空 meta，之后全软件不再要求主密码。"""
        if self.initialized():
            raise VaultError("密码库已初始化，请使用“改为免密模式”")
        with self.db.session() as s:
            s.merge(VaultMeta(id=1, salt="", verifier="", iterations=0, mode=MODE_PLAIN))
        self._mode = MODE_PLAIN
        self._salt, self._fernet = None, None

    def unlock(self, master_password: str) -> bool:
        with self.db.session() as s:
            meta = s.get(VaultMeta, 1)
        if meta is None:
            raise VaultError("密码库尚未初始化")
        mode = (getattr(meta, "mode", "") or MODE_ENCRYPTED).lower()
        if mode == MODE_PLAIN:
            self._mode = MODE_PLAIN
            self._fernet = None
            return True
        salt = base64.b64decode(meta.salt.encode("ascii"))
        key = self._derive(master_password, salt, meta.iterations)
        try:
            fernet = Fernet(key)
            if fernet.decrypt(meta.verifier.encode("utf-8")) != VERIFIER_PLAIN:
                return False
        except (InvalidToken, ValueError):
            return False
        self._mode = MODE_ENCRYPTED
        self._salt, self._fernet = salt, fernet
        register_secret(master_password)
        return True

    def lock(self) -> None:
        """免密模式不锁定；加密模式仍然按原有逻辑清掉内存密钥。"""
        if self._mode == MODE_PLAIN:
            return
        self._fernet = None

    def change_master(self, old: str, new: str) -> bool:
        """改主密码：用旧密码解出所有密文，再用新密码重新加密。

        免密模式下 old 可为空，相当于“启用加密”。
        """
        if self._mode == MODE_PLAIN:
            plain_entries, plain_accounts, plain_baidu = self._read_all_plain()
        else:
            if not self.unlocked and not self.unlock(old):
                return False
            old_fernet = self._fernet
            plain_entries, plain_accounts, plain_baidu = [], [], []
            from ..db.models import Account, BaiduAccount, PasswordEntry

            with self.db.session() as s:
                for row in s.query(PasswordEntry).all():
                    plain_entries.append((row, self._safe_decrypt(old_fernet, row.cipher)))
                for row in s.query(Account).all():
                    plain_accounts.append((row, self._safe_decrypt(old_fernet, row.cipher)))
                for row in s.query(BaiduAccount).all():
                    plain_baidu.append((row, self._safe_decrypt(old_fernet, row.cipher)))

        if not new or len(new) < 6:
            raise VaultError("主密码至少 6 位")
        salt = os.urandom(16)
        key = self._derive(new, salt, self.iterations)
        fernet = Fernet(key)
        from ..db.models import Account, BaiduAccount, PasswordEntry

        with self.db.session() as s:
            meta = s.get(VaultMeta, 1)
            if meta is None:
                meta = VaultMeta(id=1)
                s.add(meta)
            meta.salt = base64.b64encode(salt).decode("ascii")
            meta.verifier = fernet.encrypt(VERIFIER_PLAIN).decode("utf-8")
            meta.iterations = self.iterations
            meta.mode = MODE_ENCRYPTED
            for row, plain in plain_entries:
                if plain is not None:
                    s.query(PasswordEntry).filter(PasswordEntry.id == row.id).update(
                        {"cipher": fernet.encrypt(plain.encode()).decode()}
                    )
            for row, plain in plain_accounts:
                if plain is not None:
                    s.query(Account).filter(Account.id == row.id).update(
                        {"cipher": fernet.encrypt(plain.encode()).decode()}
                    )
            for row, plain in plain_baidu:
                if plain is not None:
                    s.query(BaiduAccount).filter(BaiduAccount.id == row.id).update(
                        {"cipher": fernet.encrypt(plain.encode()).decode()}
                    )
        self._mode = MODE_ENCRYPTED
        self._salt, self._fernet = salt, fernet
        register_secret(new)
        return True

    def enable_plain(self, master_password: str) -> bool:
        """把加密库转为免密模式：需输入一次当前主密码解密现有凭据。"""
        if self._mode == MODE_PLAIN:
            return True
        if not self.unlocked and not self.unlock(master_password):
            return False
        old_fernet = self._fernet
        from ..db.models import Account, BaiduAccount, PasswordEntry

        plain_entries: list[tuple[object, str | None]] = []
        plain_accounts: list[tuple[object, str | None]] = []
        plain_baidu: list[tuple[object, str | None]] = []
        with self.db.session() as s:
            for row in s.query(PasswordEntry).all():
                plain_entries.append((row, self._safe_decrypt(old_fernet, row.cipher)))
            for row in s.query(Account).all():
                plain_accounts.append((row, self._safe_decrypt(old_fernet, row.cipher)))
            for row in s.query(BaiduAccount).all():
                plain_baidu.append((row, self._safe_decrypt(old_fernet, row.cipher)))
        # 任何一条解不开就整体放弃切换：以前跳过解不开的行，切完盐被清掉，
        # 那些凭据就永久解不开了（百度网盘 Cookie 就是这么丢的）。
        failed = sum(1 for _, plain in plain_entries + plain_accounts + plain_baidu
                     if plain is None)
        if failed:
            raise VaultError(f"有 {failed} 条凭据无法用该主密码解密，已取消切换，请确认主密码")
        with self.db.session() as s:
            meta = s.get(VaultMeta, 1)
            if meta is None:
                meta = VaultMeta(id=1)
                s.add(meta)
            meta.salt = ""
            meta.verifier = ""
            meta.iterations = 0
            meta.mode = MODE_PLAIN
            for row, plain in plain_entries:
                if plain is not None:
                    s.query(PasswordEntry).filter(PasswordEntry.id == row.id).update(
                        {"cipher": self._plain_token(plain)}
                    )
            for row, plain in plain_accounts:
                if plain is not None:
                    s.query(Account).filter(Account.id == row.id).update(
                        {"cipher": self._plain_token(plain)}
                    )
            for row, plain in plain_baidu:
                if plain is not None:
                    s.query(BaiduAccount).filter(BaiduAccount.id == row.id).update(
                        {"cipher": self._plain_token(plain)}
                    )
        self._mode = MODE_PLAIN
        self._salt, self._fernet = None, None
        return True

    # ---------- 加解密 ----------
    def encrypt(self, plaintext: str) -> str:
        if self._mode == MODE_PLAIN:
            return self._plain_token(plaintext)
        return self.require_unlocked().encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, token: str) -> str:
        if not token:
            return ""
        if token.startswith(PLAIN_PREFIX):
            plain = self._plain_value(token)
        elif self._mode == MODE_PLAIN:
            raise VaultError("这条凭据还是旧的加密格式，请先在密码库对话框输入一次旧主密码，再切换为免密模式")
        else:
            plain = self.require_unlocked().decrypt(token.encode("utf-8")).decode("utf-8")
        register_secret(plain)
        return plain

    def _safe_decrypt(self, fernet: Fernet | None, token: str) -> str | None:
        if not token:
            return ""
        if token.startswith(PLAIN_PREFIX):
            try:
                return self._plain_value(token)
            except Exception:  # noqa: BLE001
                return None
        if fernet is None:
            return None
        try:
            return fernet.decrypt(token.encode("utf-8")).decode("utf-8")
        except Exception:  # noqa: BLE001
            return None

    def _read_all_plain(self) -> tuple[list[tuple[object, str | None]], list[tuple[object, str | None]], list[tuple[object, str | None]]]:
        from ..db.models import Account, BaiduAccount, PasswordEntry

        with self.db.session() as s:
            entries = [(row, self._safe_decrypt(None, row.cipher)) for row in s.query(PasswordEntry).all()]
            accounts = [(row, self._safe_decrypt(None, row.cipher)) for row in s.query(Account).all()]
            baidu = [(row, self._safe_decrypt(None, row.cipher)) for row in s.query(BaiduAccount).all()]
        return entries, accounts, baidu

    @staticmethod
    def _plain_token(plaintext: str) -> str:
        return PLAIN_PREFIX + base64.b64encode(plaintext.encode("utf-8")).decode("ascii")

    @staticmethod
    def _plain_value(token: str) -> str:
        return base64.b64decode(token[len(PLAIN_PREFIX):].encode("ascii")).decode("utf-8")

    # ---------- 内部 ----------
    @staticmethod
    def _derive(password: str, salt: bytes, iterations: int) -> bytes:
        kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations)
        return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))
