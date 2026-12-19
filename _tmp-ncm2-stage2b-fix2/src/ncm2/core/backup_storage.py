"""BackupStorage：软件数据备份专用入口（本批接口占位）。

口径（r5b 01·规则 6 / 01·基础设施边界）：
- sysbackup 类软件数据备份（DB / 规则 / 配置，不含正文）走专用 BackupStorage 入口，
  不混入业务正文读写路径；
- 本批只建立接口与隔离测试，不提前扩展为完整的软件备份与恢复业务；
- 备份对象范围、原子写入、完整性校验、失败处理与恢复要求随 08 / 09 专题细化。
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class BackupStorage(Protocol):
    """软件数据备份入口契约。"""

    def backup(self, ref: str, payload: dict[str, Any]) -> dict[str, Any]:
        """备份指定对象，返回备份记录（占位，完整实现归后续专题）。"""
        ...

    def restore(self, record: dict[str, Any]) -> bytes:
        """按备份记录恢复，返回备份字节（占位）。"""
        ...


class BackupStoragePlaceholder:
    """本批占位实现：显式标注完整备份恢复业务未开放。"""

    def backup(self, ref: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError("BackupStorage 完整备份业务归后续专题，本批仅占位")

    def restore(self, record: dict[str, Any]) -> bytes:
        raise NotImplementedError("BackupStorage 完整恢复业务归后续专题，本批仅占位")
