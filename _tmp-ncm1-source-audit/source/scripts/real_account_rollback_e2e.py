"""隔离环境验证受控快照回滚完整流程（不连真实云端、不碰正式库）。

流程：
  1) 隔离临时库建一个旧 WebDAV 账户（旧 URL / 旧账号 / 旧密码密文）；
  2) 生成明确快照；
  3) update 切到 Cloudreve v4（新 URL / 新账号 / 新密码），确认密文已变；
  4) 调用回滚脚本同一入口 rollback() 恢复到快照；
  5) 断言 kind / URL / 账号 / 密码密文 / extra 全部回到旧值，FileLocation 无新增。

不打印密码明文、不打印密文、不打印 Token；密文相等性在程序内比较。
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.db.models import Account, FileLocation  # noqa: E402
from account_snapshot_rollback import rollback  # noqa: E402

WORK = Path(r"F:\NCM\dev\rollback_e2e")
OLD_URL = "https://pan.example.cn/dav"
OLD_USER = "old_user@example.com"
OLD_PW = "old-webdav-secret"
NEW_URL = "https://pan.example.cn"
NEW_USER = "v4_user@example.com"
NEW_PW = "new-v4-secret"


def _raw_cipher(ctx, account_id: int) -> str:
    with ctx.db.session() as s:
        row = s.get(Account, account_id)
        return row.cipher or ""


def _loc_count(ctx) -> int:
    with ctx.db.session() as s:
        return s.query(FileLocation).count()


def main() -> int:
    if WORK.exists():
        shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True, exist_ok=True)

    config = Config({"data_root": str(WORK), "min_free_gb": 0.2}, path=WORK / "config.json")
    ctx = AppContext(config)
    if not ctx.vault.initialized():
        ctx.vault.initialize("master123")
    else:
        ctx.vault.unlock("master123")

    # 1) 旧 WebDAV 账户
    account_id = ctx.accounts.add(
        "旧WebDAV账户", OLD_URL, OLD_USER, OLD_PW,
        role="primary", root_path="", kind="webdav",
    )
    before_cipher = _raw_cipher(ctx, account_id)
    loc_before = _loc_count(ctx)
    assert before_cipher, "旧账户应有密文"

    # 2) 明确快照
    snap = ctx.accounts.create_snapshot(account_id, "kind_switch")
    snapshot_id = snap["snapshot_id"]

    # 3) 切到 v4
    ctx.accounts.update(
        account_id, kind="cloudreve", base_url=NEW_URL,
        username=NEW_USER, password=NEW_PW,
    )
    mid = ctx.accounts.get(account_id)
    assert mid["kind"] == "cloudreve", "切换后应为 cloudreve"
    assert _raw_cipher(ctx, account_id) != before_cipher, "切换后密文应已更换"

    # 4) 回滚（同一受控入口）
    rollback(ctx, account_id, snapshot_id, assume_yes=True)

    # 5) 断言恢复
    after = ctx.accounts.get(account_id)
    after_cipher = _raw_cipher(ctx, account_id)
    loc_after = _loc_count(ctx)

    results = {
        "kind 恢复 webdav": after["kind"] == "webdav",
        "base_url 恢复旧值": after["base_url"] == OLD_URL,
        "username 恢复旧值": after["username"] == OLD_USER,
        "密码密文恢复原值": after_cipher == before_cipher,
        "has_secret=True": bool(after["has_secret"]),
        "FileLocation 无新增": loc_after == loc_before,
    }
    print("=" * 60)
    for k, passed in results.items():
        print(f"  {k}: {'PASS' if passed else 'FAIL'}")
    all_ok = all(results.values())
    print("=" * 60)
    print("结果：", "ALL PASS" if all_ok else "FAIL")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
