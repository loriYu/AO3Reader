"""UV-7B：跨进程签名材料（``SigningMaterial``）可信分发抽象。

设计依据：《UV-7B R1 生产跨进程 HMAC 秘密可信分发 设计与威胁分析（已通过独立设计复核）》。

职责边界：

- 统一一份 :class:`SigningMaterial`：``secret``（HMAC 对称秘密）、``issuer_ref``
  （安装级稳定公开身份）、``key_id``（本版秘密标识）、``format_version``（材料格式版本）。
- :class:`SigningSecretStore` 端口：受信任装配入口在装配授权 / 确认 / 签发服务前，
  从同一 Store 读取同一份材料；读取失败、解封失败、材料缺项 / 不一致、格式不支持一律
  fail-closed，不拼接部分材料、不缺省随机补身份或秘密。
- 平台适配隔离：Windows / macOS / Linux 首选凭据原语经独立适配分支；本环境为 Linux，
  未在 Windows DPAPI / 凭据管理器、macOS Keychain 上验收。对应适配在本环境不可用即抛
  :class:`SigningStoreUnavailableError`，不伪造其他平台通过。
- 文件兜底仅在显式启用时允许，默认关闭；任何读取 / 解封 / 权限 / 材料校验失败 fail-closed。
- 秘密不进普通数据库字段、普通配置、日志、命令行参数。

诚实边界（与设计稿 §15 一致）：本抽象不防御同一 OS 用户、相同权限的恶意程序；不防御
已进入 NCM2 进程内存的执行体读取秘密；不解决跨机器 / 多端同步 / 网络分区一致性。
"""

from __future__ import annotations

import abc
import base64
import enum
import json
import os
import secrets
import stat
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .errors import PermitError

if sys.platform == "win32":  # pragma: no cover - win32 专属，Linux 不进入该分支
    from .win_acl import (
        WindowsAclError,
        assert_windows_owner_exclusive_acl,
        close_secret_file,
        discard_partial_file,
        open_exclusive_secret_file,
        verify_or_restrict_exclusive_acl_handle,
        write_secret_file,
    )

#: 材料格式版本号；格式 / 算法升级时递增，旧格式按版本号解析，不支持即 fail-closed。
SIGNING_FORMAT_VERSION = 1

#: 签名秘密固定字节长度（CSPRNG 32B，HMAC-SHA256）。
REQUIRED_SECRET_BYTES = 32


class SigningSource(str, enum.Enum):
    """签名材料来源标记（防伪装：生产入口只承认 ``PERSISTENT_STORE``）。

    - ``PERSISTENT_STORE``：经平台持久可信 Store（DPAPI / Keychain / Secret Service
      / 显式启用的受限文件兜底）成功读取并解封的材料；生产形态唯一接受的来源。
    - ``TEST_INJECTED``：测试 / 装配接缝直接注入的材料或 ``StaticSigningStore``；
      不得被生产入口当作持久化生产材料。
    - ``EPHEMERAL_TEST``：``isolated_test`` 隔离形态下进程内临时生成的材料；
      非持久、跨进程不可用，不得进入生产链路。
    """

    PERSISTENT_STORE = "PERSISTENT_STORE"
    TEST_INJECTED = "TEST_INJECTED"
    EPHEMERAL_TEST = "EPHEMERAL_TEST"


# --------------------------------------------------------------------------- #
# 错误类型（fail-closed）
# --------------------------------------------------------------------------- #


class SigningError(PermitError):
    """签名材料 / 可信分发基类错误。"""


class SigningMaterialError(SigningError):
    """材料缺项、类型 / 长度 / 取值非法，或多来源材料不一致。"""


class SigningStoreUnavailableError(SigningError):
    """可信凭据存储不可用：首选服务不可达、兜底未显式启用、解封失败、权限不合格、
    格式版本不支持或持久层 / OS 异常。fail-closed：不放行、不退回随机秘密。"""


