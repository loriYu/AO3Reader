"""云端适配层错误分类（E1 只读对账）。

错误分层回答"远端为什么不可比"，对账引擎据此区分"远端确实缺失"与"本次读不到"。

关键纪律（不得违反）：

- ``CloudNotFoundError`` 只在**明确**远端对象不存在时抛出（HTTP 404 / 接口明确返回
  键不存在）；网络失败、超时、权限失败、限流、畸形响应、元数据不全**一律不得**归为
  "远端不存在"，避免把"读不到"误判成"远端缺失"。
- 错误消息只带对象键 / 状态码 / 分类说明，**不携带**访问令牌、签名串、Cookie 等
  凭据；凭据引用由配置层以名称持有，不落错误文本。
- 本层只做只读远端描述；上传 / 删除 / 覆盖 / 移动 / 复制等写动作不在本层出现，
  对应失败也不应由本层错误表达。
"""

from __future__ import annotations

from typing import Any, Optional


class CloudError(RuntimeError):
    """云端适配层异常基类。

    Parameters
    ----------
    message:
        可安全进入日志 / 对账报告的分类说明（不含凭据）。
    kind:
        错误分类标签，供对账与测试归类，不依赖异常子类字符串匹配。
    status:
        远端返回的 HTTP 状态码（不可得时为 ``None``）。
    """

    kind: str = "cloud_error"

    def __init__(self, message: str, *, kind: Optional[str] = None,
                 status: Optional[int] = None) -> None:
        super().__init__(message)
        self.message = message
        if kind is not None:
            self.kind = kind
        self.status = status


class CloudNotFoundError(CloudError):
    """远端对象明确不存在（仅 404 / 明确空键可归此档）。"""

    kind = "not_found"


class CloudAccessDeniedError(CloudError):
    """无权访问（401 / 403）：身份或权限不足，与"对象不存在"严格区分。"""

    kind = "access_denied"


class CloudRequestFailedError(CloudError):
    """请求失败：网络层错误、5xx、响应解析失败等非明确缺失类失败。"""

    kind = "request_failed"


class CloudTimeoutError(CloudRequestFailedError):
    """请求超时：远端未在约定时限内响应，不得归为对象缺失。"""

    kind = "timeout"


class CloudRateLimitedError(CloudRequestFailedError):
    """远端限流（429 或同类退避信号）：本次未取到清单，不代表远端为空。"""

    kind = "rate_limited"


class CloudPaginationError(CloudError):
    """分页游标 / 续页异常：游标缺失、截断标志与续页矛盾等。"""

    kind = "pagination"


class CloudMetadataIncompleteError(CloudError):
    """元数据不完整：缺大小 / 修改时间 / 路径等判定所需字段，无法成可比身份。"""

    kind = "metadata_incomplete"


class CloudHashUnavailableError(CloudError):
    """哈希不可用：远端未提供可用指纹，或指纹仅为 ETag（非 SHA-256）。"""

    kind = "hash_unavailable"


class CloudIdentityUncertainError(CloudError):
    """对象身份不确定：同名多对象 / 路径冲突 / 无法唯一对齐到本地身份。"""

    kind = "identity_uncertain"


def classify_transport_error(exc: BaseException) -> CloudError:
    """把传输层抛出的网络异常归类为 :class:`CloudError`。

    纪律：网络失败 / 超时只归为请求失败或超时，**不得**归为远端不存在；已是
    :class:`CloudError` 的异常原样返回，不二次包装。
    """
    if isinstance(exc, CloudError):
        return exc
    if isinstance(exc, TimeoutError):
        return CloudTimeoutError("远端请求超时", kind="timeout")
    name = type(exc).__name__.lower()
    if "timeout" in name:
        return CloudTimeoutError("远端请求超时", kind="timeout")
    return CloudRequestFailedError(
        f"远端请求失败: {type(exc).__name__}", kind="request_failed",
    )


def classify_http_status(status: int, *, body: Any = None) -> CloudError:
    """按 HTTP 状态码映射到对应云端错误（只读分类，不发送请求）。

    - 404 → :class:`CloudNotFoundError`；
    - 401 / 403 → :class:`CloudAccessDeniedError`；
    - 429 → :class:`CloudRateLimitedError`；
    - 5xx 及其余非 2xx → :class:`CloudRequestFailedError`。

    ``body`` 仅用于状态码占位，不进入错误消息（避免把可能含签名的响应体落日志）。
    """
    if status == 404:
        return CloudNotFoundError("远端对象不存在", status=status)
    if status in (401, 403):
        return CloudAccessDeniedError("无权访问远端对象", status=status)
    if status == 429:
        return CloudRateLimitedError("远端请求限流", status=status)
    if 500 <= status < 600:
        return CloudRequestFailedError("远端服务错误", status=status)
    return CloudRequestFailedError(f"远端返回非成功状态码: {status}", status=status)
