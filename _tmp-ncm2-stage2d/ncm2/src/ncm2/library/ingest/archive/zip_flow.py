"""ZIP 导入解压编排（S3-R1 B-4）。

把 B-1 7-Zip 适配器、B-2 密码库、B-3 嵌套递归编排接成一条可操作链路：

- 密码由上层（UI）经可注入的 :data:`PasswordProbe` 在**每个需要口令的层**提供：
  可以手动输入口令，也可以从密码库勾选若干条目；本协调器不持有 UI、不自行弹出对话框。
- 单层解压先尝试上层继承口令 / 既有候选；判定为口令不正确后，才就**当前层**再次询问
  用户手动输入或勾选库内候选；不把上一层口令强当作所有层的唯一口令。
- 选定候选口令按用户勾选顺序取明文；未勾选则 fail-closed，**不自动遍历整个密码库**。
- 递归展开、深度上限、失败分类聚合由 B-3 编排器负责；本模块只做逐层口令归集、解压重试
  与结果脱敏归集。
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

from .limits import DEFAULT_LIMITS, ExtractLimits
from .nested import (
    LayerAttempt,
    NESTED_CORRUPT,
    NESTED_OK,
    NESTED_TRUNCATED,
    NESTED_WRONG_PASSWORD,
    NestedExtractResult,
    NestedExtractor,
)
from .sevenzip import SevenZipAdapter, archive_is_encrypted
from .zip_extractor import ArchiveError, extract_zip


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

#: 保存询问回调：给定本次成功使用的各层口令（按层级顺序、已去重），返回用户是否同意保存；
#: 缺省不保存。回调只拿到内存中的口令序列，口令不进入任何对外文本。
SaveProbe = Callable[[Sequence[str]], bool]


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
    #: 本次各层实际成功使用的口令（按层级顺序、已去重），仅内存回传；不进 repr / 日志 / 落库。
    used_passwords: tuple[str, ...] = field(default_factory=tuple, repr=False)
    #: 成功口令是否已经受控保存进密码库。
    saved_password: bool = False
    #: 保存环节的可读说明（脱敏，不含口令明文）；未涉及保存时为空。
    save_note: str = ""


class ZipImportFlow:
    """导入链路 ZIP 解压编排器（依赖均可注入，便于隔离测试）。"""

    def __init__(
        self,
        adapter: SevenZipAdapter | None = None,
        password_service: Any = None,
        extractor: NestedExtractor | None = None,
        probe: PasswordProbe | None = None,
        save_probe: SaveProbe | None = None,
        limits: ExtractLimits | None = None,
    ) -> None:
        self._adapter = adapter if adapter is not None else SevenZipAdapter()
        self._vault = password_service
        self._limits = limits or DEFAULT_LIMITS
        self._probe = probe
        self._save_probe = save_probe
        # 默认编排器接入本协调器的逐层口令回调；外部注入 extractor 时由其自带回调接管。
        self._extractor = extractor or NestedExtractor(
            adapter=self._adapter, layer_extractor=self._layer_callback,
        )

    # ------------------------------------------------------------ 解压编排

    def unpack(
        self,
        archive: Path | str,
        dest_root: Path | str,
        inherited: Optional[str] = None,
    ) -> ZipUnpackResult:
        """解压 ``archive`` 到 ``dest_root``，返回脱敏归集结果。

        - ``inherited``：来自更上一层的成功口令（B-3 递归继承）；
        - 各层口令由层回调在需要时经 probe 归集；本入口不再预先统一询问。
        """
        archive_path = Path(archive)
        result = self._extractor.extract(
            archive_path, Path(dest_root), chosen_passwords=(), inherited=inherited,
        )

        saved, save_note = self._maybe_save(result)
        return ZipUnpackResult(
            status=result.status,
            novels=tuple(result.novels),
            others=tuple(result.others),
            skipped=tuple(result.skipped),
            reason=result.reason,
            used_password=result.used_password,
            used_passwords=tuple(self._collect_layer_passwords(result)),
            saved_password=saved,
            save_note=save_note,
        )

    # ------------------------------------------------------------ 逐层口令回调

    def _layer_callback(
        self,
        archive: Path,
        dest: Path,
        level: int,
        inherited: Optional[str],
        candidates: list[str],
    ) -> LayerAttempt:
        """单层解压：先用继承 / 既有候选尝试；口令失败后就本层再次询问用户。"""
        attempt = self._unpack_one(archive, dest, candidates)
        # 仅口令不确定类失败值得再问本层；缺工具 / 损坏 / 超限 / 超时重试无意义。
        if not attempt.ok and attempt.status == NESTED_WRONG_PASSWORD and self._probe is not None:
            choice = self._probe(archive.name, level, inherited is not None)
            extra = self._choice_plain(choice)
            if extra:
                merged = self._merge_unique(candidates, extra)
                attempt = self._unpack_one(archive, dest, merged)
        return attempt

    # ------------------------------------------------------------ 内部

    def _unpack_one(self, archive: Path, dest: Path, candidates: list[str]) -> LayerAttempt:
        """单层解压：加密走 B-1 适配器；非加密走既有安全 stdlib 解压。"""
        if archive_is_encrypted(archive):
            res = self._adapter.extract_with_candidates(archive, dest, candidates)
            return LayerAttempt(
                ok=res.ok, status=res.status, reason=res.reason,
                used_password=res.used_password,
            )
        try:
            archived = extract_zip(archive, dest, self._limits)
        except ArchiveError as exc:
            return LayerAttempt(ok=False, status=NESTED_CORRUPT, reason=str(exc))
        if archived.truncated:
            return LayerAttempt(ok=False, status=NESTED_TRUNCATED, reason=archived.truncate_reason)
        return LayerAttempt(ok=True, status=NESTED_OK)

    def _choice_plain(self, choice: PasswordChoice) -> list[str]:
        """归集一次用户选择：手动口令优先，其次勾选库内条目明文，保序去重。"""
        merged: list[str] = []
        if choice.manual_password:
            merged.append(choice.manual_password)
        merged.extend(self._chosen_plain_passwords(choice.chosen_ids))
        return self._merge_unique([], merged)

    def _chosen_plain_passwords(self, chosen_ids: Sequence[str]) -> list[str]:
        """按勾选 id 顺序取密码库明文；无库 / 未勾选 / 取用失败一律降级为空列表。"""
        if self._vault is None or not chosen_ids:
            return []
        try:
            return list(self._vault.candidate_passwords(chosen_ids))
        except Exception:  # noqa: BLE001 - 取用失败不中断批次，不把异常文本带成口令
            return []

    @staticmethod
    def _merge_unique(*groups: Sequence[str] | None) -> list[str]:
        """合并多组口令：保序、去重；原样保留（不 strip 首尾空格）。"""
        merged: list[str] = []
        seen: set[str] = set()
        for group in groups:
            if not group:
                continue
            for value in group:
                if value is None:
                    continue
                if value in seen:
                    continue
                seen.add(value)
                merged.append(value)
        return merged

    @staticmethod
    def _collect_layer_passwords(result: NestedExtractResult) -> list[str]:
        """按层级顺序归集各层实际成功使用的口令，保序去重、过滤空值；原样保留不 strip。"""
        passwords: list[str] = []
        for report in result.levels:
            if report.used_password:
                passwords.append(report.used_password)
        return ZipImportFlow._merge_unique([], passwords)

    def _maybe_save(self, result: NestedExtractResult) -> tuple[bool, str]:
        """经用户确认后受控保存本次各层成功口令；返回 (是否已保存, 脱敏可读说明)。

        任一环节不满足即不冒充已保存；说明文本只含状态与通用原因，不含口令明文。
        """
        passwords = self._collect_layer_passwords(result)
        if result.status != NESTED_OK or not passwords:
            return False, ""
        if self._vault is None or self._save_probe is None:
            return False, "密码库未装配，本次解压口令未保存"
        # Vault 未解锁：不再弹出保存确认（避免误以为可以保存），直接给出不可用说明；
        # 手动口令解压路径不经过密码库，不受此锁定影响。
        if not self._vault.is_unlocked:
            return False, "密码库未解锁，本次解压口令未保存（不影响本次解压结果）"
        try:
            # 一次性把各层口令交用户确认；拒绝则一个都不落库。
            if not self._save_probe(passwords):
                return False, "用户选择不保存解压口令"
            # 整批在单个事务内去重保存；任一失败整体回滚，不留部分写入。
            self._vault.save_success_passwords(passwords, source="导入解压成功")
            return True, "解压口令已保存到密码库"
        except Exception:  # noqa: BLE001 - 保存失败不回滚已解压产物，不冒充已保存
            return False, "解压口令保存失败：密码库暂不可用或写入失败，未确认已保存"
