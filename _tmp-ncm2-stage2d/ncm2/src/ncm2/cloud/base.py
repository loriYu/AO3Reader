"""云端适配层统一接口与数据模型（E1 只读对账）。

本模块固定跨后端（Cloudreve v4 / S3 兼容）共用的配置、远端对象模型、分页结果、
传输抽象与路径 / 身份规范化口径。两个具体适配器只依赖本模块与 :mod:`errors`，
彼此不互相引用；真实 HTTP 传输留待后续批次接入，本轮全部经注入的 ``CloudTransport``
（测试为内存 mock）完成，不连真实云盘。

只读边界：本层与适配器只暴露列表 / 元数据查询；不提供上传、下载落地、删除、覆盖、
移动、复制等写方法，也不持有可发起写请求的凭据明文。
"""

from __future__ import annotations

import enum
import ipaddress
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Protocol, Sequence
from urllib.parse import urlparse

from . import errors

_HEX_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class CloudBackend(str, enum.Enum):
    """远端后端标识。"""

    CLOUDREVE = "cloudreve"        # 小蓝云盘 Cloudreve v4（主用）
    S3_COMPAT = "s3_compat"        # 缤纷云 S3 兼容接口（备份）
    S4_PAUSED = "s4_paused"        # 小蓝 S4：暂停，不得发起任何请求


@dataclass(frozen=True)
class Capabilities:
    """后端能力显式声明（不假设远端支持某能力）。"""

    list_objects: bool = False
    head_object: bool = False
    metadata_hash: bool = False     # 远端是否提供可与本地 SHA-256 比对的指纹
    prefix: bool = False


@dataclass(frozen=True)
class CloudConfig:
    """连接配置与能力描述。

    ``credential_ref`` 只持有凭据在配置 / 密钥管理中的**引用名**，不存明文令牌；
    错误消息与日志不得回显该引用以外的秘密内容。
    """

    backend: CloudBackend
    endpoint: str
    bucket: str = ""
    object_prefix: str = ""
    timeout_seconds: float = 30.0
    page_size: int = 100
    credential_ref: str = ""
    capabilities: Capabilities = field(default_factory=Capabilities)
    # 标记该后端是否由本地受控配置源显式配置。缺省（内置隔离保留域）为 ``False``，
    # 生产只读调用前须 fail-closed；不得把内置隔离域当作已配置的真实后端。
    configured: bool = False

    def is_paused(self) -> bool:
        """该后端是否处于暂停状态（S4 暂停不得发请求）。"""
        return self.backend is CloudBackend.S4_PAUSED


@dataclass(frozen=True)
class RemoteObject:
    """远端对象身份快照（只读对账比对单元）。

    身份置信度：
    - ``high``：键 / 路径与大小 / 时间齐全，且指纹为可比对 SHA-256；
    - ``partial``：元数据部分齐全，但哈希不可用或字段缺失；
    - ``uncertain``：同名多对象 / 路径冲突，身份无法唯一对齐。
    """

    backend: str
    key: str
    normalized_path: str
    name: str
    size: Optional[int] = None
    last_modified: Optional[datetime] = None
    fingerprint: Optional[str] = None
    fingerprint_algorithm: Optional[str] = None  # "sha256" / "etag" / None
    etag: Optional[str] = None
    identity_confidence: str = "partial"
    # 远端当前版本身份快照；真实协议未提供时为空串。空串表示“当前接口无法
    # 取得权威版本身份”，不得由入队旧值或路径 / ETag 回填冒充。
    version_snapshot: str = ""
    raw: Mapping[str, Any] = field(default_factory=dict)

    def has_sha256(self) -> bool:
        """指纹是否为可比对的 SHA-256（ETag 不计为 SHA-256）。"""
        return (
            self.fingerprint_algorithm == "sha256"
            and self.fingerprint is not None
            and _HEX_SHA256.match(self.fingerprint.lower()) is not None
        )

    def metadata_complete(self) -> bool:
        """对账所需基础元数据是否齐全（大小、修改时间非空）。"""
        return self.size is not None and self.last_modified is not None


