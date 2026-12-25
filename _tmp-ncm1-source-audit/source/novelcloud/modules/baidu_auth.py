"""百度网盘 Cookie 账户：只保存一条当前账号，密文入库。"""
from __future__ import annotations

import json

from ..core.logs import audit, register_secret
from ..db.models import BaiduAccount


class BaiduAuthService:
    def __init__(self, db, vault):
        self.db = db
        self.vault = vault

    def get(self) -> dict | None:
        with self.db.session() as s:
            row = (
                s.query(BaiduAccount)
                .filter(BaiduAccount.enabled == True)  # noqa: E712
                .order_by(BaiduAccount.updated_at.desc())
                .first()
            )
            if row is None:
                return None
            return {
                "id": row.id,
                "name": row.name,
                "has_cookies": bool(row.cipher),
                "updated_at": row.updated_at,
            }

    def save(self, cookies: dict, name: str = "百度网盘") -> int:
        if not cookies.get("BDUSS") or not cookies.get("STOKEN"):
            raise ValueError("百度 Cookie 必须同时包含 BDUSS 和 STOKEN")
        payload = json.dumps(
            {str(k): str(v) for k, v in cookies.items() if str(v).strip()},
            ensure_ascii=False,
        )
        register_secret(payload)
        cipher = self.vault.encrypt(payload)
        with self.db.session() as s:
            row = (
                s.query(BaiduAccount)
                .filter(BaiduAccount.enabled == True)  # noqa: E712
                .order_by(BaiduAccount.updated_at.desc())
                .first()
            )
            if row is None:
                row = BaiduAccount(name=name.strip() or "百度网盘", cipher=cipher)
                s.add(row)
            else:
                row.name = name.strip() or row.name or "百度网盘"
                row.cipher = cipher
            s.flush()
            account_id = row.id
        audit(self.db, "baidu", "save", f"保存百度网盘 Cookie（#{account_id}）")
        return int(account_id)

    def cookies(self) -> dict[str, str]:
        with self.db.session() as s:
            row = (
                s.query(BaiduAccount)
                .filter(BaiduAccount.enabled == True)  # noqa: E712
                .order_by(BaiduAccount.updated_at.desc())
                .first()
            )
            if row is None or not row.cipher:
                raise ValueError("还没有设置百度网盘 Cookie")
            try:
                raw = self.vault.decrypt(row.cipher)
            except Exception as exc:  # noqa: BLE001
                raise ValueError(
                    "百度网盘 Cookie 是切换免密模式前留下的旧密文，主密码盐已清空，无法再解密；"
                    "请重新点「百度账号」粘贴一次 BDUSS / STOKEN。"
                ) from exc
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("百度网盘 Cookie 密文损坏，请重新设置") from exc
        if not isinstance(data, dict):
            raise ValueError("百度网盘 Cookie 数据格式不正确")
        return {str(k): str(v) for k, v in data.items()}

    def clear(self) -> None:
        with self.db.session() as s:
            for row in s.query(BaiduAccount).all():
                s.delete(row)
        audit(self.db, "baidu", "clear", "清除百度网盘 Cookie", level="WARNING")
