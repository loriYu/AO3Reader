"""E1 云端只读适配层与对账引擎。

子模块：
- :mod:`ncm2.cloud.errors`：远端错误分类（不存在 / 无权 / 失败 / 超时 / 限流 / 分页 /
  元数据不全 / 哈希不可用 / 身份不确定）；
- :mod:`ncm2.cloud.base`：统一配置、远端对象模型、分页结果、传输抽象与路径规范化；
- :mod:`ncm2.cloud.cloudreve`：Cloudreve v4 只读适配器；
- :mod:`ncm2.cloud.s3`：S3 兼容只读适配器；
- :mod:`ncm2.cloud.reconcile`：本地清单与远端对象的只读对账引擎。

边界：本层只做远端只读描述与对账结果生成；不连真实云盘、不提供写入口、不持有
凭据明文；上传 / 删除 / 覆盖 / 移动 / 复制等写动作不在本层实现。
"""

from .base import (
    Capabilities,
    CloudBackend,
    CloudConfig,
    CloudTransport,
    Page,
    RemoteObject,
    TransportResponse,
    is_sha256_hex,
    join_prefix,
    normalize_object_key,
    object_name,
    require_not_paused,
)
from .authorizer import (
    CloudReadAuthorizer,
    IsolatedTestAuthorizer,
    PolicyCloudReadAuthorizer,
)
from .errors import (
    CloudAccessDeniedError,
    CloudError,
    CloudHashUnavailableError,
    CloudIdentityUncertainError,
    CloudMetadataIncompleteError,
    CloudNotFoundError,
    CloudPaginationError,
    CloudRateLimitedError,
    CloudRequestFailedError,
    CloudTimeoutError,
    classify_http_status,
    classify_transport_error,
)
from .read_service import CloudReadService

__all__ = [
    "Capabilities",
    "CloudBackend",
    "CloudConfig",
    "CloudTransport",
    "Page",
    "RemoteObject",
    "TransportResponse",
    "is_sha256_hex",
    "join_prefix",
    "normalize_object_key",
    "object_name",
    "require_not_paused",
    "CloudAccessDeniedError",
    "CloudError",
    "CloudHashUnavailableError",
    "CloudIdentityUncertainError",
    "CloudMetadataIncompleteError",
    "CloudNotFoundError",
    "CloudPaginationError",
    "CloudRateLimitedError",
    "CloudRequestFailedError",
    "CloudTimeoutError",
    "classify_http_status",
    "classify_transport_error",
    "CloudReadAuthorizer",
    "IsolatedTestAuthorizer",
    "PolicyCloudReadAuthorizer",
    "CloudReadService",
]
