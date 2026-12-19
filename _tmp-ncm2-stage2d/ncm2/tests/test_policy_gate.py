"""批次 D · D2 策略闸门与上下文提供者单元测试（隔离环境，不连真实云盘）。

覆盖设计稿准入层用例：T01–T04、T21、T30、T31，以及默认拒绝 / 上下文不可用 /
未知要素拒绝 / OFFICE 例外硬约束 / 类别一致性 / 既有二元组契约兼容。

口径：本阶段只落地准入闸门；M5b 执行层要素复核归 D4，授权持久化归 D3。
以下断言只针对准入结论，不代表对应动作已在执行层放行。
"""

from __future__ import annotations

import pytest

from ncm2.security import (
    Action,
    Category,
    ContextSnapshot,
    LocalModeProvider,
    Mode,
    PolicyGate,
    Scope,
    Source,
    SecurityContext,
    Visibility,
)
from ncm2.security.policy_gate import (
    CODE_CATEGORY_ACTION_MISMATCH,
    CODE_CONTEXT_UNAVAILABLE,
    CODE_DEFAULT_DENY,
    CODE_EXCEPTION_ACTION_NOT_ALLOWED,
    CODE_EXCEPTION_OBJECT_LIMIT,
    CODE_EXCEPTION_OBJECTS_EMPTY,
    CODE_EXCEPTION_SINGLE_COUNT,
    CODE_EXCEPTION_SCOPE_ALL_FORBIDDEN,
    CODE_RESTRICTED_CONTROLLED,
    CODE_READONLY_INSUFFICIENT,
    CODE_UNKNOWN_ACTION,
    CODE_UNKNOWN_AUTHORIZATION,
    CODE_UNKNOWN_MODE,
    CODE_UNKNOWN_SCOPE,
    CODE_UNKNOWN_SOURCE,
)


def _gate(mode: str, authorization: str = "rw", *, available: bool = True) -> PolicyGate:
    return PolicyGate(
        LocalModeProvider(mode=mode, authorization=authorization, available=available)
    )


# ---- T01–T04：OFFICE 默认策略 ----

def test_t01_office_default_cloud_upload_denied():
    """T01：OFFICE 下无例外授权发起上传，准入拒绝。"""
    decision = _gate("office").decide(action=Action.CLOUD_UPLOAD)
    assert not decision.allowed
    assert decision.is_denied
    assert decision.reason_code == CODE_DEFAULT_DENY
    assert decision.visibility is Visibility.EXECUTION_FORBIDDEN


def test_t02_office_default_cloud_download_denied():
    """T02：OFFICE 下普通云端下载默认拒绝。"""
    decision = _gate("office").decide(action=Action.CLOUD_DOWNLOAD)
    assert not decision.allowed
    assert decision.reason_code == CODE_DEFAULT_DENY


def test_t03_office_default_cloud_delete_denied():
    """T03：OFFICE 下云端删除无入口 / 拒绝。"""
    decision = _gate("office").decide(action=Action.CLOUD_DELETE)
    assert not decision.allowed
    assert decision.reason_code == CODE_DEFAULT_DENY


def test_t04_office_local_metadata_write_allowed():
    """T04：OFFICE 下本地元数据编辑准入允许。"""
    decision = _gate("office").decide(action=Action.METADATA_WRITE)
    assert decision.allowed
    assert decision.status.value == "allowed"


def test_office_read_local_allowed():
    decision = _gate("office").decide(action=Action.READ_LOCAL)
    assert decision.allowed


# ---- T21：HOME 正常权限路径 ----

def test_t21_home_cloud_upload_allowed():
    """T21：HOME 下合规上传准入允许（仍需执行层当场核验）。"""
    decision = _gate("home").decide(action=Action.CLOUD_UPLOAD)
    assert decision.allowed


def test_home_read_and_local_write_allowed():
    assert _gate("home").decide(action=Action.READ_LOCAL).allowed
    assert _gate("home").decide(action=Action.LOCAL_WRITE).allowed


def test_home_cloud_delete_is_restricted_not_auto_allowed():
    """HOME 云端删除为受控动作，准入层不自动放行（需高风险二次确认）。"""
    decision = _gate("home").decide(action=Action.CLOUD_DELETE)
    assert not decision.allowed
    assert decision.reason_code == CODE_RESTRICTED_CONTROLLED


# ---- T30 / T31：OFFICE 例外硬约束 ----

def test_t30_office_exception_all_scope_denied():
    """T30：OFFICE 例外使用 ALL 范围，准入拒绝（双层兜底之闸门层）。"""
    decision = _gate("office").decide(
        action=Action.CLOUD_UPLOAD, scope=Scope.ALL, source=Source.EXCEPTION,
        object_count=19,
    )
    assert not decision.allowed
    assert decision.reason_code == CODE_EXCEPTION_SCOPE_ALL_FORBIDDEN