# --------------------------------------------------------------------------- #
# 签名材料模型
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class SigningMaterial:
    """一份安装级签名材料（不可变快照）。

    - ``secret``：HMAC 对称秘密，仅在内存持有，不落库 / 不进配置 / 日志 / argv。
    - ``issuer_ref``：安装级稳定公开签发身份，跨进程一致；非秘密。
    - ``key_id``：本版秘密稳定标识，用于轮换归属与审计（不替代 `issuer_ref`）。
    - ``format_version``：材料格式版本，兼容判定依据。
    """

    secret: bytes
    issuer_ref: str
    key_id: str
    format_version: int

    def __post_init__(self) -> None:
        if isinstance(self.secret, (bytes, bytearray)):
            secret = bytes(self.secret)
        else:
            raise SigningMaterialError("签名秘密必须为字节串")
        if len(secret) != REQUIRED_SECRET_BYTES:
            raise SigningMaterialError(
                f"签名秘密长度非法: {len(secret)} != {REQUIRED_SECRET_BYTES}"
            )
        object.__setattr__(self, "secret", secret)
        if not isinstance(self.issuer_ref, str) or not self.issuer_ref.strip():
            raise SigningMaterialError("issuer_ref 必须为非空字符串")
        if not isinstance(self.key_id, str) or not self.key_id.strip():
            raise SigningMaterialError("key_id 必须为非空字符串")
        if not isinstance(self.format_version, int) or self.format_version < 1:
            raise SigningMaterialError("format_version 必须为正整数")

    @classmethod
    def generate(
        cls,
        *,
        issuer_ref: Optional[str] = None,
        key_id: Optional[str] = None,
    ) -> "SigningMaterial":
        """首装 / 测试用：CSPRNG 生成一份新材料。生产持久化由 Store 负责。"""
        return cls(
            secret=secrets.token_bytes(REQUIRED_SECRET_BYTES),
            issuer_ref=issuer_ref or uuid.uuid4().hex,
            key_id=key_id or uuid.uuid4().hex,
            format_version=SIGNING_FORMAT_VERSION,
        )

    @classmethod
    def from_parts(
        cls, secret: bytes, issuer_ref: str, key_id: str,
        format_version: int = SIGNING_FORMAT_VERSION,
    ) -> "SigningMaterial":
        return cls(
            secret=secret, issuer_ref=issuer_ref, key_id=key_id,
            format_version=format_version,
        )


@dataclass(frozen=True)
class SigningKeySet:
    """轮换窗口：``current`` 用于新签发；``previous`` 仅在窗口内核验既有授权。

    退役 `previous` 后，旧身份未终结授权按既有状态机 / 过期规则处理，不因材料轮换复活。
    """

    current: SigningMaterial
    previous: Optional[SigningMaterial] = None

    def __post_init__(self) -> None:
        if not isinstance(self.current, SigningMaterial):
            raise SigningMaterialError("current 必须为 SigningMaterial")
        if self.previous is not None and not isinstance(self.previous, SigningMaterial):
            raise SigningMaterialError("previous 必须为 SigningMaterial 或 None")

    def match(self, issuer_ref: str) -> Optional[SigningMaterial]:
        """按记录上的签发身份定位材料；未命中返回 None（由调用方 fail-closed）。"""
        if self.current.issuer_ref == issuer_ref:
            return self.current
        if self.previous is not None and self.previous.issuer_ref == issuer_ref:
            return self.previous
        return None

    def secret_for(self, issuer_ref: str) -> Optional[bytes]:
        material = self.match(issuer_ref)
        return material.secret if material is not None else None


# --------------------------------------------------------------------------- #
# Store 端口与内置实现
# --------------------------------------------------------------------------- #


