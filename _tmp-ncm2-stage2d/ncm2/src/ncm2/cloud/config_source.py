"""云端只读本地受控配置源（E1 R2）。

职责边界：

- 配置只含非密字段：endpoint / bucket / object_prefix / page_size / timeout_seconds /
  credential_ref（引用名，非明文）；明文凭据不经由此文件保存。
- 唯一来源是隔离数据目录下的本地 JSON 文件；**不读取环境变量、历史配置或遗留凭据**。
- 文件缺失：回退内置隔离保留域缺省配置，``configured=False``，生产只读须 fail-closed。
- 文件存在但 JSON 损坏 / 类型不符 / endpoint 非法：fail-closed 抛错，不静默放宽。

隔离测试可直接构造 ``CloudConfig`` 注入；本模块只负责"本地文件 → CloudConfig"的受控解析。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

from . import base, errors


#: 内置缺省保留域（RFC 保留测试域），不得在代码或本地配置中写入真实云端地址。
_DEFAULT_HOST = "example.test"


def _default_capabilities() -> base.Capabilities:
    return base.Capabilities(
        list_objects=True, head_object=True, metadata_hash=False, prefix=True,
    )


def default_config(backend: base.CloudBackend) -> base.CloudConfig:
    """内置隔离缺省配置：指向保留域，``configured=False``，不视为真实可用后端。"""
    if backend is base.CloudBackend.S3_COMPAT:
        return base.CloudConfig(
            backend=backend,
            endpoint=f"https://s3.{_DEFAULT_HOST}",
            bucket="isolated-backup",
            object_prefix="",
            page_size=100,
            timeout_seconds=30.0,
            credential_ref="",
            capabilities=_default_capabilities(),
            configured=False,
        )
    return base.CloudConfig(
        backend=backend,
        endpoint=f"https://cloudreve.{_DEFAULT_HOST}",
        bucket="",
        object_prefix="",
        page_size=100,
        timeout_seconds=30.0,
        credential_ref="",
        capabilities=_default_capabilities(),
        configured=False,
    )


@dataclass(frozen=True)
class _RawBackendConfig:
    endpoint: str
    bucket: str
    object_prefix: str
    page_size: int
    timeout_seconds: float
    credential_ref: str


def _validate_endpoint(endpoint: str) -> str:
    parsed = urlparse(endpoint)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise errors.CloudRequestFailedError(
            f"非法云端 endpoint: {endpoint!r}", kind="invalid_endpoint"
        )
    # 非回环地址禁止明文 HTTP，防止凭据泄露；本地隔离测试端点除外。
    if parsed.scheme == "http" and not base.endpoint_is_loopback(endpoint):
        raise errors.CloudRequestFailedError(
            f"非回环地址禁止明文 HTTP: {endpoint!r}", kind="invalid_endpoint"
        )
    return endpoint.rstrip("/")


def _coerce(raw: dict[str, Any], backend: base.CloudBackend) -> _RawBackendConfig:
    endpoint = str(raw.get("endpoint") or "").strip()
    if not endpoint:
        raise errors.CloudRequestFailedError(
            f"云端配置缺少 endpoint: {backend.value}", kind="invalid_endpoint"
        )
    endpoint = _validate_endpoint(endpoint)

    def _int(name: str, value: Any, *, lo: int, default: int) -> int:
        if value is None:
            return default
        try:
            n = int(value)
        except (TypeError, ValueError):
            raise errors.CloudRequestFailedError(
                f"云端配置字段 {name} 不是整数", kind="invalid_config"
            ) from None
        if n < lo:
            raise errors.CloudRequestFailedError(
                f"云端配置字段 {name} 越界", kind="invalid_config"
            )
        return n

    page_size = _int("page_size", raw.get("page_size"), lo=1, default=100)
    timeout = raw.get("timeout_seconds", 30.0)
    try:
        timeout = float(timeout)
    except (TypeError, ValueError):
        raise errors.CloudRequestFailedError(
            "云端配置字段 timeout_seconds 不是数值", kind="invalid_config"
        ) from None
    if timeout <= 0:
        raise errors.CloudRequestFailedError(
            "云端配置字段 timeout_seconds 越界", kind="invalid_config"
        )

    return _RawBackendConfig(
        endpoint=endpoint,
        bucket=str(raw.get("bucket") or ""),
        object_prefix=str(raw.get("object_prefix") or ""),
        page_size=page_size,
        timeout_seconds=timeout,
        credential_ref=str(raw.get("credential_ref") or ""),
    )


class LocalJsonCloudConfigSource:
    """从本地 JSON 文件读取各后端只读配置；文件缺失回退隔离缺省。

    Parameters
    ----------
    path:
        配置文件绝对路径（位于隔离数据目录内）。
    """

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def load(self, backend: base.CloudBackend) -> base.CloudConfig:
        data = self._read_file()
        if data is None:
            return default_config(backend)
        section = data.get(backend.value)
        if not isinstance(section, dict):
            # 文件存在但该后端未配置：回退隔离缺省，不视为已配置。
            return default_config(backend)
        raw = _coerce(section, backend)
        return base.CloudConfig(
            backend=backend,
            endpoint=raw.endpoint,
            bucket=raw.bucket,
            object_prefix=raw.object_prefix,
            page_size=raw.page_size,
            timeout_seconds=raw.timeout_seconds,
            credential_ref=raw.credential_ref,
            capabilities=_default_capabilities(),
            configured=True,
        )

    def _read_file(self) -> Optional[dict[str, Any]]:
        if not self._path.exists():
            return None
        try:
            text = self._path.read_text(encoding="utf-8")
        except OSError as exc:
            raise errors.CloudRequestFailedError(
                "云端配置文件读取失败", kind="config_unreadable"
            ) from exc
        if not text.strip():
            return {}
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise errors.CloudRequestFailedError(
                "云端配置文件不是合法 JSON", kind="invalid_config"
            ) from exc
        if not isinstance(data, dict):
            raise errors.CloudRequestFailedError(
                "云端配置文件结构非法", kind="invalid_config"
            )
        return data
