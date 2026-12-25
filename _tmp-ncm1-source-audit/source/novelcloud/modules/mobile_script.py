"""手机端 Scriptable 脚本导出。

规则一改（词库/正则/版本号），就在本地数据目录的 Mobile 下重写一份，
同时把这份 js 传到网盘 `小说书库/手机脚本/`，手机上从网盘导进 Scriptable 即可，
保证手机端和电脑端永远用同一套识别规则。

脚本正文是 `novelcloud/assets/mobile_script.js`（与 identify.py / naming.py 对齐的整合版），
文件里的 `__S3_ENDPOINT__ / __S3_ACCESSKEY__ / __S3_SECRETKEY__ / __S3_BUCKET__ /
__S3_REGION__ / __RULES_STAMP__` 在导出时替换成当前缤纷云备份盘的真实信息，
所以手机上不用手填账号密码。
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path

from ..constants import APP_VERSION
from ..core.crypto import VaultLocked
from ..core.logs import get_logger
from .s3 import S3Client

ASSET_PATH = Path(__file__).resolve().parent.parent / "assets" / "mobile_script.js"
UPDATER_ASSET_PATH = Path(__file__).resolve().parent.parent / "assets" / "updater_script.js"
REMOTE_DIR = "小说书库/手机脚本"
REMOTE_NAME = "小说云端管理器_手机版.js"
UPDATER_REMOTE_NAME = "NCM更新.js"

RE_ENDPOINT = "__S3_ENDPOINT__"
RE_ACCESSKEY = "__S3_ACCESSKEY__"
RE_SECRETKEY = "__S3_SECRETKEY__"
RE_BUCKET = "__S3_BUCKET__"
RE_REGION = "__S3_REGION__"
RE_STAMP = "__RULES_STAMP__"


def _js_literal(text: str) -> str:
    """把任意文本塞进 JS 双引号字符串里（反斜杠、双引号、换行都要转义）。"""
    return (
        (text or "")
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
    )


class MobileScriptService:
    def __init__(self, ctx):
        self.ctx = ctx

    # ---------- 生成 ----------
    def _account_spec(self) -> dict:
        """返回生成/上传所需的 S3（缤纷云备份盘）信息。

        密码库锁定时不再强行要求解锁：上一份已经导出的手机 js 里本来就写着
        凭证（Scriptable 要直接连 S3），这里从那份 js 里读回来复用，
        用户就不用为了「同步手机脚本」再输一次主密码。
        """
        account = self.ctx.accounts.backup_account()
        if not account:
            raise ValueError("没有可用的备份网盘账户：先去「设置 → 网盘账户」配好并启用缤纷云备份盘")
        endpoint = (account.get("base_url") or "").rstrip("/")
        if not endpoint:
            raise ValueError("备份网盘账户缺少 S3 端点")
        access_key = account.get("username") or ""
        try:
            secret_key = self.ctx.accounts.password_of(account["id"])
            cached = False
        except VaultLocked:
            secret_key = self._cached_secret(access_key)
            if not secret_key:
                raise ValueError(
                    "密码库未解锁，且本地还没有可复用的旧版手机脚本；"
                    "先解锁一次密码库，或手动导出一次手机脚本"
                )
            cached = True
        extra = account.get("extra") or {}
        return {
            "id": account["id"],
            "endpoint": endpoint,
            "access_key": access_key,
            "secret_key": secret_key,
            "bucket": extra.get("bucket", ""),
            "region": extra.get("region", "cn-east-1"),
            "cached": cached,
        }

    def _cached_secret(self, access_key: str) -> str:
        """从上一份已导出 js 里读回 S3 密钥；AK 对不上就不用。"""
        path = self.local_path()
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")[:120000]
        except OSError:
            return ""
        match = re.search(r'const\s+S3_SECRETKEY\s*=\s*"((?:[^"\\]|\\.)*)"', text)
        if not match:
            return ""
        try:
            secret = json.loads(f'"{match.group(1)}"')
        except Exception:  # noqa: BLE001
            secret = match.group(1)
        ak_match = re.search(r'const\s+S3_ACCESSKEY\s*=\s*"((?:[^"\\]|\\.)*)"', text)
        ak = ""
        if ak_match:
            try:
                ak = json.loads(f'"{ak_match.group(1)}"')
            except Exception:  # noqa: BLE001
                ak = ak_match.group(1)
        if ak != access_key:
            return ""
        return secret

    def render(self) -> str:
        return self._render(ASSET_PATH, inject_stamp=True)

    def render_updater(self) -> str:
        """更新器小脚本：只注入 S3 五件套，不带规则指纹。"""
        return self._render(UPDATER_ASSET_PATH, inject_stamp=False)

    def _render(self, asset_path: Path, *, inject_stamp: bool) -> str:
        spec = self._account_spec()
        text = asset_path.read_text(encoding="utf-8")
        pairs = (
            (RE_ENDPOINT, spec["endpoint"]),
            (RE_ACCESSKEY, spec["access_key"]),
            (RE_SECRETKEY, spec["secret_key"]),
            (RE_BUCKET, spec["bucket"]),
            (RE_REGION, spec["region"]),
        )
        if inject_stamp:
            pairs += ((RE_STAMP, self.rules_stamp()),)
        for token, value in pairs:
            text = text.replace(token, _js_literal(value))
        return text

    def rules_stamp(self) -> str:
        """规则指纹：词库 + 正则 + 版本号，手机上能一眼看出是不是最新那份。"""
        payload = {
            "version": APP_VERSION,
            "lexicon": self.ctx.rules.lexicon,
            "rules": self.ctx.rules.rules,
        }
        blob = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        digest = hashlib.sha1(blob.encode("utf-8")).hexdigest()[:10]
        return f"{APP_VERSION} · 规则 {digest} · {time.strftime('%Y-%m-%d %H:%M')}"

    # ---------- 落盘 ----------
    def local_path(self) -> Path:
        return self.ctx.config.dir("mobile") / REMOTE_NAME

    def updater_local_path(self) -> Path:
        return self.ctx.config.dir("mobile") / UPDATER_REMOTE_NAME

    def export(self, push: bool = True) -> dict:
        """写本地 + 传网盘；主脚本与更新器各一份。push=False 只写本地。"""
        spec = self._account_spec()
        main_text = self.render()
        upd_text = self.render_updater()
        main_local = self.local_path()
        upd_local = self.updater_local_path()
        main_local.parent.mkdir(parents=True, exist_ok=True)
        main_local.write_text(main_text, encoding="utf-8")
        upd_local.write_text(upd_text, encoding="utf-8")
        info = {
            "local": str(main_local),
            "remote": "",
            "updater_local": str(upd_local),
            "updater_remote": "",
            "pushed": False,
            "stamp": self.rules_stamp(),
            "size": len(main_text.encode("utf-8")),
            "updater_size": len(upd_text.encode("utf-8")),
            "used_cached_password": spec["cached"],
        }
        if not push:
            return info

        if spec["cached"]:
            client = S3Client(
                spec["endpoint"], spec["access_key"], spec["secret_key"],
                bucket=spec["bucket"], region=spec["region"],
            )
        else:
            client = self.ctx.accounts.client(spec["id"])
        main_remote = f"{REMOTE_DIR}/{REMOTE_NAME}"
        upd_remote = f"{REMOTE_DIR}/{UPDATER_REMOTE_NAME}"
        client.upload(main_local, main_remote, overwrite=True)
        client.upload(upd_local, upd_remote, overwrite=True)
        info["remote"] = main_remote
        info["updater_remote"] = upd_remote
        info["pushed"] = True
        return info

    def export_async(self, callback=None) -> threading.Thread:
        """后台导出：规则页保存后调用，别把界面卡在网络上。"""

        def work() -> None:
            ok = True
            try:
                info = self.export()
                if info["pushed"]:
                    message = f"手机脚本已更新并传到网盘：{info['remote']}（{info['stamp']}）"
                else:
                    message = f"手机脚本已写入本地：{info['local']}"
            except Exception as exc:  # noqa: BLE001
                ok = False
                message = f"手机脚本更新失败：{exc}"
                get_logger().warning(message)
            if callback is not None:
                try:
                    callback(ok, message)
                except Exception:  # noqa: BLE001
                    pass

        thread = threading.Thread(target=work, name="mobile-script-export", daemon=True)
        thread.start()
        return thread
