"""密码库服务：加密存储、按用户指定顺序尝试、统计与来源记录。"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import func

from ..db.models import PasswordEntry
from ..core.crypto import Vault, VaultLocked
from ..core.logs import audit


BULK_SEPARATORS = ("|", "｜", "\t")


def parse_bulk_lines(text: str) -> list[tuple[str, str]]:
    """解析批量粘贴的文本：一行一个密码，可选 `密码 | 备注`。

    跳过空行与 `#` 注释；行内重复（含解析后同密码）只留第一次出现的。
    """
    rows: list[tuple[str, str]] = []
    seen: set[str] = set()
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        password, note = line, ""
        for sep in BULK_SEPARATORS:
            if sep in line:
                password, note = [part.strip() for part in line.split(sep, 1)]
                break
        if not password or password in seen:
            continue
        seen.add(password)
        rows.append((password, note))
    return rows


class PasswordManager:
    def __init__(self, db, vault: Vault):
        self.db = db
        self.vault = vault
        self._plain_cache: dict[int, str] = {}   # entry.id -> 明文，试密码时别反复解密
        self._deduped = False

    # ---------- 查询 ----------
    def list_entries(self, reveal: bool = True) -> list[dict]:
        # 解锁后第一次列清单时顺手把历史重复项并掉，之后靠 add/update 保证不再产生。
        if reveal and self.vault.unlocked and not self._deduped:
            self._deduped = True
            try:
                self.merge_duplicates()
            except Exception:  # noqa: BLE001
                pass
        rows = []
        with self.db.session() as s:
            for entry in s.query(PasswordEntry).order_by(PasswordEntry.sort_order, PasswordEntry.id).all():
                plain = ""
                if reveal:
                    try:
                        plain = self.vault.decrypt(entry.cipher)
                    except VaultLocked:
                        plain = ""
                    except Exception:
                        plain = "<解密失败>"
                rows.append(
                    {
                        "id": entry.id,
                        "password": plain,
                        "note": entry.note,
                        "source": entry.source,
                        "success_count": entry.success_count,
                        "try_count": entry.try_count,
                        "enabled": entry.enabled,
                        "sort_order": entry.sort_order,
                    }
                )
        return rows

    def candidates(self, limit: int | None = None) -> list[str]:
        if not self.vault.unlocked:
            return []
        passwords = []
        for row in self.list_entries():
            if row["enabled"] and row["password"] and not row["password"].startswith("<"):
                passwords.append(row["password"])
        return passwords[:limit] if limit else passwords

    def find_by_password(self, password: str) -> int | None:
        for row in self.list_entries():
            if row["password"] == password:
                return row["id"]
        return None

    # ---------- 修改 ----------
    @staticmethod
    def _merge_text(old: str, new: str, limit: int = 255) -> str:
        """把两段备注/来源并成一段，去掉完全重复的部分。"""
        parts: list[str] = []
        for value in (old or "", new or ""):
            for piece in value.replace("；", ";").split(";"):
                piece = piece.strip()
                if piece and piece not in parts:
                    parts.append(piece)
        return "；".join(parts)[:limit]

    def _plain_of(self, entry: PasswordEntry) -> str:
        plain = self._plain_cache.get(entry.id)
        if plain is None:
            plain = self.vault.decrypt(entry.cipher)
            self._plain_cache[entry.id] = plain
        return plain

    def _find_by_plain(self, s, password: str, exclude_id: int | None = None) -> PasswordEntry | None:
        for entry in s.query(PasswordEntry).order_by(PasswordEntry.sort_order, PasswordEntry.id).all():
            if exclude_id is not None and entry.id == exclude_id:
                continue
            try:
                if self._plain_of(entry) == password:
                    return entry
            except Exception:  # noqa: BLE001
                continue
        return None

    def _merge_into(self, keep: PasswordEntry, dup: PasswordEntry) -> None:
        keep.try_count = (keep.try_count or 0) + (dup.try_count or 0)
        keep.success_count = (keep.success_count or 0) + (dup.success_count or 0)
        keep.note = self._merge_text(keep.note, dup.note)
        keep.source = self._merge_text(keep.source, dup.source)
        keep.sort_order = min(keep.sort_order or 0, dup.sort_order or 0)
        keep.enabled = bool(keep.enabled or dup.enabled)
        if dup.created_at and (keep.created_at is None or dup.created_at < keep.created_at):
            keep.created_at = dup.created_at

    def add_or_merge(self, password: str, note: str = "", source: str = "") -> tuple[int, bool]:
        """新增一条；明文已存在就并到原条目（备注/来源合并，顺序不变）。"""
        if not password:
            raise ValueError("密码不能为空")
        with self.db.session() as s:
            existing = self._find_by_plain(s, password)
            if existing is not None:
                existing.note = self._merge_text(existing.note, note)
                existing.source = self._merge_text(existing.source, source)
                existing.enabled = True
                existing_id = existing.id
                merged = True
            else:
                cipher = self.vault.encrypt(password)
                order = (s.query(PasswordEntry).count()) * 10
                entry = PasswordEntry(cipher=cipher, note=note[:255], source=source[:255], sort_order=order)
                s.add(entry)
                s.flush()
                existing_id = entry.id
                merged = False
        self._plain_cache.clear()
        if merged:
            audit(self.db, "password", "merge", f"重复密码已合并到 #{existing_id}")
        else:
            audit(self.db, "password", "add", f"新增密码条目（备注：{note}）")
        return existing_id, merged

    def add(self, password: str, note: str = "", source: str = "") -> int:
        entry_id, _ = self.add_or_merge(password, note, source)
        return entry_id

    def merge_duplicates(self) -> int:
        """把库里明文相同的条目并成一条；返回合并掉的条数。"""
        merged = 0
        with self.db.session() as s:
            rows = s.query(PasswordEntry).order_by(PasswordEntry.sort_order, PasswordEntry.id).all()
            kept: dict[str, PasswordEntry] = {}
            for entry in rows:
                try:
                    plain = self._plain_of(entry)
                except Exception:  # noqa: BLE001
                    continue
                if not plain:
                    continue
                winner = kept.get(plain)
                if winner is None:
                    kept[plain] = entry
                    continue
                self._merge_into(winner, entry)
                s.delete(entry)
                merged += 1
        if merged:
            self._plain_cache.clear()
            audit(self.db, "password", "dedupe", f"自动合并重复密码 {merged} 条")
        return merged

    def reorder(self, entry_ids: list[int]) -> None:
        """按传入的完整 id 顺序重排；没传到的条目接在末尾，避免丢顺序。"""
        ids = [int(i) for i in entry_ids]
        with self.db.session() as s:
            rows = s.query(PasswordEntry).order_by(PasswordEntry.sort_order, PasswordEntry.id).all()
            by_id = {row.id: row for row in rows}
            ordered = [by_id[i] for i in ids if i in by_id]
            ordered += [row for row in rows if row.id not in set(ids)]
            for index, row in enumerate(ordered):
                row.sort_order = index * 10
        audit(self.db, "password", "reorder", f"调整密码顺序（{len(ordered)} 条）")

    def update(self, entry_id: int, password: str | None = None, note: str | None = None, source: str | None = None, enabled: bool | None = None) -> None:
        with self.db.session() as s:
            entry = s.get(PasswordEntry, entry_id)
            if entry is None:
                return
            if password is not None and password:
                # 改成已存在的密码时，把对方并进当前这条再删掉，避免又出现重复。
                other = self._find_by_plain(s, password, exclude_id=entry_id)
                if other is not None:
                    self._merge_into(entry, other)
                    s.delete(other)
                entry.cipher = self.vault.encrypt(password)
            if note is not None:
                entry.note = note[:255]
            if source is not None:
                entry.source = source[:255]
            if enabled is not None:
                entry.enabled = enabled
        self._plain_cache.clear()

    def remove(self, entry_id: int) -> None:
        with self.db.session() as s:
            entry = s.get(PasswordEntry, entry_id)
            if entry is not None:
                s.delete(entry)
        audit(self.db, "password", "remove", f"删除密码条目 #{entry_id}")
        self._plain_cache.clear()

    def move_order(self, entry_id: int, up: bool = True) -> None:
        with self.db.session() as s:
            rows = s.query(PasswordEntry).order_by(PasswordEntry.sort_order, PasswordEntry.id).all()
            index = next((i for i, r in enumerate(rows) if r.id == entry_id), None)
            if index is None:
                return
            target = index - 1 if up else index + 1
            if target < 0 or target >= len(rows):
                return
            rows[index].sort_order, rows[target].sort_order = target * 10, index * 10

    # ---------- 统计 ----------
    def record_attempt(self, password: str, ok: bool, archive: Path | str) -> None:
        """记一次尝试。

        注意：不能拿 `cipher == vault.encrypt(password)` 比 ——Fernet 每次加密结果都不同，
        那样比永远匹配不上，统计会一直是 0。必须逐条解密后比明文。
        """
        if not password:
            return
        try:
            with self.db.session() as s:
                entries = s.query(PasswordEntry).all()
                for entry in entries:
                    plain = self._plain_cache.get(entry.id)
                    if plain is None:
                        try:
                            plain = self.vault.decrypt(entry.cipher)
                        except Exception:  # noqa: BLE001
                            continue
                        self._plain_cache[entry.id] = plain
                    if plain != password:
                        continue
                    entry.try_count = (entry.try_count or 0) + 1
                    if ok:
                        entry.success_count = (entry.success_count or 0) + 1
                        entry.source = Path(archive).name[:255]
                        entry.updated_at = func.now()
                    else:
                        entry.updated_at = func.now()
                    break
        except Exception:  # noqa: BLE001
            pass

    def save_success_password(self, password: str, source: str = "") -> bool:
        """解压成功后询问用户是否保存；返回是否已存在（避免重复）。"""
        if not password:
            return False
        if self.find_by_password(password) is not None:
            return False
        self.add(password, note="解压成功后保存", source=source)
        audit(self.db, "password", "save_from_archive", f"保存来自 {Path(source).name} 的成功密码")
        return True
