"""云端适配层：E1 只读适配 / 对账，E2 隔离上传编排，E3 隔离删除编排。

子模块：
- :mod:`ncm2.cloud.errors`：远端错误分类（不存在 / 无权 / 失败 / 超时 / 限流 / 分页 /
  元数据不全 / 哈希不可用 / 身份不确定）；
- :mod:`ncm2.cloud.base`：统一配置、远端对象模型、分页结果、传输抽象与路径规范化；
- :mod:`ncm2.cloud.cloudreve`：Cloudreve v4 只读适配器；
- :mod:`ncm2.cloud.s3`：S3 兼容只读适配器；
- :mod:`ncm2.cloud.reconcile`：本地清单与远端对象的只读对账引擎；
- :mod:`ncm2.cloud.upload_model`：E2 上传任务模型 / 状态机 / 补缺候选分类；
- :mod:`ncm2.cloud.upload_transport`：E2 上传传输抽象（隔离 mock；真实 HTTP 归后续）；
- :mod:`ncm2.cloud.upload_service`：E2 上传 / 补缺编排（复用既有授权 / 审计机制）；
- :mod:`ncm2.cloud.delete_model`：E3 删除任务模型 / 状态机 / 远端身份快照；
- :mod:`ncm2.cloud.delete_transport`：E3 删除传输抽象（隔离 mock；真实 HTTP 归后续）；
- :mod:`ncm2.cloud.delete_service`：E3 高风险删除编排（复用既有授权 / 确认 / 审计机制）。

边界：上传 / 删除编排全部经注入内存 mock 传输，不连真实云盘、不持凭据明文、不开放
真实云端写入口；覆盖 / 移动 / 复制 / 迁移等动作不在本层实现。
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
from .config_source import LocalJsonCloudConfigSource, default_config
from .credentials import (
    CredentialResolver,
    ScriptedCredentialResolver,
    VaultCredentialResolver,
)
from .http_transport import HttpReadOnlyTransport
from .upload_model import (
    LocalSnapshot,
    UploadCandidate,
    UploadPlan,
    UploadStage,
    VerifyState,
    classify_for_upload,
)
from .upload_transport import UploadResult, UploadTransport, iter_chunks
from .upload_service import LocalSourceReader, UploadService, UploadTaskView
from .local_reader import GuardedLocalSourceReader
from .upload_handler import build_upload_handler, TASK_TYPE_CLOUD_UPLOAD
from .delete_model import (
    DeleteCandidate,
    DeletePlan,
    DeleteStage,
    ExcludedDeleteCandidate,
    RemoteTargetSnapshot,
    classify_for_delete,
)
from .delete_transport import DeleteResult, DeleteTransport
from .delete_service import DeleteService, DeleteTaskView
from .delete_handler import build_delete_handler, TASK_TYPE_CLOUD_DELETE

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
    "LocalJsonCloudConfigSource",
    "default_config",
    "CredentialResolver",
    "ScriptedCredentialResolver",
    "VaultCredentialResolver",
    "HttpReadOnlyTransport",
    "LocalSnapshot",
    "UploadCandidate",
    "UploadPlan",
    "UploadStage",
    "VerifyState",
    "classify_for_upload",
    "UploadResult",
    "UploadTransport",
    "iter_chunks",
    "LocalSourceReader",
    "UploadService",
    "UploadTaskView",
    "GuardedLocalSourceReader",
    "build_upload_handler",
    "TASK_TYPE_CLOUD_UPLOAD",
    "DeleteCandidate",
    "DeletePlan",
    "DeleteStage",
    "ExcludedDeleteCandidate",
    "classify_for_delete",
    "RemoteTargetSnapshot",
    "DeleteResult",
    "DeleteTransport",
    "DeleteService",
    "DeleteTaskView",
    "build_delete_handler",
    "TASK_TYPE_CLOUD_DELETE",
]