def test_t31_office_exception_selected_over_limit_denied():
    """T31：SELECTED 超出对象上限（20）拒绝签发。"""
    decision = _gate("office").decide(
        action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED, source=Source.EXCEPTION,
        object_count=21,
    )
    assert not decision.allowed
    assert decision.reason_code == CODE_EXCEPTION_OBJECT_LIMIT


def test_office_exception_selected_within_limit_allowed():
    """上限内（19 条）、白名单动作、SELECTED 明细非空，例外准入通过。"""
    decision = _gate("office").decide(
        action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED, source=Source.EXCEPTION,
        object_count=19,
    )
    assert decision.allowed


def test_office_exception_single_one_object_allowed():
    decision = _gate("office").decide(
        action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE, source=Source.EXCEPTION,
        object_count=1,
    )
    assert decision.allowed


def test_office_exception_selected_empty_objects_denied():
    decision = _gate("office").decide(
        action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED, source=Source.EXCEPTION,
        object_count=0,
    )
    assert not decision.allowed
    assert decision.reason_code == CODE_EXCEPTION_OBJECTS_EMPTY


def test_office_exception_single_count_mismatch_denied():
    decision = _gate("office").decide(
        action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE, source=Source.EXCEPTION,
        object_count=3,
    )
    assert not decision.allowed
    assert decision.reason_code == CODE_EXCEPTION_SINGLE_COUNT


@pytest.mark.parametrize("action", [
    Action.CLOUD_MOVE, Action.CLOUD_DOWNLOAD, Action.DOWNLOAD_BAIDU,
    Action.CLOUD_SYNC, Action.CLOUD_DELETE,
])
def test_office_exception_non_upload_action_denied(action):
    """第一版例外白名单仅 CLOUD_UPLOAD；归类 / 删除 / 同步 / 下载不开放。"""
    decision = _gate("office").decide(
        action=action, scope=Scope.SELECTED, source=Source.EXCEPTION,
        object_count=3,
    )
    assert not decision.allowed
    assert decision.reason_code == CODE_EXCEPTION_ACTION_NOT_ALLOWED


def test_baidu_download_is_independent_channel_denied_in_office():
    """百度分享下载独立通道，未完成设计前 OFFICE 默认禁止。"""
    decision = _gate("office").decide(action=Action.DOWNLOAD_BAIDU)
    assert not decision.allowed
    assert decision.reason_code == CODE_DEFAULT_DENY


# ---- 默认拒绝：未知要素 / 上下文不可用 ----

def test_unknown_action_denied():
    decision = _gate("home").decide(action="remote_hack")
    assert not decision.allowed
    assert decision.reason_code == CODE_UNKNOWN_ACTION


def test_unknown_scope_denied():
    decision = _gate("home").decide(action=Action.CLOUD_UPLOAD, scope="whole_library")
    assert not decision.allowed
    assert decision.reason_code == CODE_UNKNOWN_SCOPE


def test_unknown_source_denied():
    decision = _gate("home").decide(
        action=Action.CLOUD_UPLOAD, source="super_user",
    )
    assert not decision.allowed
    assert decision.reason_code == CODE_UNKNOWN_SOURCE


def test_unknown_mode_denied():
    """无法归一化的旧版模式（local）不默认落到 HOME 放开。"""
    decision = _gate("local").decide(action=Action.CLOUD_UPLOAD)
    assert not decision.allowed
    assert decision.reason_code == CODE_UNKNOWN_MODE


def test_category_action_mismatch_denied():
    decision = _gate("home").decide(
        action=Action.CLOUD_UPLOAD, category=Category.LOCAL,
    )
    assert not decision.allowed
    assert decision.reason_code == CODE_CATEGORY_ACTION_MISMATCH


def test_context_unavailable_when_provider_unavailable():
    gate = PolicyGate(LocalModeProvider("office", available=False))
    decision = gate.decide(action=Action.METADATA_WRITE)
    assert not decision.allowed
    assert decision.reason_code == CODE_CONTEXT_UNAVAILABLE


def test_context_unavailable_when_provider_raises():
    class BrokenProvider:
        def snapshot(self):
            raise RuntimeError("provider exploded")

    gate = PolicyGate(BrokenProvider())
    decision = gate.decide(action=Action.METADATA_WRITE)
    assert not decision.allowed
    assert decision.reason_code == CODE_CONTEXT_UNAVAILABLE


def test_context_unavailable_when_no_provider_and_no_mode():
    """调用方未注入提供者：不得自动放行。"""
    gate = PolicyGate()
    decision = gate.decide(action=Action.METADATA_WRITE)
    assert not decision.allowed
    assert decision.reason_code == CODE_CONTEXT_UNAVAILABLE


