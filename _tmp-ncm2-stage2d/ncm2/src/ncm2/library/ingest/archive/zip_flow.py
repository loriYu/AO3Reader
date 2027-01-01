"""ZIP 导入解压编排（S3-R1 B-4）。

把 B-1 7-Zip 适配器、B-2 密码库、B-3 嵌套递归编排接成一条可操作链路：

- 密码由上层（UI）经可注入的 :data:`PasswordProbe` 提供：可以手动输入口令，也可以
  从密码库勾选若干条目；本协调器不持有 UI、不自行弹出对话框。
- 选定候选口令按用户勾选顺序取明文；未勾选则 fail-closed，**不自动遍历整个密码库**。
- 递归展开、上层成功密码继承、每层可不同密码、深度上限与失败分类由 B-3 编排器负责；
  本模块只做口令归集、解压编排结果归集与受控保存询问。
- 口令仅在内存中传递：不进入返回的可读文本、repr、任务结果或审计事件；保存口令
  必须由 :data:`SaveProbe` 返回 True（即用户在确认动作里点头），协调器不代替确认。
- 只读输入归档；解压失败 / 不完整 / 超限都不删除原始压缩包（由 B-3 与一层解压保证）。

本模块为服务层装配接缝：不连正式数据库、云端或真实凭据；真实 7z 与 GUI 交互留
Windows 实机阶段验证。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from .nested import NESTED_OK, NestedExtractResult, NestedExtractor
from .sevenzip import SevenZipAdapter


@dataclass(frozen=True)
class PasswordChoice:
    """用户在密码处理环节的选择。

    - ``manual_password``：手动输入的口令（可为空，表示未手动输入）；
    - ``chosen_ids``：从密码库勾选的条目 id，顺序即尝试顺序。
    """

    manual_password: Optional[str] = None
    chosen_ids: tuple[str, ...] = field(default_factory=tuple)


#: 密码提供回调：给定归档名、当前层级、是否存在可继承口令，返回用户选择。
#: 隔离测试可注入脚本化回调；UI 层实现为弹出密码对话框。
PasswordProbe = Callable[[str, int, bool], PasswordChoice]

#: 保存询问回调：给定解压成功口令，返回用户是否同意保存；缺省不保存。
SaveProbe = Callable[[str], bool]


@dataclass(frozen=True)
class ZipUnpackResult:
    """ZIP 解压归集结果（脱敏，不含口令明文文本）。"""

    #: 整体状态（B-3 状态常量之一）。
    status: str
    novels: tuple[Path, ...] = field(default_factory=tuple)
    others: tuple[Path, ...] = field(default_factory=tuple)
    skipped: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    reason: str = ""
    #: 最后一层成功口令，仅内存回传；不进 repr / 日志 / 落库。
    used_password: Optional[str] = field(default=None, repr=False)
    #: 成功口令是否已经受控保存进密码库。
    saved_password: bool = False


class ZipImportFlow:
    """导入链路 ZIP 解压编排器（依赖均可注入，便于隔离测试）。"""

    def __init__(
        self,
        adapter: SevenZipAdapter | None = None,
        password_service: Any = None,
        extractor: NestedExtractor | None = None,
        probe: PasswordProbe | None = None,
        save_probe: SaveProbe | None = None,
    ) -> None:
        self._adapter = adapter if adapter is not None else SevenZipAdapter()
        self._vault = password_service
        self._extractor = extractor or NestedExtractor(adapter=self._adapter)
        self._probe = probe
        self._save_probe = save_probe

    # ------------------------------------------------------------ 解压编排

    def unpack(
        self,
        archive: Path | str,
        dest_root: Path | str,
        inherited: Optional[str] = None,
    ) -> ZipUnpackResult:
        """解压 ``archive`` 到 ``dest_root``，返回脱敏归集结果。

        - ``inherited``：来自更上一层的成功口令（B-3 递归继承）；
        - 手动口令优先，其次用户勾选的密码库条目；未勾选不取全库。
        """
        archive_path = Path(archive)
        chosen_ids: tuple[str, ...] = ()
        manual: Optional[str] = None

        if self._probe is not None:
            choice = self._probe(archive_path.name, 0, inherited is not None)
            manual = choice.manual_password or None
            chosen_ids = tuple(choice.chosen_ids or ())

        chosen_plain = self._chosen_plain_passwords(chosen_ids)

        passwords: list[str] = []
        if manual:
            passwords.append(manual)
        passwords.extend(chosen_plain)

        result = self._extractor.extract(
            archive_path, Path(dest_root),
            chosen_passwords=passwords, inherited=inherited,
        )

        saved = self._maybe_save(result)
        return ZipUnpackResult(
            status=result.status,
            novels=tuple(result.novels),
            others=tuple(result.others),
            skipped=tuple(result.skipped),
            reason=result.reason,
            used_password=result.used_password,
            saved_password=saved,
        )

    # ------------------------------------------------------------ 内部

    def _chosen_plain_passwords(self, chosen_ids: Sequence[str]) -> list[str]:
        """按勾选 id 顺序取密码库明文；无库 / 未勾选 / 取用失败一律降级为空列表。"""
        if self._vault is None or not chosen_ids:
            return []
        try:
            return list(self._vault.candidate_passwords(chosen_ids))
        except Exception:  # noqa: BLE001 - 取用失败不中断批次，不把异常文本带成口令
            return []

    def _maybe_save(self, result: NestedExtractResult) -> bool:
        """经用户确认后受控保存成功口令；任一环节不满足即不保存。"""
        if result.status != NESTED_OK or not result.used_password:
            return False
        if self._vault is None or self._save_probe is None:
            return False
        try:
            if not self._save_probe(result.used_password):
                return False
            self._vault.save_success_password(result.used_password, source="导入解压成功")
            return True
        except Exception:  # noqa: BLE001 - 保存失败不回滚已解压产物，不冒充已保存
            return False
