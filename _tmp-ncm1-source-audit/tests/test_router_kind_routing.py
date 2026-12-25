"""UploadRouter 真实 kind 分流测试（装配真实 AppContext 与账户，不起 HTTP）。

验证：
* ``cloudreve`` 正确构造 CloudreveAPI，Router 进入 v4 直传分支；
* ``webdav`` 仍构造 WebDAVClient，``api=None``，不误进 v4 分支；
* base_url 尾部 ``/dav`` 归一不影响两种后端：v4 API 根剥掉 ``/dav``，
  WebDAV 网关入口保留 ``/dav``。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.modules.accounts import AccountService  # noqa: E402
from novelcloud.modules.cloudreve_api import CloudreveAPI  # noqa: E402
from novelcloud.modules.s3 import S3Client  # noqa: E402
from novelcloud.modules.upload import UploadRouter  # noqa: E402
from novelcloud.modules.webdav import WebDAVClient  # noqa: E402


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


def _add(ctx: AppContext, kind: str, base_url: str) -> int:
    return ctx.accounts.add(
        f"测试-{kind}", base_url, "tester@example.com", "secret-password",
        role="primary", kind=kind,
    )


def test_cloudreve_routes_to_v4_api(ctx: AppContext):
    aid = _add(ctx, "cloudreve", "https://pan.example.com")
    router = UploadRouter(ctx, aid)

    assert isinstance(router.api, CloudreveAPI)
    assert router.webdav is router.api
    assert router.should_use_api(1024) is True
    # 工厂构造的就是 v4 客户端，不经过 WebDAV 网关
    assert not isinstance(router.webdav, WebDAVClient)


def test_cloudreve_strips_dav_suffix(ctx: AppContext):
    """旧 WebDAV 过渡配置残留的 /dav 后缀，在 v4 客户端上归一剥除。"""
    aid = _add(ctx, "cloudreve", "https://pan.example.com/dav")
    router = UploadRouter(ctx, aid)

    assert isinstance(router.api, CloudreveAPI)
    assert router.api.base_url == "https://pan.example.com"
    assert "/dav" not in router.api.base_url


def test_webdav_stays_on_webdav_client(ctx: AppContext):
    aid = _add(ctx, "webdav", "https://pan.example.com/dav")
    router = UploadRouter(ctx, aid)

    assert router.api is None
    assert isinstance(router.webdav, WebDAVClient)
    assert router.should_use_api(1024) is False


def test_webdav_keeps_dav_gateway_entry(ctx: AppContext):
    """WebDAV 后端的 /dav 是网关入口，不能被 v4 归一逻辑剥掉。"""
    aid = _add(ctx, "webdav", "https://pan.example.com/dav")
    router = UploadRouter(ctx, aid)

    assert isinstance(router.webdav, WebDAVClient)
    assert "/dav" in router.webdav.base_url


def test_s3_uses_s3_client_without_cloudreve_api(ctx: AppContext):
    aid = ctx.accounts.add(
        "测试-s3", "https://s3.example.com", "tester-ak", "secret-sk",
        role="backup", kind="s3", extra={"bucket": "test-bucket"},
    )
    router = UploadRouter(ctx, aid)

    assert isinstance(router.api, S3Client)
    assert router.webdav is router.api
    assert not isinstance(router.api, CloudreveAPI)
