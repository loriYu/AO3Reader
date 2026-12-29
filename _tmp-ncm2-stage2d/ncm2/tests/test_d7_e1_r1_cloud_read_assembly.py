"""D7 批次 E1 R1：受控云端只读服务装配 + 授权收口 + 零字节清单隔离测试。

复核缺口定向修复（mock transport + 隔离库 / 临时目录，不连真实云盘、不碰正式资料）：

1. 真实 ``Ncm2Application`` 启动后受控云端只读服务已装配；
2. 不存在 UI / 任务中心云端操作入口；
3. HOME 模式允许读取时，mock transport 能收到只读请求；
4. OFFICE 模式拒绝读取时，transport 调用次数为零；
5. 权威上下文不可用时，transport 调用次数为零；
6. 生产缺少可信权限来源时，授权器构造期 fail-closed；
7. 绕过对账引擎直调 Cloudreve / S3 适配器不能绕过权限检查；
8. 经 ``ReconcileEngine`` 调用同样受授权端口保护；
9. 零字节本地文件大小 0 作为有效值保留，不误判元数据缺失；
10. 服务装配不带真实 HTTP 传输（隔离形态调用未注册传输即报错）。

口径：只读对账；不写本地正式库、不调远端写接口；复用既有闸门 / 注册表 / 安全上下文，
不重写 D5/D6 已验收机制；不进入 E2–E4 / F。
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any, Optional

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.cloud import (  # noqa: E402
    Capabilities,
    CloudAccessDeniedError,
    CloudBackend,
    CloudConfig,
    CloudReadService,
    CloudRequestFailedError,
    IsolatedTestAuthorizer,
    PolicyCloudReadAuthorizer,
    TransportResponse,
)
from ncm2.cloud.cloudreve import CloudreveAdapter  # noqa: E402
from ncm2.cloud.reconcile import ReconcileEngine, collect_local_inventory  # noqa: E402
from ncm2.cloud.s3 import S3CompatAdapter  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library.orm import BookFileRow, BookRow  # noqa: E402
from ncm2.security import Mode  # noqa: E402
from ncm2.security.mode_registry import ModeRegistry  # noqa: E402
from ncm2.security.policy_gate import PolicyGate  # noqa: E402


# ---------------------------------------------------------------- 夹具


class ScriptedTransport:
    """按调用顺序返回脚本响应的内存 mock；记录每次请求方法 / 路径 / 查询 / 头。"""

    def __init__(self, responses: list[TransportResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def request(
        self,
        method: str,
        path: str,
        *,
        query: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
        body: Optional[bytes] = None,
    ) -> TransportResponse:
        self.calls.append({
            "method": method,
            "path": path,
            "query": dict(query or {}),
            "headers": dict(headers or {}),
            "body": body,
        })
        if not self._responses:
            raise AssertionError("transport 脚本响应已耗尽，未预期的远端请求")
        return self._responses.pop(0)


def _json_response(status: int, payload: Any) -> TransportResponse:
    return TransportResponse(
        status=status,
        headers={"Content-Type": "application/json"},
        body=json.dumps(payload).encode("utf-8"),
    )


def _config(backend: CloudBackend) -> CloudConfig:
    return CloudConfig(
        backend=backend,
        endpoint="https://remote.example.test",
        bucket="backup-bucket" if backend is CloudBackend.S3_COMPAT else "",
        object_prefix="",
        page_size=100,
        credential_ref="isolated-cred-ref",
        capabilities=Capabilities(
            list_objects=True, head_object=True, metadata_hash=False, prefix=True,
        ),
    )


def _home_registry() -> ModeRegistry:
    return ModeRegistry(Mode.HOME.value, "rw", available=True)


def _office_registry() -> ModeRegistry:
    return ModeRegistry(Mode.OFFICE.value, "rw", available=True)


def _boot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """经真实入口 ``main.create_application`` 构造应用（不进入事件循环）。"""
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")
    from main import create_application

    return create_application([])


# ------------------------------------------------- 1. 真实应用装配服务已挂载


def test_cloud_read_service_assembled_in_real_application(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实启动：云端只读服务已装配到上下文，且绑定同一闸门 / 注册表实例。"""
    app = _boot(tmp_path, monkeypatch)
    try:
        service = app.cloud_read_service
        assert isinstance(service, CloudReadService)
        assert app.context.get("cloud_read_service") is service
        # 授权器复用既有闸门与可信注册表，不另造宽松上下文。
        assert service._gate is app.context.get("policy_gate")
        assert service._registry is app._registry
    finally:
        app.close()


# ------------------------------------------------- 2. 不开放 UI / 任务中心入口


