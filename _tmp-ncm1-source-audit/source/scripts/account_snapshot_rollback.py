"""受控账户快照回滚入口（指定 account_id + snapshot_id，确认后执行）。

用途：Cloudreve v4 切换失败 / 配置异常时，把账户行恢复到切换前快照；
只改 accounts 表对应账户行，**不写 FileLocation、不碰其他账户、不连云端、不删对象**。

安全约束：
- account_id 与 snapshot_id 都必须显式指定，不默认取最近快照。
- 执行前展示待恢复账户与快照时间/字段，交互确认（输入 yes）后才恢复；`--yes` 仅供隔离自动化。
- 不在输出 / 日志中打印密码密文、access_token / refresh_token。
- 默认拒绝指向正式库；确需对正式库操作必须显式 `--allow-prod`（本轮隔离验证不传）。

装配口径与 AppContext 一致：Config(data_root=work, path=work/config.json) → AppContext →
ctx.accounts = AccountService(db, vault, config)。

服务层真实签名（novelcloud/modules/accounts.py）：
    get(account_id: int) -> dict | None
    list_snapshots(account_id: int) -> list[dict]      # 公开快照，不含 cipher
    restore_snapshot(account_id: int, snapshot_id: str | None = None) -> bool
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PROD_DB = Path(r"F:\NCM\data\Database\library.db")

SECRET_EXTRA_KEYS = {"access_token", "refresh_token"}


def _mask(value: str | None) -> str:
    value = value or ""
    if not value:
        return "<空>"
    if len(value) <= 4:
        return "*" * len(value)
    return f"{value[:2]}***{value[-2:]}"


def _public_extra(extra: dict) -> dict:
    """剔除 token 类敏感字段，只留可展示的非密键。"""
    out = {}
    for k, v in (extra or {}).items():
        if k in SECRET_EXTRA_KEYS:
            out[k] = "<已脱敏>"
        elif k == "_snapshots":
            out[k] = f"<{len(v)} snapshot(s)>"
        else:
            out[k] = v
    return out


def _find_snapshot(ctx, account_id: int, snapshot_id: str) -> dict | None:
    for snap in ctx.accounts.list_snapshots(account_id):
        if snap.get("snapshot_id") == snapshot_id:
            return snap
    return None


def rollback(ctx, account_id: int, snapshot_id: str, *, assume_yes: bool = False) -> dict:
    """执行快照恢复。返回核对结果 dict（不含密文 / Token）。"""
    acc = ctx.accounts.get(account_id)
    if acc is None:
        raise ValueError(f"账户 #{account_id} 不存在，无法回滚")

    snap = _find_snapshot(ctx, account_id, snapshot_id)
    if snap is None:
        raise ValueError(f"账户 #{account_id} 下找不到快照 {snapshot_id}")

    print("=" * 60)
    print("受控账户快照回滚")
    print("-" * 60)
    print("当前账户（恢复前）：")
    print(f"  id={acc['id']}  name={acc['name']!r}  kind={acc['kind']}  role={acc['role']}")
    print(f"  base_url={acc['base_url']!r}  username={_mask(acc['username'])}  "
          f"has_secret={acc['has_secret']}")
    print("目标快照：")
    print(f"  snapshot_id={snap['snapshot_id']}  created_at={snap['created_at']}  "
          f"reason={snap.get('reason')}")
    print(f"  name={snap.get('name')!r}  kind={snap.get('kind')}  role={snap.get('role')}")
    print(f"  base_url={snap.get('base_url')!r}  username={_mask(snap.get('username'))}")
    print(f"  extra={_public_extra(snap.get('extra') or {})}")
    print("-" * 60)
    print("仅恢复该账户行（kind / URL / 账号 / 密码密文 / extra）；")
    print("不修改 FileLocation、不影响其他账户、不删除云端对象。")

    if not assume_yes:
        ans = input("确认按该快照恢复？输入 yes 继续：").strip().lower()
        if ans != "yes":
            raise ValueError("未确认，已取消回滚")

    ok = ctx.accounts.restore_snapshot(account_id, snapshot_id)
    if not ok:
        raise ValueError("restore_snapshot 返回 False")

    after = ctx.accounts.get(account_id)
    if after is None:
        raise ValueError("恢复后读取账户失败")

    # 字段核对（密文只比较存在性，不打印）
    checks = {
        "name": after["name"] == snap.get("name"),
        "kind": after["kind"] == snap.get("kind"),
        "role": after["role"] == snap.get("role"),
        "base_url": after["base_url"] == snap.get("base_url"),
        "username": after["username"] == snap.get("username"),
        "has_secret": bool(after["has_secret"]),
    }
    print("-" * 60)
    print("恢复后核对：")
    for k, passed in checks.items():
        print(f"  {k}: {'OK' if passed else 'MISMATCH'}")
    if not all(checks.values()):
        raise ValueError("恢复后字段与快照不一致，请人工核对（未改动 FileLocation）")
    print("=" * 60)
    print("回滚完成。")
    return {"account_id": account_id, "snapshot_id": snapshot_id, "checks": checks}


def main() -> int:
    ap = argparse.ArgumentParser(description="受控账户快照回滚（指定 account_id + snapshot_id）")
    ap.add_argument("--account-id", type=int, required=True, help="要恢复的账户 id")
    ap.add_argument("--snapshot-id", required=True, help="要恢复的快照 snapshot_id（必填）")
    ap.add_argument("--work", default=r"F:\NCM\dev\rollback_e2e", help="隔离库 data_root")
    ap.add_argument("--vault-password", default=os.environ.get("NCM_VAULT_PW", "master123"))
    ap.add_argument("--yes", action="store_true", help="跳过交互确认（仅隔离自动化用）")
    ap.add_argument("--allow-prod", action="store_true", help="显式放行指向正式库（默认拒绝）")
    args = ap.parse_args()

    work = Path(args.work)
    db_path = work / "Database" / "library.db"
    if db_path.resolve() == PROD_DB.resolve() and not args.allow_prod:
        print("拒绝：默认不允许对正式库执行回滚；如确需操作请显式 --allow-prod。")
        return 2

    from novelcloud.app import AppContext  # noqa: E402
    from novelcloud.config import Config  # noqa: E402

    config = Config({"data_root": str(work), "min_free_gb": 0.2},
                    path=work / "config.json")
    ctx = AppContext(config)
    if not ctx.vault.initialized():
        ctx.vault.initialize(args.vault_password)
    else:
        if not ctx.vault.unlock(args.vault_password):
            print("vault 解锁失败（主密码不符）。")
            return 3

    try:
        rollback(ctx, args.account_id, args.snapshot_id, assume_yes=args.yes)
    except ValueError as exc:
        print(f"回滚中止：{exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
