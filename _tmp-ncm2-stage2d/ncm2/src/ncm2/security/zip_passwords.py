"""ZIP 解压密码库服务（S3-R1 B-2，隔离库）。

职责边界：

- 密码经 Vault 会话密钥加密后落 ``zip_password_entries`` 表；明文不落库、不在行内缓存。
- 与云盘凭据表隔离：不复用后端 / 账户 / 用途语义，是独立的解压口令集合。
- 顺序由用户在导入链路勾选 / 调整：服务层按传入的 id 顺序取用；不代表后台自动遍历
  整个密码库。
- 未解锁 Vault 一律 fail-closed，不降级到明文配置或默认口令。

本服务为服务层：不弹 UI、不接解压进程；保存询问、勾选入口、实机解压属 B-3/B-4。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Optional, Sequence

from ..library.orm import ZipPasswordEntryRow
from .vault import VaultLockedError, VaultService


@dataclass(frozen=True)
class ZipPasswordView:
    """密码条目只读视图（对外返回；不含明文口令）。"""

    entry_id: str
    note: str
    source: str
    enabled: bool
    sort_order: int
    try_count: int
    success_count: int


def _view(row: ZipPasswordEntryRow) -> ZipPasswordView:
    return ZipPasswordView(
        entry_id=row.entry_id,
        note=row.note,
        source=row.source,
        enabled=bool(row.enabled),
        sort_order=row.sort_order,
        try_count=row.try_count or 0,
        success_count=row.success_count or 0,
    )


class ZipPasswordService:
    """受控 ZIP 密码库：加密存取、列表、排序、启停、删除、按序取用。"""

    def __init__(self, db: Any, vault: VaultService) -> None:
        self._db = db
        self._vault = vault

    @property
    def is_unlocked(self) -> bool:
        """当前 Vault 会话是否已解锁（只读接缝；不解密、不返回口令）。"""
        return self._vault.unlocked

    # ------------------------------------------------------------ 会话状态

    def _require_unlocked(self) -> None:
        if not self._vault.unlocked:
            raise VaultLockedError("Vault 未解锁，拒绝读取 / 保存 ZIP 密码")

    # ------------------------------------------------------------ 查询

    def list_entries(self, *, include_disabled: bool = True) -> list[ZipPasswordView]:
        """列出全部条目（默认含停用），按 ``(sort_order, entry_id)`` 次序。

        视图不含明文；需要明文取用走 :meth:`candidate_passwords`。
        """
        self._require_unlocked()
        with self._db.session() as s:
            rows = s.query(ZipPasswordEntryRow).order_by(
                ZipPasswordEntryRow.sort_order, ZipPasswordEntryRow.entry_id,
            ).all()
            if not include_disabled:
                rows = [r for r in rows if r.enabled]
            return [_view(row) for row in rows]

    def _find_row_by_plain(
        self, s, password: str, exclude_id: Optional[str] = None,
    ) -> Optional[ZipPasswordEntryRow]:
        """逐条解密比对明文；密文随机加盐不能直接比对。解密失败跳过该条。"""
        for row in s.query(ZipPasswordEntryRow).all():
            if exclude_id is not None and row.entry_id == exclude_id:
                continue
            try:
                plain = self._vault.decrypt_secret(row.encrypted_payload)
            except VaultLockedError:
                raise
            except Exception:
                continue
            if plain == password:
                return row
        return None

    # ------------------------------------------------------------ 写入

    @staticmethod
    def _merge_text(old: str, new: str) -> str:
        parts: list[str] = []
        for value in (old or "", new or ""):
            for piece in value.replace("；", ";").split(";"):
                piece = piece.strip()
                if piece and piece not in parts:
                    parts.append(piece)
        return "；".join(parts)[:255]

    def add(self, password: str, note: str = "", source: str = "") -> str:
        """新增一条；明文已存在则合并备注 / 来源并返回既有 id，不重复建行。

        返回条目 id。空口令拒绝。
        """
        self._require_unlocked()
        password = (password or "").strip()
        if not password:
            raise ValueError("密码不能为空")
        note = (note or "").strip()[:255]
        source = (source or "").strip()[:255]

        with self._db.session() as s:
            existing = self._find_row_by_plain(s, password)
            if existing is not None:
                existing.note = self._merge_text(existing.note, note)
                existing.source = self._merge_text(existing.source, source)
                existing.enabled = True
                return existing.entry_id

            encrypted = self._vault.encrypt_secret(password)
            order = s.query(ZipPasswordEntryRow).count() * 10
            row = ZipPasswordEntryRow(
                entry_id=uuid.uuid4().hex,
                encrypted_payload=encrypted,
                note=note,
                source=source,
                enabled=True,
                sort_order=order,
            )
            s.add(row)
            s.flush()
            return row.entry_id

    def save_success_password(self, password: str, source: str = "") -> bool:
        """解压成功后由用户确认保存；已存在返回 False，新增成功返回 True。

        本方法只做受控保存，不代替用户的"是否保存"确认动作（询问属 B-4）。
        """
        self._require_unlocked()
        password = (password or "").strip()
        if not password:
            return False
        with self._db.session() as s:
            if self._find_row_by_plain(s, password) is not None:
                return False
        self.add(password, note="解压成功后保存", source=source)
        return True

    def save_success_passwords(
        self, passwords: Sequence[str], source: str = "",
    ) -> dict[str, int]:
        """把本次各层成功口令作为一个批次在同一事务内受控保存。

        - 全部去重 + 加密 + 写入成功后才提交；任一项加密 / 写入失败，整个批次回滚，
          不留部分写入。
        - 已存在口令正常合并备注 / 来源，不阻止其他新口令入库；批次内重复口令只算一条。
        - 返回 ``{"added": n, "existing": m}``（不含明文）；空口令跳过。
        """
        self._require_unlocked()
        source_text = (source or "").strip()[:255]
        note = "解压成功后保存"

        # 批次内去重保序，空口令沿用单条口径跳过。
        ordered: list[str] = []
        seen: set[str] = set()
        for raw in passwords:
            password = (raw or "").strip()
            if not password or password in seen:
                continue
            seen.add(password)
            ordered.append(password)
        if not ordered:
            return {"added": 0, "existing": 0}

        added = 0
        existing = 0
        with self._db.session() as s:
            existing_rows = s.query(ZipPasswordEntryRow).all()
            by_plain: dict[str, ZipPasswordEntryRow] = {}
            for row in existing_rows:
                try:
                    plain = self._vault.decrypt_secret(row.encrypted_payload)
                except VaultLockedError:
                    raise
                except Exception:
                    continue
                if plain:
                    by_plain[plain] = row
            for password in ordered:
                row = by_plain.get(password)
                if row is not None:
                    row.note = self._merge_text(row.note, note)
                    row.source = self._merge_text(row.source, source_text)
                    row.enabled = True
                    existing += 1
                    continue
                encrypted = self._vault.encrypt_secret(password)
                row = ZipPasswordEntryRow(
                    entry_id=uuid.uuid4().hex,
                    encrypted_payload=encrypted,
                    note=note,
                    source=source_text,
                    enabled=True,
                    sort_order=(len(existing_rows) + added) * 10,
                )
                s.add(row)
                added += 1
        return {"added": added, "existing": existing}

    def set_enabled(self, entry_id: str, enabled: bool) -> None:
        """停用 / 启用条目；停用条目不进入候选集合。"""
        self._require_unlocked()
        with self._db.session() as s:
            row = s.get(ZipPasswordEntryRow, entry_id)
            if row is None:
                return
            row.enabled = bool(enabled)

    def reorder(self, entry_ids: Sequence[str]) -> None:
        """按传入的完整 id 顺序重排；未传到的条目接在末尾，不丢顺序。"""
        self._require_unlocked()
        ordered_ids = [str(i) for i in entry_ids]
        with self._db.session() as s:
            rows = s.query(ZipPasswordEntryRow).order_by(
                ZipPasswordEntryRow.sort_order, ZipPasswordEntryRow.entry_id,
            ).all()
            by_id = {row.entry_id: row for row in rows}
            ordered = [by_id[i] for i in ordered_ids if i in by_id]
            ordered += [row for row in rows if row.entry_id not in set(ordered_ids)]
            for index, row in enumerate(ordered):
                row.sort_order = index * 10

    def remove(self, entry_id: str) -> None:
        """物理删除一条；不存在静默忽略。"""
        self._require_unlocked()
        with self._db.session() as s:
            row = s.get(ZipPasswordEntryRow, entry_id)
            if row is not None:
                s.delete(row)

    # ------------------------------------------------------------ 取用

    def candidate_passwords(self, chosen_ids: Sequence[str]) -> list[str]:
        """按用户显式选择的 id 顺序返回可尝试明文口令。

        - 严格按 ``chosen_ids`` 给定顺序，取其中存在且启用的条目；不在库 / 停用的忽略。
        - 未显式选择（``chosen_ids`` 为 None 或空）：fail-closed 返回空列表，
          **不自动遍历整个密码库**；"使用密码库"场景须由上层在用户确认后传入启用项 id。

        解密失败的条目跳过；返回值不缓存到实例字段。
        """
        self._require_unlocked()
        if not chosen_ids:
            return []
        with self._db.session() as s:
            rows = s.query(ZipPasswordEntryRow).order_by(
                ZipPasswordEntryRow.sort_order, ZipPasswordEntryRow.entry_id,
            ).all()
            by_id = {row.entry_id: row for row in rows}
            chosen = [str(i) for i in chosen_ids]
            picked = [by_id[i] for i in chosen if i in by_id and by_id[i].enabled]

        passwords: list[str] = []
        for row in picked:
            try:
                plain = self._vault.decrypt_secret(row.encrypted_payload)
            except VaultLockedError:
                raise
            except Exception:
                continue
            if plain:
                passwords.append(plain)
        return passwords

    # ------------------------------------------------------------ 统计

    def record_attempt(self, password: str, ok: bool, source: str = "") -> None:
        """记录一次尝试命中的条目：更新尝试 / 成功次数与最近来源。

        明文比对（Fernet 密文不可直接比对）；匹配不到不登记。
        """
        self._require_unlocked()
        password = (password or "").strip()
        if not password:
            return
        with self._db.session() as s:
            for row in s.query(ZipPasswordEntryRow).all():
                try:
                    plain = self._vault.decrypt_secret(row.encrypted_payload)
                except VaultLockedError:
                    raise
                except Exception:
                    continue
                if plain != password:
                    continue
                row.try_count = (row.try_count or 0) + 1
                if ok:
                    row.success_count = (row.success_count or 0) + 1
                if source:
                    row.source = str(source)[:255]
                return
