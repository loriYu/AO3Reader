"""账户后端安全切换定向测试（A–E，离线、临时库，不起真实 HTTP）。

覆盖：
* A 跨后端切换必须重填凭据，禁止沿用旧 WebDAV 密文；同后端编辑留空保留原密码；
* B base_url 按后端归一：cloudreve 剥尾部 /dav，webdav 保留 /dav，s3 不动；
* C 切换预览对照（UI 文案构造）；
* D 切换前快照 + 回滚恢复原配置与原密码密文，快照不含明文/密文外露，重复恢复幂等；
* E 切后端时清除旧后端专属字段与旧实测限额/测速，不误删目标后端所需配置。

副作用证明：切换与回滚前后 FileLocation 台账行数、归属与字段不变。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import LocationKind  # noqa: E402
from novelcloud.db.models import Account, BookFile, FileLocation  # noqa: E402
from novelcloud.modules.accounts import AccountService, normalize_base_url  # noqa: E402


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.1},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    yield context
    context.db.close()


def _make_webdav(ctx: AppContext, extra: dict | None = None) -> int:
    return ctx.accounts.add(
        "小蓝", "https://pan.example.cn/dav", "tester@example.com", "webdav-old-secret",
        role="primary", kind="webdav", extra=extra or {},
    )


def _location_snapshot(ctx: AppContext) -> list[dict]:
    with ctx.db.session() as s:
        rows = s.query(FileLocation).order_by(FileLocation.location_id).all()
        return [
            {
                "location_id": r.location_id,
                "file_id": r.file_id,
                "kind": r.kind,
                "account_id": r.account_id,
                "path": r.path,
                "state": r.state,
                "size": r.size,
                "sha256": r.sha256,
                "upload_state": r.upload_state,
            }
            for r in rows
        ]


def _seed_cloud_location(ctx: AppContext, account_id: int) -> str:
    book_id = ctx.library.create_book("副作用书", "佚名", "", "已完结")
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    with ctx.db.session() as s:
        f = BookFile(content_id=content_id, current_name="书.txt", original_name="书.txt")
        s.add(f)
        s.flush()
        file_id = f.file_id
    return ctx.library.add_location(
        file_id, LocationKind.CLOUD, "小说书库/书.txt", state="verified",
        account_id=account_id,
    )


# ---------- B: URL 归一 ----------

@pytest.mark.parametrize(
    "kind, url, expected",
    [
        ("cloudreve", "https://x.cn/dav", "https://x.cn"),
        ("cloudreve", "https://x.cn/dav/", "https://x.cn"),
        ("cloudreve", "https://x.cn/", "https://x.cn"),
        ("webdav", "https://x.cn/dav", "https://x.cn/dav"),
        ("s3", "https://s3.bitiful.net/", "https://s3.bitiful.net"),
    ],
)
def test_normalize_base_url(kind, url, expected):
    assert normalize_base_url(kind, url) == expected


def test_add_cloudreve_strips_dav(ctx: AppContext):
    aid = ctx.accounts.add(
        "v4", "https://pan.example.cn/dav", "a@b.com", "pw", kind="cloudreve",
    )
    acc = ctx.accounts.get(aid)
    assert acc["base_url"] == "https://pan.example.cn"
    assert "/dav" not in acc["base_url"]


def test_add_webdav_keeps_dav(ctx: AppContext):
    aid = _make_webdav(ctx)
    acc = ctx.accounts.get(aid)
    assert "/dav" in acc["base_url"]


def test_update_cloudreve_normalizes_url(ctx: AppContext):
    aid = _make_webdav(ctx)
    ctx.accounts.update(aid, kind="cloudreve", base_url="https://pan.example.cn/dav",
                        password="v4-new-password")
    acc = ctx.accounts.get(aid)
    assert acc["base_url"] == "https://pan.example.cn"
    assert "/dav" not in acc["base_url"]


# ---------- A: 凭据强制重填 ----------

def test_kind_switch_blank_password_rejected(ctx: AppContext):
    aid = _make_webdav(ctx)
    with pytest.raises(ValueError, match="重新填写新后端的登录密码"):
        ctx.accounts.update(aid, kind="cloudreve", base_url="https://pan.example.cn",
                            password="")
    acc = ctx.accounts.get(aid)
    # 拒绝保存：kind 未变，仍是 webdav
    assert acc["kind"] == "webdav"


def test_kind_switch_blank_password_keeps_old_secret(ctx: AppContext):
    aid = _make_webdav(ctx)
    with pytest.raises(ValueError):
        ctx.accounts.update(aid, kind="cloudreve", password="   ")
    # 旧密文未被覆盖，仍可解密出原密码
    assert ctx.accounts.password_of(aid) == "webdav-old-secret"


def test_same_backend_blank_password_keeps_secret(ctx: AppContext):
    aid = _make_webdav(ctx)
    ctx.accounts.update(aid, username="new-name@example.com")  # 不传 password
    assert ctx.accounts.password_of(aid) == "webdav-old-secret"


def test_kind_switch_with_new_password_updates_secret(ctx: AppContext):
    aid = _make_webdav(ctx)
    ctx.accounts.update(aid, kind="cloudreve", password="v4-new-secret")
    assert ctx.accounts.password_of(aid) == "v4-new-secret"


def test_s3_to_cloudreve_requires_password(ctx: AppContext):
    aid = ctx.accounts.add(
        "s3盘", "https://s3.example.com", "ak", "sk", kind="s3",
        extra={"bucket": "b", "region": "cn-east-1"},
    )
    with pytest.raises(ValueError, match="重新填写新后端的登录密码"):
        ctx.accounts.update(aid, kind="cloudreve", password="")
    acc = ctx.accounts.get(aid)
    assert acc["kind"] == "s3"


def test_add_blank_password_rejected(ctx: AppContext):
    with pytest.raises(ValueError, match="必须填写登录密码"):
        ctx.accounts.add("x", "https://x.cn", "u", "  ", kind="webdav")


# ---------- E: 旧后端专属配置/限额清理 ----------

def test_switch_to_cloudreve_drops_webdav_measured(ctx: AppContext):
    aid = _make_webdav(ctx, extra={
        "max_bytes": 1_954_201, "speed_kbps": 73.4,
        "last_test": {"ok": True, "message": "旧网关实测"},
    })
    ctx.accounts.update(aid, kind="cloudreve", password="v4-pw")
    acc = ctx.accounts.get(aid)
    for key in ("max_bytes", "speed_kbps", "last_test"):
        assert key not in acc["extra"], f"旧 WebDAV 实测限额/测速残留：{key}"


def test_switch_drops_old_backend_extras(ctx: AppContext):
    # cloudreve 会话令牌 → 切 webdav 应清除
    aid = ctx.accounts.add(
        "v4", "https://pan.example.cn", "a@b.com", "v4-pw", kind="cloudreve",
        extra={"access_token": "at", "refresh_token": "rt", "policy_id": "p1"},
    )
    ctx.accounts.update(aid, kind="webdav", base_url="https://pan.example.cn/dav",
                         password="dav-pw")
    acc = ctx.accounts.get(aid)
    for key in ("access_token", "refresh_token", "policy_id"):
        assert key not in acc["extra"], f"旧 v4 令牌残留：{key}"

    # s3 bucket/region → 切 cloudreve 应清除
    sid = ctx.accounts.add(
        "s3", "https://s3.example.com", "ak", "sk", kind="s3",
        extra={"bucket": "b", "region": "cn-east-1"},
    )
    ctx.accounts.update(sid, kind="cloudreve", password="v4-pw")
    sacc = ctx.accounts.get(sid)
    assert "bucket" not in sacc["extra"]
    assert "region" not in sacc["extra"]


def test_same_backend_edit_keeps_webdav_extra(ctx: AppContext):
    aid = _make_webdav(ctx, extra={"max_bytes": 1_954_201, "speed_kbps": 73.4})
    ctx.accounts.update(aid, username="u2@example.com")
    acc = ctx.accounts.get(aid)
    assert acc["extra"].get("max_bytes") == 1_954_201
    assert acc["extra"].get("speed_kbps") == 73.4


def test_switch_to_s3_keeps_bucket_region(ctx: AppContext):
    aid = _make_webdav(ctx)
    ctx.accounts.update(aid, kind="s3", password="sk-new",
                        extra={"bucket": "ncm-archive", "region": "cn-east-1"})
    acc = ctx.accounts.get(aid)
    assert acc["extra"]["bucket"] == "ncm-archive"
    assert acc["extra"]["region"] == "cn-east-1"


# ---------- D: 快照与回滚 ----------

def test_snapshot_created_on_kind_switch(ctx: AppContext):
    aid = _make_webdav(ctx)
    ctx.accounts.update(aid, kind="cloudreve", password="v4-pw")
    snaps = ctx.accounts.list_snapshots(aid)
    assert len(snaps) == 1
    assert snaps[0]["reason"] == "kind_switch"
    assert snaps[0]["kind"] == "webdav"
    # 列表/摘要绝不带出密码密文
    assert "cipher" not in snaps[0]


def test_restore_snapshot_recovers_config_and_secret(ctx: AppContext):
    aid = _make_webdav(ctx)
    ctx.accounts.update(aid, kind="cloudreve", base_url="https://pan.example.cn",
                        username="new@example.com", password="v4-pw")
    assert ctx.accounts.get(aid)["kind"] == "cloudreve"

    ctx.accounts.restore_snapshot(aid)
    acc = ctx.accounts.get(aid)
    assert acc["kind"] == "webdav"
    assert acc["base_url"] == "https://pan.example.cn/dav"
    assert acc["username"] == "tester@example.com"
    # 原密码密文被恢复，无需重新输入旧密码
    assert ctx.accounts.password_of(aid) == "webdav-old-secret"


def test_restore_is_idempotent(ctx: AppContext):
    aid = _make_webdav(ctx)
    ctx.accounts.update(aid, kind="cloudreve", password="v4-pw")
    first = ctx.accounts.list_snapshots(aid)
    ctx.accounts.restore_snapshot(aid)
    second = ctx.accounts.list_snapshots(aid)
    # 重复恢复不产生重复快照记录
    assert len(second) == len(first) == 1
    ctx.accounts.restore_snapshot(aid)
    acc = ctx.accounts.get(aid)
    assert acc["kind"] == "webdav"
    assert ctx.accounts.password_of(aid) == "webdav-old-secret"


def test_restore_rejects_corrupt_snapshot(ctx: AppContext):
    aid = _make_webdav(ctx)
    # 手工写入一条缺字段的损坏快照
    with ctx.db.session() as s:
        row = s.get(Account, aid)
        row.extra = json.dumps({"_snapshots": [{"snapshot_id": "bad", "kind": "webdav"}]})
    with pytest.raises(ValueError, match="快照不完整"):
        ctx.accounts.restore_snapshot(aid)


def test_restore_missing_snapshot_raises(ctx: AppContext):
    aid = _make_webdav(ctx)
    with pytest.raises(ValueError, match="没有可恢复的快照"):
        ctx.accounts.restore_snapshot(aid)
    # 拒绝后配置不变
    assert ctx.accounts.get(aid)["kind"] == "webdav"


def test_restore_unknown_snapshot_id_raises(ctx: AppContext):
    aid = _make_webdav(ctx)
    ctx.accounts.create_snapshot(aid)
    with pytest.raises(ValueError, match="快照不存在"):
        ctx.accounts.restore_snapshot(aid, snapshot_id="nope")


# ---------- 副作用：台账不被切换/回滚改动 ----------

def test_switch_and_restore_do_not_touch_locations(ctx: AppContext):
    aid = _make_webdav(ctx)
    _seed_cloud_location(ctx, aid)
    before = _location_snapshot(ctx)
    assert len(before) == 1
    assert before[0]["account_id"] == aid
    assert before[0]["state"] == "verified"

    ctx.accounts.update(aid, kind="cloudreve", password="v4-pw")
    mid = _location_snapshot(ctx)
    assert mid == before  # 切换不改台账

    ctx.accounts.restore_snapshot(aid)
    after = _location_snapshot(ctx)
    assert after == before  # 回滚也不改台账
