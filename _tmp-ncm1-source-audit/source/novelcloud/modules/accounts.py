"""网盘账户服务：凭据加密保存、多账户、连接实测。

密码/令牌只以 Fernet 密文入库（密钥由主密码派生），列表接口不返回明文。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from ..constants import Completion
from ..core.logs import audit, register_secret
from ..db.models import Account
from .webdav import WebDAVClient, WebDAVError
from .cloudreve_api import CloudreveAPI, CloudreveAPIError
from .s3 import S3Client, S3Error

ROLES = {"primary": "主网盘", "backup": "备份网盘"}
ACCOUNT_KINDS = {"webdav": "WebDAV", "cloudreve": "Cloudreve v4", "s3": "S3 兼容（缤纷云）"}

# 各后端专属、需要持久化在 extra 的字段；切换后端时只保留目标后端专属字段。
_EXTRA_KEYS_BY_KIND: dict[str, frozenset[str]] = {
    "webdav": frozenset(),
    "cloudreve": frozenset({
        "access_token", "refresh_token", "access_expires", "refresh_expires", "policy_id",
    }),
    "s3": frozenset({"bucket", "region"}),
}
# 旧后端实测结果（网关限额 / 测速 / 上次连接测试），切换后端即清除，不在新后端沿用。
_MEASURED_KEYS = ("max_bytes", "speed_kbps", "last_test")
_SNAPSHOT_KEY = "_snapshots"
_MAX_SNAPSHOTS = 5


def _blank(value) -> bool:
    """密码/凭据是否为空或纯空格。"""
    return value is None or not str(value).strip()


def normalize_base_url(kind: str, url: str) -> str:
    """按后端规范归一站点地址。

    - cloudreve v4：剥掉过渡配置残留的尾部 ``/dav``（v4 API 根不带 /dav）；
    - webdav：``/dav`` 是网关入口，保留不动；
    - s3：端点不做后缀剥离。
    """
    u = (url or "").strip().rstrip("/")
    if kind == "cloudreve" and u.endswith("/dav"):
        u = u[:-4].rstrip("/")
    return u


def _validate_url(url: str) -> None:
    if not (url or "").strip().startswith(("http://", "https://")):
        raise ValueError("后端地址必须以 http:// 或 https:// 开头")


class AccountService:
    def __init__(self, db, vault, config):
        self.db = db
        self.vault = vault
        self.config = config

    # ---------- 列表 ----------
    def list_accounts(self) -> list[dict]:
        with self.db.session() as s:
            rows = s.query(Account).order_by(Account.created_at.asc()).all()
            return [self._to_dict(r) for r in rows]

    @staticmethod
    def _to_dict(row: Account) -> dict:
        try:
            extra = json.loads(row.extra or "{}")
        except Exception:  # noqa: BLE001
            extra = {}
        return {
            "id": row.id,
            "name": row.name,
            "kind": row.kind,
            "role": row.role,
            "role_label": ROLES.get(row.role, row.role),
            "base_url": row.base_url,
            "root_path": row.root_path,
            "username": row.username,
            "has_secret": bool(row.cipher),
            "enabled": row.enabled,
            "extra": extra,
            "max_bytes": extra.get("max_bytes"),
            "speed_kbps": extra.get("speed_kbps"),
            "last_test": extra.get("last_test"),
        }

    def get(self, account_id: int) -> dict | None:
        with self.db.session() as s:
            row = s.get(Account, account_id)
            return self._to_dict(row) if row else None

    # ---------- 增删改 ----------
    def add(self, name: str, base_url: str, username: str, password: str, *,
            role: str = "primary", root_path: str = "", kind: str = "webdav",
            extra: dict | None = None) -> int:
        if not name.strip():
            raise ValueError("账户名称不能为空")
        if kind not in ACCOUNT_KINDS:
            raise ValueError(f"暂不支持的账户类型：{kind}")
        base_url = normalize_base_url(kind, base_url)
        _validate_url(base_url)
        if _blank(password):
            raise ValueError("新增账户必须填写登录密码")
        register_secret(password)
        allowed = _EXTRA_KEYS_BY_KIND.get(kind, frozenset()) | set(_MEASURED_KEYS)
        extra = {k: v for k, v in (extra or {}).items() if k in allowed}
        with self.db.session() as s:
            row = Account(
                name=name.strip(), kind=kind, role=role,
                base_url=base_url, root_path=root_path.strip("/"),
                username=username.strip(), cipher=self.vault.encrypt(password),
                extra=json.dumps(extra, ensure_ascii=False),
            )
            s.add(row)
            s.flush()
            account_id = row.id
        audit(self.db, "account", "add", f"新增账户 {name}（{role}）")
        if role == "primary" and not self.config.get("primary_account_id"):
            self.config.set("primary_account_id", str(account_id))
            self.config.save()
        return account_id

    @staticmethod
    def _extra_dict(row: Account) -> dict:
        try:
            data = json.loads(row.extra or "{}")
        except Exception:  # noqa: BLE001
            data = {}
        return data if isinstance(data, dict) else {}

    def update(self, account_id: int, *, name: str | None = None, base_url: str | None = None,
               username: str | None = None, password: str | None = None, role: str | None = None,
               root_path: str | None = None, enabled: bool | None = None,
               kind: str | None = None, extra: dict | None = None) -> bool:
        with self.db.session() as s:
            row = s.get(Account, account_id)
            if row is None:
                return False
            old_kind = row.kind
            target_kind = kind if kind is not None else old_kind
            if target_kind not in ACCOUNT_KINDS:
                raise ValueError(f"暂不支持的账户类型：{target_kind}")
            kind_changed = kind is not None and kind != old_kind

            # A: 跨后端切换必须重填新后端凭据，禁止沿用原密文。
            if kind_changed and _blank(password):
                raise ValueError(
                    "切换到不同后端需要重新填写新后端的登录密码，不能沿用原账户密码"
                )

            # D: 覆盖前先抓原配置快照（含原密码密文），供回滚恢复。
            snapshots = self._extra_dict(row).get(_SNAPSHOT_KEY) or []
            if kind_changed:
                snapshots = (snapshots + [self._build_snapshot(row, "kind_switch")])[-_MAX_SNAPSHOTS:]

            if name is not None:
                row.name = name.strip()
            if kind is not None:
                row.kind = kind
            if base_url is not None:
                row.base_url = normalize_base_url(target_kind, base_url)
                _validate_url(row.base_url)
            if root_path is not None:
                row.root_path = root_path.strip("/")
            if username is not None:
                row.username = username.strip()
            if not _blank(password):
                register_secret(password)
                row.cipher = self.vault.encrypt(password)
            if role is not None:
                row.role = role
            if enabled is not None:
                row.enabled = enabled

            current = self._extra_dict(row)
            if kind_changed:
                # E: 按目标后端重建 extra，剔除旧后端专属字段与旧实测限额/测速。
                allowed = _EXTRA_KEYS_BY_KIND.get(target_kind, frozenset())
                current = {k: v for k, v in (extra or {}).items()
                           if k in allowed and v is not None}
            elif extra is not None:
                current.update({k: v for k, v in extra.items() if v is not None})
            current[_SNAPSHOT_KEY] = snapshots
            row.extra = json.dumps(current, ensure_ascii=False)
        audit(self.db, "account", "update", f"更新账户 #{account_id}")
        return True

    # ---------- 配置快照与回滚 ----------
    @staticmethod
    def _build_snapshot(row: Account, reason: str) -> dict:
        extra = AccountService._extra_dict(row)
        return {
            "snapshot_id": uuid.uuid4().hex,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "reason": reason,
            "name": row.name,
            "kind": row.kind,
            "role": row.role,
            "base_url": row.base_url,
            "root_path": row.root_path,
            "username": row.username,
            "cipher": row.cipher or "",
            "enabled": bool(row.enabled),
            "extra": {k: v for k, v in extra.items() if k != _SNAPSHOT_KEY},
        }

    @staticmethod
    def _public_snapshot(snap: dict) -> dict:
        # 快照列表/返回值绝不带出密码密文。
        return {k: v for k, v in snap.items() if k != "cipher"}

    def create_snapshot(self, account_id: int, reason: str = "manual") -> dict:
        with self.db.session() as s:
            row = s.get(Account, account_id)
            if row is None:
                raise ValueError("账户不存在")
            extra = self._extra_dict(row)
            snaps = extra.get(_SNAPSHOT_KEY) or []
            snap = self._build_snapshot(row, reason)
            extra[_SNAPSHOT_KEY] = (snaps + [snap])[-_MAX_SNAPSHOTS:]
            row.extra = json.dumps(extra, ensure_ascii=False)
        audit(self.db, "account", "snapshot", f"账户 #{account_id} 配置快照（{reason}）")
        return self._public_snapshot(snap)

    def list_snapshots(self, account_id: int) -> list[dict]:
        with self.db.session() as s:
            row = s.get(Account, account_id)
            if row is None:
                return []
            snaps = self._extra_dict(row).get(_SNAPSHOT_KEY) or []
        return [self._public_snapshot(x) for x in snaps]

    def restore_snapshot(self, account_id: int, snapshot_id: str | None = None) -> bool:
        with self.db.session() as s:
            row = s.get(Account, account_id)
            if row is None:
                return False
            extra = self._extra_dict(row)
            snaps = extra.get(_SNAPSHOT_KEY) or []
            if not snaps:
                raise ValueError("该账户没有可恢复的快照")
            if snapshot_id:
                match = [x for x in snaps if x.get("snapshot_id") == snapshot_id]
                if not match:
                    raise ValueError("指定的快照不存在")
                snap = match[0]
            else:
                snap = snaps[-1]
            required = ("name", "kind", "role", "base_url", "root_path", "username",
                        "cipher", "extra")
            if any(k not in snap for k in required):
                raise ValueError("快照不完整，无法恢复")
            if snap["kind"] not in ACCOUNT_KINDS:
                raise ValueError("快照类型无效，无法恢复")
            row.name = snap["name"]
            row.kind = snap["kind"]
            row.role = snap["role"]
            row.base_url = snap["base_url"]
            row.root_path = snap["root_path"]
            row.username = snap["username"]
            row.cipher = snap["cipher"] or ""
            row.enabled = bool(snap.get("enabled", True))
            restored = dict(snap.get("extra") or {})
            restored[_SNAPSHOT_KEY] = snaps  # 保留快照历史，便于再次回滚
            row.extra = json.dumps(restored, ensure_ascii=False)
        audit(self.db, "account", "restore",
              f"账户 #{account_id} 已恢复到快照 {snap.get('snapshot_id')}")
        return True

    def delete(self, account_id: int) -> bool:
        with self.db.session() as s:
            row = s.get(Account, account_id)
            if row is None:
                return False
            s.delete(row)
        audit(self.db, "account", "delete", f"删除账户 #{account_id}", level="WARNING")
        return True

    # ---------- 客户端 ----------
    def password_of(self, account_id: int) -> str:
        with self.db.session() as s:
            row = s.get(Account, account_id)
            if row is None:
                raise ValueError("账户不存在")
            if not row.cipher:
                raise ValueError("该账户未保存密码，请先编辑补全")
            return self.vault.decrypt(row.cipher)

    def client(self, account_id: int, *, max_bytes: int | None = None):
        with self.db.session() as s:
            row = s.get(Account, account_id)
            if row is None:
                raise ValueError("账户不存在")
            password = self.vault.decrypt(row.cipher) if row.cipher else ""
            base_url = row.base_url.rstrip("/")
            if row.root_path and row.kind == "webdav":
                base_url = base_url + "/" + row.root_path.strip("/") + "/"
            try:
                extra = json.loads(row.extra or "{}")
            except Exception:  # noqa: BLE001
                extra = {}

            if row.kind == "cloudreve":
                def persist_token(token: dict) -> None:
                    try:
                        with self.db.session() as ws:
                            wr = ws.get(Account, account_id)
                            if wr is None:
                                return
                            try:
                                ex = json.loads(wr.extra or "{}")
                            except Exception:  # noqa: BLE001
                                ex = {}
                            ex["access_token"] = token.get("access_token", "")
                            ex["refresh_token"] = token.get("refresh_token", "")
                            ex["access_expires"] = int(token.get("access_expires") or 0)
                            ex["refresh_expires"] = int(token.get("refresh_expires") or 0)
                            wr.extra = json.dumps(ex, ensure_ascii=False)
                    except Exception:  # noqa: BLE001 - 令牌回写失败不打断上传
                        pass

                client = CloudreveAPI(
                    row.base_url, row.username, password,
                    access_token=extra.get("access_token", ""),
                    refresh_token=extra.get("refresh_token", ""),
                    root_path=row.root_path,
                    policy_id=extra.get("policy_id", ""),
                    on_token=persist_token,
                )
                client.speed_kbps = extra.get("speed_kbps")
                client.probe_max_bytes = extra.get("max_bytes")
                return client

            if row.kind == "s3":
                client = S3Client(
                    row.base_url, row.username, password,
                    bucket=extra.get("bucket", ""),
                    region=extra.get("region", "cn-east-1"),
                    root_path=row.root_path,
                    max_bytes=extra.get("max_bytes"),
                )
                client.speed_kbps = extra.get("speed_kbps")
                client.probe_max_bytes = extra.get("max_bytes")
                return client

            if row.kind != "webdav":
                raise ValueError(f"暂不支持的账户类型：{row.kind}")
            limit = max_bytes or int(extra.get("max_bytes") or 2_400_000)
            # 说明：连接测试测出的 max_bytes 只作参考，实际以「设置 → 单文件上传上限」为准，
            # 避免一次 128KB 探针的探测误差把 2MB 的正常文件误杀。
            client = WebDAVClient(base_url, row.username, password, max_bytes=limit)
            # 把实测上行与实测上限挂到 client 上：上传前可据此估算「这个文件会不会传不完」
            client.speed_kbps = extra.get("speed_kbps")
            client.probe_max_bytes = extra.get("max_bytes")
            return client

    def primary(self) -> dict | None:
        for account in self.list_accounts():
            if account["role"] == "primary" and account["enabled"]:
                return account
        return None

    def backup_account(self) -> dict | None:
        """首个启用的备份网盘；未配置返回 None。"""
        for account in self.list_accounts():
            if account["role"] == "backup" and account["enabled"]:
                return account
        return None

    def account_for_completion(self, completion: str | None) -> dict | None:
        """按完结状态分仓选盘。

        - 已完结 → 首个启用的备份网盘（缤纷云 S3）；
        - 未完结 / 完结未知 → 主网盘（小蓝 WebDAV）；
        - 备份网盘未配置时回退主网盘，保证不会传丢。
        """
        primary = self.primary()
        if completion == Completion.FINISHED:
            backup = self.backup_account()
            if backup is not None:
                return backup
        return primary

    # ---------- 连接实测 ----------
    def test(self, account_id: int, progress=None) -> dict:
        try:
            client = self.client(account_id)
        except (ValueError, WebDAVError, CloudreveAPIError, S3Error) as exc:
            return {"ok": False, "message": str(exc), "report": {}}
        try:
            report = client.probe(progress=progress)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "message": f"探测中断：{type(exc).__name__}：{exc}", "report": {}}
        ok = bool(report.get("auth") and report.get("upload") and report.get("verify_size"))
        message = "连接正常" if ok else "连接失败或能力不足"
        if report.get("notes"):
            message += "：" + "；".join(report["notes"][:3])
        with self.db.session() as s:
            row = s.get(Account, account_id)
            if row is not None:
                try:
                    extra = json.loads(row.extra or "{}")
                except Exception:  # noqa: BLE001
                    extra = {}
                extra["last_test"] = {
                    "ok": ok,
                    "message": message,
                    "speed_kbps": report.get("speed_kbps"),
                    "max_bytes": report.get("max_bytes"),
                    "range": report.get("range"),
                }
                if report.get("max_bytes"):
                    # S3 是对象存储，单段上限远高于 WebDAV 网关；不套 2.4MB 网关压限。
                    if row.kind == "s3":
                        extra["max_bytes"] = int(report["max_bytes"])
                    else:
                        extra["max_bytes"] = min(int(report["max_bytes"]), 2_400_000)
                if report.get("speed_kbps_used") or report.get("speed_kbps"):
                    extra["speed_kbps"] = report.get("speed_kbps_used") or report["speed_kbps"]
                row.extra = json.dumps(extra, ensure_ascii=False)
        audit(self.db, "account", "test", f"账户 #{account_id} 连接测试：{message}")
        return {"ok": ok, "message": message, "report": report}