class SigningSecretStore(abc.ABC):
    """签名材料可信存储端口。

    信任边界：生产装配**不**依据本类上的任何可覆盖属性判断材料是否可信；
    只有受控平台工厂 :func:`build_platform_store` 产出的后端，经
    ``AppContext.attach_production_signing_store`` 装配的材料才被承认为持久来源。
    子类不得靠声明属性把自己伪装成持久 Store。
    """

    @abc.abstractmethod
    def load(self) -> SigningMaterial:
        """读取并解封一份材料；任何失败抛 :class:`SigningStoreUnavailableError` /
        :class:`SigningMaterialError`，不返回部分材料。"""

    def read_existing(self) -> Optional[SigningMaterial]:
        """只读探测既有持久材料；**不新建、不落库、不产生持久化副作用**。

        - 既有材料存在且解封 / 身份校验通过 → 返回该材料；
        - 既有材料损坏、身份不符、读取 / 解封异常 → 抛 :class:`SigningStoreUnavailableError` /
          :class:`SigningMaterialError` fail-closed，不退化为兜底；
        - 无既有材料，或首选后端当前不可用（后端缺失、服务不可达、锁定等）→ 返回 ``None``。

        装配门禁在调用任何可能触发自建落库的 :meth:`load` 之前，先经本接缝判定是否存在
        遗留材料：既不允许未验收后端在被拒绝前产生持久化写入，也不允许借兜底掩盖既有
        材料错误。默认实现视为无既有材料 / 不支持只读探测。
        """
        return None


class StaticSigningStore(SigningSecretStore):
    """静态注入 Store：持有调用方传入的固定材料（测试 / 装配注入接缝，非持久存储）。

    生产链路不承认本类为持久来源；信任由受控装配路径判定，不由本类自报。
    """

    def __init__(self, material: SigningMaterial) -> None:
        if not isinstance(material, SigningMaterial):
            raise SigningMaterialError("StaticSigningStore 只接受 SigningMaterial")
        self._material = material

    def load(self) -> SigningMaterial:
        return self._material


class EphemeralBootstrapStore(SigningSecretStore):
    """进程内临时 Bootstrap（**非持久**，隔离 / 测试接缝）。

    仅在装配尚未接入持久可信 Store 时于本进程内存生成并缓存一份材料；不跨进程持久化、
    不构成生产秘密分发。生产形态必须经 :func:`build_platform_store` 持久后端取得材料。
    """

    def __init__(self) -> None:
        self._material: Optional[SigningMaterial] = None

    def load(self) -> SigningMaterial:
        if self._material is None:
            self._material = SigningMaterial.generate()
        return self._material


#: 后端实现 / 验收状态（口径 B 生产装配门禁）：
#: - ``STATUS_NOT_IMPLEMENTED``：后端未实现，不可达即 fail-closed，不得宣称已支持；
#: - ``STATUS_LIVE_UNVERIFIED``：代码按真实平台 API 落地，但当前环境未实机验收 happy
#:   path；不得作为可信生产凭据直接挂载，只能在显式启用文件兜底且退化成功时放行；
#: - ``STATUS_LIVE_VERIFIED``：本地受控后端已完成权限 / ACL 收口验收，可作为可信
#:   持久来源装配。
STATUS_NOT_IMPLEMENTED = "UNVERIFIED_NOT_IMPLEMENTED"
STATUS_LIVE_UNVERIFIED = "IMPLEMENTED_LIVE_UNVERIFIED"
STATUS_LIVE_VERIFIED = "LIVE_VERIFIED"

_FILE_MODE_MASK = 0o077