@dataclass(frozen=True)
class Page:
    """一页远端对象清单与分页续接信息。"""

    items: Sequence[RemoteObject]
    next_cursor: Optional[str] = None
    truncated: bool = False
    backend: str = ""

    @property
    def is_empty(self) -> bool:
        return len(self.items) == 0


@dataclass(frozen=True)
class TransportResponse:
    """传输层只读响应快照。"""

    status: int
    headers: Mapping[str, str]
    body: bytes

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


class CloudTransport(Protocol):
    """远端传输抽象；具体实现（真实 HTTP / 缓存 / mock）后续接入。

    适配器只应发起 ``GET`` / ``HEAD`` 只读请求；传输层不暴露写方法。
    """

    def request(
        self,
        method: str,
        path: str,
        *,
        query: Optional[Mapping[str, Any]] = None,
        headers: Optional[Mapping[str, str]] = None,
        body: Optional[bytes] = None,
    ) -> TransportResponse: ...


# ---------------------------------------------------------------- 路径 / 身份规范化


#: 仅这些本地别名按名字精确豁免；IP 字面量一律走 ipaddress 严格解析，不做前缀匹配。
_LOOPBACK_NAMES = frozenset({"localhost", "ip6-localhost"})


def is_loopback_host(host: Optional[str]) -> bool:
    """判断主机名是否为本机回环地址（仅用于放行本地隔离 HTTP 测试）。

    - IP 字面量用标准库 :mod:`ipaddress` 严格解析，按 ``is_loopback`` 判定；
      127.0.0.0/8 与 ``::1`` 正确识别，非法 / 无法解析的名称不视为回环。
    - 名字豁免仅对 ``localhost`` / ``ip6-localhost`` 精确匹配，不以开头或前缀放行。
    - 不做 DNS 解析；形如 ``127.attacker.example`` 的域名不获得回环豁免。
    """
    if not host:
        return False
    host = host.strip().lower().strip("[]")
    if host in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def endpoint_is_loopback(endpoint: str) -> bool:
    """判断 endpoint 是否指向本机回环；解析失败按非回环处理（fail-closed）。"""
    parsed = urlparse(endpoint)
    return is_loopback_host(parsed.hostname)


def normalize_object_key(raw: Any) -> str:
    """规范化远端对象键：斜杠统一、去前导分隔、折叠重复斜杠、去尾部斜杠。

    保留大小写（远端键区分大小写场景不做小写折叠）；空输入返回空串。
    """
    if raw is None:
        return ""
    text = str(raw).strip().replace("\\", "/")
    parts = [seg for seg in text.split("/") if seg]
    return "/".join(parts)


def object_name(key: str) -> str:
    """取对象键最后一段作为对象名。"""
    norm = normalize_object_key(key)
    return norm.rsplit("/", 1)[-1] if norm else ""


def is_sha256_hex(value: Optional[str]) -> bool:
    """判断字符串是否为 64 位小写 SHA-256 十六进制。"""
    return value is not None and _HEX_SHA256.match(value.lower()) is not None


def join_prefix(prefix: str, key: str) -> str:
    """把前缀与对象键拼成规范化完整键（前缀缺省直接返回键）。"""
    p = normalize_object_key(prefix)
    k = normalize_object_key(key)
    return f"{p}/{k}" if p and k else (p or k)


def require_not_paused(config: CloudConfig) -> None:
    """守卫：暂停后端（S4）不得发起任何远端请求。"""
    if config.is_paused():
        raise errors.CloudRequestFailedError(
            "目标后端处于暂停状态，禁止发起远端请求",
            kind="backend_paused",
        )


def parse_timestamp(value: Any) -> Optional[datetime]:
    """宽松解析修改时间：Unix 时间戳、ISO 8601、HTTP RFC 1123 日期。"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime

        dt = parsedate_to_datetime(text)
        if dt is None:
            return None
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None