def test_no_cloud_entry_exposed_to_ui(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """主窗口构造参数与公开方法均不含云端操作入口；服务不传入 MainWindow。"""
    app = _boot(tmp_path, monkeypatch)
    try:
        window = app.window
        forbidden = (
            "cloud_read_service", "list_remote", "head_object", "reconcile",
            "upload", "cloud_upload", "cloudreve", "s3",
        )
        public = [m for m in dir(window) if not m.startswith("_")]
        for method in public:
            assert not any(t in method.lower() for t in forbidden), method
        params = inspect.signature(type(window).__init__).parameters
        assert "cloud_read_service" not in params
        # 窗口实例上不持有云端只读服务引用。
        assert not any(
            "cloud_read_service" in attr for attr in vars(window)
        )
    finally:
        app.close()


# ------------------------------------------------- 3. HOME 放行：transport 收到只读请求


def test_home_allows_read_transport_receives_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HOME 模式：授权端口通过，mock transport 收到 GET 只读请求。"""
    app = _boot(tmp_path, monkeypatch)
    app.mode_switch.switch_to(Mode.HOME.value, "rw")
    transport = ScriptedTransport([
        _json_response(200, {"data": {"page": 1, "total": 0, "objects": []}}),
    ])
    app.cloud_read_service.register_transport(CloudBackend.CLOUDREVE, transport)
    try:
        page = app.cloud_read_service.list_remote(CloudBackend.CLOUDREVE)
        assert page.is_empty
        assert transport.calls, "HOME 放行后应至少发起一次只读请求"
        for call in transport.calls:
            assert call["method"] in ("GET", "HEAD"), call["method"]
    finally:
        app.close()


# ------------------------------------------------- 4. OFFICE 拒绝：transport 调用为零


def test_office_denies_read_transport_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OFFICE 模式 CLOUD_READ 受控拒绝：拒绝路径不触达底层传输。"""
    app = _boot(tmp_path, monkeypatch)
    app.mode_switch.switch_to(Mode.OFFICE.value, "rw")
    transport = ScriptedTransport([])
    app.cloud_read_service.register_transport(CloudBackend.CLOUDREVE, transport)
    try:
        with pytest.raises(CloudAccessDeniedError):
            app.cloud_read_service.list_remote(CloudBackend.CLOUDREVE)
        assert transport.calls == []
    finally:
        app.close()


# ------------------------------------------------- 5. 上下文不可用：transport 调用为零


def test_unavailable_context_denies_transport_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """空库首启权威上下文不可用：授权端口拒绝，底层 transport 不被调用。"""
    app = _boot(tmp_path, monkeypatch)
    transport = ScriptedTransport([])
    app.cloud_read_service.register_transport(CloudBackend.CLOUDREVE, transport)
    try:
        snap = app._registry.snapshot()
        assert snap.available is False
        with pytest.raises(CloudAccessDeniedError):
            app.cloud_read_service.list_remote(CloudBackend.CLOUDREVE)
        assert transport.calls == []
    finally:
        app.close()


# ------------------------------------------------- 6. 生产缺可信来源：装配期 fail-closed


def test_production_missing_source_authorizer_fails_closed() -> None:
    """生产缺闸门 / 注册表：授权器构造期即拒绝，不留下可放行的只读端口。"""
    with pytest.raises(CloudAccessDeniedError):
        PolicyCloudReadAuthorizer(None, None)


# ------------------------------------------------- 7. 直调适配器不能绕过闸门


def test_direct_adapter_call_cannot_bypass_gate_office() -> None:
    """绕过引擎直调 Cloudreve / S3 适配器：list / head 均先过授权端口。"""
    registry = _office_registry()
    gate = PolicyGate(registry)
    auth = PolicyCloudReadAuthorizer(gate, registry)

    specs = [
        (CloudreveAdapter, _config(CloudBackend.CLOUDREVE)),
        (S3CompatAdapter, _config(CloudBackend.S3_COMPAT)),
    ]
    for cls, cfg in specs:
        transport = ScriptedTransport([])
        adapter = cls(cfg, transport, auth)
        with pytest.raises(CloudAccessDeniedError):
            adapter.list_dir("")
        with pytest.raises(CloudAccessDeniedError):
            adapter.head_object("x.txt")
        assert transport.calls == []


# ------------------------------------------------- 8. 经引擎同样受保护


def test_engine_call_also_protected_office() -> None:
    """经 ReconcileEngine 调用：适配器内置授权端口兜底，拒绝且 transport 为零。"""
    registry = _office_registry()
    gate = PolicyGate(registry)
    auth = PolicyCloudReadAuthorizer(gate, registry)
    transport = ScriptedTransport([])
    adapter = CloudreveAdapter(_config(CloudBackend.CLOUDREVE), transport, auth)
    engine = ReconcileEngine(adapter)

    with pytest.raises(CloudAccessDeniedError):
        engine.reconcile([], remote_prefix="")
    assert transport.calls == []


# ------------------------------------------------- 9. 零字节文件大小 0 保留


def test_zero_byte_file_size_preserved(tmp_path: Path) -> None:
    """合法零字节文件 size=0 作为有效值保留，不被 ``or None`` 误判为大小未知。"""
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    with db.session() as s:
        s.add(BookRow(book_id="z1", title="零字节", author="甲"))
        s.add(BookFileRow(
            file_id="f-z1", book_id="z1", source_path="books/zero.txt",
            sha256="", size=0,
        ))
    try:
        items = collect_local_inventory(db)
        assert len(items) == 1
        assert items[0].size == 0
        assert items[0].size is not None
    finally:
        db.close()


# ------------------------------------------------- 10. 装配不带真实传输


def test_service_has_no_real_transport_assembled() -> None:
    """受控装配不接真实 HTTP 传输；未注册隔离传输时只读调用报错，不联网。"""
    registry = _home_registry()
    gate = PolicyGate(registry)
    service = CloudReadService(gate, registry)  # 无 transports 注入
    with pytest.raises(CloudRequestFailedError):
        service.list_remote(CloudBackend.CLOUDREVE)


# 隔离测试豁免授权器可被显式构造（生产装配不使用该形态）。
def test_isolated_test_authorizer_is_explicit_only() -> None:
    auth = IsolatedTestAuthorizer()
    auth.check_read()  # 不查闸门 / 注册表，隔离测试显式豁免。
