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

from . import base, credentials, errors
from .authorizer import PolicyCloudReadAuthorizer
from .cloudreve import CloudreveAdapter
from .config_source import default_config
from .http_transport import HttpReadOnlyTransport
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
        config_source: Any = None,
        credential_resolver: Optional[credentials.CredentialResolver] = None,
    ) -> None:
        # 生产授权器：缺闸门 / 注册表即 fail-closed（在装配 / 调用前拒绝）。
        self._authorizer = PolicyCloudReadAuthorizer(gate, registry)
        self._gate = gate
        self._registry = registry
        self._transports: dict[str, base.CloudTransport] = {}
        for key, transport in (transports or {}).items():
            self._transports[_normalized_backend(key).value] = transport
        self._configs = dict(configs or {})
        self._config_source = config_source
        self._resolver = credential_resolver

    # ---- 受控配置（不指向真实云盘，不持有凭据明文）----

    def _config(self, backend: base.CloudBackend) -> base.CloudConfig:
        if backend in self._configs:
            return self._configs[backend]
        if self._config_source is not None:
            return self._config_source.load(backend)
        return default_config(backend)

    # ---- 传输注入（隔离测试优先；未注入时懒构造受控只读 HTTP 传输）----

    def register_transport(self, backend: Any, transport: base.CloudTransport) -> None:
        """登记隔离 / 注入传输；注入优先于懒构造的 HTTP 只读传输。"""
        self._transports[_normalized_backend(backend).value] = transport

    def _adapter(self, backend: Any) -> Any:
        target = _normalized_backend(backend)
        config = self._config(target)
        base.require_not_paused(config)
        transport = self._transports.get(target.value)
        if transport is None:
            # 未显式配置的后端 fail-closed，不在此触达网络。
            if not config.configured:
                raise errors.CloudRequestFailedError(
                    "后端未在本地受控配置中明确配置，拒绝云端只读",
                    kind="backend_not_configured",
                )
            transport = HttpReadOnlyTransport(config, credential_resolver=self._resolver)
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

    def check_connection(self, backend: Any) -> dict[str, Any]:
        """轻量只读连接检查：取首页清单作为探测；不落地、不写远端。

        仅在显式触发时调用，装配阶段不发起请求。未配置后端 / 授权拒绝 / 远端失败
        均向上抛 ``CloudError``；成功返回后端标识与可达标记。
        """
        adapter = self._adapter(backend)
        page = adapter.list_dir("")
        return {"backend": adapter.backend, "reachable": True, "objects": len(page.items)}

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
