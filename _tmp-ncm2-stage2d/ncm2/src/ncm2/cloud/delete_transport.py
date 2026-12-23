"""E3 删除传输抽象（隔离可替换；本轮不接真实 HTTP 传输）。

- 删除是远端写通道，与 E1 只读 ``CloudTransport`` 分离；本抽象不向 E1 只读适配器
  补任何写方法；
- 传输层不做授权 / 确认判定，授权、二次确认、审计在删除编排服务层完成；传输记录
  可被测试核验调用方法、目标键与身份摘要；
- 删除请求成功回执不等于删除结果已核实：编排层须按 ``head_object`` 远端现状复核，
  回执不确定 / 复核失败 / 身份不确定一律进入待核验，不自动重复删除。

本轮全部由注入的内存 mock 传输实现；真实 Cloudreve / S3 删除协议归后续批次。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Protocol

from . import base

# 删除回执确定性档位（传输层原始描述，未做编排层判定）。
DELETE_OUTCOME_DELETED = "deleted"        # 传输回执：对象已被删除
DELETE_OUTCOME_MISSING = "missing"        # 传输回执：对象本就不存在
DELETE_OUTCOME_REJECTED = "rejected"      # 传输回执：拒绝 / 无权删除
DELETE_OUTCOME_TIMEOUT = "timeout"        # 传输回执：超时，结果未知
DELETE_OUTCOME_UNCERTAIN = "uncertain"    # 传输回执：结果不确定（中断 / 部分失败）


@dataclass(frozen=True)
class DeleteResult:
    """单次删除回执（传输层原始描述，未做远端现状复核）。

    ``ok`` 仅表示传输调用返回了成功类回执；``outcome`` 标明回执确定性。即便
    ``ok=True``，编排层仍须 ``head_object`` 复核对象确实不存在，不得凭回执标成功。
    """

    ok: bool
    status: int
    outcome: str = DELETE_OUTCOME_UNCERTAIN
    remote_size: Optional[int] = None
    etag: str = ""
    fingerprint: str = ""
    fingerprint_algorithm: str = ""
    raw: Mapping[str, Any] = field(default_factory=dict)


class DeleteTransport(Protocol):
    """远端删除 / 现状复核传输抽象（具体实现：内存 mock；真实 HTTP 归后续批次）。

    实现方需保证：
    - ``delete_object`` 只负责按目标键发起删除并回传回执，不自行放宽授权；
    - ``head_object`` 返回目标当前远端对象；不存在时返回 ``None``，不得以读取
      失败 / 异常冒充"对象不存在"；
    - 不持有 / 回显真实凭据明文。
    """

    def delete_object(
        self,
        backend: base.CloudBackend,
        key: str,
        *,
        fingerprint: str,
        size: Optional[int],
        etag: str = "",
    ) -> DeleteResult:
        """删除远端对象；超时 / 结果不确定由实现层抛对应 CloudError 或回不确定回执。"""
        ...

    def head_object(self, backend: base.CloudBackend, key: str) -> Optional[base.RemoteObject]:
        """查询远端对象当前元数据；不存在返回 ``None``。"""
        ...
