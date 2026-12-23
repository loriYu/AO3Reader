"""云端只读服务门面（E1 R1）：受控装配，不开放入口。

- 在真实 ``Ncm2Application`` 装配链中受控装配，复用既有 ``ModeRegistry`` /
  ``PolicyGate`` / 已验收安全上下文，不重写 D5/D6 机制；
- 只暴露远端只读描述与对账入口；**不在 UI / 任务中心 / 其他用户入口暴露云端操作**；
- 本轮不接真实 HTTP 传输、不使用真实凭据；传输经注入的隔离 mock，真实传输归后续
  批次；内置隔离配置只指向保留示例域（``example.test``），不指向真实云盘；
- 服务装配不主动发起请求：首次只读调用才经授权端口核验 ``CLOUD_READ``；
- 不实现上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移等写方法。
"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from . import base, errors
from .authorizer import PolicyCloudReadAuthorizer
from .cloudreve import CloudreveAdapter
from .reconcile import LocalItem, ReconcileEngine, ReconcileReport, collect_local_inventory
from .s3 import S3CompatAdapter


def _normalized_backend(backend: Any) -> base.CloudBackend:
    """接受后端枚举或其值字符串，归一为 :class:`CloudBackend`。"""
    if isinstance(backend, base.CloudBackend):
        return backend
    for member in base.CloudBackend:
        if member.value == backend:
            return member
    raise errors.CloudRequestFailedError(
        f"未知远端后端: {backend!r}", kind="unknown_backend"
    )


class CloudReadService:
    """受控云端只读服务门面（装配到应用上下文，不向 UI 暴露）。

    Parameters
    ----------
    gate:
        既有策略闸门（``PolicyGate``）；缺失时构造期 fail-closed。
    registry:
        可信模式注册表（闸门 Provider）；缺失时构造期 fail-closed。
    transports:
        可选隔离传输注入（测试 / 后续批次）；本轮默认不装配真实传输。
    configs:
        可选后端只读配置覆盖；缺省使用内置隔离配置（示例域、无凭据明文）。
    """

    def __init__(
        self,
        gate: Any,
        registry: Any,
        *,
        transports: Optional[dict[Any, base.CloudTransport]] = None,
        configs: Optional[dict[base.CloudBackend, base.CloudConfig]] = None,
    ) -> None:
        # 生产授权器：缺闸门 / 注册表即 fail-closed（在装配 / 调用前拒绝）。
        self._authorizer = PolicyCloudReadAuthorizer(gate, registry)
        self._gate = gate
        self._registry = registry
        self._transports: dict[str, base.CloudTransport] = {}
        for key, transport in (transports or {}).items():
            self._transports[_normalized_backend(key).value] = transport
        self._configs = dict(configs or {})

    # ---- 隔离配置（不指向真实云盘，不持有凭据明文）----

    def _default_config(self, backend: base.CloudBackend) -> base.CloudConfig:
        if backend is base.CloudBackend.S3_COMPAT:
            return base.CloudConfig(
                backend=backend,
                endpoint="https://s3.example.test",
                bucket="isolated-backup",
                object_prefix="",
                page_size=100,
                credential_ref="",
                capabilities=base.Capabilities(
                    list_objects=True, head_object=True,
                    metadata_hash=False, prefix=True,
                ),
            )
        return base.CloudConfig(
            backend=backend,
            endpoint="https://cloudreve.example.test",
            bucket="",
            object_prefix="",
            page_size=100,
            credential_ref="",
            capabilities=base.Capabilities(
                list_objects=True, head_object=True,
                metadata_hash=False, prefix=True,
            ),
        )

    def _config(self, backend: base.CloudBackend) -> base.CloudConfig:
        return self._configs.get(backend) or self._default_config(backend)

    # ---- 传输注入（隔离测试 / 后续批次；不在 UI 暴露）----

    def register_transport(self, backend: Any, transport: base.CloudTransport) -> None:
        """登记隔离传输；真实 HTTP 传输归后续批次，本轮不提供真实入口。"""
        self._transports[_normalized_backend(backend).value] = transport

    def _adapter(self, backend: Any) -> Any:
        target = _normalized_backend(backend)
        base.require_not_paused(self._config(target))
        transport = self._transports.get(target.value)
        if transport is None:
            raise errors.CloudRequestFailedError(
                "本轮未装配该后端传输（隔离形态，不连真实云盘）",
                kind="transport_unavailable",
            )
        config = self._config(target)
        if target is base.CloudBackend.S3_COMPAT:
            return S3CompatAdapter(config, transport, self._authorizer)
        return CloudreveAdapter(config, transport, self._authorizer)

    # ---- 只读远端入口（经授权端口核验）----

    def list_remote(self, backend: Any, prefix: str = "", cursor: Optional[str] = None) -> base.Page:
        """列出远端对象（分页）；授权拒绝在触达传输前抛出。"""
        return self._adapter(backend).list_dir(prefix, cursor)

    def head_object(self, backend: Any, key: str) -> base.RemoteObject:
        """查询单对象元数据；授权拒绝在触达传输前抛出。"""
        return self._adapter(backend).head_object(key)

    def reconcile(
        self,
        *,
        backend: Any,
        db: Any = None,
        local_items: Optional[Sequence[LocalItem]] = None,
        remote_prefix: str = "",
    ) -> ReconcileReport:
        """生成只读对账报告；不写本地库、不调远端写接口。

        ``local_items`` 缺省时从 ``db`` 只读采集本地清单；二者都缺则报错。
        """
        if local_items is None:
            if db is None:
                raise errors.CloudRequestFailedError(
                    "对账需要本地清单或隔离库来源", kind="missing_local_source"
                )
            local_items = collect_local_inventory(db)
        engine = ReconcileEngine(self._adapter(backend))
        return engine.reconcile(local_items, remote_prefix=remote_prefix)
