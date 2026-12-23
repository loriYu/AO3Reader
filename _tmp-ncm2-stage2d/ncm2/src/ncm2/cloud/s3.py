"""S3 兼容只读适配器（缤纷云备份目标，E1）。

职责边界：

- 只做远端对象**只读描述**：ListObjectsV2 分页列表与 HEAD 元数据查询；
- 字段映射：Bucket / Object Key / ETag / Size / LastModified 显式落到
  :class:`~ncm2.cloud.base.RemoteObject`；
- 分页与截断：``IsTruncated`` 与 ``NextContinuationToken`` 透传；截断却无续接
  游标按分页异常收口；
- **ETag 不得未经验证就当作 SHA-256**：ETag 仅记入 ``etag``，指纹算法标为
  ``etag``，``has_sha256()`` 恒为 False；缺哈希 / 大小 / 时间的对象标 partial；
- **不实现也不调用** Put / Delete / Copy / Multipart Upload / 分片上传等写操作。

诚实边界：本批不连真实云盘，请求经注入的 ``CloudTransport`` 完成；真实 S3 兼容
端点的签名 / 头字段联调归后续批次。
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Optional

from . import base, errors
from .authorizer import CloudReadAuthorizer
from .base import CloudConfig, Page, RemoteObject, TransportResponse, parse_timestamp


def _local(tag: str) -> str:
    """去掉 XML 命名空间前缀，取本地元素名。"""
    return tag.rsplit("}", 1)[-1]


def _child_text(element: ET.Element, name: str) -> Optional[str]:
    for child in element:
        if _local(child.tag) == name:
            return (child.text or "").strip() or None
    return None


class S3CompatAdapter:
    """S3 兼容只读远端适配器（传输层经注入，不直接发真实请求）。

    远端读取前必经过注入的 :class:`CloudReadAuthorizer` 核验 ``CLOUD_READ``；绕过
    对账引擎直调本适配器同样先过授权端口，拒绝时不触达底层传输。
    """

    backend = base.CloudBackend.S3_COMPAT.value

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

    # ---- 列表（ListObjectsV2 分页）----

    def list_dir(self, prefix: str = "", cursor: Optional[str] = None) -> Page:
        """统一列表入口（与 Cloudreve 适配器同名，供对账引擎调用）。"""
        return self.list_objects(prefix, cursor)

    def list_objects(self, prefix: str = "", cursor: Optional[str] = None) -> Page:
        """列出 Bucket 内指定前缀对象；空前缀结果返回空 Page（非错误、非缺失）。"""
        query: dict[str, Any] = {
            "list-type": "2",
            "prefix": base.normalize_object_key(prefix),
            "max-keys": self._config.page_size,
        }
        if cursor:
            query["continuation-token"] = cursor
        resp = self._request("GET", f"/{self._config.bucket}", query=query)
        self._raise_for_status(resp)
        root = self._parse_xml(resp)

        objects = self._parse_contents(root)
        truncated_text = _child_text(root, "IsTruncated")
        truncated = truncated_text is not None and truncated_text.lower() == "true"
        next_cursor = _child_text(root, "NextContinuationToken")
        if truncated and not next_cursor:
            raise errors.CloudPaginationError("S3 截断但缺少 NextContinuationToken")
        return Page(
            items=objects, next_cursor=next_cursor, truncated=truncated,
            backend=self.backend,
        )

    # ---- 单对象 HEAD 元数据 ----

    def head_object(self, key: str) -> RemoteObject:
        """HEAD 单对象；404 归 NotFound，401/403 归 AccessDenied，其余失败归请求失败。"""
        norm_key = base.normalize_object_key(key)
        resp = self._request(
            "HEAD", f"/{self._config.bucket}/{norm_key}"
        )
        self._raise_for_status(resp)
        headers = {k.lower(): v for k, v in resp.headers.items()}

        size_text = headers.get("content-length")
        size: Optional[int] = None
        if size_text is not None:
            try:
                size = int(size_text)
            except ValueError:
                size = None
        last_modified = parse_timestamp(headers.get("last-modified"))
        etag = headers.get("etag")
        return self._build_object(
            norm_key, size=size, last_modified=last_modified, etag=etag,
        )

    # ---- 解析纯函数 ----

    def _parse_contents(self, root: ET.Element) -> list[RemoteObject]:
        """解析 ListObjectsV2 结果，兼容 ``Contents`` 包裹与平铺两种形态。"""
        contents = [el for el in root if _local(el.tag) == "Contents"]
        records: list[dict[str, Optional[str]]] = []
        if contents:
            for el in contents:
                records.append({
                    "key": _child_text(el, "Key"),
                    "etag": _child_text(el, "ETag"),
                    "size": _child_text(el, "Size"),
                    "last_modified": _child_text(el, "LastModified"),
                })
        else:
            keys = [el for el in root if _local(el.tag) == "Key"]
            for key_el in keys:
                parent = key_el
                records.append({
                    "key": (key_el.text or "").strip() or None,
                    "etag": _child_text(parent, "ETag"),
                    "size": _child_text(parent, "Size"),
                    "last_modified": _child_text(parent, "LastModified"),
                })

        objects: list[RemoteObject] = []
        for rec in records:
            key = rec["key"]
            if not key:
                continue
            size: Optional[int] = None
            if rec["size"] is not None:
                try:
                    size = int(rec["size"])
                except ValueError:
                    size = None
            # S3 Key 为相对 Bucket 的完整键，prefix 已包含在 Key 中，不再重复拼接。
            objects.append(self._build_object(
                key,
                size=size,
                last_modified=parse_timestamp(rec["last_modified"]),
                etag=rec["etag"],
            ))
        return objects

    @staticmethod
    def _build_object(
        key: str, *, size: Optional[int], last_modified: Optional[datetime],
        etag: Optional[str],
    ) -> RemoteObject:
        norm_key = base.normalize_object_key(key)
        # ETag 去引号保留原值；仅作远端标签，不参与 SHA-256 比对。
        etag_clean = (etag or "").strip().strip('"') or None
        complete = size is not None and last_modified is not None
        confidence = "partial" if complete else "uncertain"
        return RemoteObject(
            backend=base.CloudBackend.S3_COMPAT.value,
            key=norm_key,
            normalized_path=norm_key,
            name=base.object_name(norm_key),
            size=size,
            last_modified=last_modified,
            fingerprint=etag_clean,
            fingerprint_algorithm="etag",
            etag=etag_clean,
            identity_confidence=confidence,
            raw={"etag": etag_clean},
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
        except Exception as exc:
            raise errors.classify_transport_error(exc) from exc

    @staticmethod
    def _parse_xml(resp: TransportResponse) -> ET.Element:
        try:
            return ET.fromstring(resp.body)
        except ET.ParseError as exc:
            raise errors.CloudRequestFailedError(
                "S3 列表响应解析失败（非法 XML）"
            ) from exc

    @staticmethod
    def _raise_for_status(resp: TransportResponse) -> None:
        if resp.ok:
            return
        raise errors.classify_http_status(resp.status)
