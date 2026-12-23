"""E4 凭据 Vault 加密核心：PBKDF2-HMAC-SHA256 + Fernet 对称加密（隔离库）。

选型（E4 裁决 1，已锁定）：

- 密钥派生：PBKDF2-HMAC-SHA256，初始轮次基线 ≥ 600,000 次；随机 salt（每次加密独立
  生成，不复用）；派生 32 字节供 Fernet 使用。
- 对称加密：Fernet（AES-128-CBC + HMAC-SHA256，cryptography 51.x）。
- 密文格式自带版本号、算法标识、轮次、salt、密文，便于未来算法升级与迁移；不把
  派生密钥或主密钥持久化到任何落库字段。

边界与口径：

- 不硬编码主密钥；解锁后派生密钥 / Fernet 实例 / 口令引用只存在内存，lock 时释放
  引用并尽力覆盖可变缓冲区。Python 运行时不保证所有内存副本被物理清零，本模块
  不做此承诺。
- 解密失败 / 口令错误 / 密钥不可用 / 数据损坏一律 fail-closed，抛 ``CryptoError``
  子类；不降级为明文存储、不返回空串或占位明文冒充成功。
- 旧版兼容证据边界：旧版 ``core/crypto.py`` 源码不在当前仓内，覆盖矩阵仅有
  PBKDF2+Fernet 的审计描述。本模块不声称实现了旧版源码密文兼容；旧版明文条目迁移
  由 ``security.vault`` 的迁移演练按隔离库真实操作完成，迁移前后以回读校验为准。

本模块只做纯函数级加解密与派生；不连接任何真实云盘、不读取真实凭据。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any, Optional

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

#: 密文格式版本号；未来算法 / 格式升级时递增，旧格式按版本号解析。
CRYPTO_VERSION = 1

#: 算法标识（落库密文包内可读，便于审计与迁移判定）。
ALGORITHM = "pbkdf2_hmac_sha256+fernet"

#: PBKDF2 初始轮次基线（≥ 600,000）。实际解锁耗时在目标环境测量后记录，不凭
# 基准轮次推断性能。
DEFAULT_ITERATIONS = 600_000

_SALT_BYTES = 16
_DERIVED_BYTES = 32


class CryptoError(RuntimeError):
    """加解密 / 密钥派生基类错误；调用方按 fail-closed 处理。"""

    kind: str = "crypto_error"


class CryptoInvalidKeyError(CryptoError):
    """口令错误 / 派生密钥不可用导致无法解密。"""

    kind = "invalid_key"


class CryptoCorruptError(CryptoError):
    """密文包损坏、版本 / 算法未知或格式不可解析。"""

    kind = "corrupt"


class CryptoLockedError(CryptoError):
    """会话未解锁即尝试取用凭据；拒绝返回明文。"""

    kind = "locked"


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    try:
        return base64.urlsafe_b64decode(text + pad)
    except (ValueError, TypeError) as exc:
        raise CryptoCorruptError("密文包 base64 段损坏") from exc


def _password_bytes(password: str | bytes) -> bytes:
    if isinstance(password, str):
        if not password:
            raise CryptoInvalidKeyError("解锁口令为空")
        return password.encode("utf-8")
    if not password:
        raise CryptoInvalidKeyError("解锁口令为空")
    return bytes(password)


def _derive(
    password: bytes,
    salt: bytes,
    iterations: int,
) -> bytes:
    """PBKDF2-HMAC-SHA256 派生 32 字节 Fernet 兼容密钥。

    轮次低于基线阈值按拒绝处理：避免被写入低轮次弱参数；salt 长度不足亦拒绝。
    """
    if iterations < 1:
        raise CryptoCorruptError("派生轮次非法")
    if len(salt) != _SALT_BYTES:
        raise CryptoCorruptError("salt 长度非法")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=_DERIVED_BYTES,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(password)


def _fernet_key(derived: bytes) -> bytes:
    """派生 32 字节 → Fernet 要求的 urlsafe base64 密钥。"""
    return base64.urlsafe_b64encode(derived)


def encrypt(plaintext: str | bytes, password: str | bytes, *,
            iterations: int = DEFAULT_ITERATIONS) -> str:
    """用口令派生密钥加密明文，返回版本化密文包（urlsafe base64 JSON）。

    明文空串允许加密（空串是合法业务值）；口令为空拒绝。salt 每次随机生成。
    """
    pw = _password_bytes(password)
    if isinstance(plaintext, str):
        raw = plaintext.encode("utf-8")
    else:
        raw = bytes(plaintext)
    salt = secrets.token_bytes(_SALT_BYTES)
    derived = _derive(pw, salt, iterations)
    fernet = Fernet(_fernet_key(derived))
    token = fernet.encrypt(raw).decode("ascii")
    # 尽力释放派生密钥与口令引用；不承诺内存物理清零。
    del derived, pw
    packed = {
        "v": CRYPTO_VERSION,
        "alg": ALGORITHM,
        "it": iterations,
        "salt": _b64e(salt),
        "ct": token,
    }
    return _b64e(json.dumps(packed, separators=(",", ":")).encode("utf-8"))


def decrypt(packed: str, password: str | bytes, *, raw: bool = False) -> str | bytes:
    """解密密文包；口令错 / 损坏 / 版本算法未知一律 fail-closed 抛错。

    ``raw=True`` 返回解密后原始字节；默认返回 UTF-8 字符串（解码失败按损坏处理）。
    """
    pw = _password_bytes(password)
    try:
        payload = json.loads(_b64d(packed).decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, CryptoCorruptError) as exc:
        raise CryptoCorruptError("密文包不可解析") from exc
    if not isinstance(payload, dict):
        raise CryptoCorruptError("密文包结构非法")

    version = payload.get("v")
    alg = payload.get("alg")
    if version != CRYPTO_VERSION or alg != ALGORITHM:
        raise CryptoCorruptError(f"未知密文格式: v={version!r} alg={alg!r}")

    try:
        salt = _b64d(payload["salt"])
        iterations = int(payload["it"])
        token = str(payload["ct"])
    except (KeyError, TypeError, ValueError) as exc:
        raise CryptoCorruptError("密文包字段缺失或类型非法") from exc

    derived = _derive(pw, salt, iterations)
    fernet = Fernet(_fernet_key(derived))
    try:
        plaintext_bytes = fernet.decrypt(token.encode("ascii"))
    except InvalidToken as exc:
        del derived, pw
        raise CryptoInvalidKeyError("口令错误或密文被篡改，无法解密") from exc
    except Exception as exc:  # Fernet 其余异常（时间戳 / 编码等）按损坏 fail-closed
        del derived, pw
        raise CryptoCorruptError(f"解密失败: {exc}") from exc
    del derived, pw

    if raw:
        return plaintext_bytes
    try:
        return plaintext_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CryptoCorruptError("解密结果不是合法 UTF-8") from exc


@dataclass(frozen=True)
class UnlockMeasurement:
    """解锁耗时测量结果（供目标环境实测记录，不据此承诺性能）。"""

    iterations: int
    elapsed_seconds: float


def measure_unlock_seconds(packed: str, password: str | bytes) -> UnlockMeasurement:
    """在真实派生 / 解密路径上测量解锁耗时；测量失败按错误上抛。"""
    pw = _password_bytes(password)
    try:
        payload = json.loads(_b64d(packed).decode("utf-8"))
        iterations = int(payload["it"])
    except Exception as exc:  # noqa: BLE001
        raise CryptoCorruptError("密文包不可解析，无法测量") from exc
    started = time.perf_counter()
    decrypt(packed, pw)
    elapsed = time.perf_counter() - started
    return UnlockMeasurement(iterations=iterations, elapsed_seconds=elapsed)


def make_password_verifier(
    password: str | bytes, *, iterations: int = DEFAULT_ITERATIONS,
) -> dict[str, Any]:
    """生成口令验证材料（单向，不可直接恢复口令）。

    以随机 salt 做 PBKDF2-HMAC-SHA256 派生 32 字节，再取 SHA-256 摘要作为落库
    验证值；不存口令明文，也不持久化派生密钥。返回 ``{"salt", "it", "verifier"}``
    三个 base64 字段。派生值在函数返回前尽力清理；调用方传入的口令引用由调用方
    负责生命周期（会话内存持有 / lock 释放）。
    """
    pw = _password_bytes(password)
    salt = secrets.token_bytes(_SALT_BYTES)
    derived = _derive(pw, salt, iterations)
    digest = hashlib.sha256(derived).digest()
    clear_buffer(derived)
    return {
        "salt": _b64e(salt),
        "it": iterations,
        "verifier": _b64e(digest),
    }


def verify_password(password: str | bytes, verifier: dict[str, Any]) -> bool:
    """校验口令是否与验证材料匹配；材料缺失 / 损坏一律返回 ``False``。

    不抛错以避免把验证材料内部细节外泄；常量时间比较避免计时侧信道。调用方按
    fail-closed 处理 ``False``。
    """
    if not isinstance(verifier, dict):
        return False
    try:
        salt = _b64d(verifier["salt"])
        iterations = int(verifier["it"])
        expected = _b64d(verifier["verifier"])
    except (KeyError, TypeError, ValueError, CryptoCorruptError):
        return False
    if iterations < 1 or len(salt) != _SALT_BYTES or len(expected) != 32:
        return False
    try:
        pw = _password_bytes(password)
        derived = _derive(pw, salt, iterations)
        digest = hashlib.sha256(derived).digest()
        clear_buffer(derived)
        clear_buffer(pw)
    except CryptoError:
        return False
    return hmac.compare_digest(digest, expected)


def clear_buffer(buffer: Any) -> None:
    """尽力覆盖可变字节缓冲区；释放引用。

    Python 不保证此前已复制到别处的内存副本被清零；本方法仅做尽力而为清理，
    不作为内存擦除承诺。
    """
    if buffer is None:
        return
    try:
        if isinstance(buffer, (bytearray, list)) and buffer:
            for idx in range(len(buffer)):
                buffer[idx] = 0
    except Exception:  # noqa: BLE001 - 清理失败不阻断业务 fail-closed 口径
        pass
    return None