class FileFallbackSigningStore(SigningSecretStore):
    """显式启用的受限文件兜底：私有目录下的材料信封。

    - 仅当 ``enabled=True`` 才允许构造；默认关闭，装配层不得默认选用。
    - 信封为 JSON：``format_version / issuer_ref / key_id / secret_hex``；``secret_hex``
      属于受保护秘密，不得写入普通库 / 配置 / 日志 / argv。
    - 文件权限必须收紧到当前用户独占：POSIX 平台为 ``0o600``；Windows NTFS 以真实
      DACL 判定（所有者 + Administrators，去除 Users / 其他主体，隔离继承）。权限
      过宽或 ACL 边界无法核验即 fail-closed。
    - 这是设计中的弱兜底，不隔离同用户恶意程序；仅在首选凭据服务不可用且显式启用时使用。

    验收状态：本地受控文件，POSIX 0o600 与 Windows NTFS 独占 DACL 已由批次 1B 收口
    验收，记 :data:`STATUS_LIVE_VERIFIED`；装配层据此承认其为已验收本地兜底来源。
    """

    IMPLEMENTATION_STATUS = STATUS_LIVE_VERIFIED

    def __init__(self, path: Path, *, enabled: bool) -> None:
        if not enabled:
            raise SigningStoreUnavailableError(
                "文件兜底未显式启用；默认关闭，不得静默落文件"
            )
        self._path = Path(path)

    def load(self) -> SigningMaterial:
        if self._path.exists():
            self._check_permissions()
            try:
                envelope = json.loads(self._path.read_text("utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise SigningStoreUnavailableError(f"兜底材料信封读取失败: {exc}") from exc
            return _material_from_envelope(envelope)
        material = SigningMaterial.generate()
        self._write(material)
        return material

    def _check_permissions(self) -> None:
        if sys.platform == "win32":  # pragma: no cover - win32 专属判定
            try:
                assert_windows_owner_exclusive_acl(str(self._path))
            except WindowsAclError as exc:
                raise SigningStoreUnavailableError(
                    f"兜底材料 NTFS ACL 不满足当前用户独占边界: {exc}"
                ) from exc
            return
        try:
            mode = self._path.stat().st_mode
        except OSError as exc:
            raise SigningStoreUnavailableError(f"兜底材料 stat 失败: {exc}") from exc
        if mode & _FILE_MODE_MASK != 0:
            raise SigningStoreUnavailableError(
                f"兜底材料权限过宽: {stat.S_IMODE(mode):o}，须当前用户独占"
            )

    def _write(self, material: SigningMaterial) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        envelope = _envelope_dict(material)
        payload = json.dumps(envelope).encode("utf-8")
        if sys.platform == "win32":  # pragma: no cover - win32 专属落地
            self._write_windows(payload)
            return
        fd = os.open(str(self._path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(envelope, f)
        except OSError as exc:
            raise SigningStoreUnavailableError(f"兜底材料写入失败: {exc}") from exc
        self._check_permissions()

    def _write_windows(self, payload: bytes) -> None:
        """win32 创建路径：先在创建句柄上完成 ACL 收紧与复核，通过后才写入秘密信封。

        时序（R4）：CREATE_NEW 空文件 → 创建句柄存活期内 ACL 复核 + 收紧兜底 →
        复核通过后才写秘密 → 关闭句柄。ACL 阶段不写入任何秘密字节；任一环节失败即
        关闭句柄、清除半成品并 fail-closed，不留可被误用的文件。
        """
        path = str(self._path)
        try:
            handle = open_exclusive_secret_file(path)
        except WindowsAclError as exc:
            discard_partial_file(path)
            raise SigningStoreUnavailableError(
                f"兜底材料受控文件创建失败: {exc}"
            ) from exc
        try:
            # ACL 收紧 + 复核（复用创建句柄，避免 close 后按路径重开 TOCTOU）。
            # 此步通过之前，不调用 write_secret_file，秘密字节不落盘。
            try:
                verify_or_restrict_exclusive_acl_handle(handle)
            except WindowsAclError as exc:
                close_secret_file(handle)
                handle = None
                discard_partial_file(path)
                raise SigningStoreUnavailableError(
                    f"兜底材料 NTFS ACL 未满足独占边界: {exc}"
                ) from exc
            # 复核通过后才写入秘密信封。
            try:
                write_secret_file(handle, payload)
            except WindowsAclError as exc:
                close_secret_file(handle)
                handle = None
                discard_partial_file(path)
                raise SigningStoreUnavailableError(
                    f"兜底材料写入失败: {exc}"
                ) from exc
            close_secret_file(handle)
            handle = None
        except SigningStoreUnavailableError:
            if handle is not None:
                close_secret_file(handle)
            discard_partial_file(path)
            raise
        except BaseException:
            if handle is not None:
                close_secret_file(handle)
            discard_partial_file(path)
            raise


def _envelope_dict(material: SigningMaterial) -> dict[str, object]:
    """把一份材料序列化为可持久化信封（公开身份 + 版本 + 秘密 hex）。"""
    return {
        "format_version": material.format_version,
        "issuer_ref": material.issuer_ref,
        "key_id": material.key_id,
        "secret_hex": material.secret.hex(),
    }


def _material_from_envelope(envelope: object) -> SigningMaterial:
    if not isinstance(envelope, dict):
        raise SigningMaterialError("兜底材料信封结构非法")
    try:
        format_version = int(envelope["format_version"])
        issuer_ref = str(envelope["issuer_ref"])
        key_id = str(envelope["key_id"])
        secret = bytes.fromhex(str(envelope["secret_hex"]))
    except (KeyError, ValueError, TypeError) as exc:
        raise SigningMaterialError(f"兜底材料信封字段非法: {exc}") from exc
    if format_version != SIGNING_FORMAT_VERSION:
        raise SigningStoreUnavailableError(
            f"材料格式版本不支持: {format_version} != {SIGNING_FORMAT_VERSION}"
        )
    return SigningMaterial.from_parts(
        secret=secret, issuer_ref=issuer_ref, key_id=key_id,
        format_version=format_version,
    )


# --------------------------------------------------------------------------- #
# 平台适配（隔离）
# --------------------------------------------------------------------------- #

#: Secret Service 条目固定属性（公开标识，非秘密）；用于按应用取回同一安装材料。
_SS_APPLICATION = "ncm2-signing"
_SS_LABEL = "NCM2 SigningMaterial"


class _UnverifiedPlatformAdapter(SigningSecretStore):
    """未实现 / 未验收平台首选原语的诚实占位：加载即 fail-closed。"""

    PLATFORM_NAME = "未指定平台"
    IMPLEMENTATION_STATUS = STATUS_NOT_IMPLEMENTED

    def load(self) -> SigningMaterial:
        raise SigningStoreUnavailableError(
            f"{self.PLATFORM_NAME} 后端未在当前环境实现并验收；"
            "不得在本环境宣称该平台已支持"
        )


# --------------------------------------------------------------------------- #
# Windows DPAPI 后端（win32；当前环境未实机验收）
# --------------------------------------------------------------------------- #


def _win32_dpapi_protect(plaintext: bytes) -> bytes:
    """经 DPAPI ``CryptProtectData`` 密封当前用户上下文（仅 win32 调用）。"""
    import ctypes
    from ctypes import wintypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
        ]

    crypt32 = ctypes.WinDLL("crypt32")
    kernel32 = ctypes.WinDLL("kernel32")
    in_buf = ctypes.create_string_buffer(plaintext, len(plaintext))
    in_blob = _DATA_BLOB(
        len(plaintext), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_ubyte))
    )
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)
    )
    if not ok:
        raise SigningStoreUnavailableError("DPAPI CryptProtectData 失败")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _win32_dpapi_unprotect(sealed: bytes) -> bytes:
    """经 DPAPI ``CryptUnprotectData`` 解封（仅 win32 调用）；身份 / 上下文不符即失败。"""
    import ctypes
    from ctypes import wintypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
        ]

    crypt32 = ctypes.WinDLL("crypt32")
    kernel32 = ctypes.WinDLL("kernel32")
    in_buf = ctypes.create_string_buffer(sealed, len(sealed))
    in_blob = _DATA_BLOB(
        len(sealed), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_ubyte))
    )
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)
    )
    if not ok:
        raise SigningStoreUnavailableError(
            "DPAPI CryptUnprotectData 失败：密封块不可解封 / 用户上下文或身份不一致"
        )
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


