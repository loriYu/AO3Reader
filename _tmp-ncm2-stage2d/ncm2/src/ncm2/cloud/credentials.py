"""云端只读凭据解析端口（E1 R2）。

职责边界：

- 云端配置只持有凭据**引用名**（``credential_ref``），不存明文凭据；读取远端时由受控
  解析器按引用名从凭据保管处取用短生命周期明文，明文不落配置 / 日志 / 异常 / 数据库。
- 解析器是注入接缝：生产形态包装既有 ``VaultService``；隔离测试使用脚本化解析器。
  解析失败 / Vault 锁定 / 条目缺失 / 终态 / 解密失败一律 fail-closed，不自动回退到
  明文配置、默认凭据或历史遗留凭据。

本模块不连接真实云盘、不读取真实凭据；隔离测试只使用专门生成的假引用。
"""

from __future__ import annotations

from typing import Any, Optional, Protocol

from . import errors


class CredentialResolver(Protocol):
    """按凭据引用名取用短生命周期明文的受控端口。"""

    def read(self, credential_ref: str) -> str: ...


class VaultCredentialResolver:
    """生产形态：包装既有 ``VaultService``，按 ``credential_ref`` 取用凭据。

    Parameters
    ----------
    vault:
        已装配的 ``VaultService``；取用前仍须处于解锁会话。服务层不缓存解密明文。
    """

    def __init__(self, vault: Any) -> None:
        if vault is None:
            raise errors.CloudAccessDeniedError(
                "生产形态缺少凭据保管服务，拒绝取用云端凭据",
                kind="vault_unavailable",
            )
        self._vault = vault

    def read(self, credential_ref: str) -> str:
        if not credential_ref:
            raise errors.CloudAccessDeniedError(
                "凭据引用为空，拒绝取用云端凭据",
                kind="credential_ref_empty",
            )
        try:
            return self._vault.read_secret(credential_ref)
        except Exception as exc:  # noqa: BLE001 - Vault 各异常统一 fail-closed
            # 异常消息只保留分类，不带回解密明文；引用名可留作排障。
            raise errors.CloudAccessDeniedError(
                f"凭据取用失败（引用 {credential_ref}），拒绝云端只读",
                kind="credential_unavailable",
            ) from exc


class ScriptedCredentialResolver:
    """隔离测试用脚本化解析器：按引用名返回预置明文，不接触任何持久化保管处。"""

    def __init__(self, secrets: Optional[dict[str, str]] = None) -> None:
        self._secrets = dict(secrets or {})

    def read(self, credential_ref: str) -> str:
        if not credential_ref:
            raise errors.CloudAccessDeniedError(
                "凭据引用为空", kind="credential_ref_empty"
            )
        if credential_ref not in self._secrets:
            raise errors.CloudAccessDeniedError(
                f"隔离凭据引用不存在（{credential_ref}）",
                kind="credential_unavailable",
            )
        return self._secrets[credential_ref]