# ---- D2.1 P1-1：运行模式必须来自 Provider，不可被参数覆盖 ----

def test_decide_has_no_mode_or_authorization_override_params():
    """decide 公开 API 不保留 mode / authorization 覆盖参数（堵绕过通道）。"""
    import inspect

    params = inspect.signature(PolicyGate.decide).parameters
    assert "mode" not in params
    assert "authorization" not in params


def test_office_provider_cannot_be_forced_to_home():
    """Provider 为 OFFICE，调用方无法把模式改成 HOME 放行上传。"""
    gate = _gate("office", "rw")
    decision = gate.decide(action=Action.CLOUD_UPLOAD)
    assert not decision.allowed
    assert decision.reason_code == CODE_DEFAULT_DENY
    assert decision.mode == "office"


def test_home_provider_cannot_be_forced_to_office():
    """Provider 为 HOME，按 HOME 判定；无法强制改成 OFFICE 口径拒绝。"""
    gate = _gate("home", "rw")
    decision = gate.decide(action=Action.CLOUD_UPLOAD)
    assert decision.allowed
    assert decision.mode == "home"


def test_unavailable_provider_rejected_even_if_caller_claims_mode():
    """Provider 不可用时，即便调用方想给模式也不放行（无覆盖参数）。"""
    gate = PolicyGate(LocalModeProvider("office", available=False))
    decision = gate.decide(action=Action.READ_LOCAL)
    assert not decision.allowed
    assert decision.reason_code == CODE_CONTEXT_UNAVAILABLE


# ---- D2.1 P1-2：ro/rw 授权等级参与准入 ----

def test_office_ro_read_local_allowed():
    """OFFICE + ro + 本地只读：允许。"""
    decision = _gate("office", "ro").decide(action=Action.READ_LOCAL)
    assert decision.allowed


def test_office_ro_metadata_write_denied():
    """OFFICE + ro + 元数据写：等级不足拒绝。"""
    decision = _gate("office", "ro").decide(action=Action.METADATA_WRITE)
    assert not decision.allowed
    assert decision.reason_code == CODE_READONLY_INSUFFICIENT


def test_home_ro_cloud_upload_denied():
    """HOME + ro + 云端上传：等级不足拒绝（不因 HOME 矩阵允许就放行）。"""
    decision = _gate("home", "ro").decide(action=Action.CLOUD_UPLOAD)
    assert not decision.allowed
    assert decision.reason_code == CODE_READONLY_INSUFFICIENT


def test_home_rw_cloud_upload_allowed():
    """HOME + rw + 云端上传：准入允许（仍须执行层当场核验）。"""
    decision = _gate("home", "rw").decide(action=Action.CLOUD_UPLOAD)
    assert decision.allowed


def test_unknown_authorization_denied():
    """未知 / 非法授权等级保守拒绝，不降级为 ro 放行。"""
    decision = _gate("home", "superuser").decide(action=Action.READ_LOCAL)
    assert not decision.allowed
    assert decision.reason_code == CODE_UNKNOWN_AUTHORIZATION


def test_empty_authorization_denied():
    """空授权等级保守拒绝。"""
    decision = _gate("home", "").decide(action=Action.READ_LOCAL)
    assert not decision.allowed
    assert decision.reason_code == CODE_UNKNOWN_AUTHORIZATION


# ---- 上下文提供者 / 快照与既有契约兼容 ----

def test_local_mode_provider_snapshot_fields():
    provider = LocalModeProvider(mode="office", authorization="rw")
    snap = provider.snapshot()
    assert isinstance(snap, ContextSnapshot)
    assert snap.mode == "office"
    assert snap.authorization == "rw"
    assert snap.available is True
    assert snap.normalized_mode is Mode.OFFICE


def test_local_mode_provider_exception_converges_to_unavailable():
    provider = LocalModeProvider("home")
    provider.set_available(False)
    snap = provider.snapshot()
    assert snap.available is False


def test_security_context_snapshot_bridges_to_context_snapshot():
    """既有 SecurityContext 增量产出规范快照，且 current() 二元组契约不变。"""
    ctx = SecurityContext(mode="office", authorization="rw")
    mode, authorization = ctx.current()
    assert mode == "office" and authorization == "rw"

    snap = ctx.snapshot()
    assert snap.mode == "office"
    assert snap.authorization == "rw"
    assert snap.available is True
    assert snap.normalized_mode is Mode.OFFICE


def test_security_context_unavailable_snapshot_is_not_available():
    ctx = SecurityContext(mode="home", authorization="ro", available=False)
    snap = ctx.snapshot()
    assert snap.available is False


def test_security_context_provider_exception_still_compatible():
    def broken():
        raise RuntimeError("no context")

    ctx = SecurityContext("local", "rw", provider=broken)
    snap = ctx.snapshot()
    assert snap.available is False