class WindowsCredentialStoreAdapter(SigningSecretStore):
    """Windows DPAPI 后端（当前用户上下文密封）。

    材料信封 JSON 经 DPAPI ``CryptProtectData`` 密封为密文块；落盘记录只含
    base64 密文，**明文秘密不写入**普通 JSON / SQLite / 配置 / 日志 / argv。
    同一 Windows 用户、同一安装实例的多个进程及应用重启后，经
    ``CryptUnprotectData`` 取回同一份 ``SigningMaterial``。

    诚实边界：本后端按 win32 DPAPI 公开 API 编写；当前开发环境为无头 Linux，
    未在真实 Windows 上执行读写 / 重启读取 / 跨进程共享，状态为
    :data:`STATUS_LIVE_UNVERIFIED`，需在真实 Windows 环境复测。DPAPI 密封块
    绑定当前用户上下文；不防御同用户、同权限的恶意程序。
    """

    PLATFORM_NAME = "Windows DPAPI（当前用户上下文）"
    IMPLEMENTATION_STATUS = STATUS_LIVE_UNVERIFIED

    _SEALED_NAME = "ncm2_signing.bin"

    def __init__(self, *, fallback_enabled: bool = False,
                 fallback_dir: Optional[Path] = None) -> None:
        self._fallback_enabled = fallback_enabled
        self._fallback_dir = Path(fallback_dir) if fallback_dir is not None else None
        # 生效持久来源：默认首选后端；显式退化到文件兜底时指向兜底 Store。
        # 装配门禁据此判定实际生效后端的验收状态，不把兜底材料伪标为 DPAPI 已验收。
        self._effective_store: SigningSecretStore = self

    def read_existing(self) -> Optional[SigningMaterial]:
        """只读探测既有 DPAPI 密封块；不新建、不写密封块。

        非 win32 视为首选不可用（返回 None）；既有密封块解封失败（身份 / 上下文不符 /
        损坏）直接 fail-closed，不退化为兜底掩盖坏密封块。
        """
        if sys.platform != "win32":
            return None
        sealed = self._read_sealed(self._sealed_path())
        if sealed is None:
            return None
        plain = _win32_dpapi_unprotect(sealed)
        return _material_from_envelope(json.loads(plain.decode("utf-8")))

    def load(self) -> SigningMaterial:
        if sys.platform != "win32":
            raise SigningStoreUnavailableError(
                "Windows DPAPI 后端仅在 win32 可用；当前非 Windows 环境，未验收"
            )
        existing = self.read_existing()
        if existing is not None:
            # 既有密封块：解封 / 身份校验通过，材料来自首选后端。
            self._effective_store = self
            return existing
        # 首选无既有密封块：显式启用文件兜底时退化到已验收本地兜底；
        # 未启用兜底则由后端 DPAPI 自建密封块（UNVERIFIED，装配门禁不认作可信）。
        if self._fallback_enabled:
            if self._fallback_dir is None:
                raise SigningStoreUnavailableError(
                    "文件兜底已启用但未提供兜底目录"
                )
            fallback = FileFallbackSigningStore(
                Path(self._fallback_dir) / "signing_material.json", enabled=True,
            )
            self._effective_store = fallback
            return fallback.load()
        material = SigningMaterial.generate()
        sealed = _win32_dpapi_protect(
            json.dumps(_envelope_dict(material)).encode("utf-8")
        )
        self._write_sealed(self._sealed_path(), sealed)
        self._effective_store = self
        return material

    def _state_dir(self) -> Path:
        if self._fallback_dir is not None:
            return Path(self._fallback_dir)
        appdata = os.environ.get("LOCALAPPDATA", "").strip()
        if not appdata:
            raise SigningStoreUnavailableError(
                "Windows 未提供 LOCALAPPDATA，无法定位密封块目录"
            )
        return Path(appdata) / "NCM2"

    def _sealed_path(self) -> Path:
        return self._state_dir() / self._SEALED_NAME

    @staticmethod
    def _read_sealed(path: Path) -> Optional[bytes]:
        if not path.exists():
            return None
        try:
            record = json.loads(path.read_text("utf-8"))
            return base64.b64decode(record["sealed_b64"])
        except (OSError, KeyError, ValueError, TypeError) as exc:
            raise SigningStoreUnavailableError(
                f"Windows 密封块读取失败: {exc}"
            ) from exc

    def _write_sealed(self, path: Path, sealed: bytes) -> None:
        record = {
            "format_version": SIGNING_FORMAT_VERSION,
            "sealed_b64": base64.b64encode(sealed).decode("ascii"),
        }
        payload = json.dumps(record).encode("utf-8")
        if sys.platform == "win32":  # pragma: no cover - win32 专属落地
            self._write_sealed_windows(path, payload)
            return
        # 非 win32 保留 0o600（DPAPI 后端在非 win32 不可达，此分支仅为代码兜底）。
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload.decode("utf-8"))
        except OSError as exc:
            raise SigningStoreUnavailableError(
                f"Windows 密封块写入失败: {exc}"
            ) from exc

    def _write_sealed_windows(self, path: Path, payload: bytes) -> None:
        """win32 密封块落地：创建句柄存活期内完成 ACL 复核 + 收紧，通过后才写密封记录。

        时序复用批次 1B 文件兜底收口：CREATE_NEW 独占句柄 → ACL 复核 / 收紧兜底 →
        复核通过后写密封记录 → 关闭句柄。ACL 阶段不写入任何字节；任一环节失败即
        关闭句柄、清除半成品并 fail-closed，不留可被后续误用的文件。
        """
        target = str(path)
        handle = None
        try:
            try:
                handle = open_exclusive_secret_file(target)
            except WindowsAclError as exc:
                discard_partial_file(target)
                raise SigningStoreUnavailableError(
                    f"DPAPI 密封块受控文件创建失败: {exc}"
                ) from exc
            try:
                verify_or_restrict_exclusive_acl_handle(handle)
            except WindowsAclError as exc:
                close_secret_file(handle)
                handle = None
                discard_partial_file(target)
                raise SigningStoreUnavailableError(
                    f"DPAPI 密封块 NTFS ACL 未满足独占边界: {exc}"
                ) from exc
            try:
                write_secret_file(handle, payload)
            except WindowsAclError as exc:
                close_secret_file(handle)
                handle = None
                discard_partial_file(target)
                raise SigningStoreUnavailableError(
                    f"DPAPI 密封块写入失败: {exc}"
                ) from exc
            close_secret_file(handle)
            handle = None
        except SigningStoreUnavailableError:
            if handle is not None:
                close_secret_file(handle)
            discard_partial_file(target)
            raise
        except BaseException:
            if handle is not None:
                close_secret_file(handle)
            discard_partial_file(target)
            raise


