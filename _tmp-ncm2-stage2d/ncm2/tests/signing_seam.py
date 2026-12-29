"""测试专用签名装配支持（**非生产 API**）。

本模块只被 ``tests/`` 下的用例引用，**严禁**被 ``src/`` 生产代码 import：

- :class:`TestPersistentSigningStore`：固定材料的假持久 Store，仅用于复刻"经持久
  Store 取得材料"的夹具形态。生产信任只由受控平台工厂路径建立；本类不提供任何
  可被生产代码读取的"可信来源"自报属性，生产入口即使注入本类也必须被拒绝。
- :func:`build_production_context`：经**真实受控工厂**（显式启用文件兜底）装配一份
  可信上下文，供需要生产形态装配的下游服务测试复用；材料确实来自工厂路径，而非
  对测试对象开后门。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ncm2.config import Ncm2Paths
from ncm2.context import AppContext
from ncm2.security.signing import SigningMaterial, SigningSecretStore


class TestPersistentSigningStore(SigningSecretStore):
    """测试夹具用固定材料 Store（**非生产 API**，不可在 src 中实例化取得生产信任）。

    不声明任何来源标记属性；生产门禁依据受控装配路径与内部可信标记判定，子类
    覆写任何属性都无法借此伪装持久来源。
    """

    __test__ = False

    def __init__(self, material: SigningMaterial) -> None:
        if not isinstance(material, SigningMaterial):
            raise TypeError("TestPersistentSigningStore 只接受 SigningMaterial")
        self._material = material

    def load(self) -> SigningMaterial:
        return self._material


def build_production_context(
    paths: Ncm2Paths, fallback_dir: Path | str,
) -> AppContext:
    """经真实受控平台工厂（显式文件兜底）装配一份可信上下文。

    与生产 ``Ncm2Application`` 同一装配路径：``attach_production_signing_store``，
    工厂产物解封后内部可信标记置位；下游服务测试无需再手缝固定材料。
    """
    ctx = AppContext(paths=paths)
    ctx.attach_production_signing_store(
        fallback_enabled=True, fallback_dir=Path(fallback_dir),
    )
    return ctx


__all__: list[str] = [
    "TestPersistentSigningStore",
    "build_production_context",
]
