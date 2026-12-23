"""Cloudreve v4 只读适配器（小蓝云盘主用目标，E1）。

职责边界：

- 只做远端目录 / 对象的**只读描述**：列表分页与单对象元数据查询；
- 请求构造与响应解析相互独立：``_parse_directory`` / ``_parse_object`` 为纯函数，
  可直接喂构造好的 dict 单测，不经过传输层；
- 错误响应**不会被伪装成空目录**：解析失败 / 非 2xx / 字段矛盾按 :mod:`errors`
  分类抛出；空目录才返回空 :class:`~ncm2.cloud.base.Page`；
- 认证信息不进入日志 / 错误消息：适配器只持有配置引用，不回显令牌 / 签名；
- **不实现也不调用**上传、删除、覆盖、移动、复制等写接口；本类不提供写方法。

诚实边界：本批不连真实云盘，端点路径与字段映射按 Cloudreve v4 通用目录列表协议
建模，解析器独立可替换；真实端点、字段名与鉴权头联调归后续批次，不在本轮假定
远端已就绪。
"""

from __future__ import annotations

import json
from typing import Any, Optional

from . import base, errors
from .authorizer import CloudReadAuthorizer
from .base import CloudConfig, Page, RemoteObject, TransportResponse, parse_timestamp


class CloudreveAdapter:
    """Cloudreve v4 只读远端适配器（传输层经注入，不直接发真实请求）。

    远端读取前必经过注入的 :class:`CloudReadAuthorizer` 核验 ``CLOUD_READ``；绕过
    对账引擎直调本适配器同样先过授权端口，拒绝时不触达底层传输。
    """

    backend = base.CloudBackend.CLOUDREVE.value

    def __init__(
        self,
        config: CloudConfig,
        transport: base.CloudTransport,
        authorizer: CloudReadAuthorizer,
    ) -> None:
        base.require_not_paused(config)
        self._config = config
        self._transport = transport
        self._authorizer = authorizer

    # ---- 列表（分页）----

    def list_dir(self, prefix: str = "", cursor: Optional[str] = None) -> Page:
        """列出指定前缀下的远端对象；空目录返回空 Page（非错误、非缺失）。"""
        page_no = self._cursor_to_page(cursor)
        query: dict[str, Any] = {
            "path": base.normalize_object_key(prefix) or "/",
            "page": page_no,
            "per_page": self._config.page_size,
        }
        resp = self._request("GET", "/api/v3/directory", query=query)
        self._raise_for_status(resp)
        payload = self._decode_json(resp)
        objects, next_cursor, truncated = self._parse_directory(payload, prefix)
        return Page(
            items=objects, next_cursor=next_cursor, truncated=truncated,
            backend=self.backend,
        )

    # ---- 单对象元数据 ----

    def head_object(self, key: str) -> RemoteObject:
        """查询单个远端对象元数据；明确 404 归 NotFound，无权归 AccessDenied。"""
        norm_key = base.normalize_object_key(key)
        resp = self._request("GET", f"/api/v3/file/{norm_key}")
        self._raise_for_status(resp)
        payload = self._decode_json(resp)
        raw = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(raw, dict):
            raise errors.CloudMetadataIncompleteError(
                "远端单对象元数据结构不完整", status=resp.status
            )
        return self._parse_object(raw, self._config.object_prefix)

    # ---- 解析纯函数（独立于传输层，可直接单测）----

    def _parse_directory(
        self, payload: Any, prefix: str,
    ) -> tuple[list[RemoteObject], Optional[str], bool]:
        """解析目录列表响应，返回 (对象列表, 下一游标, 是否截断)。"""
        if not isinstance(payload, dict):
            raise errors.CloudRequestFailedError("目录列表响应结构非对象")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise errors.CloudRequestFailedError("目录列表缺少 data 段")
        raw_objects = data.get("objects") or data.get("files") or []
        if not isinstance(raw_objects, list):
            raise errors.CloudRequestFailedError("目录列表 objects 段非数组")

        objects = [self._parse_object(item, prefix) for item in raw_objects]

        total = data.get("total")
        page = data.get("page")
        next_cursor: Optional[str] = None
        truncated = False
        if isinstance(total, int) and isinstance(page, int):
            fetched = page * self._config.page_size
            truncated = fetched < total
            if truncated:
                next_cursor = str(page + 1)
        elif "next_cursor" in data or "has_more" in data:
            truncated = bool(data.get("has_more", False))
            next_cursor = data.get("next_cursor")
        # 截断标志与续接游标矛盾：标记截断却无可用游标，按分页异常收口。
        if truncated and not next_cursor:
            raise errors.CloudPaginationError("分页截断但缺少续接游标")
        return objects, next_cursor, truncated

    def _parse_object(self, raw: Any, prefix: str) -> RemoteObject:
        """把单条远端记录映射为 :class:`RemoteObject`。"""
        if not isinstance(raw, dict):
            raise errors.CloudMetadataIncompleteError("远端对象记录非对象")
        raw_name = raw.get("name") or raw.get("source_name") or ""
        raw_name = str(raw_name).strip()
        if not raw_name:
            raise errors.CloudMetadataIncompleteError("远端对象缺少名称字段")
        # 名称自带目录分隔符时视为完整相对键，保留路径；否则按父前缀拼接。
        if "/" in raw_name or "\\" in raw_name:
            key = base.normalize_object_key(raw_name)
            name = base.object_name(key)
        else:
            name = raw_name
            key = base.join_prefix(prefix, name)

        size = raw.get("size")
        if size is not None:
            try:
                size = int(size)
            except (TypeError, ValueError):
                size = None

        last_modified = parse_timestamp(
            raw.get("updated_at") or raw.get("last_modified") or raw.get("mtime")
        )

        # Cloudreve 目录记录通常不直接提供可比对 SHA-256；指纹留空，不拿 ETag 顶替。
        etag = raw.get("etag")
        fingerprint = raw.get("sha256") or raw.get("hash")
        algorithm = "sha256" if base.is_sha256_hex(fingerprint) else None
        if algorithm is None:
            fingerprint = None

        complete = size is not None and last_modified is not None
        confidence = "high" if (complete and algorithm == "sha256") else (
            "partial" if complete else "uncertain"
        )
        return RemoteObject(
            backend=self.backend,
            key=key,
            normalized_path=key,
            name=name,
            size=size,
            last_modified=last_modified,
            fingerprint=fingerprint,
            fingerprint_algorithm=algorithm,
            etag=etag,
            identity_confidence=confidence,
            raw={"id": raw.get("id")},
        )

    # ---- 内部工具 ----

    def _request(
        self, method: str, path: str, *,
        query: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> TransportResponse:
        """经授权端口核验后，由注入传输层发起只读请求；网络异常收口为 CloudError。

        授权拒绝在触达传输前抛出，底层 transport 不被调用（拒绝路径调用次数为零）。
        """
        self._authorizer.check_read()
        try:
            return self._transport.request(
                method, path, query=query, headers=headers,
            )
        except errors.CloudError:
            raise
        except Exception as exc:  # 传输层网络异常分类收口
            raise errors.classify_transport_error(exc) from exc

    @staticmethod
    def _cursor_to_page(cursor: Optional[str]) -> int:
        if cursor is None or cursor == "":
            return 1
        try:
            page = int(cursor)
            return page if page >= 1 else 1
        except (TypeError, ValueError):
            raise errors.CloudPaginationError(f"非法分页游标: {cursor!r}")

    @staticmethod
    def _raise_for_status(resp: TransportResponse) -> None:
        if resp.ok:
            return
        raise errors.classify_http_status(resp.status)

    @staticmethod
    def _decode_json(resp: TransportResponse) -> Any:
        try:
            return json.loads(resp.text())
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise errors.CloudRequestFailedError(
                "远端目录响应解析失败（非合法 JSON）"
            ) from exc
