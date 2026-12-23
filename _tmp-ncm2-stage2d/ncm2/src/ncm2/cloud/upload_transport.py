"""E2 上传传输抽象（隔离可替换；本轮不接真实 HTTP 传输）。

- 上传为远端写通道，与 E1 只读 ``CloudTransport`` 分离；
- 分块 / 流式只做接口抽象：真实 Cloudreve 分片 / S3 Multipart 协议归后续批次，
  本轮全部由注入的内存 mock 传输实现；
- 传输层不做授权判定，授权 / 审计在上传编排服务层完成；传输记录可被测试核验
  调用方法、目标与分块边界。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterator, Mapping, Optional, Protocol

from . import base


@dataclass(frozen=True)
class UploadResult:
    """单次上传完成后的远端回执（传输层原始描述，未做内容级判定）。

    ``remote_size`` 为 ``None`` 表示远端未返回大小；``fingerprint`` 为空表示
    远端未返回可比对哈希。``fingerprint_algorithm`` 取值 ``sha256`` / ``etag`` /
    空；ETag 不得在编排层被当作 SHA-256。
    """

    ok: bool
    status: int
    remote_size: Optional[int] = None
    etag: Optional[str] = None
    last_modified: Optional[datetime] = None
    fingerprint: str = ""
    fingerprint_algorithm: str = ""
    raw: Mapping[str, Any] = field(default_factory=dict)


def iter_chunks(data: bytes, chunk_size: int) -> Iterator[bytes]:
    """按固定大小切分字节流（分块 / 流式抽象的纯函数，真实后端分片据此适配）。"""
    if chunk_size <= 0:
        yield data
        return
    for offset in range(0, len(data), chunk_size):
        yield data[offset:offset + chunk_size]


class UploadTransport(Protocol):
    """远端上传 / 读取传输抽象（具体实现：内存 mock；真实 HTTP 归后续批次）。

    实现方需保证：
    - ``put_object`` 只负责把字节写入目标并回传远端描述，不自行放宽授权；
    - ``head_object`` 返回目标当前远端对象；不存在时返回 ``None``，不得以
      读取失败 / 异常冒充"对象不存在"；
    - 不持有 / 回显真实凭据明文。
    """

    def put_object(
        self,
        backend: base.CloudBackend,
        key: str,
        data: bytes,
        *,
        sha256: str,
        size: int,
        chunk_size: int = 0,
    ) -> UploadResult:
        """上传对象；返回远端回执。传输中断 / 超时由实现层抛对应 CloudError。"""
        ...

    def head_object(self, backend: base.CloudBackend, key: str) -> Optional[base.RemoteObject]:
        """查询远端对象当前元数据；不存在返回 ``None``。"""
        ...
