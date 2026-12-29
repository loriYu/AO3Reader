"""受控 HTTP 只读传输客户端（E1 R2）。

实现 :class:`ncm2.cloud.base.CloudTransport` 协议，把适配器的只读请求真正发出到
本地受控配置指定的后端；**只允许 GET / HEAD**，不暴露任何写方法。

安全边界（与本轮任务书一致）：

- 客户端在装配时只被构造，不主动发起网络请求；只有显式触发只读操作时才发出 GET/HEAD。
- 默认 / 未配置后端在到达本层之前已 fail-closed，本层不处理"未配置"状态。
- 凭据由 ``CredentialResolver`` 按引用名即时取用；明文不落在传输实例字段、配置或日志。
- 重定向锁定到配置 endpoint 的同一主机；跳转未授权主机直接拒绝。
- 不自动读取环境变量、历史配置或遗留凭据。
"""

from __future__ import annotations

import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Mapping, Optional

from . import base, credentials, errors


class HttpReadOnlyTransport:
    """基于标准库 ``urllib`` 的只读 HTTP 传输；不发起任何写请求。"""

    ALLOWED_METHODS = frozenset({"GET", "HEAD"})

    def __init__(
        self,
        config: base.CloudConfig,
        *,
        credential_resolver: Optional[credentials.CredentialResolver] = None,
    ) -> None:
        self._config = config
        self._resolver = credential_resolver
        self._netloc = urllib.parse.urlparse(config.endpoint).netloc
        self._opener = urllib.request.build_opener(
            _HostLockedRedirectHandler(self._netloc)
        )

    # ------------------------------------------------------------------ 只读请求

    def request(
        self,
        method: str,
        path: str,
        *,
        query: Optional[Mapping[str, Any]] = None,
        headers: Optional[Mapping[str, str]] = None,
        body: Optional[bytes] = None,
    ) -> base.TransportResponse:
        method_norm = (method or "").upper()
        if method_norm not in self.ALLOWED_METHODS:
            raise errors.CloudRequestFailedError(
                f"仅允许 GET/HEAD 只读请求，拒绝 {method_norm}",
                kind="unsupported_method",
            )
        # GET/HEAD 不带请求体；出现非空体视为越界，直接拒绝。
        if body is not None:
            raise errors.CloudRequestFailedError(
                "GET/HEAD 请求不允许携带请求体", kind="body_not_allowed"
            )

        url = self._build_url(path, query)
        request_headers = dict(headers or {})
        self._attach_credential(request_headers)

        req = urllib.request.Request(
            url, method=method_norm, headers=request_headers, data=None
        )
        try:
            with self._opener.open(req, timeout=self._config.timeout_seconds) as resp:
                payload = resp.read()
                return base.TransportResponse(
                    status=resp.status,
                    headers={k: v for k, v in resp.headers.items()},
                    body=payload,
                )
        except urllib.error.HTTPError as exc:
            # 带响应体的 HTTP 错误交给适配器 / 错误分类层按状态码收口。
            payload = exc.read()
            return base.TransportResponse(
                status=exc.code,
                headers={k: v for k, v in (exc.headers or {}).items()},
                body=payload,
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise errors.classify_transport_error(exc) from exc

    # ------------------------------------------------------------------ 内部

    def _build_url(
        self, path: str, query: Optional[Mapping[str, Any]]
    ) -> str:
        endpoint = self._config.endpoint.rstrip("/")
        rel = "/" + path.lstrip("/")
        url = endpoint + rel
        if query:
            pairs = [
                (str(k), "" if v is None else str(v))
                for k, v in query.items()
            ]
            url = f"{url}?{urllib.parse.urlencode(pairs)}"
        return url

    def _attach_credential(self, request_headers: dict[str, str]) -> None:
        ref = self._config.credential_ref
        if not ref:
            return
        if self._resolver is None:
            raise errors.CloudAccessDeniedError(
                "云端凭据引用存在但未装配凭据解析器，拒绝只读请求",
                kind="credential_resolver_missing",
            )
        secret = self._resolver.read(ref)
        if secret:
            request_headers["Authorization"] = f"Bearer {secret}"


class _HostLockedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """重定向主机守卫：只允许跳回配置 endpoint 的同一 netloc。"""

    def __init__(self, allowed_netloc: str) -> None:
        self._netloc = allowed_netloc

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        new = urllib.parse.urlparse(newurl)
        if new.netloc != self._netloc:
            raise errors.CloudRequestFailedError(
                "拒绝重定向到未授权主机", kind="redirect_blocked"
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)