class KeychainStoreAdapter(_UnverifiedPlatformAdapter):
    """macOS Keychain 后端（本 Linux 环境未实现，未验收）。

    真实实现应经 Security framework（`SecKeychainAddGenericPassword` / 读取）把材料
    信封存入当前用户 Keychain；当前环境无 macOS API，仅保留隔离适配分支与 fail-closed。
    """

    PLATFORM_NAME = "macOS Keychain"


class LinuxSecretServiceStore(SigningSecretStore):
    """Linux Secret Service（DBus 钥匙环）适配。

    经 ``secretstorage`` 访问当前用户默认钥匙环：

    - 首次安装：CSPRNG 生成材料，按固定属性把材料信封写入默认钥匙环；
    - 后续进程：按属性取回同一份材料，保证 ``issuer_ref`` / 秘密跨进程一致、
      重启后不变；
    - DBus 不可达、钥匙环缺失 / 锁定、后端缺失、读取 / 解封 / 材料校验任一失败，
      一律 :class:`SigningStoreUnavailableError` fail-closed，不退回随机秘密。

    诚实边界：本后端基于 ``secretstorage`` 公开 API；当前无头 Linux 环境无 DBus
    会话总线，仅能验证"不可用即 fail-closed"，真实读写钥匙环的 happy path 未在
    本环境验收，需在具备 gnome-keyring / kwallet 的实机复测。

    兜底文件仅在 ``fallback_enabled=True`` 时使用，默认关闭；首选钥匙环不可用
    时不静默退化到文件。
    """

    PLATFORM_NAME = "Linux Secret Service"
    IMPLEMENTATION_STATUS = STATUS_LIVE_UNVERIFIED

    def __init__(self, *, fallback_enabled: bool, fallback_dir: Optional[Path]) -> None:
        self._fallback_enabled = fallback_enabled
        self._fallback_dir = Path(fallback_dir) if fallback_dir is not None else None
        # 生效持久来源：默认首选钥匙环；退化到文件兜底时指向兜底 Store。
        self._effective_store: SigningSecretStore = self

    def read_existing(self) -> Optional[SigningMaterial]:
        """只读探测既有 Secret Service 条目；不创建、不写入钥匙环。

        后端缺失、DBus 不可达、钥匙环缺失 / 锁定 → 返回 ``None``（首选不可用）；既有条目
        损坏、解封 / 身份校验失败 → fail-closed，不退化为兜底掩盖错误。
        """
        try:
            import secretstorage  # type: ignore[import-not-found]
        except ImportError:
            return None  # 首选后端缺失：不可用，交门禁兜底判定
        try:
            bus = secretstorage.dbus_init()
        except Exception:  # noqa: BLE001 - DBus 不可达：首选不可用
            return None
        try:
            collection = secretstorage.get_default_collection(bus)
            if collection is None or collection.is_locked():
                return None  # 钥匙环缺失 / 锁定：首选不可用
            items = list(collection.search_items({"application": _SS_APPLICATION}))
            if not items:
                return None
            secret = items[0].get_secret()
            return _material_from_envelope(json.loads(secret.decode("utf-8")))
        except SigningMaterialError:
            raise
        except Exception as exc:  # noqa: BLE001 - 钥匙环读取异常 fail-closed
            raise SigningStoreUnavailableError(
                f"Secret Service 读取失败：{type(exc).__name__}；fail-closed"
            ) from exc

    def load(self) -> SigningMaterial:
        existing = self.read_existing()
        if existing is not None:
            self._effective_store = self
            return existing
        if not self._fallback_enabled:
            # 首选无既有条目且未显式启用兜底：按旧策略由后端首次落库；该首选后端状态为
            # LIVE_UNVERIFIED，生产装配门禁不认作可信，此路径仅供适配器直连 / 兼容使用。
            self._effective_store = self
            return self._provision_first_time()
        if self._fallback_dir is None:
            raise SigningStoreUnavailableError("文件兜底已启用但未提供兜底目录")
        fallback = FileFallbackSigningStore(
            self._fallback_dir / "signing_material.json", enabled=True,
        )
        self._effective_store = fallback
        return fallback.load()

    def _provision_first_time(self) -> SigningMaterial:
        """首选钥匙环首次落库（仅未启用兜底、适配器直连场景；生产门禁不走此路）。"""
        material = SigningMaterial.generate()
        envelope = _envelope_dict(material)
        try:
            import secretstorage  # type: ignore[import-not-found]
            bus = secretstorage.dbus_init()
            collection = secretstorage.get_default_collection(bus)
            collection.create_item(
                _SS_LABEL, {"application": _SS_APPLICATION},
                json.dumps(envelope).encode("utf-8"), replace=False,
            )
        except SigningMaterialError:
            raise
        except Exception as exc:  # noqa: BLE001 - 钥匙环写入异常 fail-closed
            raise SigningStoreUnavailableError(
                f"Secret Service 写入失败：{type(exc).__name__}；fail-closed"
            ) from exc
        return material


def build_platform_store(
    *,
    fallback_enabled: bool = False,
    fallback_dir: Optional[Path] = None,
) -> SigningSecretStore:
    """按 ``sys.platform`` 选择首选凭据适配；平台分支互不影响。

    不可用即抛 :class:`SigningStoreUnavailableError`；不得静默降级到文件兜底，
    除非 ``fallback_enabled=True`` 且提供兜底目录。
    """
    system = sys.platform
    if system == "win32":
        return WindowsCredentialStoreAdapter(
            fallback_enabled=fallback_enabled, fallback_dir=fallback_dir,
        )
    if system == "darwin":
        return KeychainStoreAdapter()
    if system.startswith("linux"):
        return LinuxSecretServiceStore(
            fallback_enabled=fallback_enabled, fallback_dir=fallback_dir,
        )
    raise SigningStoreUnavailableError(f"未识别平台: {system!r}")
